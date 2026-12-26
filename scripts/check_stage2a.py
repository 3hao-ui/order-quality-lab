"""Database checks against disposable files only; never reset the demo database."""
import gc
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alembic import command
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import load_settings
from app.core.security import hash_password, verify_password
from app.db.migrate import migration_config, upgrade
from app.db.seed import seed_demo
from app.db.session import make_engine, make_session_factory
from app.models import Product, User

REPORTS = ROOT / "reports" / "stage-2a"


class DatabaseChecks(unittest.TestCase):
    def setUp(self):
        REPORTS.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="orderlab-db-check-", dir=REPORTS)
        self.addCleanup(self.cleanup_directory)
        self.path = Path(self.temporary.name) / "isolated.sqlite3"
        upgrade(self.path)
        self.engine = make_engine(self.path)
        self.addCleanup(self.engine.dispose)
        self.factory = make_session_factory(self.engine)
        with self.factory.begin() as session:
            self.assertEqual(seed_demo(session), {"users_created": 3, "products_created": 6})

    def cleanup_directory(self):
        directory = Path(self.temporary.name).resolve()
        if self.path.resolve().parent != directory or directory.parent != REPORTS.resolve():
            raise RuntimeError("Refusing cleanup outside the exact disposable project directory")
        for attempt in range(4):
            gc.collect()
            try:
                self.temporary.cleanup()
                self.assertFalse(directory.exists(), "Disposable database directory remains")
                return
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.1)

    def cli(self, action, path=None):
        env = {key: value for key, value in os.environ.items() if not key.startswith("ORDERLAB_")}
        env.update(ORDERLAB_DB_PATH=str(path or self.path), PYTHONUTF8="1")
        return subprocess.run(
            [sys.executable, "-m", "app.db", action], cwd=ROOT, env=env,
            capture_output=True, text=True, encoding="utf-8", timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def test_migration_matches_models_and_can_repeat(self):
        # Exercise a real 0001 -> head upgrade with previously edited business data.
        command.downgrade(migration_config(self.path), "0001_users_products")
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE products SET stock=31 WHERE id=1"))
        upgrade(self.path)
        upgrade(self.path)
        self.assertEqual(set(inspect(self.engine).get_table_names()),
                         {"users", "products", "sessions", "orders", "order_items", "audit_events", "payments", "refunds", "alembic_version"})
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT version_num FROM alembic_version")), "0007_mysql_collation")
            self.assertEqual(connection.scalar(text("SELECT COUNT(*) FROM products")), 6)
            self.assertEqual(connection.scalar(text("SELECT stock FROM products WHERE id=1")), 31)
            self.assertEqual(connection.scalar(text("PRAGMA foreign_keys")), 1)
        insert_session = text("INSERT INTO sessions (user_id,token_hash,expires_at) VALUES (:user,:digest,:expiry)")
        with self.engine.begin() as connection:
            connection.execute(insert_session, {"user": 1, "digest": "a" * 64, "expiry": 2000000000})
        for user, digest, expiry in [(99999, "b" * 64, 1), (1, "a" * 64, 1),
                                     (1, "short", 1), (1, "c" * 64, 0)]:
            with self.subTest(user=user, digest=digest, expiry=expiry):
                with self.assertRaises(IntegrityError):
                    with self.engine.begin() as connection:
                        connection.execute(insert_session, {"user": user, "digest": digest, "expiry": expiry})
        # Alembic also checks column/index/constraint drift supported by its comparator.
        command.check(migration_config(self.path))

    def test_seed_preserves_edits_and_fills_only_missing_rows(self):
        changed_hash = hash_password("Changed-by-learner!")
        with self.factory.begin() as session:
            user = session.scalar(select(User).where(User.username == "student_a"))
            user.password_hash = changed_hash
            user.active = False
            product = session.get(Product, 1)
            product.price_cents, product.stock = 1234, 7
            session.delete(session.get(Product, 6))
        with self.factory.begin() as session:
            self.assertEqual(seed_demo(session), {"users_created": 0, "products_created": 1})
        with self.factory.begin() as session:
            self.assertEqual(seed_demo(session), {"users_created": 0, "products_created": 0})
            user = session.scalar(select(User).where(User.username == "student_a"))
            self.assertEqual(user.password_hash, changed_hash)
            self.assertFalse(user.active)
            product = session.get(Product, 1)
            self.assertEqual((product.price_cents, product.stock), (1234, 7))
            self.assertEqual(session.get(Product, 6).price_cents, 1)

    def test_passwords_are_salted_and_verified(self):
        with self.factory() as session:
            stored = session.scalar(select(User.password_hash).where(User.username == "student_a"))
        self.assertTrue(stored.startswith("$argon2id$"))
        self.assertNotIn("Study-A-2027!", stored)
        self.assertTrue(verify_password("Study-A-2027!", stored))
        self.assertFalse(verify_password("wrong", stored))
        self.assertFalse(verify_password("wrong", "invalid-hash"))
        self.assertNotEqual(stored, hash_password("Study-A-2027!"))

    def test_user_constraints_reject_invalid_direct_sql(self):
        cases = [
            ("student_a", "customer", 1), ("new", "superuser", 1),
            ("", "customer", 1), ("x" * 65, "customer", 1),
            (None, "customer", 1), ("new", "customer", 2),
        ]
        for username, role, active in cases:
            with self.subTest(username=username, role=role, active=active):
                with self.assertRaises(IntegrityError):
                    with self.engine.begin() as connection:
                        connection.execute(text(
                            "INSERT INTO users (username, password_hash, role, active) "
                            "VALUES (:username, 'test-placeholder', :role, :active)"
                        ), {"username": username, "role": role, "active": active})

    def test_product_constraints_reject_invalid_direct_sql(self):
        cases = [("new", 0, 1, 1), ("new", -1, 1, 1), ("new", 1, -1, 1),
                 ("", 1, 1, 1), ("x" * 121, 1, 1, 1),
                 (None, 1, 1, 1), ("new", 1, 1, 2)]
        for name, price, stock, active in cases:
            with self.subTest(name=name, price=price, stock=stock, active=active):
                with self.assertRaises(IntegrityError):
                    with self.engine.begin() as connection:
                        connection.execute(text(
                            "INSERT INTO products (name, price_cents, stock, active) "
                            "VALUES (:name, :price, :stock, :active)"
                        ), {"name": name, "price": price, "stock": stock, "active": active})

    def test_failed_transaction_rolls_back_prior_stock_update(self):
        with self.assertRaises(IntegrityError):
            with self.factory.begin() as session:
                session.get(Product, 1).stock = 5
                session.flush()  # A real UPDATE has reached SQLite before the failing insert.
                session.add(User(username="student_a", password_hash="test-placeholder", role="customer"))
                session.flush()
        with self.factory() as session:
            self.assertEqual(session.get(Product, 1).stock, 20)
            self.assertEqual(session.scalar(text("SELECT COUNT(*) FROM users")), 3)

    def test_downgrade_and_upgrade_on_disposable_database(self):
        # Destructive migration is exercised only on the exact file this test created.
        self.assertEqual(self.path.parent, Path(self.temporary.name))
        command.downgrade(migration_config(self.path), "base")
        self.assertFalse({"users", "products"} & set(inspect(self.engine).get_table_names()))
        upgrade(self.path)
        with self.factory.begin() as session:
            self.assertEqual(seed_demo(session), {"users_created": 3, "products_created": 6})

    def test_cli_init_is_repeatable_and_inspect_omits_secrets(self):
        initialized = self.cli("init")
        self.assertEqual(initialized.returncode, 0, initialized.stderr)
        result = json.loads(initialized.stdout)
        self.assertEqual((result["users_created"], result["products_created"]), (0, 0))
        inspected = self.cli("inspect")
        self.assertEqual(inspected.returncode, 0, inspected.stderr)
        result = json.loads(inspected.stdout)
        self.assertEqual((len(result["users"]), len(result["products"])), (3, 6))
        self.assertEqual(result["products"][0]["name"], "标准键盘")
        for secret in ("password", "$argon2", "Study-A-2027!"):
            self.assertNotIn(secret, inspected.stdout + inspected.stderr)

    def test_cli_errors_do_not_create_missing_database_or_expose_traceback(self):
        missing = self.path.parent / "not-created.sqlite3"
        for action in ("seed", "inspect"):
            result = self.cli(action, missing)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Database is missing", result.stderr)
            self.assertFalse(missing.exists())
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num='unknown_revision'"))
        result = self.cli("upgrade")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Database command failed", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_database_path_is_relative_to_project_and_blank_is_rejected(self):
        with patch.dict(os.environ, {"ORDERLAB_DB_PATH": "data/learner.sqlite3"}, clear=True):
            self.assertEqual(load_settings().database_path, ROOT / "data" / "learner.sqlite3")
        with patch.dict(os.environ, {"ORDERLAB_DB_PATH": "  "}, clear=True):
            with self.assertRaisesRegex(ValueError, "ORDERLAB_DB_PATH"):
                load_settings()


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
        "python": sys.version, "platform": platform.platform(),
        "dependencies": {name: version(name) for name in ("SQLAlchemy", "alembic", "argon2-cffi")},
        "scope": "Isolated SQLite files; no login HTTP endpoints, MySQL or concurrency claims.",
    }
    result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(DatabaseChecks))
    report.update(status="passed" if result.wasSuccessful() else "failed",
                  tests_run=result.testsRun, passed=result.passed,
                  failures=[{"test": test.id(), "traceback": error} for test, error in result.failures + result.errors],
                  finished_at_utc=datetime.now(timezone.utc).isoformat())
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Stage 2a: {report['status']}; {len(result.passed)}/{result.testsRun} checks passed.")
    raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
