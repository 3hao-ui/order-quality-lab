"""Fourteen reconciliation groups over real HTTP and independent disposable SQLite SQL.

Expected summaries and anomalies are handwritten or recomputed from independent
sqlite3 aggregation inside this script, never from the service under test.
Duplicate and orphan flow fixtures live in a separately rebuilt database whose
DDL drops only the payments/refunds uniqueness constraints; formal constraints
and the demo database are untouched.
"""
import gc
import hashlib
import json
import platform
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(SCRIPTS))

from check_stage2b import SENSITIVE, UNSET, call, free_port, launch, stop
from app.db.migrate import upgrade
from app.db.seed import seed_demo
from app.db.session import make_engine, make_session_factory

REPORTS = ROOT / "reports" / "stage-4c"
RECON = "/api/v1/admin/reconciliation"
ORDERS = "/api/v1/orders"
MARKER = "stage4c-private-query-marker"
DEMO_DATABASE = ROOT / "data" / "orderlab.sqlite3"
SENSITIVE.update({MARKER})
PRODUCTS = ((101, "组合甲", 1500, 1000, 1), (102, "组合乙", 4200, 1000, 1),
            (103, "含运费商品", 2500, 1000, 1))
SNAPSHOT_TABLES = ("users", "products", "orders", "order_items", "payments",
                   "refunds", "audit_events", "sessions")
HANDWRITTEN_TOTALS = {"pending": 5500, "paid": 19300, "cancelled": 10000, "refunded": 19300}
EXPECTED_NORMAL = {
    "currency": "CNY",
    "orders": {"total": 4,
               "by_status": {"pending": 1, "paid": 1, "cancelled": 1, "refunded": 1}},
    "flows": {"payments": {"count": 2, "total_cents": 38600},
              "refunds": {"count": 1, "total_cents": 19300},
              "net_paid_cents": 19300},
    "consistent": True,
    "anomalies": [],
}
EXPECTED_FLOW_RULES = {
    "pending": (0, 0), "cancelled": (0, 0), "paid": (1, 0), "refunded": (1, 1),
}


