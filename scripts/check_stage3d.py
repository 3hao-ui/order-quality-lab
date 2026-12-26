"""Fourteen cancellation groups over real HTTP and a disposable SQLite database.

Expected cents are handwritten. sqlite3 independently inspects committed state;
paid/refunded are SQL conflict fixtures, not implemented payment/refund APIs.
The two finite concurrency experiments make no production-load or MySQL claim.
"""
import gc
import http.client
import json
import platform
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from check_stage2b import SENSITIVE, UNSET, call, free_port, launch, redact, stop
from app.db.migrate import upgrade
from app.db.seed import seed_demo
from app.db.session import make_engine, make_session_factory

REPORTS = ROOT / "reports" / "stage-3d"
ORDERS = "/api/v1/orders"
MARKER = "stage3d-private-body-query-marker"
CLIENT_ID = "stage3d-private-client-request-id"
INTERNAL_MARKER = "stage3d_internal_trigger_failure"
SENSITIVE.update({MARKER, CLIENT_ID, "stage3d-invalid-bearer"})
PRODUCTS = ((101, "组合甲", 1500, 1000, 1), (102, "组合乙", 4200, 1000, 1),
            (103, "共享库存", 2500, 10, 1))
NORMAL_ITEMS = [
    {"product_id": 101, "name": "组合甲", "unit_price_cents": 1500,
     "quantity": 3, "line_total_cents": 4500},
    {"product_id": 102, "name": "组合乙", "unit_price_cents": 4200,
     "quantity": 4, "line_total_cents": 16800},
]
NORMAL_TOTALS = (21300, 2000, 0, 19300)


class CancellationChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        REPORTS.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix="orderlab-cancel-http-", dir=REPORTS)
        cls.cleanup_attempts = 0
        cls.addClassCleanup(cls.cleanup_temporary)
        cls.path = (Path(cls.temporary.name) / "isolated.sqlite3").resolve()
        if cls.path.parent != Path(cls.temporary.name).resolve():
            raise RuntimeError("Refusing a database outside the disposable directory")
        upgrade(cls.path)
        engine = make_engine(cls.path)
        try:
            with make_session_factory(engine).begin() as session:
                seed_demo(session)
        finally:
            engine.dispose()
        cls.port = free_port()
        cls.log_path = Path(cls.temporary.name) / "server.log"
        cls.log_file = cls.log_path.open("w", encoding="utf-8")
        cls.addClassCleanup(cls.log_file.close)
        cls.process = None
        cls.addClassCleanup(lambda: stop(cls.process))
        cls.observed_requests = {}
        cls.successful_cancellations = {}
        cls.observation_lock = threading.Lock()
        cls.sql_snapshot_checks = 0
        cls.concurrency_observations = []
        cls.lock_observations = []
        cls.restart_observations = []
        cls.audit_observations = []
        cls.failure_observations = []
        cls.process = launch(cls.port, cls.path, cls.log_file)
        cls.tokens, cls.users = {}, {}
        for username, password in (("student_a", "Study-A-2027!"),
                                   ("student_b", "Study-B-2027!"),
                                   ("admin", "Study-Admin-2027!")):
            code, _, body = call(cls.port, "/api/v1/auth/login", "POST",
                                 {"username": username, "password": password})
            if code != 200 or not isinstance(body.get("access_token"), str):
                raise AssertionError("Disposable test login failed")
            cls.tokens[username], cls.users[username] = body["access_token"], body["user"]["id"]

    @classmethod
    def cleanup_temporary(cls):
        # Stop/log close cleanups run first. Collect unreachable cycles before
        # bounded Windows file-removal retries; a final failure remains an error.
        for attempt in range(4):
            cls.cleanup_attempts = attempt + 1
            gc.collect()
            try:
                cls.temporary.cleanup()
                return
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.1)

    def setUp(self):
        # Retain redaction markers before fixtures are removed, so final log
        # checks also cover hashes and keys from earlier groups.
        for query in ("SELECT request_hash FROM orders", "SELECT token_hash FROM sessions",
                      "SELECT password_hash FROM users"):
            SENSITIVE.update(row[0] for row in self.read(query))
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("DROP TRIGGER IF EXISTS stage3d_reject_second_release")
            connection.execute("DROP TRIGGER IF EXISTS stage3d_reject_cancel_audit")
            for table in ("audit_events", "order_items", "orders", "products"):
                connection.execute(f"DELETE FROM {table}")
            connection.executemany(
                "INSERT INTO products (id,name,price_cents,stock,active) VALUES (?,?,?,?,?)", PRODUCTS)

    def read(self, query, parameters=()):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as connection:
            return connection.execute(query, parameters).fetchall()

    def mutate(self, query, parameters=()):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute(query, parameters)

    def snapshot(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as connection:
            schema = tuple(connection.execute(
                "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall())
            tables = [row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            rows = []
            for table in tables:
                quoted = '"' + table.replace('"', '""') + '"'
                values = connection.execute(f"SELECT * FROM {quoted}").fetchall()
                rows.append((table, tuple(sorted(values, key=repr))))
            return schema, tuple(rows)

    def unchanged(self, before):
        self.assertTrue(before == self.snapshot(), "Request changed schema or persisted rows unexpectedly")
        type(self).sql_snapshot_checks += 1

    def observe(self, path, response):
        status, headers, body = response
        if path.startswith(ORDERS):
            self.assertEqual(headers.get("cache-control"), "no-store")
        request_id = headers.get("x-request-id", "")
        self.assertRegex(request_id, r"^[0-9a-f]{32}$")
        with self.observation_lock:
            self.assertNotIn(request_id, self.observed_requests)
            self.observed_requests[request_id] = status
            if path.endswith("/cancel") and status == 200:
                self.successful_cancellations[request_id] = body["id"]
        return status, headers, body

    def request(self, path, method="GET", payload=UNSET, token=None, headers=None, raw=None):
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["Authorization"] = f"Bearer {token}"
        return self.observe(path, call(self.port, path, method, payload, request_headers, raw))

    def wire_cancel(self, order_id, *, timeout=12):
        # No body and no idempotency key; the longer socket timeout lets the
        # service finish its bounded retries while an external SQL lock is held.
        path = f"{ORDERS}/{order_id}/cancel"
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)) as connection:
            connection.request("POST", path, body=None, headers={
                "Authorization": f"Bearer {self.tokens['student_a']}", "Content-Length": "0"})
            response = connection.getresponse()
            body = json.loads(response.read())
            return self.observe(path, (response.status,
                                      {key.lower(): value for key, value in response.getheaders()}, body))

    @staticmethod
    def payload(*pairs):
        return {"items": [{"product_id": number, "quantity": quantity} for number, quantity in pairs]}

    def create(self, payload, key, *, user="student_a"):
        SENSITIVE.add(key)
        return self.request(ORDERS, "POST", payload, self.tokens[user], {"Idempotency-Key": key})

    def cancel(self, order_id, *, user="student_a", token=UNSET, payload=UNSET,
               query="", raw=None, headers=None):
        if token is UNSET:
            token = self.tokens[user]
        # UNSET is intentional: {} and null are forbidden nonempty bodies.
        return self.request(f"{ORDERS}/{order_id}/cancel{query}", "POST", payload, token, headers, raw)

    def error(self, response, status):
        code, headers, body = response
        self.assertEqual(code, status)
        expected = {"code", "message", "request_id"}
        if status == 422:
            expected.add("fields")
        self.assertEqual(set(body), expected)
        expected_code = "VALIDATION_ERROR" if status == 422 else (
            "INTERNAL_ERROR" if status == 500 else f"HTTP_{status}")
        self.assertEqual(body["code"], expected_code)
        self.assertEqual(body["request_id"], headers["x-request-id"])
        self.assertTrue(isinstance(body["message"], str) and body["message"])
        if status == 422:
            self.assertTrue(body["fields"])
            for field in body["fields"]:
                self.assertEqual(set(field), {"loc", "type", "message"})
                self.assertTrue(isinstance(field["loc"], list) and field["loc"])
        if status == 401:
            self.assertEqual(headers.get("www-authenticate"), "Bearer")
        if status == 503:
            self.assertEqual(headers.get("retry-after"), "1")
        serialized = json.dumps(body)
        self.assertTrue(all(secret not in serialized for secret in SENSITIVE),
                        "Error response exposed a request secret")
        for field in ('"input"', '"request_key"', '"request_hash"', INTERNAL_MARKER):
            self.assertNotIn(field, serialized)
        if status == 500:
            self.assertEqual(body["message"], "Internal server error")
            for internal in ("sqlite", "INSERT", "UPDATE", "Traceback", "IntegrityError"):
                self.assertNotIn(internal, serialized)
            type(self).failure_observations.append({"test": self._testMethodName,
                                                     "status": status, "request_id": body["request_id"]})
        return body

    def order(self, response, http_status, expected_items, totals, *, status="pending", user="student_a"):
        code, _, body = response
        self.assertEqual(code, http_status)
        self.assertEqual(set(body), {"id", "user_id", "status", "created_at", "currency", "items",
                                     "subtotal_cents", "discount_cents", "shipping_cents", "total_cents"})
        for field in ("id", "user_id", "created_at", "subtotal_cents", "discount_cents",
                      "shipping_cents", "total_cents"):
            self.assertIs(type(body[field]), int)
        self.assertGreater(body["id"], 0)
        self.assertGreater(body["created_at"], 0)
        self.assertEqual(body["user_id"], self.users[user])
        self.assertEqual(body["status"], status)
        self.assertEqual(body["currency"], "CNY")
        self.assertEqual(body["items"], expected_items)
        self.assertEqual(tuple(body[field] for field in (
            "subtotal_cents", "discount_cents", "shipping_cents", "total_cents")), totals)
        for item in body["items"]:
            for field in ("product_id", "unit_price_cents", "quantity", "line_total_cents"):
                self.assertIs(type(item[field]), int)
        self.assertEqual([item["product_id"] for item in body["items"]],
                         sorted(item["product_id"] for item in body["items"]))
        return body

    def normal_order(self, label, *, user="student_a"):
        response = self.create(self.payload((102, 4), (101, 3)), f"stage3d-{label}", user=user)
        self.order(response, 201, NORMAL_ITEMS, NORMAL_TOTALS, user=user)
        self.assertEqual(self.read("SELECT id,stock FROM products ORDER BY id"),
                         [(101, 997), (102, 996), (103, 10)])
        return response

    def assert_cancelled(self, response, creation):
        self.assertEqual(response[0], 200)
        self.assertEqual(response[2], {**creation[2], "status": "cancelled"})
        return response[2]

    def assert_sql(self, creation, cancellation, *, stocks, first_cancel_ids=None):
        body = cancellation[2]
        rows = self.read("SELECT user_id,status,subtotal_cents,discount_cents,shipping_cents,total_cents,"
                         "created_at,request_hash FROM orders WHERE id=?", (body["id"],))
        self.assertEqual(len(rows), 1)
        # All amounts were compared with handwritten expectations at creation;
        # cancellation must preserve those exact committed snapshots.
        self.assertEqual(rows[0][:7], tuple(body[field] for field in (
            "user_id", "status", "subtotal_cents", "discount_cents", "shipping_cents", "total_cents", "created_at")))
        self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", rows[0][7]) is not None)
        SENSITIVE.add(rows[0][7])
        self.assertEqual(self.read(
            "SELECT product_id,name_snapshot,unit_price_cents,quantity FROM order_items "
            "WHERE order_id=? ORDER BY product_id", (body["id"],)),
            [(item["product_id"], item["name"], item["unit_price_cents"], item["quantity"])
             for item in body["items"]])
        audits = self.read("SELECT event_type,actor_id,order_id,request_id,created_at FROM audit_events "
                           "WHERE order_id=? ORDER BY id", (body["id"],))
        self.assertEqual(len(audits), 2)
        self.assertEqual(audits[0][:4], ("order_created", body["user_id"], body["id"],
                                        creation[1]["x-request-id"]))
        self.assertEqual(audits[1][:3], ("order_cancelled", body["user_id"], body["id"]))
        eligible_ids = first_cancel_ids or {cancellation[1]["x-request-id"]}
        self.assertIn(audits[1][3], eligible_ids)
        for audit in audits:
            self.assertIs(type(audit[4]), int)
            self.assertTrue(body["created_at"] <= audit[4] <= int(time.time()))
        for number, stock in stocks.items():
            self.assertEqual(self.read("SELECT stock FROM products WHERE id=?", (number,)), [(stock,)])
        type(self).audit_observations.append({
            "test": self._testMethodName, "order_id": body["id"],
            "creation_request_id": audits[0][3], "cancellation_audit_request_id": audits[1][3],
            "eligible_successful_cancel_request_ids": sorted(eligible_ids),
            "cancel_audit_count": 1, "verified_current_stock": stocks,
        })

    def test_01_normal_cancel_preserves_handwritten_money_and_releases_each_item_once(self):
        creation = self.normal_order("normal")
        response = self.cancel(creation[2]["id"], headers={"X-Request-ID": CLIENT_ID})
        self.order(response, 200, NORMAL_ITEMS, NORMAL_TOTALS, status="cancelled")
        self.assert_cancelled(response, creation)
        self.assertNotEqual(response[1]["x-request-id"], CLIENT_ID)
        self.assert_sql(creation, response, stocks={101: 1000, 102: 1000, 103: 10})
        self.assertEqual(self.read("SELECT version_num FROM alembic_version"), [("0007_mysql_collation",)])
        detail = self.request(f"{ORDERS}/{creation[2]['id']}", token=self.tokens["student_a"])
        self.assertEqual((detail[0], detail[2]), (200, response[2]))

    def test_02_repeated_cancel_returns_same_order_without_stock_or_audit_changes(self):
        creation = self.normal_order("repeat")
        first = self.cancel(creation[2]["id"])
        self.assert_cancelled(first, creation)
        before = self.snapshot()
        for _ in range(3):
            repeated = self.cancel(creation[2]["id"])
            self.assert_cancelled(repeated, creation)
            self.unchanged(before)
        self.assert_sql(creation, first, stocks={101: 1000, 102: 1000})

    def test_03_authentication_role_and_ownership_are_enforced_without_mutation(self):
        creation = self.normal_order("permissions")
        order_id = creation[2]["id"]
        before = self.snapshot()
        for token in (None, "stage3d-invalid-bearer"):
            self.error(self.cancel(order_id, token=token), 401)
        self.error(self.cancel(order_id, user="admin"), 403)
        foreign = self.error(self.cancel(order_id, user="student_b"), 404)
        missing = self.error(self.cancel(2147483647, user="student_b"), 404)
        self.assertEqual((foreign["code"], foreign["message"]), (missing["code"], missing["message"]))
        self.unchanged(before)

    def test_04_strict_order_path_empty_body_and_no_query_values_are_not_echoed(self):
        creation = self.normal_order("validation")
        order_id = creation[2]["id"]
        before = self.snapshot()
        invalid_ids = ("0", "-1", "+1", "01", "1.0", "1e0", "2147483648", "9" * 100,
                       "%201", "1%20", "%EF%BC%91", "stage3d-private-path-value")
        for invalid_id in invalid_ids:
            with self.subTest(path=invalid_id):
                body = self.error(self.cancel(invalid_id), 422)
                self.assertNotIn("stage3d-private-path-value", json.dumps(body))
                self.unchanged(before)
        for label, payload in (("object", {}), ("null", None), ("array", []), ("boolean", False),
                               ("number", 0), ("string", MARKER), ("items", {"extra": MARKER})):
            with self.subTest(body=label):
                self.error(self.cancel(order_id, payload=payload), 422)
                self.unchanged(before)
        for raw in (b" ", b"\n", MARKER.encode("ascii"), b'{"bad":'):
            self.error(self.cancel(order_id, raw=raw), 422)
            self.unchanged(before)
        for query in ("?page=1", "?unused=", "?unused", "?unused=1&unused=2", "?unused=" + MARKER):
            self.error(self.cancel(order_id, query=query), 422)
            self.unchanged(before)
        # Inclusive legal path boundary reaches ownership lookup rather than 422.
        self.error(self.cancel(2147483647), 404)
        self.unchanged(before)
        response = self.cancel(order_id, raw=b"")
        self.assert_cancelled(response, creation)
        self.assert_sql(creation, response, stocks={101: 1000, 102: 1000})

    def test_05_paid_and_refunded_sql_conflict_fixtures_cannot_cancel(self):
        creation = self.normal_order("status-conflicts")
        order_id = creation[2]["id"]
        for status in ("paid", "refunded"):
            with self.subTest(sql_fixture_status=status):
                # Only the isolated database is changed. There is no payment or
                # refund HTTP API in this stage, and this is not an API claim.
                self.mutate("UPDATE orders SET status=? WHERE id=?", (status, order_id))
                before = self.snapshot()
                self.error(self.cancel(order_id), 409)
                self.unchanged(before)
                self.assertEqual(self.read("SELECT event_type FROM audit_events WHERE order_id=?", (order_id,)),
                                 [("order_created",)])

    def test_06_catalog_price_name_and_inactive_changes_do_not_alter_release_or_snapshot(self):
        creation = self.normal_order("catalog-mutation")
        self.mutate("UPDATE products SET name='已改名甲',price_cents=99000,active=0,stock=17 WHERE id=101")
        self.mutate("UPDATE products SET name='已改名乙',price_cents=1,active=0,stock=29 WHERE id=102")
        response = self.cancel(creation[2]["id"])
        self.assert_cancelled(response, creation)
        self.assert_sql(creation, response, stocks={101: 20, 102: 33})
        self.assertEqual(self.read("SELECT id,name,price_cents,active FROM products WHERE id IN (101,102) ORDER BY id"),
                         [(101, "已改名甲", 99000, 0), (102, "已改名乙", 1, 0)])

    def test_07_second_stock_release_failure_rolls_back_every_prior_write(self):
        creation = self.normal_order("second-release-rollback")
        # Whichever item is restored first, fail the next release only after
        # its sibling is already at its original stock inside this transaction.
        self.mutate(f"""CREATE TRIGGER stage3d_reject_second_release BEFORE UPDATE OF stock ON products
            WHEN NEW.stock > OLD.stock AND NEW.id IN (101,102) AND EXISTS
              (SELECT 1 FROM products WHERE id IN (101,102) AND id != NEW.id AND stock=1000)
            BEGIN SELECT RAISE(ABORT, '{INTERNAL_MARKER}'); END""")
        before = self.snapshot()
        self.error(self.cancel(creation[2]["id"]), 500)
        self.unchanged(before)
        self.mutate("DROP TRIGGER stage3d_reject_second_release")
        response = self.cancel(creation[2]["id"])
        self.assert_cancelled(response, creation)
        self.assert_sql(creation, response, stocks={101: 1000, 102: 1000})

        # SQLite's integer affinity permits REAL values, and adding to its
        # largest signed integer can silently become REAL. Neither may produce
        # a successful cancellation or commit a partial stock/status change.
        for label, invalid_stock in (("real-stock", 17.5), ("overflow-stock", 9_223_372_036_854_775_807)):
            with self.subTest(stored_stock=label):
                fixture = self.normal_order(label)
                self.mutate("UPDATE products SET stock=? WHERE id=102", (invalid_stock,))
                before = self.snapshot()
                self.error(self.cancel(fixture[2]["id"]), 500)
                self.unchanged(before)
                self.mutate("UPDATE products SET stock=996 WHERE id=102")
                recovered = self.cancel(fixture[2]["id"])
                self.assert_cancelled(recovered, fixture)
                self.assert_sql(fixture, recovered, stocks={101: 1000, 102: 1000})

    def test_08_cancel_audit_insert_failure_rolls_back_status_and_stock(self):
        creation = self.normal_order("audit-rollback")
        self.mutate(f"""CREATE TRIGGER stage3d_reject_cancel_audit BEFORE INSERT ON audit_events
            WHEN NEW.event_type='order_cancelled'
            BEGIN SELECT RAISE(ABORT, '{INTERNAL_MARKER}'); END""")
        before = self.snapshot()
        self.error(self.cancel(creation[2]["id"]), 500)
        self.unchanged(before)
        self.mutate("DROP TRIGGER stage3d_reject_cancel_audit")
        response = self.cancel(creation[2]["id"])
        self.assert_cancelled(response, creation)
        self.assert_sql(creation, response, stocks={101: 1000, 102: 1000})

    def test_09_cancelled_order_survives_real_process_restart_without_releasing_again(self):
        creation = self.normal_order("restart")
        first = self.cancel(creation[2]["id"])
        self.assert_cancelled(first, creation)
        before = self.snapshot()
        cls = type(self)
        old_process = cls.process
        stop(old_process)
        self.assertIsNotNone(old_process.poll())
        cls.process = None
        cls.process = launch(cls.port, cls.path, cls.log_file)
        self.assertIsNone(cls.process.poll())
        self.assertNotEqual(cls.process.pid, old_process.pid)
        cls.restart_observations.append({"previous_process_stopped": True,
                                         "new_process_pid_differs": True})
        repeated = self.cancel(creation[2]["id"])
        self.assert_cancelled(repeated, creation)
        self.unchanged(before)
        self.assert_sql(creation, first, stocks={101: 1000, 102: 1000})

    def parallel_cancels(self, order_ids, users):
        barrier = threading.Barrier(2)

        def submit(index):
            barrier.wait(timeout=5)
            return self.cancel(order_ids[index], user=users[index])

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit, index) for index in range(2)]
            initial = [future.result(timeout=20) for future in futures]
        final, retries = list(initial), [0, 0]
        for index in range(2):
            self.assertIn(initial[index][0], (200, 503))
            while final[index][0] == 503 and retries[index] < 3:
                self.error(final[index], 503)
                time.sleep(0.1)
                final[index] = self.cancel(order_ids[index], user=users[index])
                retries[index] += 1
        type(self).concurrency_observations.append({
            "test": self._testMethodName, "simultaneous_requests": 2,
            "initial_statuses": [response[0] for response in initial],
            "explicit_retry_counts": retries, "final_statuses": [response[0] for response in final],
        })
        self.assertEqual([response[0] for response in final], [200, 200])
        return final

    def test_10_two_simultaneous_cancels_of_one_order_release_and_audit_once(self):
        creation = self.normal_order("parallel-same-order")
        responses = self.parallel_cancels([creation[2]["id"]] * 2, ["student_a"] * 2)
        for response in responses:
            self.assert_cancelled(response, creation)
        self.assert_sql(creation, responses[0], stocks={101: 1000, 102: 1000},
                        first_cancel_ids={response[1]["x-request-id"] for response in responses})
        self.assertEqual(self.read("SELECT COUNT(*) FROM orders"), [(1,)])
        self.assertEqual(self.read("SELECT COUNT(*) FROM audit_events WHERE event_type='order_cancelled'"), [(1,)])

    def test_11_two_simultaneous_different_orders_add_shared_stock_without_lost_updates(self):
        first = self.create(self.payload((103, 2)), "stage3d-shared-stock-a")
        self.order(first, 201, [{"product_id": 103, "name": "共享库存", "unit_price_cents": 2500,
                                "quantity": 2, "line_total_cents": 5000}], (5000, 0, 1000, 6000))
        second = self.create(self.payload((103, 3)), "stage3d-shared-stock-b", user="student_b")
        self.order(second, 201, [{"product_id": 103, "name": "共享库存", "unit_price_cents": 2500,
                                 "quantity": 3, "line_total_cents": 7500}],
                   (7500, 0, 1000, 8500), user="student_b")
        self.assertEqual(self.read("SELECT stock FROM products WHERE id=103"), [(5,)])
        responses = self.parallel_cancels([first[2]["id"], second[2]["id"]], ["student_a", "student_b"])
        for creation, response in zip((first, second), responses):
            self.assert_cancelled(response, creation)
            self.assert_sql(creation, response, stocks={103: 10})
        self.assertEqual(self.read("SELECT COUNT(*) FROM audit_events WHERE event_type='order_cancelled'"), [(2,)])

    def test_12_immediate_and_exclusive_locks_return_503_then_recover_without_mutation(self):
        for mode in ("IMMEDIATE", "EXCLUSIVE"):
            with self.subTest(lock=mode):
                creation = self.normal_order(f"lock-{mode.lower()}")
                before = self.snapshot()
                with closing(sqlite3.connect(self.path)) as lock:
                    lock.execute(f"BEGIN {mode}")
                    try:
                        started = time.monotonic()
                        response = self.wire_cancel(creation[2]["id"])
                        elapsed = time.monotonic() - started
                        self.error(response, 503)
                        self.assertLess(elapsed, 8, "SQLite busy handling did not stop within a bounded time")
                    finally:
                        lock.rollback()
                self.unchanged(before)
                recovered = self.cancel(creation[2]["id"])
                self.assert_cancelled(recovered, creation)
                self.assert_sql(creation, recovered, stocks={101: 1000, 102: 1000})
                type(self).lock_observations.append({"lock_mode": mode, "status": response[0],
                                                     "retry_after": response[1]["retry-after"],
                                                     "elapsed_seconds": round(elapsed, 3),
                                                     "recovery_status": recovered[0]})

    def test_13_original_creation_key_replays_cancelled_and_new_key_creates_a_new_order(self):
        payload, key = self.payload((102, 4), (101, 3)), "stage3d-creation-replay"
        creation = self.create(payload, key)
        self.order(creation, 201, NORMAL_ITEMS, NORMAL_TOTALS)
        cancelled = self.cancel(creation[2]["id"])
        self.assert_cancelled(cancelled, creation)
        before = self.snapshot()
        replay = self.create(self.payload((101, 3), (102, 4)), key)
        self.assertEqual((replay[0], replay[2]), (200, cancelled[2]))
        self.unchanged(before)
        new_order = self.create(payload, "stage3d-creation-new-key")
        self.order(new_order, 201, NORMAL_ITEMS, NORMAL_TOTALS)
        self.assertNotEqual(new_order[2]["id"], creation[2]["id"])
        self.assertEqual(self.read("SELECT id,stock FROM products ORDER BY id"),
                         [(101, 997), (102, 996), (103, 10)])
        self.assert_sql(creation, cancelled, stocks={101: 997, 102: 996})
        self.assertEqual(self.read("SELECT status FROM orders ORDER BY id"), [("cancelled",), ("pending",)])
        self.assertEqual(self.read("SELECT event_type,COUNT(*) FROM audit_events GROUP BY event_type ORDER BY event_type"),
                         [("order_cancelled", 1), ("order_created", 2)])

    def test_14_openapi_and_success_logs_correlate_orders_without_secret_values(self):
        creation = self.normal_order("openapi-secret-key")
        cancelled = self.cancel(creation[2]["id"], headers={"X-Request-ID": CLIENT_ID})
        self.assert_cancelled(cancelled, creation)
        for query in ("SELECT request_hash FROM orders", "SELECT token_hash FROM sessions",
                      "SELECT password_hash FROM users"):
            SENSITIVE.update(row[0] for row in self.read(query))
        document_response = self.request("/openapi.json")
        self.assertEqual(document_response[0], 200)
        document = document_response[2]
        schemes = document["components"]["securitySchemes"]
        bearer = {name for name, scheme in schemes.items()
                  if scheme.get("type") == "http" and scheme.get("scheme", "").lower() == "bearer"}
        operation = document["paths"][ORDERS + "/{order_id}/cancel"]["post"]
        security = operation.get("security", [])
        self.assertTrue(security and all(set(requirement) & bearer for requirement in security))
        for status in ("200", "401", "403", "404", "409", "422", "503"):
            self.assertIn(status, operation["responses"])
        self.assertNotIn("requestBody", operation)
        self.assertFalse([parameter for parameter in operation.get("parameters", [])
                          if parameter["in"] == "header" and parameter["name"].lower() == "idempotency-key"])
        path_parameters = [parameter for parameter in operation.get("parameters", [])
                           if parameter["in"] == "path" and parameter["name"] == "order_id"]
        self.assertEqual(len(path_parameters), 1)
        self.assertTrue(path_parameters[0]["required"])
        schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        while "$ref" in schema:
            schema = document["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
        self.assertEqual(set(schema["properties"]), set(cancelled[2]))
        serialized = json.dumps(document)
        self.assertTrue(all(secret not in serialized for secret in SENSITIVE), "OpenAPI exposed a secret")
        for private_field in ("request_key", "request_hash", "token_hash", "password_hash"):
            self.assertNotIn(private_field, serialized)
        logs = self.log_path.read_text(encoding="utf-8")
        self.assertTrue(all(secret not in logs for secret in SENSITIVE), "Server logs exposed a secret")
        for field in ('"password"', '"authorization"', '"access_token"', '"body"', '"idempotency-key"'):
            self.assertNotIn(field, logs.lower())
        records = [json.loads(line) for line in logs.splitlines() if line.startswith("{")]
        logged = {record["request_id"]: record for record in records
                  if "request_id" in record and "status" in record}
        for request_id, status in self.observed_requests.items():
            self.assertEqual(logged.get(request_id, {}).get("status"), status,
                             "Request ID/status missing from structured logs")
        for request_id, order_id in self.successful_cancellations.items():
            self.assertEqual(logged[request_id].get("order_id"), order_id,
                             "Successful cancellation log must contain its order ID")


class RecordedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = []

    def _exc_info_to_string(self, err, test):
        return redact(super()._exc_info_to_string(err, test))

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id().split(".")[-1])


