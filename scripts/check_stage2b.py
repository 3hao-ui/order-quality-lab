"""Real HTTP authentication/catalog checks using one disposable SQLite database.

Run with the project Python. No existing server, external services, or new test
dependencies are needed. Raw server logs and session tokens stay in a temporary
directory and are removed even when a check fails.
"""
import gc
import hashlib
import json
import os
import platform
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import inspect, text

from app.db.migrate import upgrade
from app.db.seed import DEMO_PRODUCTS, DEMO_USERS, seed_demo
from app.db.session import make_engine, make_session_factory

REPORTS = ROOT / "reports" / "stage-2b"
HTTP = build_opener(ProxyHandler({}))
UNSET = object()
SENSITIVE = {password for _, password, _ in DEMO_USERS}
SENSITIVE.update({"stage2b-private-body-marker", "stage2b-private-query-marker",
                  "stage2b-private-client-id", "stage2b-wrong-password"})


def redact(value):
    for secret in sorted(SENSITIVE, key=len, reverse=True):
        if secret:
            value = value.replace(secret, "[REDACTED]")
    return value


def call(port, path, method="GET", payload=UNSET, headers=None, raw=None):
    request_headers = dict(headers or {})
    body = raw
    if payload is not UNSET:
        body = json.dumps(payload).encode("utf-8")
    if body is not None:
        request_headers["Content-Type"] = "application/json"
    request = Request(f"http://127.0.0.1:{port}{path}", data=body,
                      headers=request_headers, method=method)
    try:
        response = HTTP.open(request, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        result = response.read()
        try:
            decoded = json.loads(result)
        except (ValueError, UnicodeDecodeError):
            raise AssertionError("HTTP response must contain valid JSON") from None
        if isinstance(decoded, dict) and isinstance(decoded.get("access_token"), str):
            SENSITIVE.add(decoded["access_token"])
        return response.status, {key.lower(): value for key, value in response.headers.items()}, decoded


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stop(process):
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def launch(port, database_path, log_file):
    # An inherited ORDERLAB_DB_PATH must never select the learner's database.
    env = {key: value for key, value in os.environ.items() if not key.startswith("ORDERLAB_")}
    env.update(PYTHONUTF8="1", ORDERLAB_PORT=str(port), ORDERLAB_LOG_LEVEL="INFO",
               ORDERLAB_DB_PATH=str(database_path))
    process = subprocess.Popen(
        [sys.executable, "-m", "app"], cwd=ROOT, env=env,
        stdout=log_file, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Test server exited with code {process.returncode}")
            try:
                if call(port, "/health")[0] == 200:
                    return process
            except (URLError, OSError):
                pass
            time.sleep(0.1)
        raise TimeoutError("Test server did not become ready within 15 seconds")
    except BaseException:
        stop(process)
        raise


class IdentityCatalogChecks(unittest.TestCase):
    @classmethod
    def cleanup_temporary(cls):
        # SQLite/SQLAlchemy exception cycles can delay Windows handle release.
        for attempt in range(4):
            gc.collect()
            try:
                cls.temporary.cleanup()
                return
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.1)

    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="orderlab-auth-http-")
        cls.addClassCleanup(cls.cleanup_temporary)
        cls.path = (Path(cls.temporary.name) / "isolated.sqlite3").resolve()
        if cls.path.parent != Path(cls.temporary.name).resolve():
            raise RuntimeError("Refusing to use a database outside the disposable directory")
        upgrade(cls.path)
        cls.engine = make_engine(cls.path)
        cls.addClassCleanup(cls.engine.dispose)
        with make_session_factory(cls.engine).begin() as session:
            seed_demo(session)
        cls.port = free_port()
        cls.log_path = Path(cls.temporary.name) / "server.log"
        cls.log_file = cls.log_path.open("w", encoding="utf-8")
        cls.addClassCleanup(cls.log_file.close)
        cls.process = None
        cls.addClassCleanup(lambda: stop(cls.process))
        cls.observed_requests = {}
        cls.process = launch(cls.port, cls.path, cls.log_file)

    def setUp(self):
        with self.engine.begin() as connection:
            connection.execute(text("DELETE FROM sessions"))
            connection.execute(text("UPDATE users SET active=1"))

    def request(self, path, method="GET", payload=UNSET, token=None, headers=None, raw=None):
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["Authorization"] = f"Bearer {token}"
        code, response_headers, body = call(self.port, path, method, payload, request_headers, raw)
        if path.startswith("/api/v1/auth/"):
            self.assertEqual(response_headers.get("cache-control"), "no-store")
        request_id = response_headers.get("x-request-id", "")
        self.assertRegex(request_id, r"^[0-9a-f]{32}$")
        self.observed_requests[request_id] = code
        return code, response_headers, body

    def error(self, response, status):
        code, headers, body = response
        self.assertEqual(code, status)
        self.assertIsInstance(body, dict)
        expected_fields = {"code", "message", "request_id"}
        if status == 422:
            expected_fields.add("fields")
        self.assertEqual(set(body), expected_fields)
        self.assertEqual(body["code"], "VALIDATION_ERROR" if status == 422 else f"HTTP_{status}")
        self.assertIsInstance(body["code"], str)
        self.assertTrue(body["code"])
        self.assertIsInstance(body["message"], str)
        self.assertTrue(body["message"])
        self.assertEqual(body["request_id"], headers["x-request-id"])
        if status == 401:
            self.assertEqual(headers.get("www-authenticate"), "Bearer")
        serialized = json.dumps(body)
        self.assertTrue(all(secret not in serialized for secret in SENSITIVE),
                        "An error response exposed a request secret")
        if status == 422:
            self.assertIsInstance(body["fields"], list)
            self.assertTrue(body["fields"])
            for field in body["fields"]:
                self.assertEqual(set(field), {"loc", "type", "message"})
        else:
            self.assertNotIn('"password"', serialized)
        self.assertNotIn('"access_token"', serialized)
        self.assertNotIn('"input"', serialized)
        return body

    def login(self, username="student_a", password="Study-A-2027!"):
        before = int(time.time())
        code, _, body = self.request("/api/v1/auth/login", "POST",
                                    {"username": username, "password": password})
        after = int(time.time())
        self.assertEqual(code, 200)
        self.assertEqual(set(body), {"access_token", "token_type", "expires_in", "user"})
        self.assertEqual(body["token_type"], "bearer")
        self.assertEqual(body["expires_in"], 86400)
        self.assertIs(type(body["expires_in"]), int)
        token = body["access_token"]
        self.assertTrue(isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is not None,
                        "Access token must contain 43 URL-safe characters")
        self.assertEqual(set(body["user"]), {"id", "username", "role"})
        self.assertIs(type(body["user"]["id"]), int)
        self.assertEqual(body["user"]["username"], username)
        with self.engine.connect() as connection:
            row = connection.execute(text(
                "SELECT user_id, token_hash, expires_at, revoked_at FROM sessions WHERE token_hash=:hash"
            ), {"hash": hashlib.sha256(token.encode()).hexdigest()}).mappings().one()
        self.assertEqual(row["user_id"], body["user"]["id"])
        self.assertIs(type(row["expires_at"]), int)
        self.assertTrue(before + 86400 <= row["expires_at"] <= after + 86400,
                        "Session expiry must be 24 hours from login in UTC Unix seconds")
        self.assertIsNone(row["revoked_at"])
        return token, body["user"]

    def mutate_session(self, token, column, value):
        self.assertIn(column, {"expires_at", "revoked_at"})
        with self.engine.begin() as connection:
            result = connection.execute(text(f"UPDATE sessions SET {column}=:value WHERE token_hash=:hash"),
                                        {"value": value, "hash": hashlib.sha256(token.encode()).hexdigest()})
            self.assertEqual(result.rowcount, 1)

    def test_01_login_roles_random_tokens_and_hash_only_storage(self):
        tokens = []
        for username, password, role in DEMO_USERS:
            with self.subTest(user=username):
                token, user = self.login(username, password)
                tokens.append(token)
                self.assertEqual(user["role"], role)
        tokens.append(self.login()[0])
        self.assertEqual(len(set(tokens)), 4)
        columns = {column["name"]: column for column in inspect(self.engine).get_columns("sessions")}
        self.assertEqual(set(columns), {"id", "user_id", "token_hash", "expires_at", "revoked_at"})
        self.assertEqual(str(columns["expires_at"]["type"]).upper(), "BIGINT")
        self.assertTrue(columns["revoked_at"]["nullable"])
        with self.engine.connect() as connection:
            hashes = connection.execute(text("SELECT token_hash FROM sessions")).scalars().all()
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes))
        self.assertEqual(set(hashes), {hashlib.sha256(token.encode()).hexdigest() for token in tokens})
        # Inspect every SQLite file (including a possible WAL), without reporting bytes.
        database_bytes = b"".join(path.read_bytes() for path in self.path.parent.glob("isolated.sqlite3*"))
        self.assertTrue(all(token.encode() not in database_bytes for token in tokens),
                        "A raw access token was persisted in SQLite")

    def test_02_login_strict_schema_and_safe_validation(self):
        good = {"username": "student_a", "password": "Study-A-2027!"}
        invalid = [
            ("empty-object", {}), ("null-body", None), ("array-body", []),
            ("missing-username", {"password": good["password"]}),
            ("missing-password", {"username": good["username"]}),
            ("extra-field", {**good, "extra": "stage2b-private-body-marker"}),
        ]
        for field, limit in (("username", 64), ("password", 128)):
            for label, value in (("empty", ""), ("null", None), ("number", 123),
                                 ("boolean", True), ("list", []), ("object", {}),
                                 ("too-long", "x" * (limit + 1))):
                invalid.append((f"{field}-{label}", {**good, field: value}))
        for label, payload in invalid:
            with self.subTest(case=label):
                self.error(self.request("/api/v1/auth/login", "POST", payload), 422)
        self.error(self.request("/api/v1/auth/login", "POST",
                                raw=b'{"password":"stage2b-private-body-marker",'), 422)
        # Legal endpoints of both length ranges reach authentication, not validation.
        for username, password in (("x", "x"), ("x" * 64, "x" * 128)):
            self.error(self.request("/api/v1/auth/login", "POST",
                                    {"username": username, "password": password}), 401)
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT COUNT(*) FROM sessions")), 0)

    def test_03_bad_unknown_and_disabled_login_are_indistinguishable(self):
        failures = []
        for username, password in (("student_a", "stage2b-wrong-password"),
                                   ("no-such-user", "stage2b-wrong-password")):
            body = self.error(self.request("/api/v1/auth/login", "POST",
                                           {"username": username, "password": password}), 401)
            failures.append((body["code"], body["message"]))
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE users SET active=0 WHERE username='student_a'"))
        body = self.error(self.request("/api/v1/auth/login", "POST",
                                       {"username": "student_a", "password": "Study-A-2027!"}), 401)
        failures.append((body["code"], body["message"]))
        self.assertEqual(len(set(failures)), 1)

    def test_04_me_returns_authenticated_identity_for_both_roles(self):
        for username, password, _ in (DEMO_USERS[0], DEMO_USERS[2]):
            token, identity = self.login(username, password)
            code, _, body = self.request("/api/v1/auth/me", token=token)
            self.assertEqual(code, 200)
            self.assertEqual(body, identity)

    def test_05_missing_malformed_and_invalid_bearer_are_unauthorized(self):
        token, _ = self.login()
        absent_token = "z" * 43
        SENSITIVE.add(absent_token)
        for label, authorization in (
            ("missing", None), ("empty", ""), ("basic", "Basic invalid"),
            ("no-value", "Bearer"), ("invalid", "Bearer invalid"),
            ("well-formed-but-absent", f"Bearer {absent_token}"),
            ("extra-part", f"Bearer {token} extra"), ("wrong-scheme", f"Token {token}"),
        ):
            with self.subTest(case=label):
                headers = {} if authorization is None else {"Authorization": authorization}
                for path, method in (("/api/v1/auth/me", "GET"), ("/api/v1/auth/logout", "POST"),
                                     ("/api/v1/admin/products", "GET")):
                    self.error(self.request(path, method, headers=headers), 401)

    def test_06_logout_revokes_only_the_current_session(self):
        first, _ = self.login()
        second, _ = self.login()
        before = int(time.time())
        code, _, body = self.request("/api/v1/auth/logout", "POST", token=first)
        self.assertEqual(code, 200)
        self.assertEqual(body, {"message": "Logged out"})
        after = int(time.time())
        with self.engine.connect() as connection:
            rows = dict(connection.execute(text("SELECT token_hash, revoked_at FROM sessions")).all())
        revoked = rows[hashlib.sha256(first.encode()).hexdigest()]
        self.assertIs(type(revoked), int)
        self.assertTrue(before <= revoked <= after)
        self.assertIsNone(rows[hashlib.sha256(second.encode()).hexdigest()])
        self.error(self.request("/api/v1/auth/me", token=first), 401)
        self.error(self.request("/api/v1/auth/logout", "POST", token=first), 401)
        self.assertEqual(self.request("/api/v1/auth/me", token=second)[0], 200)

    def test_07_expiration_uses_real_utc_seconds_including_equality(self):
        token, _ = self.login()
        self.mutate_session(token, "expires_at", int(time.time()) + 60)
        self.assertEqual(self.request("/api/v1/auth/me", token=token)[0], 200)
        self.mutate_session(token, "expires_at", int(time.time()) - 1)
        self.error(self.request("/api/v1/auth/me", token=token), 401)
        # Retry only if the wall clock rolls over: the successful observation must
        # start and finish in the same second as expires_at, exercising <= exactly.
        equality_observed = False
        for _ in range(5):
            while time.time() % 1 > 0.5:
                time.sleep(0.01)
            now = int(time.time())
            self.mutate_session(token, "expires_at", now)
            response = self.request("/api/v1/auth/me", token=token)
            if int(time.time()) == now:
                self.error(response, 401)
                equality_observed = True
                break
        self.assertTrue(equality_observed, "Could not observe the exact real-time expiry boundary")

    def test_08_revoked_and_disabled_sessions_are_rejected_immediately(self):
        token, _ = self.login()
        self.mutate_session(token, "revoked_at", int(time.time()))
        self.error(self.request("/api/v1/auth/me", token=token), 401)
        token, _ = self.login()
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE users SET active=0 WHERE username='student_a'"))
        self.error(self.request("/api/v1/auth/me", token=token), 401)
        self.error(self.request("/api/v1/auth/logout", "POST", token=token), 401)
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE users SET active=1 WHERE username='student_a'"))
        self.assertEqual(self.request("/api/v1/auth/me", token=token)[0], 200)

    def expected_products(self, active_only):
        return [{"id": product_id, "name": name, "price_cents": price, "stock": stock, "active": active}
                for product_id, name, price, stock, active in DEMO_PRODUCTS if active or not active_only]

    def assert_products(self, response, active_only):
        code, _, body = response
        self.assertEqual(code, 200)
        self.assertEqual(body, {"items": self.expected_products(active_only)})
        for item in body["items"]:
            for field in ("id", "price_cents", "stock"):
                self.assertIs(type(item[field]), int)
            self.assertIs(type(item["active"]), bool)
        return body["items"]

    def test_09_public_catalog_includes_zero_stock_and_excludes_inactive(self):
        items = self.assert_products(self.request("/api/v1/products"), active_only=True)
        self.assertEqual([item["id"] for item in items], [1, 2, 3, 4, 6])
        self.assertEqual(next(item for item in items if item["id"] == 4)["stock"], 0)

    def test_10_admin_catalog_enforces_role_and_lists_inactive(self):
        self.error(self.request("/api/v1/admin/products"), 401)
        customer, _ = self.login()
        self.error(self.request("/api/v1/admin/products", token=customer), 403)
        administrator, _ = self.login("admin", "Study-Admin-2027!")
        items = self.assert_products(self.request("/api/v1/admin/products", token=administrator),
                                     active_only=False)
        self.assertEqual([item["id"] for item in items], [1, 2, 3, 4, 5, 6])
        self.assertFalse(items[4]["active"])

    def test_11_sessions_survive_a_real_server_restart(self):
        token, identity = self.login()
        cls = type(self)
        stop(cls.process)
        cls.process = None
        cls.process = launch(cls.port, cls.path, cls.log_file)
        code, _, body = self.request("/api/v1/auth/me", token=token)
        self.assertEqual(code, 200)
        self.assertEqual(body, identity)

    def test_12_openapi_bearer_and_correlated_logs_without_secrets(self):
        token, _ = self.login()
        self.request("/api/v1/auth/me", token=token,
                     headers={"X-Request-ID": "stage2b-private-client-id"})
        self.request("/health?token=stage2b-private-query-marker")
        self.error(self.request("/api/v1/auth/login", "POST",
                                {"username": "student_a", "password": "stage2b-private-body-marker"}), 401)
        code, _, document = self.request("/openapi.json")
        self.assertEqual(code, 200)
        schemes = document.get("components", {}).get("securitySchemes", {})
        bearer = {name for name, scheme in schemes.items()
                  if scheme.get("type") == "http" and scheme.get("scheme", "").lower() == "bearer"}
        self.assertTrue(bearer, "OpenAPI must declare HTTP Bearer authentication")
        self.assertIn("BearerToken", bearer)
        for path, method in (("/api/v1/auth/me", "get"), ("/api/v1/auth/logout", "post"),
                             ("/api/v1/admin/products", "get")):
            requirements = document["paths"][path][method].get("security", [])
            self.assertTrue(requirements and all(set(item) & bearer for item in requirements),
                            f"OpenAPI must require Bearer authentication for {method.upper()} {path}")
        for path, method in (("/api/v1/auth/login", "post"), ("/api/v1/products", "get")):
            self.assertFalse(document["paths"][path][method].get("security"))
        logs = self.log_path.read_text(encoding="utf-8")
        self.assertTrue(all(secret not in logs for secret in SENSITIVE), "Server logs exposed a request secret")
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
        "scope": "Real HTTP against a disposable SQLite database; no formal database changes, MySQL or concurrency claims.",
        "tests_run": 0, "passed": [], "failures": [],
    }
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(IdentityCatalogChecks))
        report.update(status="passed" if result.wasSuccessful() else "failed", tests_run=result.testsRun,
                      passed=result.passed,
                      failures=[{"test": test.id(), "traceback": redact(error)}
                                for test, error in result.failures + result.errors],
                      http_requests_observed=len(getattr(IdentityCatalogChecks, "observed_requests", {})))
    except BaseException as error:
        report.update(status="interrupted", error=redact(f"{type(error).__name__}: {error}"))
        raise
    finally:
        # unittest normally performs these cleanups; this also covers interruption.
        stop(getattr(IdentityCatalogChecks, "process", None))
        IdentityCatalogChecks.doClassCleanups()
        temporary = getattr(IdentityCatalogChecks, "temporary", None)
        report["temporary_directory_removed"] = temporary is not None and not Path(temporary.name).exists()
        report["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        destination.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Stage 2b: {report['status']}; {len(report['passed'])}/{report['tests_run']} checks passed.")
        print(f"Report: {destination}")
    raise SystemExit(0 if report["status"] == "passed" else 1)


if __name__ == "__main__":
    main()
