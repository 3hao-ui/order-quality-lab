"""Sixteen real-HTTP order checks on disposable SQLite, with independent SQL.

Expected cents are handwritten. Preparation logins and readiness probes are not
counted as observed requests. Concurrency results describe this finite SQLite
experiment only; they make no claim about MySQL or arbitrary production load.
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

REPORTS = ROOT / "reports" / "stage-3c"
ORDERS = "/api/v1/orders"
ADMIN = "/api/v1/admin/orders"
MARKER = "stage3c-private-body-marker"
CLIENT_ID = "stage3c-private-client-request-id"
INTERNAL_MARKER = "stage3c_internal_trigger_failure"
SENSITIVE.update({MARKER, CLIENT_ID, "stage3c-invalid-bearer"})
PRODUCTS = (
    (101, "组合甲", 1500, 1000, 1),
    (102, "组合乙", 4200, 1000, 1),
    (103, "实时价格", 1100, 1000, 1),
    (104, "库存三件", 2500, 3, 1),
    (105, "缺货商品", 2500, 0, 1),
    (106, "下架商品", 1200, 1000, 0),
    (107, "数量边界", 100, 1000, 1),
    (108, "最大小计", 1000000, 1000, 1),
    (109, "超额小计", 1000001, 1000, 1),
    (110, "最低小计", 1, 1000, 1),
    (111, "最后一件", 9900, 1, 1),
    (2147483647, "最大编号商品", 1, 1000, 1),
) + tuple((number, f"列表边界{number}", 1, 1000, 1) for number in range(201, 222))


class OrderChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        REPORTS.mkdir(parents=True, exist_ok=True)
        cls.temporary = tempfile.TemporaryDirectory(prefix="orderlab-create-http-", dir=REPORTS)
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
        cls.observation_lock = threading.Lock()
        cls.sql_snapshot_checks = 0
        cls.concurrency_observations = []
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
        # Retain only in-memory redaction markers before prior fixtures disappear.
        # The final log assertion must cover hashes from every earlier group too.
        for query in ("SELECT request_hash FROM orders", "SELECT token_hash FROM sessions",
                      "SELECT password_hash FROM users"):
            SENSITIVE.update(row[0] for row in self.read(query))
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("DROP TRIGGER IF EXISTS stage3c_reject_second_update")
            connection.execute("DROP TRIGGER IF EXISTS stage3c_reject_audit")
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
        if path.startswith((ORDERS, ADMIN)):
            self.assertEqual(headers.get("cache-control"), "no-store")
        request_id = headers.get("x-request-id", "")
        self.assertRegex(request_id, r"^[0-9a-f]{32}$")
        with self.observation_lock:
            self.assertNotIn(request_id, self.observed_requests)
            self.observed_requests[request_id] = status
        return status, headers, body

    def request(self, path, method="GET", payload=UNSET, token=None, headers=None, raw=None):
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["Authorization"] = f"Bearer {token}"
        return self.observe(path, call(self.port, path, method, payload, request_headers, raw))

    def wire_request(self, path, method, payload, header_pairs, timeout=12):
        """http.client preserves repeated headers, unlike urllib's header dict."""
        encoded = json.dumps(payload).encode("utf-8")
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)) as connection:
            connection.putrequest(method, path)
            connection.putheader("Content-Type", "application/json")
            connection.putheader("Content-Length", str(len(encoded)))
            for name, value in header_pairs:
                connection.putheader(name, value)
            connection.endheaders(encoded)
            response = connection.getresponse()
            body = json.loads(response.read())
            return self.observe(path, (response.status,
                                      {key.lower(): value for key, value in response.getheaders()}, body))

    @staticmethod
    def payload(*pairs):
        return {"items": [{"product_id": number, "quantity": quantity} for number, quantity in pairs]}

    def create(self, payload, key, *, user="student_a", token=UNSET, headers=None, raw=None):
        request_headers = dict(headers or {})
        if key is not None:
            request_headers["Idempotency-Key"] = key
            # A one-character boundary fixture cannot meaningfully be searched as
            # a raw substring in logs. Header/body field exclusion also covers it.
            if len(key) >= 8:
                SENSITIVE.add(key)
        if token is UNSET:
            token = self.tokens[user]
        return self.request(ORDERS, "POST", payload, token, request_headers, raw)

    def error(self, response, status, *, validation=False):
        code, headers, body = response
        self.assertEqual(code, status)
        expected = {"code", "message", "request_id"}
        if validation:
            expected.add("fields")
        self.assertEqual(set(body), expected)
        error_code = "VALIDATION_ERROR" if validation else (
            "INTERNAL_ERROR" if status == 500 else f"HTTP_{status}")
        self.assertEqual(body["code"], error_code)
        self.assertEqual(body["request_id"], headers["x-request-id"])
        self.assertTrue(isinstance(body["message"], str) and body["message"])
        if validation:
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
        return body

    @staticmethod
    def item(number, name, price, quantity, line_total):
        return {"product_id": number, "name": name, "unit_price_cents": price,
                "quantity": quantity, "line_total_cents": line_total}

    def order(self, response, status, expected_items, totals, *, user="student_a"):
        code, _, body = response
        self.assertEqual(code, status)
        self.assertEqual(set(body), {"id", "user_id", "status", "created_at", "currency", "items",
                                     "subtotal_cents", "discount_cents", "shipping_cents", "total_cents"})
        for field in ("id", "user_id", "created_at", "subtotal_cents", "discount_cents",
                      "shipping_cents", "total_cents"):
            self.assertIs(type(body[field]), int)
        self.assertGreater(body["id"], 0)
        self.assertGreater(body["created_at"], 0)
        self.assertEqual(body["user_id"], self.users[user])
        self.assertEqual(body["status"], "pending")
        self.assertEqual(body["currency"], "CNY")
        self.assertEqual(body["items"], expected_items)
        self.assertEqual(tuple(body[field] for field in (
            "subtotal_cents", "discount_cents", "shipping_cents", "total_cents")), totals)
        self.assertEqual(body["total_cents"], body["subtotal_cents"] - body["discount_cents"] + body["shipping_cents"])
        self.assertEqual([item["product_id"] for item in body["items"]],
                         sorted(item["product_id"] for item in body["items"]))
        for item in body["items"]:
            for field in ("product_id", "unit_price_cents", "quantity", "line_total_cents"):
                self.assertIs(type(item[field]), int)
        return body

    def assert_sql_order(self, body, creation_response, key, *, stocks):
        rows = self.read("SELECT user_id,status,subtotal_cents,discount_cents,shipping_cents,total_cents,"
                         "created_at,request_key,request_hash FROM orders WHERE id=?", (body["id"],))
        self.assertEqual(len(rows), 1)
        expected = tuple(body[field] for field in ("user_id", "status", "subtotal_cents", "discount_cents",
                                                  "shipping_cents", "total_cents", "created_at"))
        self.assertEqual(rows[0][:7], expected)
        self.assertTrue(rows[0][7] == key, "Stored request key does not match the request")
        self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", rows[0][8]) is not None)
        SENSITIVE.add(rows[0][8])
        expected_items = [(item["product_id"], item["name"], item["unit_price_cents"], item["quantity"])
                          for item in body["items"]]
        self.assertEqual(self.read("SELECT product_id,name_snapshot,unit_price_cents,quantity FROM order_items "
                                   "WHERE order_id=? ORDER BY product_id", (body["id"],)), expected_items)
        audit = self.read("SELECT event_type,actor_id,order_id,request_id,created_at FROM audit_events "
                         "WHERE order_id=?", (body["id"],))
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit[0][:4], ("order_created", body["user_id"], body["id"],
                                       creation_response[1]["x-request-id"]))
        self.assertIs(type(audit[0][4]), int)
        self.assertGreater(audit[0][4], 0)
        for number, stock in stocks.items():
            self.assertEqual(self.read("SELECT stock FROM products WHERE id=?", (number,)), [(stock,)])

    def test_01_atomic_order_handwritten_money_stock_snapshot_and_audit(self):
        before = int(time.time())
        key = "stage3c-normal-order"
        response = self.create(self.payload((102, 4), (101, 3)), key,
                               headers={"X-Request-ID": CLIENT_ID})
        body = self.order(response, 201, [self.item(101, "组合甲", 1500, 3, 4500),
                                         self.item(102, "组合乙", 4200, 4, 16800)], (21300, 2000, 0, 19300))
        self.assertTrue(before <= body["created_at"] <= int(time.time()))
        self.assertNotEqual(response[1]["x-request-id"], CLIENT_ID)
        self.assert_sql_order(body, response, key, stocks={101: 997, 102: 996})
        self.assertEqual(self.read("SELECT version_num FROM alembic_version"), [("0007_mysql_collation",)])
        self.assertEqual(self.read("SELECT COUNT(*) FROM orders"), [(1,)])

    def test_02_strict_body_boundaries_and_server_amount_limits(self):
        good = {"product_id": 107, "quantity": 1}
        invalid = [None, [], {}, {"items": []}, {"items": None}, {"items": good},
                   {"items": [None]}, {"items": [{}]}, {"items": [{"quantity": 1}]},
                   {"items": [{"product_id": 107}]}, {"items": [good], "total_cents": 1},
                   {"items": [{**good, "name": MARKER}]},
                   {"items": [{**good, "unit_price_cents": 1}]},
                   {"items": [good, good]}, self.payload(*[(number, 1) for number in range(201, 222)])]
        for field, values in (("product_id", (0, -1, 2147483648, "107", 107.0, True, None, [])),
                              ("quantity", (0, -1, 100, "1", 1.0, True, None, {}))):
            invalid.extend({"items": [{**good, field: value}]} for value in values)
        for index, payload in enumerate(invalid):
            with self.subTest(case=index):
                before = self.snapshot()
                self.error(self.create(payload, f"stage3c-invalid-body-{index}"), 422, validation=True)
                self.unchanged(before)
        before = self.snapshot()
        self.error(self.create(UNSET, "stage3c-malformed-json", raw=b'{"items":"stage3c-private-body-marker",'),
                   422, validation=True)
        self.error(self.create(UNSET, "stage3c-missing-body"), 422, validation=True)
        self.unchanged(before)
        for index, payload in enumerate((self.payload((109, 1)), self.payload((108, 2)),
                                         self.payload((108, 1), (110, 1)))):
            before = self.snapshot()
            self.error(self.create(payload, f"stage3c-amount-overflow-{index}"), 422)
            self.unchanged(before)
        for index, (payload, items, totals) in enumerate((
            (self.payload((110, 1)), [self.item(110, "最低小计", 1, 1, 1)], (1, 0, 1000, 1001)),
            (self.payload((108, 1)), [self.item(108, "最大小计", 1000000, 1, 1000000)], (1000000, 2000, 0, 998000)),
            (self.payload((107, 99)), [self.item(107, "数量边界", 100, 99, 9900)], (9900, 0, 0, 9900)),
            (self.payload((2147483647, 1)), [self.item(2147483647, "最大编号商品", 1, 1, 1)], (1, 0, 1000, 1001)),
            (self.payload(*[(number, 1) for number in range(201, 221)]),
             [self.item(number, f"列表边界{number}", 1, 1, 1) for number in range(201, 221)], (20, 0, 1000, 1020)),
        )):
            self.order(self.create(payload, f"stage3c-legal-boundary-{index}"), 201, items, totals)

    def test_03_exactly_one_strict_ascii_idempotency_header(self):
        payload = self.payload((107, 1))
        for key in (None, "", "stage3c.invalid", "stage3c invalid", "stage3c,key", "k" * 65, "é"):
            with self.subTest(case="missing" if key is None else f"length-{len(key)}"):
                before = self.snapshot()
                self.error(self.create(payload, key), 422, validation=True)
                self.unchanged(before)
        duplicate_key = "stage3c-duplicate-header"
        SENSITIVE.add(duplicate_key)
        for second in (duplicate_key, "stage3c-other-header"):
            SENSITIVE.add(second)
            before = self.snapshot()
            self.error(self.wire_request(ORDERS, "POST", payload, [
                ("Authorization", f"Bearer {self.tokens['student_a']}"),
                ("Idempotency-Key", duplicate_key), ("idempotency-key", second)]), 422, validation=True)
            self.unchanged(before)
        for key in ("K", "stage3c_" + "a" * 56):
            self.order(self.create(payload, key), 201,
                       [self.item(107, "数量边界", 100, 1, 100)], (100, 0, 1000, 1100))

    def test_04_authentication_and_role_boundaries(self):
        before = self.snapshot()
        for token in (None, "stage3c-invalid-bearer"):
            self.error(self.create(self.payload((107, 1)), "stage3c-unauthorized", token=token), 401)
            for path in (ORDERS, ORDERS + "/1", ADMIN):
                self.error(self.request(path, token=token), 401)
        self.error(self.create(self.payload((107, 1)), "stage3c-admin-create", user="admin"), 403)
        for path in (ORDERS, ORDERS + "/1"):
            self.error(self.request(path, token=self.tokens["admin"]), 403)
        self.error(self.request(ADMIN, token=self.tokens["student_a"]), 403)
        self.unchanged(before)

    def test_05_replay_normalization_conflict_and_user_scoped_key(self):
        key = "stage3c-shared-key"
        payload = self.payload((102, 3), (101, 2))
        first = self.create(payload, key)
        body = self.order(first, 201, [self.item(101, "组合甲", 1500, 2, 3000),
                                       self.item(102, "组合乙", 4200, 3, 12600)], (15600, 0, 0, 15600))
        before = self.snapshot()
        for repeat in (payload, self.payload((101, 2), (102, 3))):
            replay = self.create(repeat, key)
            self.assertEqual(replay[0], 200)
            self.assertEqual(replay[2], body)
            self.unchanged(before)
        for changed in (self.payload((101, 3), (102, 3)), self.payload((101, 2))):
            self.error(self.create(changed, key), 409)
            self.unchanged(before)
        other = self.create(self.payload((107, 1)), key, user="student_b")
        other_body = self.order(other, 201, [self.item(107, "数量边界", 100, 1, 100)],
                                (100, 0, 1000, 1100), user="student_b")
        self.assertNotEqual(other_body["id"], body["id"])
        self.assert_sql_order(body, first, key, stocks={101: 998, 102: 997})
        self.assert_sql_order(other_body, other, key, stocks={107: 999})

    def test_06_create_reprices_and_replay_preserves_successful_history(self):
        payload, key = self.payload((103, 2)), "stage3c-repricing-history"
        quote = self.request(ORDERS + "/quote", "POST", payload, self.tokens["student_a"])
        self.assertEqual(quote[0], 200)
        self.assertEqual(quote[2]["total_cents"], 3200)
        self.mutate("UPDATE products SET price_cents=6000,name='下单时名称' WHERE id=103")
        first = self.create(payload, key)
        body = self.order(first, 201, [self.item(103, "下单时名称", 6000, 2, 12000)], (12000, 0, 0, 12000))
        self.assert_sql_order(body, first, key, stocks={103: 998})
        self.mutate("UPDATE products SET price_cents=9999,name='后改名称',active=0,stock=0 WHERE id=103")
        before = self.snapshot()
        replay = self.create(payload, key)
        self.assertEqual(replay[0], 200)
        self.assertEqual(replay[2], body)
        detail = self.request(f"{ORDERS}/{body['id']}", token=self.tokens["student_a"])
        self.assertEqual(detail[0], 200)
        self.assertEqual(detail[2], body)
        self.unchanged(before)
        self.error(self.create(payload, "stage3c-new-key-after-change"), 409)
        self.unchanged(before)

    def test_07_business_failures_have_no_writes_and_same_key_can_recover(self):
        for number, status in ((2147483646, 404), (106, 409), (105, 409), (104, 409)):
            quantity = 4 if number == 104 else 1
            before = self.snapshot()
            self.error(self.create(self.payload((101, 1), (number, quantity)),
                                   f"stage3c-business-failure-{number}"), status)
            self.unchanged(before)
        key, payload = "stage3c-recover-stock", self.payload((101, 2), (105, 2))
        before = self.snapshot()
        self.error(self.create(payload, key), 409)
        self.unchanged(before)
        self.mutate("UPDATE products SET stock=2 WHERE id=105")
        response = self.create(payload, key)
        body = self.order(response, 201, [self.item(101, "组合甲", 1500, 2, 3000),
                                         self.item(105, "缺货商品", 2500, 2, 5000)], (8000, 0, 1000, 9000))
        self.assert_sql_order(body, response, key, stocks={101: 998, 105: 0})

    def test_08_second_product_update_failure_rolls_back_every_write(self):
        self.mutate("CREATE TRIGGER stage3c_reject_second_update BEFORE UPDATE OF stock ON products "
                    "WHEN OLD.id=102 AND (SELECT stock FROM products WHERE id=101)=998 "
                    f"BEGIN SELECT RAISE(ABORT, '{INTERNAL_MARKER}'); END")
        key, payload = "stage3c-update-failure-retry", self.payload((102, 1), (101, 2))
        before = self.snapshot()
        self.error(self.create(payload, key), 500)
        self.unchanged(before)
        self.mutate("DROP TRIGGER stage3c_reject_second_update")
        response = self.create(payload, key)
        body = self.order(response, 201, [self.item(101, "组合甲", 1500, 2, 3000),
                                         self.item(102, "组合乙", 4200, 1, 4200)], (7200, 0, 1000, 8200))
        self.assert_sql_order(body, response, key, stocks={101: 998, 102: 999})

    def test_09_audit_insert_failure_rolls_back_stock_order_items_and_key(self):
        self.mutate("CREATE TRIGGER stage3c_reject_audit BEFORE INSERT ON audit_events "
                    "WHEN (SELECT COUNT(*) FROM orders)=1 AND (SELECT COUNT(*) FROM order_items)=2 "
                    "AND (SELECT stock FROM products WHERE id=101)=999 "
                    f"BEGIN SELECT RAISE(ABORT, '{INTERNAL_MARKER}'); END")
        key, payload = "stage3c-audit-failure-retry", self.payload((101, 1), (102, 1))
        before = self.snapshot()
        self.error(self.create(payload, key), 500)
        self.unchanged(before)
        self.mutate("DROP TRIGGER stage3c_reject_audit")
        response = self.create(payload, key)
        body = self.order(response, 201, [self.item(101, "组合甲", 1500, 1, 1500),
                                         self.item(102, "组合乙", 4200, 1, 4200)], (5700, 0, 1000, 6700))
        self.assert_sql_order(body, response, key, stocks={101: 999, 102: 999})

    def test_10_detail_ownership_not_found_and_strict_identifier(self):
        body = self.create(self.payload((107, 1)), "stage3c-detail-ownership")[2]
        before = self.snapshot()
        mine = self.request(f"{ORDERS}/{body['id']}", token=self.tokens["student_a"])
        self.assertEqual((mine[0], mine[2]), (200, body))
        other = self.error(self.request(f"{ORDERS}/{body['id']}", token=self.tokens["student_b"]), 404)
        missing = self.error(self.request(ORDERS + "/2147483647", token=self.tokens["student_b"]), 404)
        self.assertEqual((other["code"], other["message"]), (missing["code"], missing["message"]))
        for identifier in ("0", "-1", "+1", "01", "1.0", "1e0", "abc", "2147483648", "9" * 100,
                           "%201", "%EF%BC%91"):
            self.error(self.request(f"{ORDERS}/{identifier}", token=self.tokens["student_a"]),
                       422, validation=True)
        self.unchanged(before)

    def assert_list(self, path, user, expected, total, page, page_size):
        response = self.request(path, token=self.tokens[user])
        self.assertEqual(response[0], 200)
        self.assertEqual(response[2], {"items": expected, "total": total, "page": page, "page_size": page_size})

    def test_11_own_and_admin_lists_sorted_pagination_and_strict_query(self):
        self.assert_list(ORDERS, "student_a", [], 0, 1, 20)
        bodies = []
        for index, user in enumerate(("student_a", "student_b", "student_a", "student_a")):
            response = self.create(self.payload((107, 1)), f"stage3c-list-{index}", user=user)
            bodies.append(self.order(response, 201, [self.item(107, "数量边界", 100, 1, 100)],
                                     (100, 0, 1000, 1100), user=user))
        before = self.snapshot()
        own = [bodies[3], bodies[2], bodies[0]]
        self.assert_list(ORDERS, "student_a", own, 3, 1, 20)
        self.assert_list(ORDERS, "student_b", [bodies[1]], 1, 1, 20)
        self.assert_list(ORDERS + "?page=1&page_size=2", "student_a", own[:2], 3, 1, 2)
        self.assert_list(ORDERS + "?page=2&page_size=2", "student_a", own[2:], 3, 2, 2)
        self.assert_list(ORDERS + "?page=1000000&page_size=100", "student_a", [], 3, 1000000, 100)
        self.assert_list(ADMIN, "admin", list(reversed(bodies)), 4, 1, 20)
        self.assert_list(ADMIN + "?page=2&page_size=1", "admin", [bodies[2]], 4, 2, 1)
        invalid = ("page=0", "page=-1", "page=+1", "page=%2B1", "page=01", "page=1.0", "page=1e0",
                   "page=", "page=1000001", "page=" + "9" * 100, "page_size=0", "page_size=101",
                   "page_size=01", "page_size=1.0", "page=1&page=1", "page_size=2&page_size=2",
                   "unknown=1", "user_id=2", "page=%EF%BC%91")
        for path, user in ((ORDERS, "student_a"), (ADMIN, "admin")):
            for query in invalid:
                self.error(self.request(path + "?" + query, token=self.tokens[user]), 422, validation=True)
        self.unchanged(before)

    def test_12_idempotency_and_snapshot_survive_real_server_restart(self):
        key, payload = "stage3c-restart-persisted", self.payload((104, 3))
        first = self.create(payload, key)
        body = self.order(first, 201, [self.item(104, "库存三件", 2500, 3, 7500)], (7500, 0, 1000, 8500))
        before = self.snapshot()
        cls = type(self)
        stop(cls.process)
        cls.process = None
        cls.process = launch(cls.port, cls.path, cls.log_file)
        replay = self.create(payload, key)
        self.assertEqual((replay[0], replay[2]), (200, body))
        detail = self.request(f"{ORDERS}/{body['id']}", token=self.tokens["student_a"])
        self.assertEqual((detail[0], detail[2]), (200, body))
        self.unchanged(before)
        self.assert_sql_order(body, first, key, stocks={104: 0})

    def parallel_creates(self, payload, keys, users):
        barrier = threading.Barrier(2)

        def submit(index):
            barrier.wait(timeout=5)
            return self.create(payload, keys[index], user=users[index])

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit, index) for index in range(2)]
            initial = [future.result(timeout=20) for future in futures]
        final = list(initial)
        retries = [0, 0]
        for index in range(2):
            while final[index][0] == 503 and retries[index] < 3:
                self.error(final[index], 503)
                time.sleep(0.1)
                final[index] = self.create(payload, keys[index], user=users[index])
                retries[index] += 1
        type(self).concurrency_observations.append({
            "test": self._testMethodName, "simultaneous_requests": 2,
            "initial_statuses": [response[0] for response in initial],
            "explicit_retry_counts": retries, "final_statuses": [response[0] for response in final],
        })
        return final

    def test_13_two_simultaneous_same_key_requests_create_once(self):
        key = "stage3c-concurrent-same-key"
        responses = self.parallel_creates(self.payload((104, 2)), [key, key], ["student_a", "student_a"])
        self.assertEqual(sorted(response[0] for response in responses), [200, 201])
        self.assertEqual(responses[0][2], responses[1][2])
        first = next(response for response in responses if response[0] == 201)
        body = self.order(first, 201, [self.item(104, "库存三件", 2500, 2, 5000)], (5000, 0, 1000, 6000))
        self.assert_sql_order(body, first, key, stocks={104: 1})
        self.assertEqual(self.read("SELECT COUNT(*) FROM orders"), [(1,)])
        self.assertEqual(self.read("SELECT COUNT(*) FROM order_items"), [(1,)])
        self.assertEqual(self.read("SELECT COUNT(*) FROM audit_events"), [(1,)])

    def test_14_two_customers_competing_for_last_stock_have_one_winner(self):
        keys = ["stage3c-last-stock-a", "stage3c-last-stock-b"]
        users = ["student_a", "student_b"]
        responses = self.parallel_creates(self.payload((111, 1)), keys, users)
        self.assertEqual(sorted(response[0] for response in responses), [201, 409])
        winner = next(index for index, response in enumerate(responses) if response[0] == 201)
        self.error(responses[1 - winner], 409)
        body = self.order(responses[winner], 201, [self.item(111, "最后一件", 9900, 1, 9900)],
                          (9900, 0, 0, 9900), user=users[winner])
        self.assert_sql_order(body, responses[winner], keys[winner], stocks={111: 0})
        self.assertEqual(self.read("SELECT COUNT(*) FROM orders"), [(1,)])
        self.assertEqual(self.read("SELECT COUNT(*) FROM order_items"), [(1,)])
        self.assertEqual(self.read("SELECT COUNT(*) FROM audit_events"), [(1,)])

    def test_15_sqlite_busy_is_retryable_and_does_not_reserve_the_key(self):
        payload = self.payload((107, 1))
        # IMMEDIATE blocks creation writes; EXCLUSIVE also blocks the auth read
        # before the order service. Both must be retryable without leaked state.
        for mode, remaining in (("IMMEDIATE", 999), ("EXCLUSIVE", 998)):
            with self.subTest(lock=mode):
                key = f"stage3c-lock-recovery-{mode.lower()}"
                SENSITIVE.add(key)
                before = self.snapshot()
                with closing(sqlite3.connect(self.path)) as lock:
                    lock.execute(f"BEGIN {mode}")
                    try:
                        response = self.wire_request(ORDERS, "POST", payload, [
                            ("Authorization", f"Bearer {self.tokens['student_a']}"), ("Idempotency-Key", key)])
                        self.error(response, 503)
                    finally:
                        lock.rollback()
                self.unchanged(before)
                response = self.create(payload, key)
                body = self.order(response, 201, [self.item(107, "数量边界", 100, 1, 100)],
                                  (100, 0, 1000, 1100))
                self.assert_sql_order(body, response, key, stocks={107: remaining})

    def test_16_openapi_and_correlated_logs_do_not_expose_secrets(self):
        response = self.create(self.payload((107, 1)), "stage3c-openapi-secret-key")
        self.assertEqual(response[0], 201)
        SENSITIVE.update(row[0] for row in self.read("SELECT request_hash FROM orders"))
        document_response = self.request("/openapi.json")
        self.assertEqual(document_response[0], 200)
        document = document_response[2]
        schemes = document["components"]["securitySchemes"]
        bearer = {name for name, scheme in schemes.items()
                  if scheme.get("type") == "http" and scheme.get("scheme", "").lower() == "bearer"}
        for path, method, statuses in (
            (ORDERS, "post", ("200", "201", "401", "403", "404", "409", "422", "503")),
            (ORDERS, "get", ("200", "401", "403", "422")),
            (ORDERS + "/{order_id}", "get", ("200", "401", "403", "404", "422")),
            (ADMIN, "get", ("200", "401", "403", "422")),
        ):
            operation = document["paths"][path][method]
            security = operation.get("security", [])
            self.assertTrue(security and all(set(requirement) & bearer for requirement in security))
            for status in statuses:
                self.assertIn(status, operation["responses"])
        operation = document["paths"][ORDERS]["post"]
        headers = [parameter for parameter in operation.get("parameters", [])
                   if parameter["in"] == "header" and parameter["name"].lower() == "idempotency-key"]
        self.assertEqual(len(headers), 1)
        self.assertTrue(headers[0]["required"])

        def resolve(schema):
            while "$ref" in schema:
                schema = document["components"]["schemas"][schema["$ref"].rsplit("/", 1)[-1]]
            return schema

        schema = resolve(operation["responses"]["201"]["content"]["application/json"]["schema"])
        self.assertEqual(set(schema["properties"]), set(response[2]))
        serialized = json.dumps(document)
        self.assertTrue(all(secret not in serialized for secret in SENSITIVE), "OpenAPI exposed a secret")
        for private_field in ("request_key", "request_hash", "token_hash", "password_hash"):
            self.assertNotIn(private_field, serialized)
        logs = self.log_path.read_text(encoding="utf-8")
        self.assertTrue(all(secret not in logs for secret in SENSITIVE), "Server logs exposed a secret")
        for field in ('"password"', '"authorization"', '"access_token"', '"body"', '"idempotency-key"'):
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
        "scope": "Stage 3.3: real HTTP against disposable SQLite; handwritten expected cents; independent sqlite3 state and audit checks; two finite simultaneous-request experiments. No formal database changes, MySQL or production-load claims.",
        "planned_test_groups": 16, "tests_run": 0, "passed": [], "failures": [],
        "request_count_excludes": "Preparation logins and server readiness probes.",
    }
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(OrderChecks))
        report.update(status="passed" if result.wasSuccessful() else "failed", tests_run=result.testsRun,
                      passed=result.passed,
                      failures=[{"test": test.id(), "traceback": redact(error)}
                                for test, error in result.failures + result.errors],
                      http_requests_observed=len(getattr(OrderChecks, "observed_requests", {})),
                      full_database_unchanged_checks=getattr(OrderChecks, "sql_snapshot_checks", 0),
                      sqlite_concurrency_observations=getattr(OrderChecks, "concurrency_observations", []))
    except BaseException as error:
        report.update(status="interrupted", error=redact(f"{type(error).__name__}: {error}"))
        raise
    finally:
        process = getattr(OrderChecks, "process", None)
        stop(process)
        OrderChecks.doClassCleanups()
        temporary = getattr(OrderChecks, "temporary", None)
        report["server_process_stopped"] = process is not None and process.poll() is not None
        report["temporary_directory_removed"] = temporary is not None and not Path(temporary.name).exists()
        report["cleanup_attempts"] = getattr(OrderChecks, "cleanup_attempts", 0)
        report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Stage 3c: {report['status']}; {len(report['passed'])}/{report['tests_run']} groups passed.")
        print(f"Report: {destination}")
    raise SystemExit(0 if report["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
