"""Ten SQLite storage checks, each using its own disposable database.

No order API, stock deduction, service-level idempotency or concurrency is tested.
Expected amounts are handwritten; SQL reads are independent of ORM writes and
never call the application's quote function to obtain an expected result.
"""
import gc
import json
import os
import platform
import sqlite3
import sys
import tempfile
import time
import unittest
from contextlib import closing
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alembic import command
from sqlalchemy import BigInteger, Integer, String, inspect, text
from sqlalchemy.exc import IntegrityError

from check_stage2b import SENSITIVE, redact
from app.db.migrate import migration_config, upgrade
from app.db.seed import seed_demo
from app.db.session import make_engine, make_session_factory
from app.models import AuditEvent, AuthSession, Order, OrderItem, Payment, Product, Refund, User

REPORTS = ROOT / "reports" / "stage-3b"
REVISION = "0007_mysql_collation"
OLD_REVISION = "0002_auth_sessions"
OLD_TABLES = {"users", "products", "sessions", "alembic_version"}
NEW_TABLES = {"orders", "order_items", "audit_events", "payments", "refunds"}
STAMP = 1793851200  # 2026-11-05 04:00:00 UTC, stored as Unix seconds.
REQUEST_KEY = "stage3b-private-request-key"
REQUEST_HASH = "b" * 64
SESSION_HASH = "c" * 64
SENSITIVE.update({REQUEST_KEY, REQUEST_HASH, SESSION_HASH, "stage3b-edited-password-hash"})


