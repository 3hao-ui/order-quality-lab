"""Sixteen payment groups over real HTTP and independent disposable SQLite SQL.

Expected cents are handwritten, including shipping and discount examples.
Finite concurrency experiments cover SQLite only, not production load/MySQL.
The payment is a local teaching ledger; no gateway or real money is involved.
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
from urllib.error import HTTPError
from urllib.request import Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from check_stage2b import HTTP, SENSITIVE, UNSET, call, free_port, launch, redact, stop
from app.db.migrate import upgrade
from app.db.seed import seed_demo
from app.db.session import make_engine, make_session_factory

REPORTS = ROOT / "reports" / "stage-4a"
ORDERS = "/api/v1/orders"
MARKER = "stage4a-private-body-query-marker"
CLIENT_ID = "stage4a-private-client-request-id"
INTERNAL_MARKER = "stage4a_internal_trigger_failure"
SENSITIVE.update({MARKER, CLIENT_ID, "stage4a-invalid-bearer"})
PRODUCTS = ((101, "组合甲", 1500, 1000, 1), (102, "组合乙", 4200, 1000, 1),
            (103, "含运费商品", 2500, 1000, 1))
NORMAL_ITEMS = [
    {"product_id": 101, "name": "组合甲", "unit_price_cents": 1500,
     "quantity": 3, "line_total_cents": 4500},
    {"product_id": 102, "name": "组合乙", "unit_price_cents": 4200,
     "quantity": 4, "line_total_cents": 16800},
]
NORMAL_TOTALS = (21300, 2000, 0, 19300)
TRIGGERS = ("stage4a_reject_payment", "stage4a_reject_paid_audit", "stage4a_nonlock_failure")


class PaymentChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        REPORTS.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix="payment-http-", dir=REPORTS)
        cls.addClassCleanup(cls.cleanup_temporary)
        cls.path = (Path(cls.temporary.name) / "isolated.sqlite3").resolve()
        if cls.path.parent != Path(cls.temporary.name).resolve() or not cls.path.is_relative_to(ROOT):
            raise RuntimeError("Refusing a database outside the disposable project directory")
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
        cls.observed_requests, cls.successful_payments = {}, {}
        cls.observation_lock = threading.Lock()
        cls.sql_snapshot_checks = 0
        cls.concurrency_observations, cls.lock_observations = [], []
        cls.restart_observations, cls.audit_observations = [], []
        cls.failure_observations, cls.storage_observations = [], []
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
        # SQLite/SQLAlchemy exception cycles can delay Windows handle release.
        # Stop/log close cleanups run first; never ignore a failed final removal.
        for attempt in range(4):
            gc.collect()
            try:
                cls.temporary.cleanup()
                return
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.1)

    def setUp(self):
        for query in ("SELECT request_hash FROM orders", "SELECT token_hash FROM sessions",
                      "SELECT password_hash FROM users"):
            SENSITIVE.update(row[0] for row in self.read(query))
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("PRAGMA foreign_keys=ON")
            for trigger in TRIGGERS:
                connection.execute(f"DROP TRIGGER IF EXISTS {trigger}")
            for table in ("audit_events", "payments", "order_items", "orders", "products"):
                connection.execute(f"DELETE FROM {table}")
            connection.executemany(
                "INSERT INTO products (id,name,price_cents,stock,active) VALUES (?,?,?,?,?)", PRODUCTS)

    def read(self, query, parameters=()):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as connection:
            return connection.execute(query, parameters).fetchall()

    def mutate(self, query, parameters=(), *, corrupt_fixture=False):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("PRAGMA foreign_keys=ON")
            if corrupt_fixture:
                # This is deliberately corrupt test data, confined to the
                # disposable file; the service must reject it, not repair it.
                connection.execute("PRAGMA ignore_check_constraints=ON")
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
        if path.startswith((ORDERS, "/api/v1/admin/orders")):
            self.assertEqual(headers.get("cache-control"), "no-store")
        request_id = headers.get("x-request-id", "")
        self.assertRegex(request_id, r"^[0-9a-f]{32}$")
        with self.observation_lock:
            self.assertNotIn(request_id, self.observed_requests)
            self.observed_requests[request_id] = status
            if path.endswith("/pay") and status == 200:
                self.successful_payments[request_id] = body["order_id"]
        return status, headers, body

    def request(self, path, method="GET", payload=UNSET, token=None, headers=None, raw=None):
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["Authorization"] = f"Bearer {token}"
        body = raw if payload is UNSET else json.dumps(payload).encode("utf-8")
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        request = Request(f"http://127.0.0.1:{self.port}{path}", data=body,
                          headers=request_headers, method=method)
        try:
            response = HTTP.open(request, timeout=12)
        except HTTPError as error:
            response = error
        with response:
            try:
                decoded = json.loads(response.read())
            except (ValueError, UnicodeDecodeError):
                raise AssertionError("HTTP response must contain valid JSON") from None
            return self.observe(path, (response.status,
                {key.lower(): value for key, value in response.headers.items()}, decoded))

    @staticmethod
    def payload(*pairs):
        return {"items": [{"product_id": number, "quantity": quantity} for number, quantity in pairs]}

    def create(self, payload, key, *, user="student_a"):
        SENSITIVE.add(key)
        return self.request(ORDERS, "POST", payload, self.tokens[user], {"Idempotency-Key": key})

    def pay(self, order_id, *, user="student_a", token=UNSET, payload=UNSET,
            query="", raw=None, headers=None):
        if token is UNSET:
            token = self.tokens[user]
        return self.request(f"{ORDERS}/{order_id}/pay{query}", "POST", payload, token, headers, raw)

    def cancel(self, order_id):
        return self.request(f"{ORDERS}/{order_id}/cancel", "POST", token=self.tokens["student_a"])

    def error(self, response, status):
        code, headers, body = response
        self.assertEqual(code, status)
        self.assertEqual(set(body), {"code", "message", "request_id"} | ({"fields"} if status == 422 else set()))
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
            for internal in ("sqlite", "INSERT", "UPDATE", "Traceback", "IntegrityError", "no such table"):
                self.assertNotIn(internal, serialized)
            type(self).failure_observations.append({"test": self._testMethodName,
                "status": status, "request_id": body["request_id"]})
        return body

    def order(self, response, expected_items, totals):
        code, _, body = response
        self.assertEqual(code, 201)
        self.assertEqual(set(body), {"id", "user_id", "status", "created_at", "currency", "items",
                                     "subtotal_cents", "discount_cents", "shipping_cents", "total_cents"})
        for field in ("id", "user_id", "created_at", "subtotal_cents", "discount_cents",
                      "shipping_cents", "total_cents"):
            self.assertIs(type(body[field]), int)
        self.assertEqual(body["status"], "pending")
        self.assertEqual(body["currency"], "CNY")
        self.assertEqual(body["items"], expected_items)
        self.assertEqual(tuple(body[field] for field in (
            "subtotal_cents", "discount_cents", "shipping_cents", "total_cents")), totals)
        return body

    def normal_order(self, label):
        response = self.create(self.payload((102, 4), (101, 3)), f"stage4a-{label}")
        self.order(response, NORMAL_ITEMS, NORMAL_TOTALS)
        return response

    def shipping_order(self, label):
        response = self.create(self.payload((103, 1)), f"stage4a-{label}")
        self.order(response, [{"product_id": 103, "name": "含运费商品", "unit_price_cents": 2500,
                               "quantity": 1, "line_total_cents": 2500}], (2500, 0, 1000, 3500))
        return response

    def payment(self, response, order_id, amount):
        code, _, body = response
        self.assertEqual(code, 200)
        self.assertEqual(set(body), {"id", "order_id", "amount_cents", "created_at", "currency"})
        for field in ("id", "order_id", "amount_cents", "created_at"):
            self.assertIs(type(body[field]), int)
            self.assertGreater(body[field], 0)
        self.assertEqual((body["order_id"], body["amount_cents"], body["currency"]), (order_id, amount, "CNY"))
        self.assertLessEqual(body["created_at"], int(time.time()))
        return body

    def assert_sql(self, creation, response, amount, *, stocks, first_pay_ids=None):
        body = self.payment(response, creation[2]["id"], amount)
        order = creation[2]
        rows = self.read("SELECT user_id,status,subtotal_cents,discount_cents,shipping_cents,total_cents,"
                         "created_at,request_hash FROM orders WHERE id=?", (order["id"],))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][:7], (order["user_id"], "paid", order["subtotal_cents"],
            order["discount_cents"], order["shipping_cents"], amount, order["created_at"]))
        self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", rows[0][7]) is not None)
        SENSITIVE.add(rows[0][7])
        self.assertEqual(self.read("SELECT product_id,name_snapshot,unit_price_cents,quantity FROM order_items "
                                   "WHERE order_id=? ORDER BY product_id", (order["id"],)),
            [(item["product_id"], item["name"], item["unit_price_cents"], item["quantity"]) for item in order["items"]])
        self.assertEqual(self.read("SELECT id,order_id,amount_cents,created_at FROM payments WHERE order_id=?",
                                  (order["id"],)), [tuple(body[field] for field in (
                                      "id", "order_id", "amount_cents", "created_at"))])
        self.assertGreaterEqual(body["created_at"], order["created_at"])
        audits = self.read("SELECT event_type,actor_id,order_id,request_id,created_at FROM audit_events "
                           "WHERE order_id=? ORDER BY id", (order["id"],))
        self.assertEqual(len(audits), 2)
        self.assertEqual(audits[0][:4], ("order_created", order["user_id"], order["id"], creation[1]["x-request-id"]))
        self.assertEqual(audits[1][:3], ("order_paid", order["user_id"], order["id"]))
        eligible_ids = first_pay_ids or {response[1]["x-request-id"]}
        self.assertIn(audits[1][3], eligible_ids)
        for audit in audits:
            self.assertIs(type(audit[4]), int)
            self.assertTrue(order["created_at"] <= audit[4] <= int(time.time()))
        for number, stock in stocks.items():
            self.assertEqual(self.read("SELECT stock FROM products WHERE id=?", (number,)), [(stock,)])
        type(self).audit_observations.append({"test": self._testMethodName, "order_id": order["id"],
            "payment_id": body["id"], "amount_cents": amount, "creation_request_id": audits[0][3],
            "payment_audit_request_id": audits[1][3], "eligible_successful_pay_request_ids": sorted(eligible_ids),
            "payment_count": 1, "paid_audit_count": 1, "verified_current_stock": stocks})

    def test_01_handwritten_discount_and_shipping_amounts_are_paid_without_deducting_stock(self):
        creation = self.normal_order("discount")
        response = self.pay(creation[2]["id"], headers={"X-Request-ID": CLIENT_ID})
        self.assertNotEqual(response[1]["x-request-id"], CLIENT_ID)
        self.assert_sql(creation, response, 19300, stocks={101: 997, 102: 996, 103: 1000})
        shipping = self.shipping_order("shipping")
        response = self.pay(shipping[2]["id"])
        self.assert_sql(shipping, response, 3500, stocks={101: 997, 102: 996, 103: 999})
        self.assertEqual(self.read("SELECT version_num FROM alembic_version"), [("0007_mysql_collation",)])
        self.assertEqual(self.read("SELECT COUNT(*) FROM payments"), [(2,)])

    def test_02_replays_return_one_payment_and_ignore_unneeded_idempotency_header(self):
        creation = self.normal_order("repeat")
        first = self.pay(creation[2]["id"])
        self.payment(first, creation[2]["id"], 19300)
        before = self.snapshot()
        for headers in ({}, {"Idempotency-Key": ""}, {"Idempotency-Key": MARKER},
                        {"Idempotency-Key": "stage4a invalid.key,value"}):
            repeated = self.pay(creation[2]["id"], headers=headers)
            self.assertEqual((repeated[0], repeated[2]), (200, first[2]))
            self.unchanged(before)
        # Repeated header fields are also irrelevant to order-based replay.
        path = f"{ORDERS}/{creation[2]['id']}/pay"
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=12)) as connection:
            connection.putrequest("POST", path)
            connection.putheader("Authorization", f"Bearer {self.tokens['student_a']}")
            connection.putheader("Content-Length", "0")
            connection.putheader("Idempotency-Key", MARKER)
            connection.putheader("idempotency-key", "stage4a duplicate ignored")
            connection.endheaders()
            response = connection.getresponse()
            repeated = self.observe(path, (response.status,
                {key.lower(): value for key, value in response.getheaders()}, json.loads(response.read())))
        self.assertEqual((repeated[0], repeated[2]), (200, first[2]))
        self.unchanged(before)
        self.assert_sql(creation, first, 19300, stocks={101: 997, 102: 996})

    def test_03_authentication_role_and_ownership_are_enforced_without_mutation(self):
        creation = self.normal_order("permissions")
        before = self.snapshot()
        for token in (None, "stage4a-invalid-bearer"):
            self.error(self.pay(creation[2]["id"], token=token), 401)
        self.error(self.pay(creation[2]["id"], user="admin"), 403)
        foreign = self.error(self.pay(creation[2]["id"], user="student_b"), 404)
        missing = self.error(self.pay(2147483647, user="student_b"), 404)
        self.assertEqual((foreign["code"], foreign["message"]), (missing["code"], missing["message"]))
        self.unchanged(before)

    def test_04_strict_positive_id_empty_body_and_no_query_are_not_echoed(self):
        creation = self.normal_order("validation")
        order_id, before = creation[2]["id"], self.snapshot()
        for invalid_id in ("0", "-1", "+1", "01", "1.0", "1e0", "2147483648", "9" * 100,
                           "%201", "1%20", "%EF%BC%91", "stage4a-private-path-value"):
            with self.subTest(path=invalid_id):
                error_body = self.error(self.pay(invalid_id), 422)
                self.assertNotIn("stage4a-private-path-value", json.dumps(error_body))
                self.unchanged(before)
        for payload in ({}, None, [], False, 0, MARKER, {"amount_cents": 1}, {"extra": MARKER}):
            with self.subTest(body_type=type(payload).__name__):
                self.error(self.pay(order_id, payload=payload), 422)
                self.unchanged(before)
        for raw in (b" ", b"\n", MARKER.encode("ascii"), b'{"bad":'):
            self.error(self.pay(order_id, raw=raw), 422)
            self.unchanged(before)
        for query in ("?page=1", "?unused=", "?unused", "?unused=1&unused=2", "?unused=" + MARKER):
            self.error(self.pay(order_id, query=query), 422)
            self.unchanged(before)
        self.error(self.pay(2147483647), 404)
        self.unchanged(before)
        response = self.pay(order_id, raw=b"")
        self.assert_sql(creation, response, 19300, stocks={101: 997, 102: 996})

    def test_05_cancelled_and_refunded_orders_conflict_without_payment(self):
        creation = self.normal_order("cancel-conflict")
        cancelled = self.cancel(creation[2]["id"])
        self.assertEqual((cancelled[0], cancelled[2]), (200, {**creation[2], "status": "cancelled"}))
        before = self.snapshot()
        self.error(self.pay(creation[2]["id"]), 409)
        self.unchanged(before)
        refunded = self.normal_order("refund-conflict")
        # Refunded is an isolated SQL fixture: no refund HTTP API is claimed.
        self.mutate("UPDATE orders SET status='refunded' WHERE id=?", (refunded[2]["id"],))
        before = self.snapshot()
        self.error(self.pay(refunded[2]["id"]), 409)
        self.unchanged(before)
        self.assertEqual(self.read("SELECT COUNT(*) FROM payments"), [(0,)])
        self.assertEqual(self.read("SELECT COUNT(*) FROM audit_events WHERE event_type='order_paid'"), [(0,)])

    def test_06_paid_order_cannot_cancel_and_creation_key_replays_paid_snapshot(self):
        creation = self.normal_order("creation-replay")
        response = self.pay(creation[2]["id"])
        self.payment(response, creation[2]["id"], 19300)
        before = self.snapshot()
        self.error(self.cancel(creation[2]["id"]), 409)
        replay = self.create(self.payload((101, 3), (102, 4)), "stage4a-creation-replay")
        self.assertEqual((replay[0], replay[2]), (200, {**creation[2], "status": "paid"}))
        detail = self.request(f"{ORDERS}/{creation[2]['id']}", token=self.tokens["student_a"])
        self.assertEqual((detail[0], detail[2]), (200, replay[2]))
        self.unchanged(before)
        self.assert_sql(creation, response, 19300, stocks={101: 997, 102: 996})

    def test_07_catalog_price_name_and_inactive_changes_do_not_reprice_payment(self):
        creation = self.normal_order("catalog-change")
        self.mutate("UPDATE products SET name='已改名甲',price_cents=99000,active=0,stock=17 WHERE id=101")
        self.mutate("UPDATE products SET name='已改名乙',price_cents=1,active=0,stock=29 WHERE id=102")
        response = self.pay(creation[2]["id"])
        self.assert_sql(creation, response, 19300, stocks={101: 17, 102: 29})
        self.assertEqual(self.read("SELECT id,name,price_cents,active FROM products WHERE id IN (101,102) ORDER BY id"),
                         [(101, "已改名甲", 99000, 0), (102, "已改名乙", 1, 0)])

    def test_08_payment_insert_integrity_and_nonlock_errors_roll_back_every_write(self):
        for label, trigger in (
            ("integrity", f"""CREATE TRIGGER stage4a_reject_payment BEFORE INSERT ON payments
                BEGIN SELECT RAISE(ABORT, '{INTERNAL_MARKER}'); END"""),
            ("nonlock", """CREATE TRIGGER stage4a_nonlock_failure BEFORE INSERT ON payments
                BEGIN INSERT INTO stage4a_nonexistent_table VALUES (1); END"""),
        ):
            with self.subTest(error=label):
                creation = self.shipping_order(f"payment-failure-{label}")
                self.mutate(trigger)
                before = self.snapshot()
                self.error(self.pay(creation[2]["id"]), 500)
                self.unchanged(before)
                self.mutate("DROP TRIGGER " + ("stage4a_reject_payment" if label == "integrity" else "stage4a_nonlock_failure"))
                recovered = self.pay(creation[2]["id"])
                self.assert_sql(creation, recovered, 3500, stocks={103: 999 if label == "integrity" else 998})

    def test_09_paid_audit_insert_failure_rolls_back_payment_and_status(self):
        creation = self.normal_order("audit-failure")
        self.mutate(f"""CREATE TRIGGER stage4a_reject_paid_audit BEFORE INSERT ON audit_events
            WHEN NEW.event_type='order_paid'
            BEGIN SELECT RAISE(ABORT, '{INTERNAL_MARKER}'); END""")
        before = self.snapshot()
        self.error(self.pay(creation[2]["id"]), 500)
        self.unchanged(before)
        self.mutate("DROP TRIGGER stage4a_reject_paid_audit")
        recovered = self.pay(creation[2]["id"])
        self.assert_sql(creation, recovered, 19300, stocks={101: 997, 102: 996})

    def test_10_paid_with_missing_mismatched_or_noninteger_ledger_is_not_false_success(self):
        creation = self.normal_order("corrupt-ledger")
        first = self.pay(creation[2]["id"])
        payment = self.payment(first, creation[2]["id"], 19300)
        self.mutate("DELETE FROM payments WHERE order_id=?", (creation[2]["id"],))
        before = self.snapshot()
        self.error(self.pay(creation[2]["id"]), 500)
        self.unchanged(before)
        self.mutate("INSERT INTO payments (id,order_id,amount_cents,created_at) VALUES (?,?,?,?)",
                    tuple(payment[field] for field in ("id", "order_id", "amount_cents", "created_at")))
        for label, bad_amount in (("mismatch", 19301), ("noninteger", 19300.5)):
            with self.subTest(corruption=label):
                self.mutate("UPDATE payments SET amount_cents=? WHERE order_id=?", (bad_amount, creation[2]["id"]),
                            corrupt_fixture=True)
                before = self.snapshot()
                self.error(self.pay(creation[2]["id"]), 500)
                self.unchanged(before)
        self.mutate("UPDATE payments SET amount_cents=19300 WHERE order_id=?", (creation[2]["id"],))
        repeated = self.pay(creation[2]["id"])
        self.assertEqual((repeated[0], repeated[2]), (200, first[2]))
        self.assert_sql(creation, first, 19300, stocks={101: 997, 102: 996})

        # A pre-existing payment on a pending order is corruption, not a replay.
        # The attempted second INSERT raises the real unique-order constraint;
        # it must not turn arbitrary IntegrityError into a successful response.
        self.mutate("UPDATE orders SET status='pending' WHERE id=?", (creation[2]["id"],))
        before = self.snapshot()
        self.error(self.pay(creation[2]["id"]), 500)
        self.unchanged(before)
        self.mutate("UPDATE orders SET status='paid' WHERE id=?", (creation[2]["id"],))
        self.assert_sql(creation, first, 19300, stocks={101: 997, 102: 996})

    def test_11_payment_replay_survives_real_server_process_restart(self):
        creation = self.normal_order("restart")
        first = self.pay(creation[2]["id"])
        self.payment(first, creation[2]["id"], 19300)
        before = self.snapshot()
        cls, old_process = type(self), type(self).process
        stop(old_process)
        self.assertIsNotNone(old_process.poll())
        cls.process = None
        cls.process = launch(cls.port, cls.path, cls.log_file)
        self.assertIsNone(cls.process.poll())
        self.assertNotEqual(cls.process.pid, old_process.pid)
        cls.restart_observations.append({"previous_process_stopped": True, "new_process_pid_differs": True})
        repeated = self.pay(creation[2]["id"])
        self.assertEqual((repeated[0], repeated[2]), (200, first[2]))
        self.unchanged(before)
        self.assert_sql(creation, first, 19300, stocks={101: 997, 102: 996})

    def parallel_actions(self, order_id, actions, *, round_number=1):
        barrier = threading.Barrier(2)

        def submit(action):
            barrier.wait(timeout=5)
            return getattr(self, action)(order_id)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit, action) for action in actions]
            initial = [future.result(timeout=20) for future in futures]
        final, retries = list(initial), [0, 0]
        for index, action in enumerate(actions):
            self.assertIn(initial[index][0], (200, 409, 503))
            while final[index][0] == 503 and retries[index] < 3:
                self.error(final[index], 503)
                time.sleep(0.1)
                final[index] = getattr(self, action)(order_id)
                retries[index] += 1
        observation = {"test": self._testMethodName, "round": round_number, "order_id": order_id,
            "simultaneous_requests": 2, "actions": list(actions),
            "initial_statuses": [response[0] for response in initial], "explicit_retry_counts": retries,
            "final_statuses": [response[0] for response in final]}
        type(self).concurrency_observations.append(observation)
        return final, observation

    def test_12_two_simultaneous_payments_share_one_ledger_and_one_audit(self):
        creation = self.normal_order("parallel-pay")
        responses, _ = self.parallel_actions(creation[2]["id"], ("pay", "pay"))
        self.assertEqual([response[0] for response in responses], [200, 200])
        self.assertEqual(responses[0][2], responses[1][2])
        self.assert_sql(creation, responses[0], 19300, stocks={101: 997, 102: 996},
                        first_pay_ids={response[1]["x-request-id"] for response in responses})
        self.assertEqual(self.read("SELECT COUNT(*) FROM payments"), [(1,)])

    def test_13_simultaneous_pay_and_cancel_have_exactly_one_winner(self):
        for round_number in range(1, 7):
            with self.subTest(round=round_number):
                creation = self.shipping_order(f"pay-cancel-{round_number}")
                order_id = creation[2]["id"]
                stock = self.read("SELECT stock FROM products WHERE id=103")[0][0]
                responses, observation = self.parallel_actions(order_id, ("pay", "cancel"), round_number=round_number)
                self.assertEqual(sorted(response[0] for response in responses), [200, 409])
                if responses[0][0] == 200:
                    observation["winner"] = "pay"
                    self.assert_sql(creation, responses[0], 3500, stocks={103: stock})
                    self.error(responses[1], 409)
                    loser = self.cancel
                else:
                    observation["winner"] = "cancel"
                    self.error(responses[0], 409)
                    self.assertEqual(responses[1][2], {**creation[2], "status": "cancelled"})
                    self.assertEqual(self.read("SELECT status FROM orders WHERE id=?", (order_id,)), [("cancelled",)])
                    self.assertEqual(self.read("SELECT COUNT(*) FROM payments WHERE order_id=?", (order_id,)), [(0,)])
                    self.assertEqual(self.read("SELECT event_type,request_id FROM audit_events WHERE order_id=? ORDER BY id",
                                              (order_id,)), [("order_created", creation[1]["x-request-id"]),
                                                            ("order_cancelled", responses[1][1]["x-request-id"])])
                    self.assertEqual(self.read("SELECT stock FROM products WHERE id=103"), [(stock + 1,)])
                    loser = self.pay
                before = self.snapshot()
                self.error(loser(order_id), 409)
                self.unchanged(before)

    def test_14_immediate_and_exclusive_locks_return_bounded_503_and_recover(self):
        for mode in ("IMMEDIATE", "EXCLUSIVE"):
            with self.subTest(lock=mode):
                creation = self.shipping_order(f"lock-{mode.lower()}")
                before = self.snapshot()
                with closing(sqlite3.connect(self.path)) as lock:
                    lock.execute(f"BEGIN {mode}")
                    try:
                        started = time.monotonic()
                        response = self.pay(creation[2]["id"])
                        elapsed = time.monotonic() - started
                        self.error(response, 503)
                        self.assertLess(elapsed, 8, "SQLite busy handling did not stop within a bounded time")
                    finally:
                        lock.rollback()
                self.unchanged(before)
                recovered = self.pay(creation[2]["id"])
                self.assert_sql(creation, recovered, 3500, stocks={103: 999 if mode == "IMMEDIATE" else 998})
                type(self).lock_observations.append({"lock_mode": mode, "status": response[0],
                    "retry_after": response[1]["retry-after"], "elapsed_seconds": round(elapsed, 3),
                    "recovery_status": recovered[0]})

    def test_15_storage_unique_order_foreign_key_positive_amount_and_timestamp_constraints(self):
        creation = self.normal_order("storage")
        order_id = creation[2]["id"]
        columns = {row[1]: row for row in self.read("PRAGMA table_info(payments)")}
        self.assertEqual(set(columns), {"id", "order_id", "amount_cents", "created_at"})
        self.assertEqual(columns["id"][5], 1)
        for field in ("order_id", "amount_cents", "created_at"):
            self.assertEqual(columns[field][3], 1)
        foreign_keys = self.read("PRAGMA foreign_key_list(payments)")
        self.assertTrue(any(row[2:5] == ("orders", "order_id", "id") for row in foreign_keys))
        cases = (("missing-order", 2147483647, 19300, int(time.time())),
                 ("null-order", None, 19300, int(time.time())),
                 ("zero-amount", order_id, 0, int(time.time())),
                 ("negative-amount", order_id, -1, int(time.time())),
                 ("null-amount", order_id, None, int(time.time())),
                 ("fractional-amount", order_id, 19300.5, int(time.time())),
                 ("text-amount", order_id, "not-an-integer", int(time.time())),
                 ("zero-time", order_id, 19300, 0),
                 ("negative-time", order_id, 19300, -1),
                 ("null-time", order_id, 19300, None),
                 ("fractional-time", order_id, 19300, time.time() + 0.5),
                 ("text-time", order_id, 19300, "not-an-integer"))
        for label, target, amount, created_at in cases:
            with self.subTest(constraint=label):
                before = self.snapshot()
                with self.assertRaises(sqlite3.IntegrityError):
                    self.mutate("INSERT INTO payments (order_id,amount_cents,created_at) VALUES (?,?,?)",
                                (target, amount, created_at))
                self.unchanged(before)
                type(self).storage_observations.append({"constraint_case": label, "integrity_error": True})
        paid = self.pay(order_id)
        self.assert_sql(creation, paid, 19300, stocks={101: 997, 102: 996})
        before = self.snapshot()
        with self.assertRaises(sqlite3.IntegrityError):
            self.mutate("INSERT INTO payments (order_id,amount_cents,created_at) VALUES (?,?,?)",
                        (order_id, 19300, int(time.time())))
        self.unchanged(before)
        type(self).storage_observations.append({"constraint_case": "duplicate-order", "integrity_error": True})
        self.assertEqual(self.read("PRAGMA foreign_key_check"), [])
        self.assertEqual(self.read("PRAGMA integrity_check"), [("ok",)])

    def test_16_openapi_and_correlated_success_logs_do_not_expose_secrets(self):
        creation = self.normal_order("openapi-secret-key")
        paid = self.pay(creation[2]["id"], headers={"X-Request-ID": CLIENT_ID, "Idempotency-Key": MARKER})
        self.payment(paid, creation[2]["id"], 19300)
        for query in ("SELECT request_hash FROM orders", "SELECT token_hash FROM sessions",
                      "SELECT password_hash FROM users"):
            SENSITIVE.update(row[0] for row in self.read(query))
        document_response = self.request("/openapi.json")
        self.assertEqual(document_response[0], 200)
        document = document_response[2]
        schemes = document["components"]["securitySchemes"]
        bearer = {name for name, scheme in schemes.items()
                  if scheme.get("type") == "http" and scheme.get("scheme", "").lower() == "bearer"}
        operation = document["paths"][ORDERS + "/{order_id}/pay"]["post"]
        security = operation.get("security", [])
        self.assertTrue(security and all(set(requirement) & bearer for requirement in security))
        for status in ("200", "401", "403", "404", "409", "422", "503"):
            self.assertIn(status, operation["responses"])
        self.assertNotIn("requestBody", operation)
        self.assertFalse([parameter for parameter in operation.get("parameters", [])
                          if parameter["in"] == "header" and parameter["name"].lower() == "idempotency-key"])
        self.assertFalse([parameter for parameter in operation.get("parameters", []) if parameter["in"] == "query"])
        parameters = [parameter for parameter in operation.get("parameters", [])
                      if parameter["in"] == "path" and parameter["name"] == "order_id"]
        self.assertEqual(len(parameters), 1)
        self.assertTrue(parameters[0]["required"])
        schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        while "$ref" in schema:
            schema = document["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
        self.assertEqual(set(schema["properties"]), set(paid[2]))
        for field in ("id", "order_id", "amount_cents", "created_at"):
            self.assertEqual(schema["properties"][field]["type"], "integer")
        serialized = json.dumps(document)
        self.assertTrue(all(secret not in serialized for secret in SENSITIVE), "OpenAPI exposed a secret")
        for private_field in ("request_key", "request_hash", "token_hash", "password_hash"):
            self.assertNotIn(private_field, serialized)
        logs = self.log_path.read_text(encoding="utf-8")
        self.assertTrue(all(secret not in logs for secret in SENSITIVE), "Server logs exposed a secret")
        # Request paths and diagnostic exception stacks are intentionally logged;
        # only response bodies must hide the artificial internal error marker.
        for field in ('"password"', '"authorization"', '"access_token"', '"body"', '"idempotency-key"'):
            self.assertNotIn(field, logs.lower())
        records = [json.loads(line) for line in logs.splitlines() if line.startswith("{")]
        logged = {record["request_id"]: record for record in records if "request_id" in record and "status" in record}
        for request_id, status in self.observed_requests.items():
            self.assertEqual(logged.get(request_id, {}).get("status"), status,
                             "Request ID/status missing from structured logs")
        for request_id, order_id in self.successful_payments.items():
            self.assertEqual(logged[request_id].get("order_id"), order_id,
                             "Successful payment log must contain its order ID")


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
        "scope": "Stage 4.1: real HTTP against disposable SQLite; handwritten expected cents; independent sqlite3 state, payment and audit checks; finite two-payment and pay-versus-cancel races. No formal database changes, gateway, real-money, MySQL or production-load claims.",
        "fixture_limits": "refunded and corrupt paid-ledger records are isolated SQL fixtures only; no refund API is claimed.",
        "harness_revision_notes": [
            "An initial run passed 15/16 groups; the last group incorrectly treated retained request paths and diagnostic exception stacks as secret fields. Assertions were corrected to the established logging contract; application logging was not changed.",
            "The initial run also exposed delayed Windows temporary-SQLite handle cleanup. The harness now collects exception cycles and retries removal at most four times, without ignoring cleanup failures. The final run verifies removal explicitly.",
        ],
        "planned_test_groups": 16, "tests_run": 0, "passed": [], "failures": [],
        "http_timeout_seconds": 12,
        "request_count_excludes": "Preparation logins and server readiness probes.",
    }
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(PaymentChecks))
        report.update(status="passed" if result.wasSuccessful() else "failed", tests_run=result.testsRun,
            passed=result.passed,
            failures=[{"test": test.id(), "traceback": redact(error)} for test, error in result.failures + result.errors],
            http_requests_observed=len(getattr(PaymentChecks, "observed_requests", {})),
            successful_payment_responses=len(getattr(PaymentChecks, "successful_payments", {})),
            full_database_unchanged_checks=getattr(PaymentChecks, "sql_snapshot_checks", 0),
            sqlite_concurrency_observations=getattr(PaymentChecks, "concurrency_observations", []),
            sqlite_lock_observations=getattr(PaymentChecks, "lock_observations", []),
            real_restart_observations=getattr(PaymentChecks, "restart_observations", []),
            verified_audit_observations=getattr(PaymentChecks, "audit_observations", []),
            rollback_failure_responses=getattr(PaymentChecks, "failure_observations", []),
            storage_constraint_observations=getattr(PaymentChecks, "storage_observations", []))
    except BaseException as error:
        report.update(status="interrupted", error=redact(f"{type(error).__name__}: {error}"))
        raise
    finally:
        process = getattr(PaymentChecks, "process", None)
        stop(process)
        PaymentChecks.doClassCleanups()
        temporary = getattr(PaymentChecks, "temporary", None)
        report["server_process_stopped"] = process is not None and process.poll() is not None
        report["temporary_directory_removed"] = temporary is not None and not Path(temporary.name).exists()
        report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Stage 4a: {report['status']}; {len(report['passed'])}/{report['tests_run']} groups passed.")
        print(f"Report: {destination}")
    raise SystemExit(0 if report["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
