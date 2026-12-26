"""Twelve independent, real-HTTP quote checks on a disposable SQLite database.

Run with the project Python. Expected monetary values below are handwritten
examples, not calculations performed by the application under test. Only the
low-level HTTP/process utilities are reused from stage 2b; its tests never run.
"""
import gc
import json
import platform
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from check_stage2b import SENSITIVE, UNSET, call, free_port, launch, redact, stop
from app.db.migrate import upgrade
from app.db.seed import seed_demo
from app.db.session import make_engine, make_session_factory

REPORTS = ROOT / "reports" / "stage-3a"
QUOTE = "/api/v1/orders/quote"
MARKER = "stage3a-private-price-marker"
CLIENT_ID = "stage3a-private-client-request-id"
SENSITIVE.update({MARKER, CLIENT_ID, "stage3a-invalid-bearer"})

# All prices and stock are isolated fixtures. IDs 201..221 exercise list size.
PRODUCTS = (
    (1, "最低编号商品", 1, 1000, 1),
    (101, "满减前一分", 19999, 1000, 1),
    (102, "满减整点", 20000, 1000, 1),
    (103, "满减后一分", 20001, 1000, 1),
    (104, "运费前一分", 9899, 1000, 1),
    (105, "免运整点", 9900, 1000, 1),
    (106, "免运后一分", 9901, 1000, 1),
    (107, "最低小计", 1, 1000, 1),
    (108, "最大小计", 1000000, 1000, 1),
    (109, "超额小计", 1000001, 1000, 1),
    (110, "数量边界", 100, 1000, 1),
    (111, "库存三件", 2500, 3, 1),
    (112, "缺货商品", 2500, 0, 1),
    (113, "下架商品", 1200, 1000, 0),
    (114, "组合甲", 1500, 1000, 1),
    (115, "组合乙", 4200, 1000, 1),
    (116, "实时价格", 1100, 1000, 1),
    (2147483647, "最大编号商品", 100, 1000, 1),
) + tuple((product_id, f"列表边界{product_id}", 1, 1000, 1)
          for product_id in range(201, 222))


class QuoteChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        REPORTS.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix="orderlab-quote-http-", dir=REPORTS)
        cls.addClassCleanup(cls.cleanup_temporary)
        cls.path = (Path(cls.temporary.name) / "isolated.sqlite3").resolve()
        if cls.path.parent != Path(cls.temporary.name).resolve() or not cls.path.is_relative_to(ROOT):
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
        cls.read_only_checks = 0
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

    @classmethod
    def cleanup_temporary(cls):
        # LIFO cleanups have already stopped/waited for the server and closed its
        # log. Connections are explicitly closed; collect delayed finalizers
        # and retry transient Windows file-sharing errors without hiding failure.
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
        # Fixture writes are intentionally outside the before/after quote checks.
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("DELETE FROM products")
            connection.executemany(
                "INSERT INTO products (id,name,price_cents,stock,active) VALUES (?,?,?,?,?)",
                PRODUCTS,
            )

    def snapshot(self):
        """Independent SQL snapshots cover every table and the complete schema."""
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as connection:
            schema = tuple(connection.execute(
                "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
            ).fetchall())
            tables = [row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )]
            rows = []
            for name in tables:
                quoted = '"' + name.replace('"', '""') + '"'
                content = connection.execute(f"SELECT * FROM {quoted}").fetchall()
                rows.append((name, tuple(sorted(content, key=repr))))
            return schema, tuple(rows)

    def request(self, path, method="GET", payload=UNSET, token=None, headers=None, raw=None):
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["Authorization"] = f"Bearer {token}"
        response = call(self.port, path, method, payload, request_headers, raw)
        code, response_headers, _ = response
        request_id = response_headers.get("x-request-id", "")
        self.assertRegex(request_id, r"^[0-9a-f]{32}$")
        self.assertNotIn(request_id, self.observed_requests)
        self.observed_requests[request_id] = code
        return response

    def quote(self, payload=UNSET, *, token=UNSET, headers=None, raw=None):
        if token is UNSET:
            token = self.tokens["student_a"]
        before = self.snapshot()
        try:
            return self.request(QUOTE, "POST", payload, token, headers, raw)
        finally:
            after = self.snapshot()
            # Do not render database contents (password/session hashes) on failure.
            self.assertTrue(before == after,
                            "Quote changed database schema or stored rows, including sessions/stock")
            type(self).read_only_checks += 1

    def one(self, product_id, quantity=1, **kwargs):
        return self.quote({"items": [{"product_id": product_id, "quantity": quantity}]}, **kwargs)

    def error(self, response, status, *, validation=False):
        code, headers, body = response
        self.assertEqual(code, status)
        self.assertIsInstance(body, dict)
        keys = {"code", "message", "request_id"}
        if validation:
            keys.add("fields")
        self.assertEqual(set(body), keys)
        self.assertEqual(body["code"], "VALIDATION_ERROR" if validation else f"HTTP_{status}")
        self.assertIsInstance(body["message"], str)
        self.assertTrue(body["message"])
        self.assertEqual(body["request_id"], headers["x-request-id"])
        if status == 401:
            self.assertEqual(headers.get("www-authenticate"), "Bearer")
        if validation:
            self.assertIsInstance(body["fields"], list)
            self.assertTrue(body["fields"])
            for field in body["fields"]:
                self.assertEqual(set(field), {"loc", "type", "message"})
                self.assertIsInstance(field["loc"], list)
                self.assertTrue(field["loc"])
                self.assertIsInstance(field["type"], str)
                self.assertIsInstance(field["message"], str)
        serialized = json.dumps(body)
        self.assertTrue(all(secret not in serialized for secret in SENSITIVE),
                        "Error response exposed a request secret")
        self.assertNotIn('"input"', serialized)
        self.assertNotIn('"access_token"', serialized)
        return body

    def success(self, response, expected_items, totals):
        code, _, body = response
        self.assertEqual(code, 200)
        subtotal, discount, shipping, total = totals
        expected = {
            "currency": "CNY", "items": expected_items,
            "subtotal_cents": subtotal, "discount_cents": discount,
            "shipping_cents": shipping, "total_cents": total,
        }
        self.assertEqual(body, expected)
        for field in ("subtotal_cents", "discount_cents", "shipping_cents", "total_cents"):
            self.assertIs(type(body[field]), int)
        for item in body["items"]:
            for field in ("product_id", "unit_price_cents", "quantity", "line_total_cents"):
                self.assertIs(type(item[field]), int)
        self.assertEqual(body["total_cents"],
                         body["subtotal_cents"] - body["discount_cents"] + body["shipping_cents"])
        return body

    @staticmethod
    def item(product_id, name, price, quantity, line_total):
        return {"product_id": product_id, "name": name, "unit_price_cents": price,
                "quantity": quantity, "line_total_cents": line_total}

    def test_01_customer_only_authorization(self):
        self.error(self.one(110, token=None), 401)
        self.error(self.one(110, token="stage3a-invalid-bearer"), 401)
        self.error(self.one(110, token=self.tokens["admin"]), 403)
        for user in ("student_a", "student_b"):
            with self.subTest(user=user):
                self.success(self.one(110, token=self.tokens[user]),
                             [self.item(110, "数量边界", 100, 1, 100)], (100, 0, 1000, 1100))

    def test_02_strict_body_structure_and_price_tampering(self):
        good = {"product_id": 110, "quantity": 1}
        invalid = [
            ("null-body", None), ("array-body", []), ("empty-body", {}),
            ("empty-items", {"items": []}), ("null-items", {"items": None}),
            ("object-items", {"items": good}), ("string-items", {"items": "110"}),
            ("null-item", {"items": [None]}), ("array-item", {"items": [[]]}),
            ("string-item", {"items": ["110"]}), ("empty-item", {"items": [{}]}),
            ("missing-id", {"items": [{"quantity": 1}]}),
            ("missing-quantity", {"items": [{"product_id": 110}]}),
            ("extra-root", {"items": [good], "total_cents": 1}),
            ("extra-item", {"items": [{**good, "extra": MARKER}]}),
            ("price-tampering", {"items": [{**good, "unit_price_cents": 1}]}),
            ("line-total-tampering", {"items": [{**good, "line_total_cents": 1}]}),
        ]
        for label, payload in invalid:
            with self.subTest(case=label):
                self.error(self.quote(payload), 422, validation=True)
        self.error(self.quote(raw=b'{"items":['), 422, validation=True)
        self.error(self.quote(), 422, validation=True)

    def test_03_product_id_strict_integer_and_bounds(self):
        for value in (0, -1, 2147483648, True, False, 1.0, 1.1, "1", None, [], {}):
            with self.subTest(value=repr(value)):
                self.error(self.one(value), 422, validation=True)
        self.success(self.one(1), [self.item(1, "最低编号商品", 1, 1, 1)], (1, 0, 1000, 1001))
        self.success(self.one(2147483647),
                     [self.item(2147483647, "最大编号商品", 100, 1, 100)], (100, 0, 1000, 1100))

    def test_04_quantity_strict_integer_and_bounds(self):
        for value in (0, 100, -1, True, False, 1.0, 1.1, "1", None, [], {}):
            with self.subTest(value=repr(value)):
                self.error(self.one(110, value), 422, validation=True)
        self.success(self.one(110, 1), [self.item(110, "数量边界", 100, 1, 100)],
                     (100, 0, 1000, 1100))
        self.success(self.one(110, 99), [self.item(110, "数量边界", 100, 99, 9900)],
                     (9900, 0, 0, 9900))

    def test_05_item_count_and_duplicate_ids(self):
        items = [{"product_id": product_id, "quantity": 1} for product_id in range(220, 200, -1)]
        expected = [self.item(product_id, f"列表边界{product_id}", 1, 1, 1)
                    for product_id in range(201, 221)]
        self.success(self.quote({"items": items}), expected, (20, 0, 1000, 1020))
        self.error(self.quote({"items": items + [{"product_id": 221, "quantity": 1}]}),
                   422, validation=True)
        self.error(self.quote({"items": [{"product_id": 110, "quantity": 1},
                                         {"product_id": 110, "quantity": 2}]}),
                   422, validation=True)

    def test_06_discount_threshold_and_single_discount(self):
        cases = (
            (101, "满减前一分", 19999, 1, 19999, (19999, 0, 0, 19999)),
            (102, "满减整点", 20000, 1, 20000, (20000, 2000, 0, 18000)),
            (103, "满减后一分", 20001, 1, 20001, (20001, 2000, 0, 18001)),
            (102, "满减整点", 20000, 2, 40000, (40000, 2000, 0, 38000)),
        )
        for product_id, name, price, quantity, line_total, totals in cases:
            with self.subTest(subtotal=totals[0]):
                self.success(self.one(product_id, quantity),
                             [self.item(product_id, name, price, quantity, line_total)], totals)

    def test_07_shipping_threshold(self):
        cases = (
            (104, "运费前一分", 9899, (9899, 0, 1000, 10899)),
            (105, "免运整点", 9900, (9900, 0, 0, 9900)),
            (106, "免运后一分", 9901, (9901, 0, 0, 9901)),
        )
        for product_id, name, price, totals in cases:
            with self.subTest(discounted_subtotal=totals[0]):
                self.success(self.one(product_id), [self.item(product_id, name, price, 1, price)], totals)

    def test_08_subtotal_range_and_non_field_422(self):
        self.success(self.one(107), [self.item(107, "最低小计", 1, 1, 1)], (1, 0, 1000, 1001))
        self.success(self.one(108), [self.item(108, "最大小计", 1000000, 1, 1000000)],
                     (1000000, 2000, 0, 998000))
        self.error(self.one(109), 422)
        self.error(self.quote({"items": [{"product_id": 108, "quantity": 1},
                                         {"product_id": 107, "quantity": 1}]}), 422)
        self.error(self.one(108, 2), 422)

    def test_09_multiple_products_are_sorted_and_totals_are_integer_cents(self):
        payload = {"items": [{"product_id": 115, "quantity": 3},
                             {"product_id": 114, "quantity": 2}]}
        expected = [self.item(114, "组合甲", 1500, 2, 3000),
                    self.item(115, "组合乙", 4200, 3, 12600)]
        first = self.success(self.quote(payload), expected, (15600, 0, 0, 15600))
        second = self.success(self.quote(payload), expected, (15600, 0, 0, 15600))
        self.assertEqual(first, second)
        # Neither line reaches 20000; the combined subtotal does.
        self.success(self.quote({"items": [{"product_id": 115, "quantity": 4},
                                           {"product_id": 114, "quantity": 3}]}),
                     [self.item(114, "组合甲", 1500, 3, 4500),
                      self.item(115, "组合乙", 4200, 4, 16800)], (21300, 2000, 0, 19300))

    def test_10_next_quote_uses_current_database_price(self):
        self.success(self.one(116, 2), [self.item(116, "实时价格", 1100, 2, 2200)],
                     (2200, 0, 1000, 3200))
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("UPDATE products SET price_cents=6000 WHERE id=116")
        self.success(self.one(116, 2), [self.item(116, "实时价格", 6000, 2, 12000)],
                     (12000, 0, 0, 12000))

    def test_11_missing_inactive_and_stock_boundaries_are_read_only(self):
        self.error(self.one(2147483646), 404)
        self.error(self.one(113), 409)
        self.error(self.one(112), 409)
        for _ in range(2):
            self.success(self.one(111, 3), [self.item(111, "库存三件", 2500, 3, 7500)],
                         (7500, 0, 1000, 8500))
        self.error(self.one(111, 4), 409)
        for invalid_id, status in ((2147483646, 404), (113, 409), (112, 409)):
            with self.subTest(product_id=invalid_id):
                self.error(self.quote({"items": [{"product_id": 110, "quantity": 1},
                                                 {"product_id": invalid_id, "quantity": 1}]}), status)

    def test_12_request_ids_openapi_and_safe_logs(self):
        self.success(self.one(110, headers={"X-Request-ID": CLIENT_ID}),
                     [self.item(110, "数量边界", 100, 1, 100)], (100, 0, 1000, 1100))
        code, _, document = self.request("/openapi.json")
        self.assertEqual(code, 200)
        operation = document["paths"][QUOTE]["post"]
        schemes = document["components"]["securitySchemes"]
        bearer = {name for name, scheme in schemes.items()
                  if scheme.get("type") == "http" and scheme.get("scheme", "").lower() == "bearer"}
        requirements = operation.get("security", [])
        self.assertTrue(requirements and all(set(item) & bearer for item in requirements))
        for status in ("200", "401", "403", "404", "409", "422"):
            self.assertIn(status, operation["responses"])

        def resolve(schema):
            while "$ref" in schema:
                reference = schema["$ref"]
                self.assertTrue(reference.startswith("#/components/schemas/"))
                schema = document["components"]["schemas"][reference.rsplit("/", 1)[-1]]
            return schema

        request_schema = resolve(operation["requestBody"]["content"]["application/json"]["schema"])
        self.assertEqual(set(request_schema["properties"]), {"items"})
        self.assertFalse(request_schema["additionalProperties"])
        items_schema = request_schema["properties"]["items"]
        self.assertEqual((items_schema["minItems"], items_schema["maxItems"]), (1, 20))
        item_schema = resolve(items_schema["items"])
        self.assertFalse(item_schema["additionalProperties"])
        self.assertEqual(set(item_schema["properties"]), {"product_id", "quantity"})
        for field, maximum in (("product_id", 2147483647), ("quantity", 99)):
            schema = item_schema["properties"][field]
            self.assertEqual(schema["type"], "integer")
            self.assertEqual((schema["minimum"], schema["maximum"]), (1, maximum))
        response_schema = resolve(operation["responses"]["200"]["content"]["application/json"]["schema"])
        self.assertEqual(set(response_schema["properties"]),
                         {"currency", "items", "subtotal_cents", "discount_cents", "shipping_cents", "total_cents"})
        logs = self.log_path.read_text(encoding="utf-8")
        self.assertTrue(all(secret not in logs for secret in SENSITIVE),
                        "Server logs exposed a request secret")
        for field in ('"password"', '"authorization"', '"access_token"', '"body"'):
            self.assertNotIn(field, logs.lower())
        records = [json.loads(line) for line in logs.splitlines() if line.startswith("{")]
        logged = {record["request_id"]: record.get("status") for record in records
                  if "request_id" in record and "status" in record}
        for request_id, status in self.observed_requests.items():
            self.assertEqual(logged.get(request_id), status, "Request ID/status missing from structured logs")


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
        "scope": "Stage 3.1 quote only: real HTTP, disposable SQLite, handwritten expected cents, independent SQL snapshots; no formal data, MySQL or concurrency claims.",
        "planned_test_groups": 12, "tests_run": 0, "passed": [], "failures": [],
    }
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(QuoteChecks))
        report.update(status="passed" if result.wasSuccessful() else "failed", tests_run=result.testsRun,
                      passed=result.passed,
                      failures=[{"test": test.id(), "traceback": redact(error)}
                                for test, error in result.failures + result.errors],
                      http_requests_observed=len(getattr(QuoteChecks, "observed_requests", {})),
                      quote_read_only_snapshot_checks=getattr(QuoteChecks, "read_only_checks", 0))
    except BaseException as error:
        report.update(status="interrupted", error=redact(f"{type(error).__name__}: {error}"))
        raise
    finally:
        process = getattr(QuoteChecks, "process", None)
        stop(process)
        QuoteChecks.doClassCleanups()
        temporary = getattr(QuoteChecks, "temporary", None)
        report["server_process_stopped"] = process is not None and process.poll() is not None
        report["temporary_directory_removed"] = temporary is not None and not Path(temporary.name).exists()
        report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Stage 3a: {report['status']}; {len(report['passed'])}/{report['tests_run']} checks passed.")
        print(f"Report: {destination}")
    raise SystemExit(0 if report["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