class OrderStorageChecks(unittest.TestCase):
    temporary_paths = []
    rejected_inserts = 0
    rejected_refund_inserts = 0
    readonly_sql_examples_checked = 0

    def setUp(self):
        REPORTS.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="orderlab-orders-storage-", dir=REPORTS)
        self.directory = Path(self.temporary.name).resolve()
        self.path = (self.directory / "isolated.sqlite3").resolve()
        type(self).temporary_paths.append(self.directory)
        self.addCleanup(self.cleanup_directory)
        self.assert_temporary_path()
        self.engine = make_engine(self.path)
        self.addCleanup(self.engine.dispose)  # Runs before removing the directory.
        self.factory = make_session_factory(self.engine)

    def assert_temporary_path(self):
        if self.path.parent != self.directory or self.directory.parent != REPORTS.resolve():
            raise RuntimeError("Refusing a database outside the exact disposable directory")

    def cleanup_directory(self):
        self.assert_temporary_path()
        for attempt in range(4):
            gc.collect()
            try:
                self.temporary.cleanup()
                self.assertFalse(self.directory.exists(), "Disposable database directory remains")
                return
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.1)

    def initialize(self, revision="head", *, seed=True):
        self.assert_temporary_path()
        command.upgrade(migration_config(self.path), revision)
        if seed:
            with self.factory.begin() as session:
                self.assertEqual(seed_demo(session), {"users_created": 3, "products_created": 6})
            SENSITIVE.update(row[0] for row in self.sql("SELECT password_hash FROM users"))

    def sql(self, statement, parameters=()):
        # A fresh, read-only sqlite3 connection does not use SQLAlchemy's identity map.
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as connection:
            return connection.execute(statement, parameters).fetchall()

    def snapshot(self, tables):
        return tuple((table, self.sql(f'SELECT * FROM "{table}" ORDER BY id'))
                     for table in sorted(tables))

    def raw_insert(self, table, values):
        columns = ",".join(values)
        parameters = ",".join(":" + column for column in values)
        with self.engine.begin() as connection:
            connection.execute(text(f"INSERT INTO {table} ({columns}) VALUES ({parameters})"), values)

    @staticmethod
    def order_values(**changes):
        values = {"user_id": 1, "status": "pending", "subtotal_cents": 24700,
                  "discount_cents": 2000, "shipping_cents": 0, "total_cents": 22700,
                  "request_key": REQUEST_KEY, "request_hash": REQUEST_HASH, "created_at": STAMP}
        values.update(changes)
        return values

    @staticmethod
    def item_values(**changes):
        values = {"order_id": 1, "product_id": 1, "name_snapshot": "标准键盘",
                  "unit_price_cents": 9900, "quantity": 2}
        values.update(changes)
        return values

    @staticmethod
    def audit_values(**changes):
        values = {"actor_id": 1, "order_id": 1, "event_type": "order_created",
                  "request_id": "d" * 32, "created_at": STAMP}
        values.update(changes)
        return values

    @staticmethod
    def payment_values(**changes):
        values = {"order_id": 1, "amount_cents": 22700, "created_at": STAMP}
        values.update(changes)
        return values

    @staticmethod
    def refund_values(**changes):
        values = {"order_id": 1, "amount_cents": 22700, "created_at": STAMP}
        values.update(changes)
        return values

    def demo_order(self):
        # Explicit snapshot assignment is test-fixture setup, not a creation service.
        with self.factory.begin() as session:
            order = Order(**self.order_values())
            session.add(order)
            session.flush()
            for product_id, quantity in ((1, 2), (2, 1)):
                product = session.get(Product, product_id)
                session.add(OrderItem(order_id=order.id, product_id=product.id,
                                      name_snapshot=product.name, unit_price_cents=product.price_cents,
                                      quantity=quantity))
            session.flush()
            return order.id

    def reject_insert(self, table, values):
        with self.assertRaises(IntegrityError):
            self.raw_insert(table, values)
        type(self).rejected_inserts += 1
        if table == "refunds":
            type(self).rejected_refund_inserts += 1

    def test_01_migration_round_trip_preserves_edited_existing_rows(self):
        self.initialize(OLD_REVISION)
        with self.factory.begin() as session:
            user = session.get(User, 1)
            user.active = False
            user.password_hash = "stage3b-edited-password-hash"
            product = session.get(Product, 1)
            product.name, product.price_cents, product.stock = "已修改键盘", 12345, 7
            session.add(AuthSession(user_id=1, token_hash=SESSION_HASH,
                                    expires_at=STAMP + 86400, revoked_at=STAMP))
        before = self.snapshot({"users", "products", "sessions"})
        self.engine.dispose()
        upgrade(self.path)
        upgrade(self.path)
        self.assertEqual(set(inspect(self.engine).get_table_names()), OLD_TABLES | NEW_TABLES)
        self.assertEqual(self.sql("SELECT version_num FROM alembic_version"), [(REVISION,)])
        self.assertTrue(before == self.snapshot({"users", "products", "sessions"}),
                        "Upgrade changed existing users, products or sessions")
        self.demo_order()  # Downgrade must also handle populated new tables.
        self.raw_insert("audit_events", self.audit_values())
        self.raw_insert("payments", self.payment_values())
        refund_existing_tables = {"users", "products", "sessions", "orders", "order_items", "audit_events", "payments"}
        refund_existing = self.snapshot(refund_existing_tables)
        self.engine.dispose()
        command.downgrade(migration_config(self.path), "0005_payments")
        self.assertEqual(set(inspect(self.engine).get_table_names()), OLD_TABLES | (NEW_TABLES - {"refunds"}))
        self.assertEqual(self.sql("SELECT version_num FROM alembic_version"), [("0005_payments",)])
        self.assertTrue(refund_existing == self.snapshot(refund_existing_tables),
                        "Preparing revision 0005 changed existing business rows")
        self.engine.dispose()
        upgrade(self.path)
        self.assertEqual(self.sql("SELECT version_num FROM alembic_version"), [(REVISION,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM refunds"), [(0,)])
        self.assertTrue(refund_existing == self.snapshot(refund_existing_tables),
                        "Refund upgrade changed existing business rows, including payments")
        self.raw_insert("refunds", self.refund_values())
        refund_populated = self.snapshot(refund_existing_tables | {"refunds"})
        self.engine.dispose()
        upgrade(self.path)
        self.assertTrue(refund_populated == self.snapshot(refund_existing_tables | {"refunds"}),
                        "Repeated refund upgrade changed populated business rows")
        self.engine.dispose()
        command.downgrade(migration_config(self.path), "0005_payments")
        self.assertEqual(set(inspect(self.engine).get_table_names()), OLD_TABLES | (NEW_TABLES - {"refunds"}))
        self.assertEqual(self.sql("SELECT version_num FROM alembic_version"), [("0005_payments",)])
        self.assertTrue(refund_existing == self.snapshot(refund_existing_tables),
                        "Populated refund downgrade changed existing business rows, including payments")
        self.engine.dispose()
        upgrade(self.path)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM refunds"), [(0,)])
        self.assertTrue(refund_existing == self.snapshot(refund_existing_tables),
                        "Refund re-upgrade changed existing business rows, including payments")
        self.raw_insert("refunds", self.refund_values())
        payment_existing = self.snapshot({"users", "products", "sessions", "orders", "order_items", "audit_events"})
        self.engine.dispose()
        command.downgrade(migration_config(self.path), "0004_audit_events")
        self.assertEqual(set(inspect(self.engine).get_table_names()), OLD_TABLES | (NEW_TABLES - {"payments", "refunds"}))
        self.assertEqual(self.sql("SELECT version_num FROM alembic_version"), [("0004_audit_events",)])
        self.assertTrue(payment_existing == self.snapshot(
            {"users", "products", "sessions", "orders", "order_items", "audit_events"}),
                        "Payment downgrade changed existing rows")
        self.engine.dispose()
        upgrade(self.path)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM payments"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM refunds"), [(0,)])
        self.assertTrue(payment_existing == self.snapshot(
            {"users", "products", "sessions", "orders", "order_items", "audit_events"}),
                        "Payment upgrade changed existing rows")
        self.raw_insert("payments", self.payment_values())
        existing = self.snapshot({"users", "products", "sessions", "orders", "order_items"})
        self.engine.dispose()
        command.downgrade(migration_config(self.path), "0003_orders_items")
        self.assertEqual(set(inspect(self.engine).get_table_names()), OLD_TABLES | {"orders", "order_items"})
        self.assertTrue(existing == self.snapshot({"users", "products", "sessions", "orders", "order_items"}),
                        "Audit downgrade changed existing rows")
        self.engine.dispose()
        upgrade(self.path)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit_events"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM payments"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM refunds"), [(0,)])
        self.assertTrue(existing == self.snapshot({"users", "products", "sessions", "orders", "order_items"}),
                        "Audit re-upgrade changed existing rows")
        self.raw_insert("audit_events", self.audit_values())
        self.assert_temporary_path()
        self.engine.dispose()
        command.downgrade(migration_config(self.path), OLD_REVISION)
        self.assertEqual(set(inspect(self.engine).get_table_names()), OLD_TABLES)
        self.assertEqual(self.sql("SELECT version_num FROM alembic_version"), [(OLD_REVISION,)])
        self.assertTrue(before == self.snapshot({"users", "products", "sessions"}),
                        "Temporary downgrade changed pre-existing rows")
        self.engine.dispose()
        upgrade(self.path)
        command.check(migration_config(self.path))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM orders"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM order_items"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit_events"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM payments"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM refunds"), [(0,)])
        self.assertTrue(before == self.snapshot({"users", "products", "sessions"}),
                        "Re-upgrade changed pre-existing rows")

    def test_02_schema_defaults_and_valid_boundaries(self):
        self.initialize()
        inspector = inspect(self.engine)
        expected = {
            "orders": {"id", "user_id", "status", "subtotal_cents", "discount_cents", "shipping_cents",
                       "total_cents", "request_key", "request_hash", "created_at"},
            "order_items": {"id", "order_id", "product_id", "name_snapshot", "unit_price_cents", "quantity"},
            "audit_events": {"id", "actor_id", "order_id", "event_type", "request_id", "created_at"},
            "payments": {"id", "order_id", "amount_cents", "created_at"},
            "refunds": {"id", "order_id", "amount_cents", "created_at"},
        }
        strings = {"status": 20, "request_key": 64, "request_hash": 64, "name_snapshot": 120,
                   "event_type": 32, "request_id": 32}
        for table, names in expected.items():
            columns = {column["name"]: column for column in inspector.get_columns(table)}
            self.assertEqual(set(columns), names)
            self.assertEqual(inspector.get_pk_constraint(table)["constrained_columns"], ["id"])
            for name, column in columns.items():
                with self.subTest(table=table, column=name):
                    self.assertFalse(column["nullable"])
                    if name in strings:
                        self.assertIsInstance(column["type"], String)
                        self.assertEqual(column["type"].length, strings[name])
                    else:
                        self.assertIsInstance(column["type"], BigInteger if name == "created_at" else Integer)
            for foreign_key in inspector.get_foreign_keys(table):
                self.assertIn(foreign_key["options"].get("ondelete", "NO ACTION"), ("NO ACTION", "RESTRICT"))
        self.assertEqual({(tuple(item["column_names"]), item["name"])
                          for item in inspector.get_unique_constraints("orders")},
                         {(("user_id", "request_key"), "uq_orders_user_request_key")})
        self.assertEqual({(tuple(item["column_names"]), item["name"])
                          for item in inspector.get_unique_constraints("order_items")},
                         {(("order_id", "product_id"), "uq_order_items_order_product")})
        self.assertEqual({(tuple(item["column_names"]), item["name"])
                          for item in inspector.get_unique_constraints("payments")},
                         {(("order_id",), "uq_payments_order_id")})
        self.assertEqual({(tuple(item["column_names"]), item["name"])
                          for item in inspector.get_unique_constraints("refunds")},
                         {(("order_id",), "uq_refunds_order_id")})
        self.assertFalse(inspect(Order).relationships)
        self.assertFalse(inspect(OrderItem).relationships)
        self.assertFalse(inspect(AuditEvent).relationships)
        self.assertFalse(inspect(Payment).relationships)
        self.assertFalse(inspect(Refund).relationships)
        self.assertEqual({(tuple(key["constrained_columns"]), key["referred_table"],
                           tuple(key["referred_columns"])) for key in inspector.get_foreign_keys("payments")},
                         {(("order_id",), "orders", ("id",))})
        self.assertEqual({(tuple(key["constrained_columns"]), key["referred_table"],
                           tuple(key["referred_columns"])) for key in inspector.get_foreign_keys("refunds")},
                         {(("order_id",), "orders", ("id",))})
        self.assertEqual({(tuple(index["column_names"]), index["unique"])
                          for index in inspector.get_indexes("audit_events")},
                         {(("actor_id",), 0), (("order_id",), 0)})
        self.assertEqual({(tuple(key["constrained_columns"]), key["referred_table"],
                           tuple(key["referred_columns"])) for key in inspector.get_foreign_keys("audit_events")},
                         {(("actor_id",), "users", ("id",)), (("order_id",), "orders", ("id",))})
        self.assertNotIn("line_total_cents", inspect(OrderItem).columns)
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("PRAGMA foreign_keys")), 1)
        with self.factory.begin() as session:
            values = self.order_values(request_key="a", subtotal_cents=1, discount_cents=0,
                                       shipping_cents=0, total_cents=1, created_at=1)
            values.pop("status")
            order = Order(**values)
            session.add(order)
            session.flush()
            self.assertEqual(order.status, "pending")
        for number, status in enumerate(("paid", "cancelled", "refunded"), start=2):
            self.raw_insert("orders", self.order_values(
                id=number, status=status, request_key="k" * 63 + str(number),
                subtotal_cents=1000000, discount_cents=2000, shipping_cents=1000, total_cents=999000))
        server_default = self.order_values(request_key="database-default")
        server_default.pop("status")
        self.raw_insert("orders", server_default)
        self.assertEqual(self.sql("SELECT status FROM orders ORDER BY id"),
                         [("pending",), ("paid",), ("cancelled",), ("refunded",), ("pending",)])
        for order_id, price, quantity, name in ((1, 1, 1, "一"), (2, 1000000, 1, "字" * 120),
                                               (3, 10000, 99, "数量上界")):
            self.raw_insert("order_items", self.item_values(order_id=order_id, name_snapshot=name,
                                                            unit_price_cents=price, quantity=quantity))
        self.assertEqual(self.sql("SELECT unit_price_cents * quantity FROM order_items ORDER BY id"),
                         [(1,), (1000000,), (990000,)])
        event_types = ("x", "x" * 32, "order_created", "order_cancelled", "order_paid", "order_refunded", "future_event")
        with self.factory.begin() as session:
            for event_type in event_types:
                session.add(AuditEvent(**self.audit_values(event_type=event_type, created_at=1)))
        self.assertEqual(self.sql("SELECT event_type,created_at FROM audit_events ORDER BY id"),
                         [(event_type, 1) for event_type in event_types])
        with self.factory.begin() as session:
            session.add(Payment(**self.payment_values(amount_cents=1, created_at=1)))
        self.raw_insert("payments", self.payment_values(order_id=2, amount_cents=999000, created_at=2147483648))
        self.assertEqual(self.sql("SELECT order_id,amount_cents,created_at FROM payments ORDER BY id"),
                         [(1, 1, 1), (2, 999000, 2147483648)])
        with self.factory.begin() as session:
            session.add(Refund(**self.refund_values(amount_cents=1, created_at=1)))
        self.raw_insert("refunds", self.refund_values(order_id=2, amount_cents=999000, created_at=2147483648))
        self.assertEqual(self.sql("SELECT order_id,amount_cents,created_at FROM refunds ORDER BY id"),
                         [(1, 1, 1), (2, 999000, 2147483648)])

    def test_03_empty_upgrade_seed_and_existing_openapi_surface(self):
        self.initialize(seed=False)
        for table in ("users", "products", "sessions", "orders", "order_items", "audit_events", "payments", "refunds"):
            self.assertEqual(self.sql(f"SELECT COUNT(*) FROM {table}"), [(0,)])
        for expected in ({"users_created": 3, "products_created": 6},
                         {"users_created": 0, "products_created": 0}):
            with self.factory.begin() as session:
                self.assertEqual(seed_demo(session), expected)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM orders"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM order_items"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit_events"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM payments"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM refunds"), [(0,)])
        self.assertEqual(self.sql("SELECT id,stock FROM products ORDER BY id"),
                         [(1, 20), (2, 30), (3, 10), (4, 0), (5, 5), (6, 1000)])
        environment = {key: value for key, value in os.environ.items() if not key.startswith("ORDERLAB_")}
        environment["ORDERLAB_DB_PATH"] = str(self.path)
        with patch.dict(os.environ, environment, clear=True):
            from app.main import create_app
            document = create_app().openapi()  # No server, lifespan, httpx or formal DB access.
        existing_paths = {
            "/health": {"get"}, "/api/v1/auth/login": {"post"}, "/api/v1/auth/me": {"get"},
            "/api/v1/auth/logout": {"post"}, "/api/v1/products": {"get"},
            "/api/v1/admin/products": {"get"}, "/api/v1/orders/quote": {"post"},
        }
        for path, operations in existing_paths.items():
            self.assertIn(path, document["paths"])
            self.assertTrue(operations <= set(document["paths"][path]))
        schemas = document["components"]["schemas"]
        self.assertEqual(set(schemas["QuoteRequest"]["properties"]), {"items"})
        self.assertEqual(set(schemas["QuoteResponse"]["properties"]),
                         {"currency", "items", "subtotal_cents", "discount_cents", "shipping_cents", "total_cents"})

    def test_04_orm_write_and_independent_join_match_handwritten_amounts(self):
        self.initialize()
        stock_before = self.sql("SELECT id,stock FROM products ORDER BY id")
        order_id = self.demo_order()
        self.assertEqual(self.sql(
            "SELECT o.id,u.username,o.status,o.subtotal_cents,o.discount_cents,o.shipping_cents,"
            "o.total_cents,o.created_at,i.product_id,i.name_snapshot,i.unit_price_cents,i.quantity,"
            "i.unit_price_cents*i.quantity FROM orders o JOIN users u ON u.id=o.user_id "
            "JOIN order_items i ON i.order_id=o.id JOIN products p ON p.id=i.product_id ORDER BY i.product_id"), [
                (order_id, "student_a", "pending", 24700, 2000, 0, 22700, STAMP, 1, "标准键盘", 9900, 2, 19800),
                (order_id, "student_a", "pending", 24700, 2000, 0, 22700, STAMP, 2, "无线鼠标", 4900, 1, 4900),
            ])
        self.assertEqual(self.sql("SELECT SUM(unit_price_cents*quantity) FROM order_items WHERE order_id=?",
                                  (order_id,)), [(24700,)])
        self.assertEqual(datetime.fromtimestamp(STAMP, timezone.utc).isoformat(), "2026-11-05T04:00:00+00:00")
        self.assertTrue(stock_before == self.sql("SELECT id,stock FROM products ORDER BY id"),
                        "Storage fixture unexpectedly changed stock")
        sql_source = (ROOT / "sql" / "01-order-snapshots.sql").read_text(encoding="utf-8")
        statements = "\n".join(line for line in sql_source.splitlines() if not line.lstrip().startswith("--"))
        examples = [statement.strip() for statement in statements.split(";") if statement.strip()]
        self.assertEqual(len(examples), 2)
        self.assertEqual(self.sql(examples[0]), [
            (order_id, "pending", 1, "标准键盘", 9900, 2, 19800, "标准键盘", 9900),
            (order_id, "pending", 2, "无线鼠标", 4900, 1, 4900, "无线鼠标", 4900),
        ])
        self.assertEqual(self.sql(examples[1]), [])
        # Row CHECKs intentionally do not enforce item count or cross-row sums.
        self.raw_insert("orders", self.order_values(id=2, request_key="inconsistent-fixture"))
        self.assertEqual(self.sql(examples[1]), [(2, 24700, 0, 0)])
        self.raw_insert("order_items", self.item_values(order_id=2, quantity=1))
        self.assertEqual(self.sql(examples[1]), [(2, 24700, 1, 9900)])
        type(self).readonly_sql_examples_checked = len(examples)

    def test_05_product_edits_do_not_change_stored_snapshots(self):
        self.initialize()
        self.demo_order()
        before = self.snapshot(NEW_TABLES)
        with self.factory.begin() as session:
            product = session.get(Product, 1)
            product.name, product.price_cents, product.stock = "更新后的键盘", 22222, 3
        self.assertTrue(before == self.snapshot(NEW_TABLES), "Current product edits changed stored orders/items")
        self.assertEqual(self.sql(
            "SELECT i.name_snapshot,i.unit_price_cents,i.quantity,p.name,p.price_cents,p.stock "
            "FROM order_items i JOIN products p ON p.id=i.product_id WHERE i.product_id=1"),
            [("标准键盘", 9900, 2, "更新后的键盘", 22222, 3)])

    def test_06_request_key_and_item_composite_uniqueness(self):
        self.initialize()
        self.raw_insert("orders", self.order_values(id=1))
        self.raw_insert("orders", self.order_values(id=2, user_id=2))
        self.reject_insert("orders", self.order_values())
        self.raw_insert("order_items", self.item_values())
        self.raw_insert("order_items", self.item_values(order_id=2))
        self.reject_insert("order_items", self.item_values(quantity=1))
        self.raw_insert("payments", self.payment_values())
        self.reject_insert("payments", self.payment_values(amount_cents=1))
        self.raw_insert("refunds", self.refund_values())
        self.reject_insert("refunds", self.refund_values(amount_cents=1))
        self.assertEqual(self.sql("SELECT user_id,COUNT(*) FROM orders GROUP BY user_id"), [(1, 1), (2, 1)])
        self.assertEqual(self.sql("SELECT order_id,product_id FROM order_items ORDER BY order_id"), [(1, 1), (2, 1)])
        self.assertEqual(self.sql("SELECT order_id,amount_cents FROM payments"), [(1, 22700)])
        self.assertEqual(self.sql("SELECT order_id,amount_cents FROM refunds"), [(1, 22700)])

    def test_07_invalid_order_values_are_rejected_by_database(self):
        self.initialize()
        invalid = [
            ("unknown-status", {"status": "shipped"}), ("empty-status", {"status": ""}),
            ("subtotal-zero", {"subtotal_cents": 0, "discount_cents": 0, "shipping_cents": 1000, "total_cents": 1000}),
            ("subtotal-negative", {"subtotal_cents": -1, "discount_cents": 0, "shipping_cents": 1000, "total_cents": 999}),
            ("subtotal-over", {"subtotal_cents": 1000001, "total_cents": 998001}),
            ("discount-other", {"discount_cents": 1000, "total_cents": 23700}),
            ("discount-negative", {"discount_cents": -1, "total_cents": 24701}),
            ("discount-exceeds-subtotal", {"subtotal_cents": 1999, "shipping_cents": 1000, "total_cents": 999}),
            ("shipping-other", {"shipping_cents": 1, "total_cents": 22701}),
            ("shipping-negative", {"shipping_cents": -1, "total_cents": 22699}),
            ("total-unbalanced", {"total_cents": 22701}),
            ("total-zero", {"subtotal_cents": 2000, "total_cents": 0}),
            ("total-negative", {"total_cents": -1}),
            ("key-empty", {"request_key": ""}), ("key-too-long", {"request_key": "k" * 65}),
            ("hash-short", {"request_hash": "h" * 63}), ("hash-long", {"request_hash": "h" * 65}),
            ("created-zero", {"created_at": 0}), ("created-negative", {"created_at": -1}),
        ]
        invalid += [("null-" + field, {field: None}) for field in self.order_values()]
        for label, changes in invalid:
            with self.subTest(case=label):
                self.reject_insert("orders", self.order_values(**changes))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM orders"), [(0,)])

    def test_08_invalid_item_and_audit_values_are_rejected_by_database(self):
        self.initialize()
        self.raw_insert("orders", self.order_values(id=1))
        invalid = [
            ("name-empty", {"name_snapshot": ""}), ("name-too-long", {"name_snapshot": "字" * 121}),
            ("price-zero", {"unit_price_cents": 0}), ("price-negative", {"unit_price_cents": -1}),
            ("price-over", {"unit_price_cents": 1000001, "quantity": 1}),
            ("quantity-zero", {"quantity": 0}), ("quantity-negative", {"quantity": -1}),
            ("quantity-over", {"quantity": 100}),
            ("line-amount-over", {"unit_price_cents": 500001, "quantity": 2}),
        ]
        invalid += [("null-" + field, {field: None}) for field in self.item_values()]
        for label, changes in invalid:
            with self.subTest(case=label):
                self.reject_insert("order_items", self.item_values(**changes))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM order_items"), [(0,)])
        invalid_audit = [
            ("event-empty", {"event_type": ""}), ("event-too-long", {"event_type": "e" * 33}),
            ("request-short", {"request_id": "r" * 31}), ("request-long", {"request_id": "r" * 33}),
            ("created-zero", {"created_at": 0}), ("created-negative", {"created_at": -1}),
        ]
        invalid_audit += [("null-" + field, {field: None}) for field in self.audit_values()]
        for label, changes in invalid_audit:
            with self.subTest(audit_case=label):
                self.reject_insert("audit_events", self.audit_values(**changes))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit_events"), [(0,)])
        invalid_payment = [
            ("amount-zero", {"amount_cents": 0}), ("amount-negative", {"amount_cents": -1}),
            ("amount-fraction", {"amount_cents": 1.5}), ("amount-text", {"amount_cents": "abc"}),
            ("amount-blob", {"amount_cents": b"1"}),
            ("created-zero", {"created_at": 0}), ("created-negative", {"created_at": -1}),
            ("created-fraction", {"created_at": STAMP + 0.5}), ("created-text", {"created_at": "abc"}),
            ("created-blob", {"created_at": b"1"}),
        ]
        invalid_payment += [("null-" + field, {field: None}) for field in self.payment_values()]
        for label, changes in invalid_payment:
            with self.subTest(payment_case=label):
                self.reject_insert("payments", self.payment_values(**changes))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM payments"), [(0,)])
        invalid_refund = [
            ("amount-zero", {"amount_cents": 0}), ("amount-negative", {"amount_cents": -1}),
            ("amount-fraction", {"amount_cents": 1.5}), ("amount-text", {"amount_cents": "abc"}),
            ("amount-blob", {"amount_cents": b"1"}),
            ("created-zero", {"created_at": 0}), ("created-negative", {"created_at": -1}),
            ("created-fraction", {"created_at": STAMP + 0.5}), ("created-text", {"created_at": "abc"}),
            ("created-blob", {"created_at": b"1"}),
        ]
        invalid_refund += [("null-" + field, {field: None}) for field in self.refund_values()]
        for label, changes in invalid_refund:
            with self.subTest(refund_case=label):
                self.reject_insert("refunds", self.refund_values(**changes))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM refunds"), [(0,)])

    def test_09_foreign_keys_and_referenced_rows_cannot_be_deleted(self):
        self.initialize()
        self.demo_order()
        self.reject_insert("orders", self.order_values(user_id=99999, request_key="missing-user"))
        self.reject_insert("order_items", self.item_values(order_id=99999))
        self.reject_insert("order_items", self.item_values(product_id=99999))
        self.reject_insert("audit_events", self.audit_values(actor_id=99999))
        self.reject_insert("audit_events", self.audit_values(order_id=99999))
        self.reject_insert("payments", self.payment_values(order_id=99999))
        self.reject_insert("refunds", self.refund_values(order_id=99999))
        # These rows are referenced only by audit_events, so other FKs cannot mask a cascade.
        self.raw_insert("orders", self.order_values(id=2, request_key="audit-only-order"))
        self.raw_insert("audit_events", self.audit_values(actor_id=2, order_id=2))
        # This header is referenced only by payments, independently exercising its FK.
        self.raw_insert("orders", self.order_values(id=3, request_key="payment-only-order"))
        self.raw_insert("payments", self.payment_values(order_id=3))
        # This header is referenced only by refunds, independently exercising its FK.
        self.raw_insert("orders", self.order_values(id=4, request_key="refund-only-order"))
        self.raw_insert("refunds", self.refund_values(order_id=4))
        tables = {"users", "products", "sessions", "orders", "order_items", "audit_events", "payments", "refunds"}
        before = self.snapshot(tables)
        for model, identifier in ((User, 1), (Product, 1), (Order, 1), (User, 2), (Order, 2), (Order, 3), (Order, 4)):
            with self.subTest(model=model.__name__, identifier=identifier):
                with self.assertRaises(IntegrityError):
                    with self.factory.begin() as session:
                        session.delete(session.get(model, identifier))
                        session.flush()
                self.assertTrue(before == self.snapshot(tables), "Delete removed a referenced row or cascaded")

    def test_10_failed_second_item_rolls_back_header_and_first_item(self):
        self.initialize()
        stock_before = self.sql("SELECT id,stock FROM products ORDER BY id")
        with self.assertRaises(IntegrityError):
            with self.factory.begin() as session:
                order = Order(**self.order_values())
                session.add(order)
                session.flush()
                session.add(OrderItem(**self.item_values(order_id=order.id)))
                session.flush()  # Both the header and first line have reached SQLite.
                self.assertEqual(session.scalar(text("SELECT COUNT(*) FROM orders")), 1)
                self.assertEqual(session.scalar(text("SELECT COUNT(*) FROM order_items")), 1)
                session.add(OrderItem(**self.item_values(order_id=order.id, product_id=2, quantity=0)))
                session.flush()
        self.assertEqual(self.sql("SELECT COUNT(*) FROM orders"), [(0,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM order_items"), [(0,)])
        self.assertTrue(stock_before == self.sql("SELECT id,stock FROM products ORDER BY id"),
                        "Failed order fixture changed stock")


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
        "python": sys.version, "platform": platform.platform(), "sqlite": sqlite3.sqlite_version,
        "dependencies": {name: version(name) for name in ("SQLAlchemy", "alembic", "fastapi")},
        "status": "running", "planned_test_groups": 10, "tests_run": 0, "passed": [], "failures": [],
        "scope": "SQLite order, audit, payment and refund storage only: one disposable database per group under the project on E:, ORM writes, independent SQL and handwritten amounts, migration round trip, constraints and rollback; payment/refund migrations preserve preceding business rows, including payments for 0005 to 0006 and back; payment/refund CHECKs reject non-integer stored values; read-only SQL examples detect cross-row inconsistencies that row CHECKs cannot prevent; existing OpenAPI surface inspection only. Order API, stock deduction, full HTTP regression, complete idempotency, MySQL and concurrency are outside this script's coverage; formal data is never accessed.",
    }
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(OrderStorageChecks))
        report.update(status="passed" if result.wasSuccessful() else "failed", tests_run=result.testsRun,
                      passed=result.passed,
                      failures=[{"test": test.id(), "traceback": redact(error)}
                                for test, error in result.failures + result.errors],
                      rejected_insert_cases=OrderStorageChecks.rejected_inserts,
                      rejected_refund_insert_cases=OrderStorageChecks.rejected_refund_inserts,
                      readonly_sql_examples_checked=OrderStorageChecks.readonly_sql_examples_checked)
    except BaseException as error:
        report.update(status="failed", error=redact(f"{type(error).__name__}: {error}"))
        raise
    finally:
        paths = OrderStorageChecks.temporary_paths
        report["temporary_database_count"] = len(paths)
        report["temporary_directories_removed"] = bool(paths) and all(not path.exists() for path in paths)
        if not report["temporary_directories_removed"]:
            report["status"] = "failed"
        report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        destination.write_text(redact(json.dumps(report, ensure_ascii=False, indent=2)), encoding="utf-8")
        print(f"Stage 3b: {report['status']}; {len(report['passed'])}/{report['tests_run']} checks passed.")
        print(f"Report: {destination}")
    raise SystemExit(0 if report["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