def main():
    REPORTS.mkdir(parents=True, exist_ok=True)
    destination = REPORTS / "verification.json"
    report = {
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "python": sys.version, "platform": platform.platform(), "status": "running",
        "scope": "Stage 3.4: real HTTP against disposable SQLite; handwritten expected cents; independent sqlite3 state and audit checks; two finite simultaneous-cancellation experiments. No formal database changes, MySQL or production-load claims.",
        "status_conflict_fixture_limit": "paid and refunded are isolated SQL fixtures only; no payment/refund API is claimed or exercised.",
        "planned_test_groups": 14, "tests_run": 0, "passed": [], "failures": [],
        "request_count_excludes": "Preparation logins and server readiness probes.",
    }
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(CancellationChecks))
        report.update(status="passed" if result.wasSuccessful() else "failed", tests_run=result.testsRun,
                      passed=result.passed,
                      failures=[{"test": test.id(), "traceback": redact(error)}
                                for test, error in result.failures + result.errors],
                      http_requests_observed=len(getattr(CancellationChecks, "observed_requests", {})),
                      successful_cancel_responses=len(getattr(CancellationChecks, "successful_cancellations", {})),
                      full_database_unchanged_checks=getattr(CancellationChecks, "sql_snapshot_checks", 0),
                      sqlite_concurrency_observations=getattr(CancellationChecks, "concurrency_observations", []),
                      sqlite_lock_observations=getattr(CancellationChecks, "lock_observations", []),
                      real_restart_observations=getattr(CancellationChecks, "restart_observations", []),
                      verified_audit_observations=getattr(CancellationChecks, "audit_observations", []),
                      rollback_failure_responses=getattr(CancellationChecks, "failure_observations", []))
    except BaseException as error:
        report.update(status="interrupted", error=redact(f"{type(error).__name__}: {error}"))
        raise
    finally:
        process = getattr(CancellationChecks, "process", None)
        stop(process)
        CancellationChecks.doClassCleanups()
        temporary = getattr(CancellationChecks, "temporary", None)
        report["server_process_stopped"] = process is not None and process.poll() is not None
        report["temporary_directory_removed"] = temporary is not None and not Path(temporary.name).exists()
        report["cleanup_attempts"] = getattr(CancellationChecks, "cleanup_attempts", 0)
        report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Stage 3d: {report['status']}; {len(report['passed'])}/{report['tests_run']} groups passed.")
        print(f"Report: {destination}")
    raise SystemExit(0 if report["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