def database_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ReconciliationChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        REPORTS.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix="reconcile-http-", dir=REPORTS)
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
        cls.demo_hash = database_hash(DEMO_DATABASE)
        cls.port = free_port()
        cls.log_path = Path(cls.temporary.name) / "server.log"
        cls.log_file = cls.log_path.open("w", encoding="utf-8")
        cls.addClassCleanup(cls.log_file.close)
        cls.process = None
        cls.addClassCleanup(lambda: stop(cls.process))
        cls.http_requests = 0
        cls.snapshot_checks = 0
        cls.cleanup_attempts = 0
        cls.process = launch(cls.port, cls.path, cls.log_file)
        cls.tokens = {}
        for username, password in (("student_a", "Study-A-2027!"),
                                   ("student_b", "Study-B-2027!"),
                                   ("admin", "Study-Admin-2027!")):
            code, _, body = call(cls.port, "/api/v1/auth/login", "POST",
                                 {"username": username, "password": password})
            if code != 200 or not isinstance(body.get("access_token"), str):
                raise AssertionError("Disposable test login failed")
            cls.tokens[username] = body["access_token"]
        SENSITIVE.update(cls.tokens.values())

    @classmethod
    def cleanup_temporary(cls):
        # SQLite/SQLAlchemy exception cycles can delay Windows handle release.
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
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("PRAGMA foreign_keys=ON")
            for table in ("audit_events", "refunds", "payments", "order_items", "orders", "products"):
                connection.execute(f"DELETE FROM {table}")
            connection.executemany(
                "INSERT INTO products (id,name,price_cents,stock,active) VALUES (?,?,?,?,?)", PRODUCTS)

    # --- helpers ---------------------------------------------------------
    def api(self, path, method="GET", payload=UNSET, token=None, headers=None, raw=None, port=None):
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["Authorization"] = f"Bearer {token}"
        type(self).http_requests += 1
        return call(port or self.port, path, method, payload, request_headers, raw)

    def reconcile(self, port=None):
        code, headers, body = self.api(RECON, token=self.tokens["admin"], port=port)
        self.assertEqual(code, 200)
        return headers, body

    def read(self, query, parameters=()):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as connection:
            return connection.execute(query, parameters).fetchall()

    def mutate(self, query, parameters=(), *, foreign_keys=True):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(f"PRAGMA foreign_keys={'ON' if foreign_keys else 'OFF'}")
            connection.execute(query, parameters)

    def snapshot(self):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as connection:
            return {table: connection.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
                    for table in SNAPSHOT_TABLES}

    def create(self, key, *pairs):
        payload = {"items": [{"product_id": product_id, "quantity": quantity}
                             for product_id, quantity in pairs]}
        code, _, body = self.api(ORDERS, "POST", payload, self.tokens["student_a"],
                                 {"Idempotency-Key": key})
        self.assertIn(code, (200, 201))
        return body

    def normal_chain(self):
        pending = self.create("rec4c-pending", (101, 3))
        paid = self.create("rec4c-paid", (102, 4), (101, 3))
        cancelled = self.create("rec4c-cancelled", (103, 4))
        refunded = self.create("rec4c-refunded", (102, 4), (101, 3))
        code, _, _ = self.api(f"{ORDERS}/{paid['id']}/pay", "POST", token=self.tokens["student_a"])
        self.assertEqual(code, 200)
        code, _, _ = self.api(f"{ORDERS}/{refunded['id']}/pay", "POST", token=self.tokens["student_a"])
        self.assertEqual(code, 200)
        code, _, _ = self.api(f"{ORDERS}/{refunded['id']}/refund", "POST", token=self.tokens["student_a"])
        self.assertEqual(code, 200)
        code, _, _ = self.api(f"{ORDERS}/{cancelled['id']}/cancel", "POST", token=self.tokens["student_a"])
        self.assertEqual(code, 200)
        return {"pending": pending["id"], "paid": paid["id"],
                "cancelled": cancelled["id"], "refunded": refunded["id"]}

    def independent_expectation(self):
        """Recompute the whole response from independent SQL and the docs matrix."""
        orders = self.read("SELECT id, status, total_cents FROM orders")
        payments = self.read("SELECT order_id, COUNT(*), SUM(amount_cents), MIN(id) FROM payments GROUP BY order_id")
        refunds = self.read("SELECT order_id, COUNT(*), SUM(amount_cents), MIN(id) FROM refunds GROUP BY order_id")
        pay = {row[0]: row[1:] for row in payments}
        ref = {row[0]: row[1:] for row in refunds}
        by_status = {"pending": 0, "paid": 0, "cancelled": 0, "refunded": 0}
        for _, status, _ in orders:
            by_status[status] += 1
        anomalies = []
        for order_id, status, total in orders:
            p_count, p_total, p_first = pay.get(order_id, (0, 0, None))
            r_count, r_total, r_first = ref.get(order_id, (0, 0, None))
            e_pay_count, e_ref_count = EXPECTED_FLOW_RULES[status]
            expected = {"payment_count": e_pay_count, "refund_count": e_ref_count,
                        "payment_cents": total if e_pay_count else 0,
                        "refund_cents": total if e_ref_count else 0}
            actual = {"payment_count": p_count, "refund_count": r_count,
                      "payment_cents": p_total or 0, "refund_cents": r_total or 0}
            if status in ("paid", "refunded"):
                if p_count == 0:
                    anomalies.append(("missing_payment", order_id, None, expected, actual))
                elif p_count > 1:
                    second = self.read("SELECT id FROM payments WHERE order_id=? ORDER BY id LIMIT 1 OFFSET 1",
                                       (order_id,))[0][0]
                    anomalies.append(("duplicate_payment", order_id, second, expected, actual))
                elif p_total != total:
                    anomalies.append(("payment_amount_mismatch", order_id, p_first, expected, actual))
            elif p_count:
                anomalies.append(("unexpected_payment", order_id, p_first, expected, actual))
            if status == "refunded":
                if r_count == 0:
                    anomalies.append(("missing_refund", order_id, None, expected, actual))
                elif r_count > 1:
                    second = self.read("SELECT id FROM refunds WHERE order_id=? ORDER BY id LIMIT 1 OFFSET 1",
                                       (order_id,))[0][0]
                    anomalies.append(("duplicate_refund", order_id, second, expected, actual))
                elif r_total != total:
                    anomalies.append(("refund_amount_mismatch", order_id, r_first, expected, actual))
            elif r_count:
                anomalies.append(("unexpected_refund", order_id, r_first, expected, actual))
        known = {order_id for order_id, _, _ in orders}
        for table, category, is_payment in (("payments", "orphan_payment", True),
                                            ("refunds", "orphan_refund", False)):
            for flow_id, order_id, amount in self.read(
                    f"SELECT id, order_id, amount_cents FROM {table} ORDER BY id"):
                if order_id in known:
                    continue
                zero = {"payment_count": 0, "refund_count": 0, "payment_cents": 0, "refund_cents": 0}
                actual = dict(zero)
                if is_payment:
                    actual.update(payment_count=1, payment_cents=amount)
                else:
                    actual.update(refund_count=1, refund_cents=amount)
                anomalies.append((category, None, flow_id, zero, actual))
        anomalies.sort(key=lambda item: (item[0], item[1] is None, item[1] or 0, item[2] or 0))
        pay_count, pay_total = self.read("SELECT COUNT(*), COALESCE(SUM(amount_cents),0) FROM payments")[0]
        ref_count, ref_total = self.read("SELECT COUNT(*), COALESCE(SUM(amount_cents),0) FROM refunds")[0]
        return {
            "currency": "CNY",
            "orders": {"total": len(orders), "by_status": by_status},
            "flows": {"payments": {"count": pay_count, "total_cents": pay_total},
                      "refunds": {"count": ref_count, "total_cents": ref_total},
                      "net_paid_cents": pay_total - ref_total},
            "consistent": not anomalies,
            "anomalies": [{"category": c, "order_id": o, "flow_id": f, "expected": e, "actual": a}
                          for c, o, f, e, a in anomalies],
        }

    def find_anomaly(self, body, category, order_id):
        matches = [item for item in body["anomalies"]
                   if item["category"] == category and item["order_id"] == order_id]
        self.assertEqual(len(matches), 1, f"expected one {category} for order {order_id}")
        return matches[0]

    # --- groups ----------------------------------------------------------
    def test_01_permissions_contract_headers_and_rejections(self):
        code, _, body = self.api(RECON)
        self.assertEqual(code, 401)
        self.assertEqual(body["code"], "HTTP_401")
        code, _, body = self.api(RECON, token=self.tokens["student_a"])
        self.assertEqual(code, 403)
        self.assertEqual(body["code"], "HTTP_403")
        headers, body = self.reconcile()
        self.assertEqual(headers.get("cache-control"), "no-store")
        self.assertTrue(headers.get("x-request-id"))
        code, _, body = self.api(RECON + f"?{MARKER}=1", token=self.tokens["admin"])
        self.assertEqual(code, 422)
        self.assertNotIn(MARKER, json.dumps(body))
        code, _, body = self.api(RECON, token=self.tokens["admin"],
                                 raw=json.dumps({MARKER: 1}).encode("utf-8"))
        self.assertEqual(code, 422)
        self.assertNotIn(MARKER, json.dumps(body))

    def test_02_openapi_documents_admin_reconciliation(self):
        code, _, spec = self.api("/openapi.json")
        self.assertEqual(code, 200)
        operation = spec["paths"][RECON]["get"]
        self.assertIn("admin", operation["tags"])
        for status in ("401", "403", "422"):
            self.assertIn(status, operation["responses"])
        self.assertIn("ReconciliationResponse", json.dumps(operation))

    def test_03_empty_database_baseline(self):
        _, body = self.reconcile()
        self.assertEqual(body["orders"], {"total": 0, "by_status": {
            "pending": 0, "paid": 0, "cancelled": 0, "refunded": 0}})
        self.assertEqual(body["flows"], {"payments": {"count": 0, "total_cents": 0},
                                         "refunds": {"count": 0, "total_cents": 0},
                                         "net_paid_cents": 0})
        self.assertTrue(body["consistent"])
        self.assertEqual(body["anomalies"], [])
        self.assertAlmostEqual(body["generated_at"], int(time.time()), delta=300)

    def test_04_normal_chain_matches_handwritten_cents(self):
        ids = self.normal_chain()
        for status, order_id in ids.items():
            self.assertEqual(self.read("SELECT total_cents FROM orders WHERE id=?", (order_id,))[0][0],
                             HANDWRITTEN_TOTALS[status])
        _, body = self.reconcile()
        observed = {key: value for key, value in body.items() if key != "generated_at"}
        self.assertEqual(observed, EXPECTED_NORMAL)

    def test_05_independent_sql_aggregation_matches_response(self):
        ids = self.normal_chain()
        self.mutate("DELETE FROM payments WHERE order_id=?", (ids["paid"],))
        self.mutate("INSERT INTO payments (order_id, amount_cents, created_at) VALUES (?,?,?)",
                    (ids["pending"], 1234, int(time.time())))
        expected = self.independent_expectation()
        _, body = self.reconcile()
        observed = {key: value for key, value in body.items() if key != "generated_at"}
        self.assertEqual(observed, expected)
        self.assertFalse(body["consistent"])
        self.assertEqual({item["category"] for item in body["anomalies"]},
                         {"missing_payment", "unexpected_payment"})

    def test_06_full_database_snapshot_unchanged(self):
        self.normal_chain()
        before = self.snapshot()
        for _ in range(3):
            self.reconcile()
            type(self).snapshot_checks += 1
        self.assertEqual(self.snapshot(), before)

    def test_07_missing_payment_and_payment_amount_mismatch(self):
        ids = self.normal_chain()
        self.mutate("DELETE FROM payments WHERE order_id=?", (ids["paid"],))
        _, body = self.reconcile()
        anomaly = self.find_anomaly(body, "missing_payment", ids["paid"])
        self.assertIsNone(anomaly["flow_id"])
        self.assertEqual(anomaly["expected"], {"payment_count": 1, "refund_count": 0,
                                               "payment_cents": 19300, "refund_cents": 0})
        self.assertEqual(anomaly["actual"], {"payment_count": 0, "refund_count": 0,
                                             "payment_cents": 0, "refund_cents": 0})
        second = self.create("rec4c-paid-2", (102, 4), (101, 3))
        code, _, payment = self.api(f"{ORDERS}/{second['id']}/pay", "POST", token=self.tokens["student_a"])
        self.assertEqual(code, 200)
        self.mutate("UPDATE payments SET amount_cents = amount_cents - 1 WHERE order_id=?",
                    (second["id"],))
        _, body = self.reconcile()
        anomaly = self.find_anomaly(body, "payment_amount_mismatch", second["id"])
        self.assertEqual(anomaly["flow_id"], payment["id"])
        self.assertEqual(anomaly["actual"]["payment_cents"], 19299)

    def test_08_missing_refund_and_refund_amount_mismatch(self):
        ids = self.normal_chain()
        self.mutate("DELETE FROM refunds WHERE order_id=?", (ids["refunded"],))
        _, body = self.reconcile()
        anomaly = self.find_anomaly(body, "missing_refund", ids["refunded"])
        self.assertEqual(anomaly["expected"], {"payment_count": 1, "refund_count": 1,
                                               "payment_cents": 19300, "refund_cents": 19300})
        self.assertEqual(anomaly["actual"], {"payment_count": 1, "refund_count": 0,
                                             "payment_cents": 19300, "refund_cents": 0})
        second = self.create("rec4c-refunded-2", (102, 4), (101, 3))
        self.api(f"{ORDERS}/{second['id']}/pay", "POST", token=self.tokens["student_a"])
        code, _, refund = self.api(f"{ORDERS}/{second['id']}/refund", "POST", token=self.tokens["student_a"])
        self.assertEqual(code, 200)
        self.mutate("UPDATE refunds SET amount_cents = amount_cents + 1 WHERE order_id=?",
                    (second["id"],))
        _, body = self.reconcile()
        anomaly = self.find_anomaly(body, "refund_amount_mismatch", second["id"])
        self.assertEqual(anomaly["flow_id"], refund["id"])
        self.assertEqual(anomaly["actual"]["refund_cents"], 19301)

    def test_09_unexpected_flows_for_wrong_states(self):
        ids = self.normal_chain()
        now = int(time.time())
        self.mutate("INSERT INTO payments (order_id, amount_cents, created_at) VALUES (?,?,?)",
                    (ids["pending"], 777, now))
        self.mutate("INSERT INTO refunds (order_id, amount_cents, created_at) VALUES (?,?,?)",
                    (ids["cancelled"], 888, now))
        self.mutate("INSERT INTO refunds (order_id, amount_cents, created_at) VALUES (?,?,?)",
                    (ids["paid"], 999, now))
        _, body = self.reconcile()
        categories = sorted((item["category"], item["order_id"]) for item in body["anomalies"])
        self.assertEqual(categories, [("unexpected_payment", ids["pending"]),
                                      ("unexpected_refund", ids["paid"]),
                                      ("unexpected_refund", ids["cancelled"])])
        pending = self.find_anomaly(body, "unexpected_payment", ids["pending"])
        self.assertEqual(pending["expected"], {"payment_count": 0, "refund_count": 0,
                                               "payment_cents": 0, "refund_cents": 0})
        self.assertEqual(pending["actual"], {"payment_count": 1, "refund_count": 0,
                                             "payment_cents": 777, "refund_cents": 0})

    def test_10_duplicate_and_orphan_flows_in_rebuilt_database(self):
        corrupt = Path(self.temporary.name) / "corrupt.sqlite3"
        self.build_constraint_free_database(corrupt)
        engine = make_engine(corrupt)
        try:
            with make_session_factory(engine).begin() as session:
                seed_demo(session)
        finally:
            engine.dispose()
        with closing(sqlite3.connect(corrupt)) as connection, connection:
            connection.executemany(
                "INSERT INTO products (id,name,price_cents,stock,active) VALUES (?,?,?,?,?)", PRODUCTS)
        port = free_port()
        log_file = (Path(self.temporary.name) / "corrupt-server.log").open("w", encoding="utf-8")
        process = None
        try:
            process = launch(port, corrupt, log_file)
            code, _, login = call(port, "/api/v1/auth/login", "POST",
                                  {"username": "admin", "password": "Study-Admin-2027!"})
            self.assertEqual(code, 200)
            token = login["access_token"]
            code, _, customer_login = call(port, "/api/v1/auth/login", "POST",
                                           {"username": "student_a", "password": "Study-A-2027!"})
            self.assertEqual(code, 200)
            customer = customer_login["access_token"]
            paid, refunded = None, None
            for key, target in (("rec4c-dup-paid", "paid"), ("rec4c-dup-refunded", "refunded")):
                payload = {"items": [{"product_id": 102, "quantity": 4}, {"product_id": 101, "quantity": 3}]}
                code, _, order = call(port, "/api/v1/orders", "POST", payload,
                                      {"Authorization": f"Bearer {customer}", "Idempotency-Key": key})
                self.assertEqual(code, 201)
                code, _, _ = call(port, f"/api/v1/orders/{order['id']}/pay", "POST",
                              UNSET, {"Authorization": f"Bearer {customer}"})
                self.assertEqual(code, 200)
                if target == "refunded":
                    code, _, _ = call(port, f"/api/v1/orders/{order['id']}/refund", "POST",
                                      UNSET, {"Authorization": f"Bearer {customer}"})
                    self.assertEqual(code, 200)
                    refunded = order["id"]
                else:
                    paid = order["id"]
            now = int(time.time())
            with closing(sqlite3.connect(corrupt)) as connection, connection:
                connection.execute("INSERT INTO payments (order_id, amount_cents, created_at) VALUES (?,?,?)",
                                   (paid, 1, now))
                connection.execute("INSERT INTO refunds (order_id, amount_cents, created_at) VALUES (?,?,?)",
                                   (refunded, 1, now))
                connection.execute("PRAGMA foreign_keys=OFF")
                connection.execute("INSERT INTO payments (order_id, amount_cents, created_at) VALUES (?,?,?)",
                                   (999999, 1234, now))
                connection.execute("INSERT INTO refunds (order_id, amount_cents, created_at) VALUES (?,?,?)",
                                   (999998, 4321, now))
            type(self).http_requests += 8
            code, _, body = call(port, RECON, "GET", UNSET, {"Authorization": f"Bearer {token}"})
            self.assertEqual(code, 200)
            duplicate_payment = self.find_anomaly(body, "duplicate_payment", paid)
            self.assertEqual(duplicate_payment["expected"]["payment_count"], 1)
            self.assertEqual(duplicate_payment["actual"]["payment_count"], 2)
            duplicate_refund = self.find_anomaly(body, "duplicate_refund", refunded)
            self.assertEqual(duplicate_refund["actual"]["refund_count"], 2)
            orphan_payment = self.find_anomaly(body, "orphan_payment", None)
            self.assertEqual(orphan_payment["actual"], {"payment_count": 1, "refund_count": 0,
                                                        "payment_cents": 1234, "refund_cents": 0})
            orphan_refund = self.find_anomaly(body, "orphan_refund", None)
            self.assertEqual(orphan_refund["actual"], {"payment_count": 0, "refund_count": 1,
                                                       "payment_cents": 0, "refund_cents": 4321})
            self.assertEqual(body["flows"]["payments"]["total_cents"], 19300 * 2 + 1 + 1234)
            self.assertEqual(body["flows"]["refunds"]["total_cents"], 19300 + 1 + 4321)
        finally:
            stop(process)
            log_file.close()

    def test_11_anomaly_ordering_and_consistent_flag(self):
        ids = self.normal_chain()
        now = int(time.time())
        self.mutate("DELETE FROM payments WHERE order_id=?", (ids["paid"],))
        self.mutate("INSERT INTO refunds (order_id, amount_cents, created_at) VALUES (?,?,?)",
                    (ids["pending"], 555, now))
        _, body = self.reconcile()
        self.assertFalse(body["consistent"])
        keys = [(item["category"], item["order_id"] is None, item["order_id"] or 0,
                 item["flow_id"] or 0) for item in body["anomalies"]]
        self.assertEqual(keys, sorted(keys))
        self.mutate("DELETE FROM payments")
        self.mutate("DELETE FROM refunds")
        self.mutate("DELETE FROM order_items")
        self.mutate("DELETE FROM audit_events")
        self.mutate("DELETE FROM orders")
        _, body = self.reconcile()
        self.assertTrue(body["consistent"])
        self.assertEqual(body["anomalies"], [])

    def test_12_logs_correlated_and_secrets_redacted(self):
        self.normal_chain()
        headers, body = self.reconcile()
        request_id = headers["x-request-id"]
        log_text = self.log_path.read_text(encoding="utf-8", errors="replace")
        self.assertIn(f'"request_id": "{request_id}"', log_text)
        self.assertIn(RECON, log_text)
        for secret in SENSITIVE:
            self.assertNotIn(secret, log_text)
        for (hash_value,) in self.read("SELECT request_hash FROM orders"):
            self.assertNotIn(hash_value, log_text)
            self.assertNotIn(hash_value, json.dumps(body))

    def test_13_restart_keeps_read_only_reconciliation(self):
        self.normal_chain()
        _, first = self.reconcile()
        before = self.snapshot()
        stop(self.process)
        type(self).process = launch(self.port, self.path, self.log_file)
        _, second = self.reconcile()
        self.assertEqual({key: value for key, value in second.items() if key != "generated_at"},
                         {key: value for key, value in first.items() if key != "generated_at"})
        self.assertEqual(self.snapshot(), before)

    def test_14_formal_demo_database_untouched(self):
        self.assertEqual(database_hash(DEMO_DATABASE), self.demo_hash)

    # --- fixtures --------------------------------------------------------
    def build_constraint_free_database(self, path):
        """Rebuild the schema without payments/refunds uniqueness only, in a disposable file."""
        source = Path(self.temporary.name) / "schema-source.sqlite3"
        upgrade(source)
        with closing(sqlite3.connect(source)) as connection:
            statements = connection.execute(
                "SELECT type, sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY rowid").fetchall()
        with closing(sqlite3.connect(path)) as connection:
            for kind, sql in statements:
                if kind == "table" and "CREATE TABLE payments" in sql:
                    sql = re.sub(r",\s*CONSTRAINT uq_payments_order_id UNIQUE \(order_id\)", "", sql)
                if kind == "table" and "CREATE TABLE refunds" in sql:
                    sql = re.sub(r",\s*CONSTRAINT uq_refunds_order_id UNIQUE \(order_id\)", "", sql)
                connection.execute(sql)


