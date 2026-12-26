"""Shared pytest fixtures supporting isolated SQLite (default) or real MySQL 8 (*_test only)."""
from __future__ import annotations

import gc
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
import requests
from sqlalchemy import text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db.migrate import upgrade
from app.db.seed import seed_demo
from app.db.session import make_engine, make_session_factory

DEFAULT_TEST_MYSQL_URL = "mysql+pymysql://orderlab:OrderLab-Local-2027!@127.0.0.1:3306/orderlab_test"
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


def _assert_disposable_mysql_test_url(raw_url: str) -> str:
    url = make_url(raw_url)
    if url.get_backend_name() != "mysql":
        raise RuntimeError(f"Refusing non-MySQL URL in mysql mode: {url.get_backend_name()!r}")
    if not url.database or not url.database.endswith("_test"):
        raise RuntimeError(f"Refusing cleanup on non-test MySQL database {url.database!r}; must end with '_test'")
    return raw_url


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _stop_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


@pytest.fixture(scope="session")
def db_backend() -> str:
    backend = os.getenv("ORDERLAB_PYTEST_BACKEND", "sqlite").strip().lower()
    if backend not in {"sqlite", "mysql"}:
        raise RuntimeError(f"ORDERLAB_PYTEST_BACKEND must be 'sqlite' or 'mysql', got {backend!r}")
    return backend


@pytest.fixture(scope="session")
def db_target(db_backend: str, tmp_path_factory):
    if db_backend == "mysql":
        raw_url = os.getenv("ORDERLAB_TEST_MYSQL_URL", DEFAULT_TEST_MYSQL_URL)
        _assert_disposable_mysql_test_url(raw_url)
        engine = make_engine(raw_url)
        try:
            with engine.begin() as conn:
                for trg in ("trg_fail_audit", "trg_fail_payment", "trg_fail_refund"):
                    conn.execute(text(f"DROP TRIGGER IF EXISTS `{trg}`"))
                conn.execute(text("SET FOREIGN_KEY_CHECKS=0"))
                for tbl in (*TABLES_IN_DELETE_ORDER, "alembic_version"):
                    conn.execute(text(f"DROP TABLE IF EXISTS `{tbl}`"))
                conn.execute(text("SET FOREIGN_KEY_CHECKS=1"))
        finally:
            engine.dispose()
        upgrade(raw_url)
        yield raw_url
        return

    temp_dir = tempfile.TemporaryDirectory(prefix="orderlab-pytest-")
    db_path = Path(temp_dir.name) / "pytest-isolated.sqlite3"
    upgrade(db_path)
    try:
        yield db_path
    finally:
        for attempt in range(4):
            gc.collect()
            try:
                temp_dir.cleanup()
                break
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.1)


@pytest.fixture(scope="session")
def db_engine(db_target):
    engine = make_engine(db_target)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def db_session_factory(db_engine):
    return make_session_factory(db_engine)


@pytest.fixture(scope="session")
def base_url(db_backend: str, db_target):
    port = _free_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith("ORDERLAB_")}
    env.update(ORDERLAB_PORT=str(port), ORDERLAB_LOG_LEVEL="INFO", PYTHONUTF8="1")
    if db_backend == "mysql":
        env["ORDERLAB_DATABASE_URL"] = str(db_target)
    else:
        env["ORDERLAB_DB_PATH"] = str(db_target)

    log_dir = ROOT / "reports" / "stage-7"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = (log_dir / f"pytest-server-{db_backend}.log").open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "app"],
        cwd=ROOT,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 20.0
        session = requests.Session()
        session.trust_env = False
        try:
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    log_file.flush()
                    raise RuntimeError(f"Uvicorn exited early with code {proc.returncode}")
                try:
                    r = session.get(f"{url}/health", timeout=1.5)
                    if r.status_code == 200 and r.json().get("status") == "ok":
                        break
                except requests.RequestException:
                    time.sleep(0.15)
            else:
                raise RuntimeError("Uvicorn server did not become healthy within 20s")
        finally:
            session.close()
        yield url
    finally:
        _stop_process(proc)
        log_file.close()


@pytest.fixture(autouse=True)
def reset_test_database(db_backend: str, db_engine, db_session_factory):
    """Reset disposable test data before each test so tests never depend on run order."""
    with db_engine.begin() as conn:
        if db_backend == "mysql":
            for tbl in TABLES_IN_DELETE_ORDER:
                conn.execute(text(f"DELETE FROM `{tbl}`"))
            for tbl in TABLES_IN_DELETE_ORDER:
                conn.execute(text(f"ALTER TABLE `{tbl}` AUTO_INCREMENT = 1"))
        else:
            for tbl in TABLES_IN_DELETE_ORDER:
                conn.execute(text(f"DELETE FROM {tbl}"))
            has_seq = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='sqlite_sequence'")
            ).first()
            if has_seq is not None:
                conn.execute(text("DELETE FROM sqlite_sequence"))
    with db_session_factory.begin() as session:
        seed_demo(session)


@pytest.fixture(autouse=True)
def skip_mysql_only_tests(request, db_backend: str):
    if request.node.get_closest_marker("mysql") and db_backend != "mysql":
        pytest.skip("Requires ORDERLAB_PYTEST_BACKEND=mysql")


@pytest.fixture()
def http_session():
    session = requests.Session()
    session.trust_env = False
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def login_as(base_url: str, http_session: requests.Session):
    def _login(username: str, password: str) -> str:
        resp = http_session.post(
            f"{base_url}/api/v1/auth/login",
            json={"username": username, "password": password},
            timeout=10,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["access_token"]

    return _login
