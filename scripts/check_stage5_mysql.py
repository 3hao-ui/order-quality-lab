"""Stage 5 verification against a real MySQL 8 instance (disposable *_test DB only)."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import platform
import socket
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import DataError, IntegrityError, OperationalError

from app.core.config import load_settings, safe_database_label
from app.db.migrate import migration_config, upgrade
from app.db.seed import seed_demo
from app.db.session import make_engine, make_session_factory
from app.models import Product

DEFAULT_TEST_URL = "mysql+pymysql://orderlab:OrderLab-Local-2027!@127.0.0.1:3306/orderlab_test"
DEFAULT_DEMO_URL = "mysql+pymysql://orderlab:OrderLab-Local-2027!@127.0.0.1:3306/orderlab_demo"
REPORTS = ROOT / "reports" / "stage-5"
SQLITE_DEMO = ROOT / "data" / "orderlab.sqlite3"
EXPECTED_REVISION = "0007_mysql_collation"
EXPECTED_TABLES = {
    "users",
    "products",
    "sessions",
    "orders",
    "order_items",
    "audit_events",
    "payments",
    "refunds",
    "alembic_version",
}
TABLES_IN_DELETE_ORDER = (
    "refunds",
    "payments",
    "audit_events",
    "order_items",
    "orders",
    "sessions",
    "products",
    "users",
)


def assert_disposable_mysql_database(url_or_str: str | URL) -> URL:
    """Refuse destructive operations unless the target is a MySQL *_test database."""
    url = make_url(url_or_str) if isinstance(url_or_str, str) else url_or_str
    if url.get_backend_name() != "mysql":
        raise RuntimeError(f"Refusing cleanup: non-MySQL backend {url.get_backend_name()!r}")
    if not url.database or not url.database.endswith("_test"):
        raise RuntimeError(f"Refusing cleanup on non-test database {url.database!r}; name must end with '_test'")
    return url


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def http_json(port: int, method: str, path: str, *, token: str | None = None,
              headers: dict[str, str] | None = None, body: object = None,
              timeout: float = 15.0) -> tuple[int, dict[str, str], object]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    req_headers: dict[str, str] = {}
    if token is not None:
        req_headers["Authorization"] = f"Bearer {token}"
    if headers:
        req_headers.update(headers)
    payload: bytes | None = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            payload = bytes(body)
        elif isinstance(body, str):
            payload = body.encode("utf-8")
        else:
            payload = json.dumps(body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
    try:
        conn.request(method, path, body=payload, headers=req_headers)
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        try:
            parsed = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = raw.decode("utf-8", errors="replace")
        return resp.status, resp_headers, parsed
    finally:
        conn.close()


class Stage5MySqlChecks(unittest.TestCase):
    test_url_str: str
    demo_url_str: str
    test_url: URL
    port: int
    server_process: subprocess.Popen
    log_handle: object
    engine: object
    factory: object
    sqlite_before_hash: str | None
    demo_before_snapshot: dict | None
    runtime_facts: dict = {}

    @classmethod
    def setUpClass(cls):
        REPORTS.mkdir(parents=True, exist_ok=True)
        cls.test_url_str = os.getenv("ORDERLAB_TEST_MYSQL_URL", DEFAULT_TEST_URL)
        cls.demo_url_str = os.getenv("ORDERLAB_DEMO_MYSQL_URL", DEFAULT_DEMO_URL)
        cls.test_url = assert_disposable_mysql_database(cls.test_url_str)
        cls.sqlite_before_hash = file_sha256(SQLITE_DEMO)
        cls.demo_before_snapshot = cls._snapshot_demo_if_initialized()

        cls.engine = make_engine(cls.test_url)
        cls.factory = make_session_factory(cls.engine)
        cls._reset_test_schema()

        cls.port = free_port()
        env = {k: v for k, v in os.environ.items() if not k.startswith("ORDERLAB_")}
        env.update(
            ORDERLAB_PORT=str(cls.port),
            ORDERLAB_LOG_LEVEL="INFO",
            ORDERLAB_DATABASE_URL=cls.test_url_str,
            PYTHONUTF8="1",
        )
        log_path = REPORTS / "server.log"
        cls.log_handle = open(log_path, "w", encoding="utf-8")
        cls.server_process = subprocess.Popen(
            [sys.executable, "-m", "app"],
            cwd=ROOT,
            env=env,
            stdout=cls.log_handle,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if cls.server_process.poll() is not None:
                cls.log_handle.flush()
                raise RuntimeError(f"Server exited early: {log_path.read_text(encoding='utf-8', errors='replace')}")
            try:
                status, _, data = http_json(cls.port, "GET", "/health", timeout=1.5)
                if status == 200 and isinstance(data, dict) and data.get("status") == "ok":
                    break
            except OSError:
                time.sleep(0.2)
        else:
            stop_process(cls.server_process)
            raise RuntimeError("MySQL-backed Uvicorn server did not become healthy in time")

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "server_process"):
            stop_process(cls.server_process)
        if hasattr(cls, "log_handle") and cls.log_handle:
            cls.log_handle.close()
        if hasattr(cls, "engine"):
            cls.engine.dispose()

    @classmethod
    def _snapshot_demo_if_initialized(cls) -> dict | None:
        demo_url = make_url(cls.demo_url_str)
        engine = make_engine(demo_url)
        try:
            tables = set(inspect(engine).get_table_names())
            if not tables:
                return None
            with engine.connect() as conn:
                return {
                    table: int(conn.execute(text(f"SELECT COUNT(*) FROM `{table}`")).scalar_one())
                    for table in sorted(tables)
                }
        finally:
            engine.dispose()

    @classmethod
    def _drop_all_test_tables(cls) -> None:
        assert_disposable_mysql_database(cls.test_url)
        with cls.engine.begin() as conn:
            for name in ("trg_fail_audit", "trg_fail_payment", "trg_fail_refund"):
                conn.execute(text(f"DROP TRIGGER IF EXISTS `{name}`"))
            conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
            for table in (*TABLES_IN_DELETE_ORDER, "alembic_version"):
                conn.execute(text(f"DROP TABLE IF EXISTS `{table}`"))
            conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
        cls.engine.dispose()

    @classmethod
    def _reset_test_schema(cls) -> None:
        cls._drop_all_test_tables()
        upgrade(cls.test_url)
        with cls.factory.begin() as session:
            seed_demo(session)

    def setUp(self):
        # Reset disposable test rows cleanly before each test method.
        assert_disposable_mysql_database(self.test_url)
        with self.engine.begin() as conn:
            for name in ("trg_fail_audit", "trg_fail_payment", "trg_fail_refund"):
                conn.execute(text(f"DROP TRIGGER IF EXISTS `{name}`"))
            for table in TABLES_IN_DELETE_ORDER:
                conn.execute(text(f"DELETE FROM `{table}`"))
            for table in TABLES_IN_DELETE_ORDER:
                conn.execute(text(f"ALTER TABLE `{table}` AUTO_INCREMENT = 1"))
        with self.factory.begin() as session:
            seed_demo(session)

    def login(self, username: str, password: str) -> str:
        status, _, body = http_json(self.port, "POST", "/api/v1/auth/login",
                                    body={"username": username, "password": password})
        self.assertEqual(status, 200, body)
        return body["access_token"]

    def create_order(self, token: str, items: list[dict], key: str) -> tuple[int, dict]:
        status, _, body = http_json(self.port, "POST", "/api/v1/orders", token=token,
                                    headers={"Idempotency-Key": key}, body={"items": items})
        return status, body

    def test_01_mysql_environment_and_cleanup_guard(self):
        with self.assertRaisesRegex(RuntimeError, "Refusing cleanup"):
            assert_disposable_mysql_database(self.demo_url_str)
        with self.assertRaisesRegex(RuntimeError, "Refusing cleanup"):
            assert_disposable_mysql_database("sqlite+pysqlite:///orderlab_test.sqlite3")

        with self.engine.connect() as conn:
            mysql_version = conn.execute(text("SELECT VERSION()")).scalar_one()
            sql_mode = conn.execute(text("SELECT @@SESSION.sql_mode")).scalar_one()
            time_zone = conn.execute(text("SELECT @@SESSION.time_zone")).scalar_one()
            tx_isolation = conn.execute(text("SELECT @@SESSION.transaction_isolation")).scalar_one()
            engines = {
                row[0]: row[1]
                for row in conn.execute(
                    text(
                        "SELECT TABLE_NAME, ENGINE FROM information_schema.TABLES "
                        "WHERE TABLE_SCHEMA = DATABASE()"
                    )
                ).all()
            }
        self.assertTrue(str(mysql_version).startswith("8."), mysql_version)
        for mode in ("STRICT_TRANS_TABLES", "STRICT_ALL_TABLES", "ONLY_FULL_GROUP_BY"):
            self.assertIn(mode, sql_mode)
        self.assertEqual(time_zone, "+00:00")
        for table in EXPECTED_TABLES - {"alembic_version"}:
            self.assertEqual(engines.get(table), "InnoDB", f"{table} engine={engines.get(table)}")
        Stage5MySqlChecks.runtime_facts.update({
            "mysql_version": mysql_version,
            "session_sql_mode": sql_mode,
            "session_time_zone": time_zone,
            "session_transaction_isolation": tx_isolation,
            "table_engines": engines,
        })

    def test_02_migrations_downgrade_upgrade_and_alembic_check(self):
        self._drop_all_test_tables()
        self.assertEqual(set(inspect(self.engine).get_table_names()), set())

        upgrade(self.test_url)
        self.assertEqual(set(inspect(self.engine).get_table_names()), EXPECTED_TABLES)
        with self.engine.connect() as conn:
            rev = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            self.assertEqual(rev, EXPECTED_REVISION)
            checks = conn.execute(
                text(
                    "SELECT CONSTRAINT_NAME, CHECK_CLAUSE "
                    "FROM information_schema.CHECK_CONSTRAINTS "
                    "WHERE CONSTRAINT_SCHEMA = DATABASE()"
                )
            ).all()
            self.assertTrue(checks)
            for name, clause in checks:
                self.assertNotIn("typeof", clause.lower(), f"SQLite-only typeof leaked into MySQL: {name}: {clause}")

        command.downgrade(migration_config(self.test_url), "0006_refunds")
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one(), "0006_refunds")
        upgrade(self.test_url)
        command.check(migration_config(self.test_url))

    def test_03_collation_case_sensitivity_and_char_length(self):
        with self.engine.connect() as conn:
            collations = {
                (row[0], row[1]): row[2]
                for row in conn.execute(
                    text(
                        "SELECT TABLE_NAME, COLUMN_NAME, COLLATION_NAME "
                        "FROM information_schema.COLUMNS "
                        "WHERE TABLE_SCHEMA = DATABASE() "
                        "AND (TABLE_NAME, COLUMN_NAME) IN "
                        "(('users','username'), ('sessions','token_hash'), "
                        "('orders','request_key'), ('orders','request_hash'))"
                    )
                ).all()
            }
        self.assertEqual(
            collations,
            {
                ("users", "username"): "utf8mb4_bin",
                ("sessions", "token_hash"): "utf8mb4_bin",
                ("orders", "request_key"): "utf8mb4_bin",
                ("orders", "request_hash"): "utf8mb4_bin",
            },
        )

        # Case-sensitive username check over HTTP
        bad_status, _, _ = http_json(self.port, "POST", "/api/v1/auth/login",
                                     body={"username": "Student_A", "password": "Study-A-2027!"})
        self.assertEqual(bad_status, 401)
        token = self.login("student_a", "Study-A-2027!")

        # Case-sensitive Idempotency-Key check over HTTP
        st1, o1 = self.create_order(token, [{"product_id": 6, "quantity": 1}], "CaseKey-1")
        st2, o2 = self.create_order(token, [{"product_id": 6, "quantity": 1}], "casekey-1")
        self.assertEqual(st1, 201, o1)
        self.assertEqual(st2, 201, o2)
        self.assertNotEqual(o1["id"], o2["id"])

        # Chinese char_length check (50 chars = 150 UTF-8 bytes <= 120 chars; "" hits CHECK; 121 chars hits strict VARCHAR)
        with self.factory.begin() as session:
            session.add(Product(id=100, name="测" * 50, price_cents=100, stock=1, active=True))
        with self.assertRaises((OperationalError, IntegrityError)) as empty_ctx:
            with self.factory.begin() as session:
                session.add(Product(id=101, name="", price_cents=100, stock=1, active=True))
        self.assertIn("ck_products_name_length", str(empty_ctx.exception))
        with self.assertRaises((DataError, OperationalError, IntegrityError)):
            with self.factory.begin() as session:
                session.add(Product(id=102, name="测" * 121, price_cents=100, stock=1, active=True))

    def test_04_cli_init_seed_inspect_and_no_secret_leak(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("ORDERLAB_")}
        env.update(
            ORDERLAB_DATABASE_URL=self.test_url_str,
            ORDERLAB_DB_PATH="   ",  # Must be ignored when ORDERLAB_DATABASE_URL is set.
            PYTHONUTF8="1",
        )
        run_cli = lambda action: subprocess.run(
            [sys.executable, "-m", "app.db", action],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        init_res = run_cli("init")
        self.assertEqual(init_res.returncode, 0, init_res.stderr)
        init_json = json.loads(init_res.stdout)
        self.assertEqual((init_json["users_created"], init_json["products_created"]), (0, 0))
        self.assertNotIn("OrderLab-Local-2027!", init_res.stdout + init_res.stderr)

        with self.factory.begin() as session:
            p1 = session.get(Product, 1)
            p1.stock = 19
        seed_res = run_cli("seed")
        self.assertEqual(seed_res.returncode, 0, seed_res.stderr)
        self.assertEqual(json.loads(seed_res.stdout)["products_created"], 0)
        with self.factory() as session:
            self.assertEqual(session.get(Product, 1).stock, 19)

        inspect_res = run_cli("inspect")
        self.assertEqual(inspect_res.returncode, 0, inspect_res.stderr)
        inspect_json = json.loads(inspect_res.stdout)
        self.assertEqual(inspect_json["revision"], EXPECTED_REVISION)
        self.assertEqual(len(inspect_json["users"]), 3)
        self.assertEqual(len(inspect_json["products"]), 6)
        combined = inspect_res.stdout + inspect_res.stderr
        for secret in ("OrderLab-Local-2027!", "Study-A-2027!", "$argon2", "password"):
            self.assertNotIn(secret, combined)

        with patch.dict(os.environ, {"ORDERLAB_DATABASE_URL": "  "}, clear=True):
            with self.assertRaisesRegex(ValueError, "ORDERLAB_DATABASE_URL"):
                load_settings()
        with patch.dict(os.environ, {"ORDERLAB_DATABASE_URL": "postgresql://user:pass@localhost/db"}, clear=True):
            with self.assertRaisesRegex(ValueError, "supports only"):
                load_settings()
        self.assertNotIn("OrderLab-Local-2027!", safe_database_label(self.test_url))

    def test_05_full_http_business_chain_and_audit_on_mysql(self):
        token_a = self.login("student_a", "Study-A-2027!")
        token_b = self.login("student_b", "Study-B-2027!")
        token_admin = self.login("admin", "Study-Admin-2027!")

        # Quote boundary: 20000 -> -2000 = 18000 -> >=9900 => total 18000
        q_st, _, q_body = http_json(self.port, "POST", "/api/v1/orders/quote", token=token_a,
                                    body={"items": [{"product_id": 3, "quantity": 1}]})
        self.assertEqual(q_st, 200, q_body)
        self.assertEqual((q_body["subtotal_cents"], q_body["discount_cents"],
                          q_body["shipping_cents"], q_body["total_cents"]), (20000, 2000, 0, 18000))

        # Order 1: create, replay, conflict, cross-user 404, snapshot immutability, cancel
        s1, o1 = self.create_order(token_a, [{"product_id": 2, "quantity": 2}], "chain-cancel-1")
        self.assertEqual(s1, 201, o1)
        self.assertEqual((o1["subtotal_cents"], o1["shipping_cents"], o1["total_cents"]), (9800, 1000, 10800))

        s1_rep, o1_rep = self.create_order(token_a, [{"product_id": 2, "quantity": 2}], "chain-cancel-1")
        self.assertEqual(s1_rep, 200)
        self.assertEqual(o1_rep["id"], o1["id"])

        s1_conf, _ = self.create_order(token_a, [{"product_id": 2, "quantity": 1}], "chain-cancel-1")
        self.assertEqual(s1_conf, 409)

        other_st, _, _ = http_json(self.port, "GET", f"/api/v1/orders/{o1['id']}", token=token_b)
        self.assertEqual(other_st, 404)

        # Modify product 2 after order creation; snapshot & cancel must preserve original price/name
        with self.factory.begin() as session:
            p2 = session.get(Product, 2)
            p2.name = "已改名鼠标"
            p2.price_cents = 7777
            p2.active = False

        c_st, _, c_body = http_json(self.port, "POST", f"/api/v1/orders/{o1['id']}/cancel", token=token_a)
        self.assertEqual(c_st, 200, c_body)
        self.assertEqual(c_body["status"], "cancelled")
        self.assertEqual(c_body["items"][0]["name"], "无线鼠标")
        self.assertEqual(c_body["items"][0]["unit_price_cents"], 4900)
        c_rep_st, _, _ = http_json(self.port, "POST", f"/api/v1/orders/{o1['id']}/cancel", token=token_a)
        self.assertEqual(c_rep_st, 200)
        with self.factory() as session:
            self.assertEqual(session.get(Product, 2).stock, 30)

        # Order 2: create -> pay -> repeat pay -> cancel 409 -> refund -> repeat refund -> pay/cancel 409
        s2, o2 = self.create_order(token_a, [{"product_id": 1, "quantity": 1}], "chain-refund-1")
        self.assertEqual(s2, 201)
        p_st, _, p_body = http_json(self.port, "POST", f"/api/v1/orders/{o2['id']}/pay", token=token_a)
        self.assertEqual(p_st, 200, p_body)
        p_rep, _, p_rep_body = http_json(self.port, "POST", f"/api/v1/orders/{o2['id']}/pay", token=token_a)
        self.assertEqual(p_rep, 200)
        self.assertEqual(p_rep_body["id"], p_body["id"])

        cap_st, _, _ = http_json(self.port, "POST", f"/api/v1/orders/{o2['id']}/cancel", token=token_a)
        self.assertEqual(cap_st, 409)

        r_st, _, r_body = http_json(self.port, "POST", f"/api/v1/orders/{o2['id']}/refund", token=token_a)
        self.assertEqual(r_st, 200, r_body)
        self.assertEqual(r_body["amount_cents"], o2["total_cents"])
        r_rep, _, r_rep_body = http_json(self.port, "POST", f"/api/v1/orders/{o2['id']}/refund", token=token_a)
        self.assertEqual(r_rep, 200)
        self.assertEqual(r_rep_body["id"], r_body["id"])

        for ep in ("pay", "cancel"):
            st, _, _ = http_json(self.port, "POST", f"/api/v1/orders/{o2['id']}/{ep}", token=token_a)
            self.assertEqual(st, 409)

        with self.factory() as session:
            self.assertEqual(session.get(Product, 1).stock, 20)

        # Admin check + logout check
        adm_st, _, adm_body = http_json(self.port, "GET", "/api/v1/admin/orders", token=token_admin)
        self.assertEqual(adm_st, 200)
        self.assertEqual(adm_body["total"], 2)
        cust_adm_st, _, _ = http_json(self.port, "GET", "/api/v1/admin/orders", token=token_a)
        self.assertEqual(cust_adm_st, 403)

        out_st, _, _ = http_json(self.port, "POST", "/api/v1/auth/logout", token=token_a)
        self.assertEqual(out_st, 200)
        me_st, _, _ = http_json(self.port, "GET", "/api/v1/auth/me", token=token_a)
        self.assertEqual(me_st, 401)

        with self.engine.connect() as conn:
            events = conn.execute(
                text("SELECT order_id, event_type FROM audit_events ORDER BY id")
            ).all()
        self.assertEqual(
            events,
            [
                (o1["id"], "order_created"),
                (o1["id"], "order_cancelled"),
                (o2["id"], "order_created"),
                (o2["id"], "order_paid"),
                (o2["id"], "order_refunded"),
            ],
        )

    def test_06_mysql_rollback_and_trigger_fault_injection(self):
        token = self.login("student_a", "Study-A-2027!")
        # Multi-item stock shortage: product 1 ok (qty 2), product 4 out-of-stock (stock 0)
        st, _ = self.create_order(
            token,
            [{"product_id": 1, "quantity": 2}, {"product_id": 4, "quantity": 1}],
            "rollback-shortage",
        )
        self.assertEqual(st, 409)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT stock FROM products WHERE id=1")).scalar_one(), 20)
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM orders")).scalar_one(), 0)

        # Trigger fault injection on audit_events during create_order
        try:
            with self.engine.begin() as conn:
                conn.execute(text(
                    "CREATE TRIGGER trg_fail_audit BEFORE INSERT ON audit_events "
                    "FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'injected audit failure'"
                ))
            st_fail, _ = self.create_order(token, [{"product_id": 1, "quantity": 3}], "rollback-audit")
            self.assertEqual(st_fail, 500)
        finally:
            with self.engine.begin() as conn:
                conn.execute(text("DROP TRIGGER IF EXISTS trg_fail_audit"))

        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT stock FROM products WHERE id=1")).scalar_one(), 20)
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM orders")).scalar_one(), 0)
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM order_items")).scalar_one(), 0)

        # Create real order for payment and refund trigger fault injections
        s_ok, order = self.create_order(token, [{"product_id": 1, "quantity": 2}], "trigger-order")
        self.assertEqual(s_ok, 201)

        try:
            with self.engine.begin() as conn:
                conn.execute(text(
                    "CREATE TRIGGER trg_fail_payment BEFORE INSERT ON payments "
                    "FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'injected payment failure'"
                ))
            st_pay, _, _ = http_json(self.port, "POST", f"/api/v1/orders/{order['id']}/pay", token=token)
            self.assertEqual(st_pay, 500)
        finally:
            with self.engine.begin() as conn:
                conn.execute(text("DROP TRIGGER IF EXISTS trg_fail_payment"))

        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT status FROM orders WHERE id=:id"), {"id": order["id"]}).scalar_one(), "pending")
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM payments")).scalar_one(), 0)

        # Pay normally, then inject refund trigger failure
        st_pay_ok, _, _ = http_json(self.port, "POST", f"/api/v1/orders/{order['id']}/pay", token=token)
        self.assertEqual(st_pay_ok, 200)
        try:
            with self.engine.begin() as conn:
                conn.execute(text(
                    "CREATE TRIGGER trg_fail_refund BEFORE INSERT ON refunds "
                    "FOR EACH ROW SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'injected refund failure'"
                ))
            st_ref, _, _ = http_json(self.port, "POST", f"/api/v1/orders/{order['id']}/refund", token=token)
            self.assertEqual(st_ref, 500)
        finally:
            with self.engine.begin() as conn:
                conn.execute(text("DROP TRIGGER IF EXISTS trg_fail_refund"))

        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT status FROM orders WHERE id=:id"), {"id": order["id"]}).scalar_one(), "paid")
            self.assertEqual(conn.execute(text("SELECT stock FROM products WHERE id=1")).scalar_one(), 18)
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM refunds")).scalar_one(), 0)

    def _run_barrier(self, count: int, worker):
        barrier = threading.Barrier(count)
        results = [None] * count
        errors = []

        def target(idx: int):
            try:
                barrier.wait(timeout=10)
                results[idx] = worker(idx)
            except BaseException as exc:
                errors.append((idx, repr(exc)))

        threads = [threading.Thread(target=target, args=(i,)) for i in range(count)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [], f"Concurrent thread errors: {errors}")
        return results

    def test_07_mysql_innodb_concurrency_races(self):
        token_a = self.login("student_a", "Study-A-2027!")
        token_b = self.login("student_b", "Study-B-2027!")
        concurrency_summary = {}

        # 1) Same user + same Idempotency-Key (6 threads)
        same_key_res = self._run_barrier(
            6, lambda _i: self.create_order(token_a, [{"product_id": 1, "quantity": 2}], "race-same-key")
        )
        statuses = [st for st, _ in same_key_res]
        self.assertEqual(statuses.count(201), 1, same_key_res)
        self.assertTrue(all(st in (200, 201) for st in statuses), same_key_res)
        order_ids = {body["id"] for _, body in same_key_res}
        self.assertEqual(len(order_ids), 1)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT stock FROM products WHERE id=1")).scalar_one(), 18)
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM orders")).scalar_one(), 1)
        concurrency_summary["same_idempotency_key"] = {"statuses": sorted(statuses), "orders": 1, "stock_p1": 18}

        # 2) Last-stock race: set product 6 stock=1, 6 distinct keys across 2 users
        with self.factory.begin() as session:
            session.get(Product, 6).stock = 1
        last_stock_res = self._run_barrier(
            6,
            lambda i: self.create_order(
                token_a if i % 2 == 0 else token_b,
                [{"product_id": 6, "quantity": 1}],
                f"race-last-stock-{i}",
            ),
        )
        ls_statuses = [st for st, _ in last_stock_res]
        self.assertEqual(ls_statuses.count(201), 1, last_stock_res)
        self.assertEqual(ls_statuses.count(409), 5, last_stock_res)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT stock FROM products WHERE id=6")).scalar_one(), 0)
        concurrency_summary["last_stock_race"] = {"statuses": sorted(ls_statuses), "final_stock_p6": 0}

        # 3) Concurrent pay vs pay (6 threads)
        _, pay_order = self.create_order(token_a, [{"product_id": 2, "quantity": 1}], "race-pay-pay")
        pay_res = self._run_barrier(
            6, lambda _i: http_json(self.port, "POST", f"/api/v1/orders/{pay_order['id']}/pay", token=token_a)
        )
        pay_statuses = [st for st, _, _ in pay_res]
        self.assertTrue(all(st == 200 for st in pay_statuses), pay_res)
        self.assertEqual(len({body["id"] for _, _, body in pay_res}), 1)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM payments WHERE order_id=:id"),
                                          {"id": pay_order["id"]}).scalar_one(), 1)
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM audit_events WHERE order_id=:id AND event_type='order_paid'"),
                                          {"id": pay_order["id"]}).scalar_one(), 1)
        concurrency_summary["pay_vs_pay"] = {"statuses": pay_statuses, "payments_rows": 1}

        # 4) Concurrent pay vs cancel (3 pay + 3 cancel)
        _, pc_order = self.create_order(token_a, [{"product_id": 3, "quantity": 2}], "race-pay-cancel")
        pc_res = self._run_barrier(
            6,
            lambda i: (
                "pay" if i % 2 == 0 else "cancel",
                *http_json(
                    self.port,
                    "POST",
                    f"/api/v1/orders/{pc_order['id']}/{'pay' if i % 2 == 0 else 'cancel'}",
                    token=token_a,
                ),
            ),
        )
        with self.engine.connect() as conn:
            final_status = conn.execute(text("SELECT status FROM orders WHERE id=:id"), {"id": pc_order["id"]}).scalar_one()
            p_cnt = conn.execute(text("SELECT COUNT(*) FROM payments WHERE order_id=:id"), {"id": pc_order["id"]}).scalar_one()
            stock_p3 = conn.execute(text("SELECT stock FROM products WHERE id=3")).scalar_one()
        self.assertIn(final_status, ("paid", "cancelled"))
        if final_status == "paid":
            self.assertEqual((p_cnt, stock_p3), (1, 8))
        else:
            self.assertEqual((p_cnt, stock_p3), (0, 10))
        concurrency_summary["pay_vs_cancel"] = {
            "winner_status": final_status,
            "payments": p_cnt,
            "stock_p3": stock_p3,
            "outcomes": [(role, st) for role, st, _, _ in pc_res],
        }

        # 5) Concurrent refund vs refund (6 threads)
        _, ref_order = self.create_order(token_b, [{"product_id": 1, "quantity": 3}], "race-ref-ref")
        p_ok, _, _ = http_json(self.port, "POST", f"/api/v1/orders/{ref_order['id']}/pay", token=token_b)
        self.assertEqual(p_ok, 200)
        ref_res = self._run_barrier(
            6, lambda _i: http_json(self.port, "POST", f"/api/v1/orders/{ref_order['id']}/refund", token=token_b)
        )
        ref_statuses = [st for st, _, _ in ref_res]
        self.assertTrue(all(st == 200 for st in ref_statuses), ref_res)
        self.assertEqual(len({body["id"] for _, _, body in ref_res}), 1)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM refunds WHERE order_id=:id"),
                                          {"id": ref_order["id"]}).scalar_one(), 1)
            self.assertEqual(conn.execute(text("SELECT stock FROM products WHERE id=1")).scalar_one(), 18)
        concurrency_summary["refund_vs_refund"] = {"statuses": ref_statuses, "refunds_rows": 1, "stock_p1": 18}

        # 6) Concurrent refund vs pay on paid order (3 refund + 3 pay)
        _, rp_order = self.create_order(token_b, [{"product_id": 2, "quantity": 4}], "race-ref-pay")
        rp_pay, _, _ = http_json(self.port, "POST", f"/api/v1/orders/{rp_order['id']}/pay", token=token_b)
        self.assertEqual(rp_pay, 200)
        rp_res = self._run_barrier(
            6,
            lambda i: (
                "refund" if i % 2 == 0 else "pay",
                *http_json(
                    self.port,
                    "POST",
                    f"/api/v1/orders/{rp_order['id']}/{'refund' if i % 2 == 0 else 'pay'}",
                    token=token_b,
                ),
            ),
        )
        with self.engine.connect() as conn:
            rp_status = conn.execute(text("SELECT status FROM orders WHERE id=:id"), {"id": rp_order["id"]}).scalar_one()
            rp_p_cnt = conn.execute(text("SELECT COUNT(*) FROM payments WHERE order_id=:id"), {"id": rp_order["id"]}).scalar_one()
            rp_r_cnt = conn.execute(text("SELECT COUNT(*) FROM refunds WHERE order_id=:id"), {"id": rp_order["id"]}).scalar_one()
            stock_p2 = conn.execute(text("SELECT stock FROM products WHERE id=2")).scalar_one()
        self.assertEqual((rp_status, rp_p_cnt, rp_r_cnt, stock_p2), ("refunded", 1, 1, 29))
        concurrency_summary["refund_vs_pay"] = {
            "final_status": rp_status,
            "payments": rp_p_cnt,
            "refunds": rp_r_cnt,
            "stock_p2": stock_p2,
            "outcomes": [(role, st) for role, st, _, _ in rp_res],
        }
        Stage5MySqlChecks.runtime_facts["concurrency"] = concurrency_summary

    def test_08_independent_mysql_join_groupby_reconciliation_and_anomalies(self):
        token_a = self.login("student_a", "Study-A-2027!")
        token_admin = self.login("admin", "Study-Admin-2027!")

        # Build 4 orders across all 4 states: pending, cancelled, paid, refunded
        _, o_pend = self.create_order(token_a, [{"product_id": 1, "quantity": 1}], "rec-pend")
        _, o_canc = self.create_order(token_a, [{"product_id": 2, "quantity": 1}], "rec-canc")
        http_json(self.port, "POST", f"/api/v1/orders/{o_canc['id']}/cancel", token=token_a)
        _, o_paid = self.create_order(token_a, [{"product_id": 3, "quantity": 1}], "rec-paid")
        http_json(self.port, "POST", f"/api/v1/orders/{o_paid['id']}/pay", token=token_a)
        _, o_ref = self.create_order(token_a, [{"product_id": 1, "quantity": 2}], "rec-ref")
        http_json(self.port, "POST", f"/api/v1/orders/{o_ref['id']}/pay", token=token_a)
        http_json(self.port, "POST", f"/api/v1/orders/{o_ref['id']}/refund", token=token_a)

        rec_st, _, rec = http_json(self.port, "GET", "/api/v1/admin/reconciliation", token=token_admin)
        self.assertEqual(rec_st, 200, rec)
        self.assertTrue(rec["consistent"])
        self.assertEqual(rec["anomalies"], [])

        # Independent MySQL JOIN + GROUP BY SQL (mirrors sql/02-mysql-reconciliation.sql)
        with self.engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT o.id, o.status, o.total_cents, "
                "COALESCE(p.cnt, 0) AS p_cnt, COALESCE(p.amt, 0) AS p_amt, "
                "COALESCE(r.cnt, 0) AS r_cnt, COALESCE(r.amt, 0) AS r_amt "
                "FROM orders AS o "
                "LEFT JOIN (SELECT order_id, COUNT(*) AS cnt, COALESCE(SUM(amount_cents), 0) AS amt "
                "           FROM payments GROUP BY order_id) AS p ON p.order_id = o.id "
                "LEFT JOIN (SELECT order_id, COUNT(*) AS cnt, COALESCE(SUM(amount_cents), 0) AS amt "
                "           FROM refunds GROUP BY order_id) AS r ON r.order_id = o.id "
                "ORDER BY o.id"
            )).all()
            totals = conn.execute(text(
                "SELECT "
                "(SELECT COUNT(*) FROM payments), "
                "(SELECT COALESCE(SUM(amount_cents), 0) FROM payments), "
                "(SELECT COUNT(*) FROM refunds), "
                "(SELECT COALESCE(SUM(amount_cents), 0) FROM refunds)"
            )).one()

        self.assertEqual(len(rows), 4)
        self.assertEqual(rec["flows"]["payments"]["count"], int(totals[0]))
        self.assertEqual(rec["flows"]["payments"]["total_cents"], int(totals[1]))
        self.assertEqual(rec["flows"]["refunds"]["count"], int(totals[2]))
        self.assertEqual(rec["flows"]["refunds"]["total_cents"], int(totals[3]))
        self.assertEqual(rec["flows"]["net_paid_cents"], int(totals[1]) - int(totals[3]))
        self.assertIs(type(rec["flows"]["net_paid_cents"]), int)

        # Inject isolated anomalies into *_test and verify reconciliation detects & stays read-only
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM payments WHERE order_id=:id"), {"id": o_paid["id"]})
            conn.execute(text("UPDATE refunds SET amount_cents = amount_cents - 1 WHERE order_id=:id"),
                         {"id": o_ref["id"]})
            conn.execute(text("INSERT INTO payments (order_id, amount_cents, created_at) VALUES (:id, 500, 1700000000)"),
                         {"id": o_pend["id"]})

        bad_st, _, bad_rec = http_json(self.port, "GET", "/api/v1/admin/reconciliation", token=token_admin)
        self.assertEqual(bad_st, 200, bad_rec)
        self.assertFalse(bad_rec["consistent"])
        found = {(a["category"], a["order_id"]) for a in bad_rec["anomalies"]}
        self.assertEqual(
            found,
            {
                ("missing_payment", o_paid["id"]),
                ("refund_amount_mismatch", o_ref["id"]),
                ("unexpected_payment", o_pend["id"]),
            },
        )

    def test_09_demo_mysql_and_sqlite_untouched(self):
        self.assertEqual(file_sha256(SQLITE_DEMO), self.sqlite_before_hash)
        demo_after = self._snapshot_demo_if_initialized()
        self.assertEqual(demo_after, self.demo_before_snapshot)


class RecordedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id().split(".")[-1])


def main():
    report = {
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "python": sys.version,
        "platform": platform.platform(),
        "dependencies": {name: version(name) for name in ("SQLAlchemy", "alembic", "PyMySQL", "cryptography")},
        "scope": "Real MySQL 8.4.9 verification against disposable orderlab_test database.",
    }
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Stage5MySqlChecks)
    result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(suite)
    report.update(
        status="passed" if result.wasSuccessful() else "failed",
        tests_run=result.testsRun,
        passed=result.passed,
        failures=[{"test": test.id(), "traceback": error} for test, error in result.failures + result.errors],
        runtime_facts=Stage5MySqlChecks.runtime_facts,
        finished_at_utc=datetime.now(timezone.utc).isoformat(),
    )
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Stage 5 MySQL: {report['status']}; {len(result.passed)}/{result.testsRun} checks passed.")
    raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