if __name__ == "__main__":
    started = datetime.now(timezone.utc)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ReconciliationChecks)
    names = [test.id().split(".")[-1] for test in suite]
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    failed = {test.id().split(".")[-1] for test, _ in result.failures + result.errors}
    report = {
        "started_at_utc": started.isoformat(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "status": "passed" if result.wasSuccessful() else "failed",
        "scope": ("Stage 4.3: read-only administrator reconciliation over real HTTP; handwritten "
                  "summaries; independent sqlite3 aggregation and docs matrix as expectation; "
                  "isolated anomaly fixtures; duplicate/orphan flows in a rebuilt constraint-free "
                  "disposable database; no formal database writes or repairs."),
        "fixture_limits": ("Invalid ledger rows exist only in disposable databases; normal "
                           "pending/paid/cancelled/refunded orders are created through real HTTP APIs."),
        "planned_test_groups": suite.countTestCases(),
        "tests_run": result.testsRun,
        "passed": [name for name in names if name not in failed],
        "failures": sorted(failed),
        "http_requests_observed": ReconciliationChecks.http_requests,
        "full_database_unchanged_checks": ReconciliationChecks.snapshot_checks,
        "temporary_cleanup_attempts": ReconciliationChecks.cleanup_attempts,
    }
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "verification.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    sys.exit(0 if result.wasSuccessful() else 1)
