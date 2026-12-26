"""Eighteen refund groups over real HTTP and independent disposable SQLite SQL.

Expected cents are handwritten, including shipping and discount examples.
Finite refund/refund, shared-stock and refund/pay races cover SQLite only.
Payments and refunds are local teaching ledgers; no gateway or real money is involved.
"""
import gc
import hashlib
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

REPORTS = ROOT / "reports" / "stage-4b"
ORDERS = "/api/v1/orders"
MARKER = "stage4b-private-body-query-marker"
CLIENT_ID = "stage4b-private-client-request-id"
INTERNAL_MARKER = "stage4b_internal_trigger_failure"
SENSITIVE.update({MARKER, CLIENT_ID, "stage4b-invalid-bearer"})
PRODUCTS = ((101, "组合甲", 1500, 1000, 1), (102, "组合乙", 4200, 1000, 1),
            (103, "含运费商品", 2500, 1000, 1))
NORMAL_ITEMS = [
    {"product_id": 101, "name": "组合甲", "unit_price_cents": 1500,
     "quantity": 3, "line_total_cents": 4500},
    {"product_id": 102, "name": "组合乙", "unit_price_cents": 4200,
     "quantity": 4, "line_total_cents": 16800},
]
NORMAL_TOTALS = (21300, 2000, 0, 19300)
TRIGGERS = ("stage4b_reject_second_release", "stage4b_reject_refund", "stage4b_reject_refund_audit", "stage4b_nonlock_failure")


class RefundChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        REPORTS.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix="refund-http-", dir=REPORTS)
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
        cls.observed_requests, cls.successful_refunds = {}, {}
        cls.prepared_payments, cls.payment_request_ids = {}, {}
        cls.cleanup_attempts = 0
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
            cls.cleanup_attempts += 1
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
            for table in ("audit_events", "refunds", "payments", "order_items", "orders", "products"):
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
            if path.endswith("/refund") and status == 200:
                self.successful_refunds[request_id] = body["order_id"]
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

    def refund(self, order_id, *, user="student_a", token=UNSET, payload=UNSET,
            query="", raw=None, headers=None):
        if token is UNSET:
            token = self.tokens[user]
        return self.request(f"{ORDERS}/{order_id}/refund{query}", "POST", payload, token, headers, raw)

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
        response = self.create(self.payload((102, 4), (101, 3)), f"stage4b-{label}")
        self.order(response, NORMAL_ITEMS, NORMAL_TOTALS)
        return response

    def shipping_order(self, label):
        response = self.create(self.payload((103, 1)), f"stage4b-{label}")
        self.order(response, [{"product_id": 103, "name": "含运费商品", "unit_price_cents": 2500,
                               "quantity": 1, "line_total_cents": 2500}], (2500, 0, 1000, 3500))
        return response

    def ledger(self, response, order_id, amount):
        code, _, body = response
        self.assertEqual(code, 200)
        self.assertEqual(set(body), {"id", "order_id", "amount_cents", "created_at", "currency"})
        for field in ("id", "order_id", "amount_cents", "created_at"):
            self.assertIs(type(body[field]), int)
            self.assertGreater(body[field], 0)
        self.assertEqual((body["order_id"], body["amount_cents"], body["currency"]), (order_id, amount, "CNY"))
        self.assertLessEqual(body["created_at"], int(time.time()))
        return body


    def pay(self, order_id, *, user="student_a"):
        return self.request(f"{ORDERS}/{order_id}/pay", "POST", token=self.tokens[user])

    def prepare_payment(self, creation, amount, *, user="student_a"):
        order_id = creation[2]["id"]
        paid = self.pay(order_id, user=user)
        body = self.ledger(paid, order_id, amount)
        expected = tuple(body[field] for field in ("id", "order_id", "amount_cents", "created_at"))
        self.assertEqual(self.read("SELECT id,order_id,amount_cents,created_at FROM payments WHERE order_id=?",
                                   (order_id,)), [expected])
        self.assertEqual(self.read("SELECT status FROM orders WHERE id=?", (order_id,)), [("paid",)])
        self.assertEqual(self.read("SELECT COUNT(*) FROM refunds WHERE order_id=?", (order_id,)), [(0,)])
        self.prepared_payments[order_id] = expected
        self.payment_request_ids[order_id] = paid[1]["x-request-id"]
        return paid

    def paid_normal(self, label):
        creation = self.normal_order(label)
        self.prepare_payment(creation, 19300)
        return creation

    def paid_shipping(self, label):
        creation = self.shipping_order(label)
        self.prepare_payment(creation, 3500)
        return creation

    def assert_sql(self, creation, response, amount, *, stocks, first_refund_ids=None):
        order = creation[2]
        body = self.ledger(response, order["id"], amount)
        rows = self.read("SELECT user_id,status,subtotal_cents,discount_cents,shipping_cents,total_cents,"
                         "created_at,request_hash FROM orders WHERE id=?", (order["id"],))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][:7], (order["user_id"], "refunded", order["subtotal_cents"],
            order["discount_cents"], order["shipping_cents"], amount, order["created_at"]))
        self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", rows[0][7]) is not None)
        SENSITIVE.add(rows[0][7])
        self.assertEqual(self.read("SELECT product_id,name_snapshot,unit_price_cents,quantity FROM order_items "
                                   "WHERE order_id=? ORDER BY product_id", (order["id"],)),
            [(item["product_id"], item["name"], item["unit_price_cents"], item["quantity"]) for item in order["items"]])
        self.assertEqual(self.read("SELECT id,order_id,amount_cents,created_at FROM payments WHERE order_id=?",
                                  (order["id"],)), [self.prepared_payments[order["id"]]])
        self.assertEqual(self.read("SELECT id,order_id,amount_cents,created_at FROM refunds WHERE order_id=?",
                                  (order["id"],)), [tuple(body[field] for field in (
                                      "id", "order_id", "amount_cents", "created_at"))])
        self.assertGreaterEqual(body["created_at"], self.prepared_payments[order["id"]][3])
        audits = self.read("SELECT event_type,actor_id,order_id,request_id,created_at FROM audit_events "
                           "WHERE order_id=? ORDER BY id", (order["id"],))
        self.assertEqual(len(audits), 3)
        self.assertEqual(audits[0][:4], ("order_created", order["user_id"], order["id"], creation[1]["x-request-id"]))
        self.assertEqual(audits[1][:4], ("order_paid", order["user_id"], order["id"], self.payment_request_ids[order["id"]]))
        self.assertEqual(audits[2][:3], ("order_refunded", order["user_id"], order["id"]))
        eligible_ids = first_refund_ids or {response[1]["x-request-id"]}
        self.assertIn(audits[2][3], eligible_ids)
        for audit in audits:
            self.assertIs(type(audit[4]), int)
            self.assertTrue(order["created_at"] <= audit[4] <= int(time.time()))
        for number, stock in stocks.items():
            self.assertEqual(self.read("SELECT stock FROM products WHERE id=?", (number,)), [(stock,)])
        type(self).audit_observations.append({"test": self._testMethodName, "order_id": order["id"],
            "payment_id": self.prepared_payments[order["id"]][0], "refund_id": body["id"], "amount_cents": amount,
            "creation_request_id": audits[0][3], "payment_audit_request_id": audits[1][3],
            "refund_audit_request_id": audits[2][3], "eligible_successful_refund_request_ids": sorted(eligible_ids),
            "payment_count": 1, "refund_count": 1, "refund_audit_count": 1, "verified_current_stock": stocks})

    def test_01_handwritten_discount_and_full_shipping_amounts_are_refunded(self):
        creation = self.paid_normal("discount")
        response = self.refund(creation[2]["id"], headers={"X-Request-ID": CLIENT_ID})
        self.assertNotEqual(response[1]["x-request-id"], CLIENT_ID)
        self.assert_sql(creation, response, 19300, stocks={101: 1000, 102: 1000, 103: 1000})
        shipping = self.paid_shipping("shipping")
        response = self.refund(shipping[2]["id"])
        self.assert_sql(shipping, response, 3500, stocks={101: 1000, 102: 1000, 103: 1000})
        self.assertEqual(self.read("SELECT version_num FROM alembic_version"), [("0007_mysql_collation",)])
        self.assertEqual(self.read("SELECT COUNT(*) FROM payments"), [(2,)])
        self.assertEqual(self.read("SELECT COUNT(*) FROM refunds"), [(2,)])

    def test_02_replays_return_same_refund_and_ignore_idempotency_headers(self):
        creation = self.paid_normal("repeat")
        first = self.refund(creation[2]["id"])
        self.ledger(first, creation[2]["id"], 19300)
        before = self.snapshot()
        for headers in ({}, {"Idempotency-Key": ""}, {"Idempotency-Key": MARKER},
                        {"Idempotency-Key": "stage4b invalid.key,value"}):
            repeated = self.refund(creation[2]["id"], headers=headers)
            self.assertEqual((repeated[0], repeated[2]), (200, first[2]))
            self.unchanged(before)
        path = f"{ORDERS}/{creation[2]['id']}/refund"
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=12)) as connection:
            connection.putrequest("POST", path)
            connection.putheader("Authorization", f"Bearer {self.tokens['student_a']}")
            connection.putheader("Content-Length", "0")
            connection.putheader("Idempotency-Key", MARKER)
            connection.putheader("idempotency-key", "stage4b duplicate ignored")
            connection.endheaders()
            response = connection.getresponse()
            repeated = self.observe(path, (response.status,
                {key.lower(): value for key, value in response.getheaders()}, json.loads(response.read())))
        self.assertEqual((repeated[0], repeated[2]), (200, first[2]))
        self.unchanged(before)
        self.assert_sql(creation, first, 19300, stocks={101: 1000, 102: 1000})

    def test_03_authentication_role_ownership_and_expired_token_do_not_mutate(self):
        creation = self.paid_normal("permissions")
        login = call(self.port, "/api/v1/auth/login", "POST",
                     {"username": "student_a", "password": "Study-A-2027!"})
        self.assertEqual(login[0], 200)
        expired = login[2]["access_token"]
        self.mutate("UPDATE sessions SET expires_at=1 WHERE token_hash=?",
                    (hashlib.sha256(expired.encode()).hexdigest(),))
        before = self.snapshot()
        for token in (None, "stage4b-invalid-bearer", expired):
            self.error(self.refund(creation[2]["id"], token=token), 401)
            self.unchanged(before)
        self.error(self.refund(creation[2]["id"], user="admin"), 403)
        foreign = self.error(self.refund(creation[2]["id"], user="student_b"), 404)
        missing = self.error(self.refund(2147483647, user="student_b"), 404)
        self.assertEqual((foreign["code"], foreign["message"]), (missing["code"], missing["message"]))
        self.unchanged(before)

    def test_04_strict_ids_empty_body_and_no_query_do_not_echo_inputs(self):
        creation = self.paid_normal("validation")
        order_id, before = creation[2]["id"], self.snapshot()
        for invalid_id in ("0", "-1", "+1", "01", "1.0", "1e0", "2147483648", "9" * 100,
                           "%201", "1%20", "%EF%BC%91", "stage4b-private-path-value"):
            with self.subTest(path=invalid_id):
                error_body = self.error(self.refund(invalid_id), 422)
                self.assertNotIn("stage4b-private-path-value", json.dumps(error_body))
                self.unchanged(before)
        for payload in ({}, None, [], False, 0, MARKER, {"amount_cents": 1}, {"extra": MARKER}):
            with self.subTest(body_type=type(payload).__name__):
                self.error(self.refund(order_id, payload=payload), 422)
                self.unchanged(before)
        for raw in (b" ", b"\n", MARKER.encode("ascii"), b'{"bad":'):
            self.error(self.refund(order_id, raw=raw), 422)
            self.unchanged(before)
        for query in ("?page=1", "?unused=", "?unused", "?unused=1&unused=2", "?unused=" + MARKER):
            self.error(self.refund(order_id, query=query), 422)
            self.unchanged(before)
        self.error(self.refund(2147483647), 404)
        self.unchanged(before)
        response = self.refund(order_id, raw=b"")
        self.assert_sql(creation, response, 19300, stocks={101: 1000, 102: 1000})

    def test_05_state_conflicts_and_original_creation_key_replay_refunded(self):
        pending = self.normal_order("pending-conflict")
        before = self.snapshot()
        self.error(self.refund(pending[2]["id"]), 409)
        self.unchanged(before)
        cancelled = self.cancel(pending[2]["id"])
        self.assertEqual(cancelled[0], 200)
        before = self.snapshot()
        self.error(self.refund(pending[2]["id"]), 409)
        self.unchanged(before)
        creation = self.paid_normal("creation-replay")
        first = self.refund(creation[2]["id"])
        self.ledger(first, creation[2]["id"], 19300)
        before = self.snapshot()
        self.error(self.pay(creation[2]["id"]), 409)
        self.error(self.cancel(creation[2]["id"]), 409)
        replay = self.create(self.payload((101, 3), (102, 4)), "stage4b-creation-replay")
        self.assertEqual((replay[0], replay[2]), (200, {**creation[2], "status": "refunded"}))
        detail = self.request(f"{ORDERS}/{creation[2]['id']}", token=self.tokens["student_a"])
        self.assertEqual((detail[0], detail[2]), (200, replay[2]))
        self.unchanged(before)
        self.assert_sql(creation, first, 19300, stocks={101: 1000, 102: 1000})

    def test_06_catalog_changes_restore_historical_quantities_into_current_stock(self):
        creation = self.paid_normal("catalog-change")
        self.mutate("UPDATE products SET name='已改名甲',price_cents=99000,active=0,stock=17 WHERE id=101")
        self.mutate("UPDATE products SET name='已改名乙',price_cents=1,active=0,stock=29 WHERE id=102")
        response = self.refund(creation[2]["id"])
        self.assert_sql(creation, response, 19300, stocks={101: 20, 102: 33})
        self.assertEqual(self.read("SELECT id,name,price_cents,active FROM products WHERE id IN (101,102) ORDER BY id"),
                         [(101, "已改名甲", 99000, 0), (102, "已改名乙", 1, 0)])

    def test_07_second_stock_release_failure_rolls_back_first_release_and_status(self):
        creation = self.paid_normal("second-release-rollback")
        self.mutate(f"""CREATE TRIGGER stage4b_reject_second_release BEFORE UPDATE OF stock ON products
            WHEN NEW.stock > OLD.stock AND NEW.id IN (101,102) AND EXISTS
              (SELECT 1 FROM products WHERE id IN (101,102) AND id != NEW.id AND stock=1000)
            BEGIN SELECT RAISE(ABORT, '{INTERNAL_MARKER}'); END""")
        before = self.snapshot()
        self.error(self.refund(creation[2]["id"]), 500)
        self.unchanged(before)
        self.mutate("DROP TRIGGER stage4b_reject_second_release")
        recovered = self.refund(creation[2]["id"])
        self.assert_sql(creation, recovered, 19300, stocks={101: 1000, 102: 1000})

    def test_08_refund_insert_integrity_failure_rolls_back_stock_and_status(self):
        creation = self.paid_normal("refund-insert-rollback")
        self.mutate(f"""CREATE TRIGGER stage4b_reject_refund BEFORE INSERT ON refunds
            BEGIN SELECT RAISE(ABORT, '{INTERNAL_MARKER}'); END""")
        before = self.snapshot()
        self.error(self.refund(creation[2]["id"]), 500)
        self.unchanged(before)
        self.mutate("DROP TRIGGER stage4b_reject_refund")
        recovered = self.refund(creation[2]["id"])
        self.assert_sql(creation, recovered, 19300, stocks={101: 1000, 102: 1000})

    def test_09_refund_audit_failure_after_refund_insert_rolls_back_all_writes(self):
        creation = self.paid_normal("audit-rollback")
        # Failure occurs only after a refund row exists inside the transaction.
        self.mutate(f"""CREATE TRIGGER stage4b_reject_refund_audit BEFORE INSERT ON audit_events
            WHEN NEW.event_type='order_refunded' AND EXISTS
              (SELECT 1 FROM refunds WHERE order_id=NEW.order_id)
            BEGIN SELECT RAISE(ABORT, '{INTERNAL_MARKER}'); END""")
        before = self.snapshot()
        self.error(self.refund(creation[2]["id"]), 500)
        self.unchanged(before)
        self.mutate("DROP TRIGGER stage4b_reject_refund_audit")
        recovered = self.refund(creation[2]["id"])
        self.assert_sql(creation, recovered, 19300, stocks={101: 1000, 102: 1000})

    def test_10_nonlock_operational_error_is_500_and_rolls_back_all_writes(self):
        creation = self.paid_normal("nonlock-rollback")
        self.mutate("""CREATE TRIGGER stage4b_nonlock_failure BEFORE INSERT ON refunds
            BEGIN INSERT INTO stage4b_nonexistent_table VALUES (1); END""")
        before = self.snapshot()
        self.error(self.refund(creation[2]["id"]), 500)
        self.unchanged(before)
        self.mutate("DROP TRIGGER stage4b_nonlock_failure")
        recovered = self.refund(creation[2]["id"])
        self.assert_sql(creation, recovered, 19300, stocks={101: 1000, 102: 1000})

    def test_11_invalid_payment_order_amount_or_refund_never_returns_false_success(self):
        creation = self.paid_normal("corrupt-ledgers")
        order_id = creation[2]["id"]
        payment = self.prepared_payments[order_id]
        self.mutate("DELETE FROM payments WHERE order_id=?", (order_id,))
        before = self.snapshot()
        self.error(self.refund(order_id), 500)
        self.unchanged(before)
        self.mutate("INSERT INTO payments (id,order_id,amount_cents,created_at) VALUES (?,?,?,?)", payment)
        for table, field, bad_value in (
            ("payments", "amount_cents", 19301), ("payments", "amount_cents", 19300.5),
            ("payments", "amount_cents", 0), ("payments", "amount_cents", -1),
            ("payments", "created_at", 0), ("payments", "created_at", 1.5),
            ("orders", "total_cents", 19300.5), ("orders", "total_cents", 0),
        ):
            with self.subTest(table=table, field=field, value=bad_value):
                target = "id" if table == "orders" else "order_id"
                self.mutate(f"UPDATE {table} SET {field}=? WHERE {target}=?", (bad_value, order_id), corrupt_fixture=True)
                before = self.snapshot()
                self.error(self.refund(order_id), 500)
                self.unchanged(before)
                restored = payment[3] if field == "created_at" else 19300
                self.mutate(f"UPDATE {table} SET {field}=? WHERE {target}=?", (restored, order_id))
        # A paid order with an existing refund is corruption, even if amounts match.
        self.mutate("INSERT INTO refunds (order_id,amount_cents,created_at) VALUES (?,?,?)",
                    (order_id, 19300, int(time.time())))
        before = self.snapshot()
        self.error(self.refund(order_id), 500)
        self.unchanged(before)
        self.mutate("DELETE FROM refunds WHERE order_id=?", (order_id,))
        first = self.refund(order_id)
        self.assert_sql(creation, first, 19300, stocks={101: 1000, 102: 1000})
        refund = tuple(first[2][field] for field in ("id", "order_id", "amount_cents", "created_at"))
        for table, row in (("payments", payment), ("refunds", refund)):
            with self.subTest(refunded_missing=table):
                self.mutate(f"DELETE FROM {table} WHERE order_id=?", (order_id,))
                before = self.snapshot()
                self.error(self.refund(order_id), 500)
                self.unchanged(before)
                self.mutate(f"INSERT INTO {table} (id,order_id,amount_cents,created_at) VALUES (?,?,?,?)", row)
            for field, bad_value in (("amount_cents", 19301), ("amount_cents", 19300.5),
                                     ("amount_cents", 0), ("created_at", 0), ("created_at", 1.5)):
                with self.subTest(refunded_table=table, field=field, value=bad_value):
                    self.mutate(f"UPDATE {table} SET {field}=? WHERE order_id=?", (bad_value, order_id), corrupt_fixture=True)
                    before = self.snapshot()
                    self.error(self.refund(order_id), 500)
                    self.unchanged(before)
                    self.mutate(f"UPDATE {table} SET {field}=? WHERE order_id=?",
                                (row[3] if field == "created_at" else 19300, order_id))
        before = self.snapshot()
        repeated = self.refund(order_id)
        self.assertEqual((repeated[0], repeated[2]), (200, first[2]))
        self.unchanged(before)
        self.assert_sql(creation, first, 19300, stocks={101: 1000, 102: 1000})

    def test_12_invalid_stored_items_quantities_stock_and_overflow_roll_back(self):
        creation = self.paid_normal("corrupt-stock-items")
        order_id = creation[2]["id"]
        lines = self.read("SELECT id,order_id,product_id,name_snapshot,unit_price_cents,quantity FROM order_items WHERE order_id=?", (order_id,))
        self.mutate("DELETE FROM order_items WHERE order_id=?", (order_id,))
        before = self.snapshot()
        self.error(self.refund(order_id), 500)
        self.unchanged(before)
        for line in lines:
            self.mutate("INSERT INTO order_items (id,order_id,product_id,name_snapshot,unit_price_cents,quantity) VALUES (?,?,?,?,?,?)", line)
        for field, bad_value in (("quantity", 1.5), ("quantity", 0), ("quantity", -1),
                                 ("quantity", 100), ("quantity", "bad-quantity"),
                                 ("stock", 17.5), ("stock", -1), ("stock", "bad-stock"),
                                 ("stock", 9_223_372_036_854_775_807)):
            with self.subTest(stored_field=field, value=bad_value):
                table, where, params = ("order_items", "order_id=? AND product_id=102", (order_id,)) if field == "quantity" else ("products", "id=102", ())
                self.mutate(f"UPDATE {table} SET {field}=? WHERE {where}", (bad_value, *params), corrupt_fixture=True)
                before = self.snapshot()
                self.error(self.refund(order_id), 500)
                self.unchanged(before)
                self.mutate(f"UPDATE {table} SET {field}=? WHERE {where}", (4 if field == "quantity" else 996, *params))
        recovered = self.refund(order_id)
        self.assert_sql(creation, recovered, 19300, stocks={101: 1000, 102: 1000})

    def test_13_refund_replay_survives_real_server_restart_without_writes(self):
        creation = self.paid_normal("restart")
        first = self.refund(creation[2]["id"])
        self.ledger(first, creation[2]["id"], 19300)
        before = self.snapshot()
        cls, old_process = type(self), type(self).process
        stop(old_process)
        self.assertIsNotNone(old_process.poll())
        cls.process = None
        cls.process = launch(cls.port, cls.path, cls.log_file)
        self.assertIsNone(cls.process.poll())
        self.assertNotEqual(cls.process.pid, old_process.pid)
        cls.restart_observations.append({"previous_process_stopped": True, "new_process_pid_differs": True})
        repeated = self.refund(creation[2]["id"])
        self.assertEqual((repeated[0], repeated[2]), (200, first[2]))
        self.unchanged(before)
        self.assert_sql(creation, first, 19300, stocks={101: 1000, 102: 1000})

    def parallel_actions(self, order_ids, actions, *, users=None, round_number=1):
        barrier = threading.Barrier(2)
        users = users or ["student_a", "student_a"]

        def submit(index):
            barrier.wait(timeout=5)
            return getattr(self, actions[index])(order_ids[index], user=users[index])

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit, index) for index in range(2)]
            initial = [future.result(timeout=20) for future in futures]
        final, retries = list(initial), [0, 0]
        for index, action in enumerate(actions):
            self.assertIn(initial[index][0], (200, 409, 503))
            while final[index][0] == 503 and retries[index] < 3:
                self.error(final[index], 503)
                time.sleep(0.1)
                final[index] = getattr(self, action)(order_ids[index], user=users[index])
                retries[index] += 1
        observation = {"test": self._testMethodName, "round": round_number, "order_ids": order_ids,
            "simultaneous_requests": 2, "actions": list(actions),
            "initial_statuses": [response[0] for response in initial], "explicit_retry_counts": retries,
            "final_statuses": [response[0] for response in final]}
        type(self).concurrency_observations.append(observation)
        return final, observation

    def test_14_two_simultaneous_refunds_restore_and_audit_once(self):
        creation = self.paid_normal("parallel-refund")
        responses, _ = self.parallel_actions([creation[2]["id"]] * 2, ("refund", "refund"))
        self.assertEqual([response[0] for response in responses], [200, 200])
        self.assertEqual(responses[0][2], responses[1][2])
        self.assert_sql(creation, responses[0], 19300, stocks={101: 1000, 102: 1000},
                        first_refund_ids={response[1]["x-request-id"] for response in responses})
        self.assertEqual(self.read("SELECT COUNT(*) FROM refunds"), [(1,)])

    def test_15_different_orders_add_shared_stock_without_lost_updates(self):
        first = self.create(self.payload((103, 2)), "stage4b-shared-stock-a")
        self.order(first, [{"product_id": 103, "name": "含运费商品", "unit_price_cents": 2500,
                            "quantity": 2, "line_total_cents": 5000}], (5000, 0, 1000, 6000))
        second = self.create(self.payload((103, 3)), "stage4b-shared-stock-b", user="student_b")
        self.order(second, [{"product_id": 103, "name": "含运费商品", "unit_price_cents": 2500,
                             "quantity": 3, "line_total_cents": 7500}], (7500, 0, 1000, 8500))
        self.prepare_payment(first, 6000)
        self.prepare_payment(second, 8500, user="student_b")
        self.assertEqual(self.read("SELECT stock FROM products WHERE id=103"), [(995,)])
        responses, _ = self.parallel_actions([first[2]["id"], second[2]["id"]], ("refund", "refund"),
                                             users=["student_a", "student_b"])
        self.assertEqual([response[0] for response in responses], [200, 200])
        self.assert_sql(first, responses[0], 6000, stocks={103: 1000})
        self.assert_sql(second, responses[1], 8500, stocks={103: 1000})
        self.assertEqual(self.read("SELECT COUNT(*) FROM refunds"), [(2,)])

    def test_16_refund_and_pay_replay_races_end_refunded_with_one_of_each_ledger(self):
        for round_number in range(1, 7):
            with self.subTest(round=round_number):
                creation = self.paid_shipping(f"refund-pay-{round_number}")
                order_id = creation[2]["id"]
                responses, observation = self.parallel_actions([order_id] * 2, ("refund", "pay"), round_number=round_number)
                self.assertEqual(responses[0][0], 200)
                self.assertIn(responses[1][0], (200, 409))
                if responses[1][0] == 200:
                    payment = self.ledger(responses[1], order_id, 3500)
                    self.assertEqual(tuple(payment[field] for field in ("id", "order_id", "amount_cents", "created_at")),
                                     self.prepared_payments[order_id])
                    observation["pay_result"] = "original payment replayed before refund"
                else:
                    self.error(responses[1], 409)
                    observation["pay_result"] = "conflict after refund"
                self.assert_sql(creation, responses[0], 3500, stocks={103: 1000})
                before = self.snapshot()
                self.error(self.pay(order_id), 409)
                self.error(self.cancel(order_id), 409)
                repeated = self.refund(order_id)
                self.assertEqual((repeated[0], repeated[2]), (200, responses[0][2]))
                self.unchanged(before)

    def test_17_sqlite_locks_recover_and_refund_storage_constraints_hold(self):
        for mode in ("IMMEDIATE", "EXCLUSIVE"):
            with self.subTest(lock=mode):
                creation = self.paid_shipping(f"lock-{mode.lower()}")
                before = self.snapshot()
                with closing(sqlite3.connect(self.path)) as lock:
                    lock.execute(f"BEGIN {mode}")
                    try:
                        started = time.monotonic()
                        response = self.refund(creation[2]["id"])
                        elapsed = time.monotonic() - started
                        self.error(response, 503)
                        self.assertLess(elapsed, 8, "SQLite busy handling did not stop within a bounded time")
                    finally:
                        lock.rollback()
                self.unchanged(before)
                recovered = self.refund(creation[2]["id"])
                self.assert_sql(creation, recovered, 3500, stocks={103: 1000})
                type(self).lock_observations.append({"lock_mode": mode, "status": response[0],
                    "retry_after": response[1]["retry-after"], "elapsed_seconds": round(elapsed, 3),
                    "recovery_status": recovered[0]})
        creation = self.paid_normal("storage")
        order_id = creation[2]["id"]
        columns = {row[1]: row for row in self.read("PRAGMA table_info(refunds)")}
        self.assertEqual(set(columns), {"id", "order_id", "amount_cents", "created_at"})
        self.assertEqual(columns["id"][5], 1)
        for field in ("order_id", "amount_cents", "created_at"):
            self.assertEqual(columns[field][3], 1)
        self.assertTrue(any(row[2:5] == ("orders", "order_id", "id") for row in self.read("PRAGMA foreign_key_list(refunds)")))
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
                    self.mutate("INSERT INTO refunds (order_id,amount_cents,created_at) VALUES (?,?,?)", (target, amount, created_at))
                self.unchanged(before)
                type(self).storage_observations.append({"constraint_case": label, "integrity_error": True})
        refunded = self.refund(order_id)
        self.assert_sql(creation, refunded, 19300, stocks={101: 1000, 102: 1000})
        before = self.snapshot()
        with self.assertRaises(sqlite3.IntegrityError):
            self.mutate("INSERT INTO refunds (order_id,amount_cents,created_at) VALUES (?,?,?)", (order_id, 19300, int(time.time())))
        self.unchanged(before)
        type(self).storage_observations.append({"constraint_case": "duplicate-order", "integrity_error": True})
        self.assertEqual(self.read("PRAGMA foreign_key_check"), [])
        self.assertEqual(self.read("PRAGMA integrity_check"), [("ok",)])

    def test_18_openapi_and_correlated_logs_do_not_expose_secrets(self):
        creation = self.paid_normal("openapi-secret-key")
        refunded = self.refund(creation[2]["id"], headers={"X-Request-ID": CLIENT_ID, "Idempotency-Key": MARKER})
        self.ledger(refunded, creation[2]["id"], 19300)
        for query in ("SELECT request_hash FROM orders", "SELECT token_hash FROM sessions", "SELECT password_hash FROM users"):
            SENSITIVE.update(row[0] for row in self.read(query))
        document_response = self.request("/openapi.json")
        self.assertEqual(document_response[0], 200)
        document = document_response[2]
        schemes = document["components"]["securitySchemes"]
        bearer = {name for name, scheme in schemes.items() if scheme.get("type") == "http" and scheme.get("scheme", "").lower() == "bearer"}
        operation = document["paths"][ORDERS + "/{order_id}/refund"]["post"]
        security = operation.get("security", [])
        self.assertTrue(security and all(set(requirement) & bearer for requirement in security))
        for status in ("200", "401", "403", "404", "409", "422", "500", "503"):
            self.assertIn(status, operation["responses"])
        self.assertNotIn("requestBody", operation)
        self.assertFalse([parameter for parameter in operation.get("parameters", []) if parameter["in"] == "header" and parameter["name"].lower() == "idempotency-key"])
        self.assertFalse([parameter for parameter in operation.get("parameters", []) if parameter["in"] == "query"])
        parameters = [parameter for parameter in operation.get("parameters", []) if parameter["in"] == "path" and parameter["name"] == "order_id"]
        self.assertEqual(len(parameters), 1)
        self.assertTrue(parameters[0]["required"])
        schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
        while "$ref" in schema:
            schema = document["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
        self.assertEqual(set(schema["properties"]), set(refunded[2]))
        for field in ("id", "order_id", "amount_cents", "created_at"):
            self.assertEqual(schema["properties"][field]["type"], "integer")
        serialized = json.dumps(document)
        self.assertTrue(all(secret not in serialized for secret in SENSITIVE), "OpenAPI exposed a secret")
        for private_field in ("request_key", "request_hash", "token_hash", "password_hash"):
            self.assertNotIn(private_field, serialized)
        logs = self.log_path.read_text(encoding="utf-8")
        self.assertTrue(all(secret not in logs for secret in SENSITIVE), "Server logs exposed a secret")
        # Server paths and diagnostic exception stacks are allowed. Response
        # bodies must hide internal details; credentials and payloads stay private.
        for field in ('"password"', '"authorization"', '"access_token"', '"body"', '"idempotency-key"'):
            self.assertNotIn(field, logs.lower())
        records = [json.loads(line) for line in logs.splitlines() if line.startswith("{")]
        logged = {record["request_id"]: record for record in records if "request_id" in record and "status" in record}
        for request_id, status in self.observed_requests.items():
            self.assertEqual(logged.get(request_id, {}).get("status"), status, "Request ID/status missing from structured logs")
        for request_id, order_id in self.successful_refunds.items():
            self.assertEqual(logged[request_id].get("order_id"), order_id, "Successful refund log must contain its order ID")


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
        "scope": "Stage 4.2: real HTTP against disposable SQLite; handwritten full-refund cents including shipping and discounts; independent sqlite3 state, original-payment, refund and audit checks; finite double-refund, shared-stock and refund-versus-pay races. No formal database changes, gateway, real-money, MySQL or production-load claims.",
        "fixture_limits": "Invalid rows and fault triggers exist only in the disposable database; normal paid/refunded orders are created through real HTTP APIs.",
        "planned_test_groups": 18, "tests_run": 0, "passed": [], "failures": [],
        "http_timeout_seconds": 12,
        "request_count_excludes": "Preparation logins and server readiness probes.",
        "logging_contract": "Server request paths and diagnostic exception stacks are allowed; passwords, tokens, hashes, idempotency keys, request body and query values must not leak. Client error responses conceal internal details.",
    }
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(RefundChecks))
        report.update(status="passed" if result.wasSuccessful() else "failed", tests_run=result.testsRun,
            passed=result.passed,
            failures=[{"test": test.id(), "traceback": redact(error)} for test, error in result.failures + result.errors],
            http_requests_observed=len(getattr(RefundChecks, "observed_requests", {})),
            successful_refund_responses=len(getattr(RefundChecks, "successful_refunds", {})),
            full_database_unchanged_checks=getattr(RefundChecks, "sql_snapshot_checks", 0),
            sqlite_concurrency_observations=getattr(RefundChecks, "concurrency_observations", []),
            sqlite_lock_observations=getattr(RefundChecks, "lock_observations", []),
            real_restart_observations=getattr(RefundChecks, "restart_observations", []),
            verified_audit_observations=getattr(RefundChecks, "audit_observations", []),
            rollback_failure_responses=getattr(RefundChecks, "failure_observations", []),
            storage_constraint_observations=getattr(RefundChecks, "storage_observations", []))
    except BaseException as error:
        report.update(status="interrupted", error=redact(f"{type(error).__name__}: {error}"))
        raise
    finally:
        process = getattr(RefundChecks, "process", None)
        stop(process)
        RefundChecks.doClassCleanups()
        temporary = getattr(RefundChecks, "temporary", None)
        report["server_process_stopped"] = process is not None and process.poll() is not None
        report["temporary_directory_removed"] = temporary is not None and not Path(temporary.name).exists()
        report["temporary_cleanup_attempts"] = getattr(RefundChecks, "cleanup_attempts", 0)
        if not report["server_process_stopped"] or not report["temporary_directory_removed"]:
            report["status"] = "failed"
            report["cleanup_error"] = "Server process or disposable directory cleanup was incomplete"
        report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Stage 4b: {report['status']}; {len(report['passed'])}/{report['tests_run']} groups passed.")
        print(f"Report: {destination}")
    raise SystemExit(0 if report["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
