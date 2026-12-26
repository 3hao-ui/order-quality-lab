"""Stage 6 verification for the same-server HTML/CSS/JS QA workbench UI."""
from __future__ import annotations

import gc
import http.client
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db.migrate import upgrade
from app.db.seed import seed_demo
from app.db.session import make_engine, make_session_factory

REPORTS = ROOT / "reports" / "stage-6"
WEB_DIR = ROOT / "app" / "web"
INDEX_HTML = WEB_DIR / "index.html"
STYLES_CSS = WEB_DIR / "static" / "styles.css"
APP_JS = WEB_DIR / "static" / "app.js"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def http_call(port: int, method: str, path: str, *, token: str | None = None,
              headers: dict[str, str] | None = None, body: object = None) -> tuple[int, dict[str, str], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    req_headers: dict[str, str] = {}
    if token is not None:
        req_headers["Authorization"] = f"Bearer {token}"
    if headers:
        req_headers.update(headers)
    payload: bytes | None = None
    if body is not None:
        payload = json.dumps(body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    try:
        conn.request(method, path, body=payload, headers=req_headers)
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, raw
    finally:
        conn.close()


class Stage6UiChecks(unittest.TestCase):
    temp_dir: tempfile.TemporaryDirectory
    db_path: Path
    port: int
    process: subprocess.Popen
    log_handle: object

    @classmethod
    def setUpClass(cls):
        REPORTS.mkdir(parents=True, exist_ok=True)
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="orderlab-ui-check-", dir=REPORTS)
        cls.db_path = Path(cls.temp_dir.name) / "ui-check.sqlite3"
        upgrade(cls.db_path)
        engine = make_engine(cls.db_path)
        try:
            factory = make_session_factory(engine)
            with factory.begin() as session:
                seed_demo(session)
        finally:
            engine.dispose()

        cls.port = free_port()
        env = {k: v for k, v in os.environ.items() if not k.startswith("ORDERLAB_")}
        env.update(ORDERLAB_PORT=str(cls.port), ORDERLAB_DB_PATH=str(cls.db_path), PYTHONUTF8="1")
        log_path = REPORTS / "server.log"
        cls.log_handle = open(log_path, "w", encoding="utf-8")
        cls.process = subprocess.Popen(
            [sys.executable, "-m", "app"],
            cwd=ROOT,
            env=env,
            stdout=cls.log_handle,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            if cls.process.poll() is not None:
                cls.log_handle.flush()
                raise RuntimeError(f"Server exited early: {log_path.read_text(encoding='utf-8', errors='replace')}")
            try:
                st, _, raw = http_call(cls.port, "GET", "/health")
                if st == 200 and json.loads(raw).get("status") == "ok":
                    break
            except OSError:
                time.sleep(0.15)
        else:
            stop_process(cls.process)
            raise RuntimeError("Server did not become healthy in time")

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "process"):
            stop_process(cls.process)
        if hasattr(cls, "log_handle") and cls.log_handle:
            cls.log_handle.close()
        for attempt in range(4):
            gc.collect()
            try:
                cls.temp_dir.cleanup()
                return
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.1)

    def test_01_static_assets_and_openapi_isolation(self):
        st, hdrs, html_raw = http_call(self.port, "GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("text/html", hdrs.get("content-type", ""))
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        self.assertEqual(len(hdrs.get("x-request-id", "")), 32)
        html_text = html_raw.decode("utf-8")
        for expected_id in ("login-form", "products-tbody", "quote-btn", "create-order-btn",
                            "customer-orders-tbody", "reconcile-summary", "inspector-list"):
            self.assertIn(expected_id, html_text)

        st_css, hdrs_css, css_raw = http_call(self.port, "GET", "/static/styles.css")
        self.assertEqual(st_css, 200)
        self.assertIn("text/css", hdrs_css.get("content-type", ""))
        self.assertGreater(len(css_raw), 200)

        st_js, hdrs_js, js_raw = http_call(self.port, "GET", "/static/app.js")
        self.assertEqual(st_js, 200)
        self.assertIn("javascript", hdrs_js.get("content-type", ""))
        self.assertGreater(len(js_raw), 500)

        st_oa, _, oa_raw = http_call(self.port, "GET", "/openapi.json")
        self.assertEqual(st_oa, 200)
        paths = json.loads(oa_raw)["paths"]
        self.assertNotIn("/", paths)
        self.assertNotIn("/static", paths)

        st_404, hdrs_404, raw_404 = http_call(self.port, "GET", "/not-found")
        self.assertEqual(st_404, 404)
        self.assertEqual(json.loads(raw_404)["code"], "HTTP_404")
        self.assertEqual(json.loads(raw_404)["request_id"], hdrs_404["x-request-id"])

    def test_02_ui_security_offline_and_beijing_time_audit(self):
        html_text = INDEX_HTML.read_text(encoding="utf-8")
        js_text = APP_JS.read_text(encoding="utf-8")
        css_text = STYLES_CSS.read_text(encoding="utf-8")

        # Zero external CDN links in HTML/CSS/JS
        for source in (html_text, js_text, css_text):
            self.assertNotRegex(source, r"https?://")

        # Token lives only in memory; no DOM XSS sinks or inline scripts
        self.assertNotRegex(html_text, r"<script(?![^>]*\bsrc=['\"]/static/app\.js['\"])[^>]*>")
        for forbidden in ("localStorage", "sessionStorage", "document.cookie",
                          "innerHTML", "outerHTML", "insertAdjacentHTML", "eval("):
            self.assertNotIn(forbidden, js_text)

        self.assertIn("Asia/Shanghai", js_text)
        self.assertIn("Bearer ${state.token}", js_text)
        self.assertIn("Idempotency-Key", js_text)
        # Ensure every HTML element ID referenced via $("...") in app.js exists in index.html
        referenced_ids = set(re.findall(r'\$\("([a-z0-9-]+)"\)', js_text))
        self.assertTrue(referenced_ids)
        for elem_id in referenced_ids:
            self.assertIn(f'id="{elem_id}"', html_text, f"Missing HTML id={elem_id!r}")

    def test_03_end_to_end_ui_api_flows_customer_and_admin(self):
        # 1) Anonymous catalog
        st, _, raw = http_call(self.port, "GET", "/api/v1/products")
        self.assertEqual(st, 200)
        products = json.loads(raw)["items"]
        self.assertEqual(len(products), 5)  # excludes inactive id=5

        # 2) Customer login & quote & create order + idempotent replay + conflict + pay + refund
        st, _, raw = http_call(self.port, "POST", "/api/v1/auth/login",
                               body={"username": "student_a", "password": "Study-A-2027!"})
        self.assertEqual(st, 200)
        token_a = json.loads(raw)["access_token"]

        st, _, raw = http_call(self.port, "POST", "/api/v1/orders/quote", token=token_a,
                               body={"items": [{"product_id": 1, "quantity": 2}]})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["total_cents"], 19800)

        st1, _, raw1 = http_call(self.port, "POST", "/api/v1/orders", token=token_a,
                                 headers={"Idempotency-Key": "ui-key-1"},
                                 body={"items": [{"product_id": 1, "quantity": 2}]})
        self.assertEqual(st1, 201)
        order_1 = json.loads(raw1)

        st_rep, _, raw_rep = http_call(self.port, "POST", "/api/v1/orders", token=token_a,
                                       headers={"Idempotency-Key": "ui-key-1"},
                                       body={"items": [{"product_id": 1, "quantity": 2}]})
        self.assertEqual(st_rep, 200)
        self.assertEqual(json.loads(raw_rep)["id"], order_1["id"])

        st_conf, _, _ = http_call(self.port, "POST", "/api/v1/orders", token=token_a,
                                  headers={"Idempotency-Key": "ui-key-1"},
                                  body={"items": [{"product_id": 2, "quantity": 1}]})
        self.assertEqual(st_conf, 409)

        # Customer blocked from admin reconciliation
        st_403, _, raw_403 = http_call(self.port, "GET", "/api/v1/admin/reconciliation", token=token_a)
        self.assertEqual(st_403, 403)
        self.assertEqual(json.loads(raw_403)["code"], "HTTP_403")

        # Pay & refund order 1; create & cancel order 2
        st_pay, _, _ = http_call(self.port, "POST", f"/api/v1/orders/{order_1['id']}/pay", token=token_a)
        self.assertEqual(st_pay, 200)
        st_ref, _, _ = http_call(self.port, "POST", f"/api/v1/orders/{order_1['id']}/refund", token=token_a)
        self.assertEqual(st_ref, 200)

        st2, _, raw2 = http_call(self.port, "POST", "/api/v1/orders", token=token_a,
                                 headers={"Idempotency-Key": "ui-key-2"},
                                 body={"items": [{"product_id": 2, "quantity": 1}]})
        self.assertEqual(st2, 201)
        order_2 = json.loads(raw2)
        st_canc, _, _ = http_call(self.port, "POST", f"/api/v1/orders/{order_2['id']}/cancel", token=token_a)
        self.assertEqual(st_canc, 200)

        # Customer lists & views detail
        st_list, _, raw_list = http_call(self.port, "GET", "/api/v1/orders?page=1&page_size=10", token=token_a)
        self.assertEqual(st_list, 200)
        self.assertEqual(json.loads(raw_list)["total"], 2)
        st_det, _, raw_det = http_call(self.port, "GET", f"/api/v1/orders/{order_1['id']}", token=token_a)
        self.assertEqual(st_det, 200)
        self.assertEqual(json.loads(raw_det)["status"], "refunded")

        # 3) Admin login -> admin products (includes inactive), admin orders, reconciliation
        st_adm, _, raw_adm = http_call(self.port, "POST", "/api/v1/auth/login",
                                       body={"username": "admin", "password": "Study-Admin-2027!"})
        self.assertEqual(st_adm, 200)
        token_admin = json.loads(raw_adm)["access_token"]

        st_ap, _, raw_ap = http_call(self.port, "GET", "/api/v1/admin/products", token=token_admin)
        self.assertEqual(st_ap, 200)
        self.assertEqual(len(json.loads(raw_ap)["items"]), 6)

        st_ao, _, raw_ao = http_call(self.port, "GET", "/api/v1/admin/orders?page=1&page_size=10", token=token_admin)
        self.assertEqual(st_ao, 200)
        self.assertEqual(json.loads(raw_ao)["total"], 2)

        st_rec, _, raw_rec = http_call(self.port, "GET", "/api/v1/admin/reconciliation", token=token_admin)
        self.assertEqual(st_rec, 200)
        rec = json.loads(raw_rec)
        self.assertTrue(rec["consistent"])
        self.assertEqual(rec["flows"]["net_paid_cents"], 0)

        # 4) Logout revokes session
        st_out, _, _ = http_call(self.port, "POST", "/api/v1/auth/logout", token=token_a)
        self.assertEqual(st_out, 200)
        st_me, _, _ = http_call(self.port, "GET", "/api/v1/auth/me", token=token_a)
        self.assertEqual(st_me, 401)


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
        "scope": "Stage 6 same-server HTML/CSS/JS demo UI hosting, static safety audit, and end-to-end API flow.",
    }
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Stage6UiChecks)
    result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(suite)
    report.update(
        status="passed" if result.wasSuccessful() else "failed",
        tests_run=result.testsRun,
        passed=result.passed,
        failures=[{"test": test.id(), "traceback": error} for test, error in result.failures + result.errors],
        finished_at_utc=datetime.now(timezone.utc).isoformat(),
    )
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Stage 6 UI: {report['status']}; {len(result.passed)}/{result.testsRun} checks passed.")
    raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
