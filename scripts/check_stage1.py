"""Repeatable real-HTTP smoke verification. No pytest or running server required."""
import json
import os
import platform
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports" / "stage-1"
HTTP = build_opener(ProxyHandler({}))
BASE_ENV = {**os.environ, "PYTHONUTF8": "1", "ORDERLAB_LOG_LEVEL": "INFO"}
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def call(port, path, method="GET"):
    request = Request(f"http://127.0.0.1:{port}{path}", method=method)
    try:
        response = HTTP.open(request, timeout=2)
    except HTTPError as error:
        response = error
    with response:
        return response.status, dict(response.headers), response.read()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def launch(port, log_file):
    process = subprocess.Popen(
        [sys.executable, "-m", "app"], cwd=ROOT,
        env={**BASE_ENV, "ORDERLAB_PORT": str(port)},
        stdout=log_file, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
    )
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Server exited with {process.returncode}; inspect server.log")
            try:
                if call(port, "/health")[0] == 200:
                    return process
            except (URLError, OSError):
                pass
            time.sleep(0.1)
        raise TimeoutError("Server did not become ready within 15 seconds")
    except BaseException:
        stop(process)
        raise


def stop(process):
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def main():
    REPORTS.mkdir(parents=True, exist_ok=True)
    result = {"started_at_utc": datetime.now(timezone.utc).isoformat(),
              "python": sys.version, "platform": platform.platform(), "checks": []}
    # Write an incomplete report first so an interrupted run cannot look like a previous success.
    (REPORTS / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    passed = result["checks"]
    try:
        port = free_port()
        with (REPORTS / "server.log").open("w", encoding="utf-8") as log_file:
            process = launch(port, log_file)
            try:
                code, headers, body = call(port, "/health?token=stage1-private-marker")
                assert code == 200
                assert json.loads(body) == {"status": "ok", "service": "order-quality-lab", "version": "0.1.0"}
                request_id = headers["x-request-id"]
                assert len(request_id) == 32
                passed.append("health_200_with_request_id")

                code, _, body = call(port, "/openapi.json")
                assert code == 200 and "/health" in json.loads(body)["paths"]
                code, _, body = call(port, "/docs")
                assert code == 200 and b"swagger" in body.lower()
                passed.append("openapi_and_docs_http")

                for path, method, expected in [("/not-found", "GET", 404), ("/health", "POST", 405)]:
                    code, error_headers, body = call(port, path, method)
                    payload = json.loads(body)
                    assert code == expected and payload["code"] == f"HTTP_{expected}"
                    assert payload["request_id"] == error_headers["x-request-id"]
                    if expected == 405:
                        assert "GET" in error_headers["allow"]
                    passed.append(f"http_{expected}_with_matching_request_id")
            finally:
                stop(process)

        text = (REPORTS / "server.log").read_text(encoding="utf-8")
        records = [json.loads(line) for line in text.splitlines() if line.startswith("{")]
        assert any(item.get("request_id") == request_id and item.get("status") == 200 for item in records)
        assert "stage1-private-marker" not in text
        passed.append("request_log_correlated_and_query_omitted")

        with (REPORTS / "restart.log").open("w", encoding="utf-8") as log_file:
            process = launch(port, log_file)
            stop(process)
        passed.append("stop_and_restart_same_port")

        for variable, value in [("ORDERLAB_PORT", "abc"), ("ORDERLAB_PORT", "0"),
                                ("ORDERLAB_PORT", "65536"), ("ORDERLAB_LOG_LEVEL", "wrong")]:
            env = {**BASE_ENV, "ORDERLAB_PORT": str(port), variable: value}
            completed = subprocess.run([sys.executable, "-m", "app"], cwd=ROOT, env=env,
                                       capture_output=True, timeout=10, creationflags=NO_WINDOW)
            assert completed.returncode == 2 and b"Configuration error:" in completed.stderr
        passed.append("invalid_configuration_rejected_4_cases")

        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen(1)
            occupied_port = occupied.getsockname()[1]
            completed = subprocess.run(
                [sys.executable, "-m", "app"], cwd=ROOT,
                env={**BASE_ENV, "ORDERLAB_PORT": str(occupied_port)},
                capture_output=True, timeout=10, creationflags=NO_WINDOW)
            assert completed.returncode != 0
            assert b"Startup failed." in completed.stderr
            (REPORTS / "occupied-port.txt").write_bytes(completed.stdout + completed.stderr)
        passed.append("occupied_port_exits_with_explanation")
        result["status"] = "passed"
    except Exception as error:
        result["status"] = "failed"
        result["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        result["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        (REPORTS / "verification.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"Stage 1: {result.get('status', 'interrupted')}; {len(passed)} checks passed.")
        print(f"Report: {REPORTS / 'verification.json'}")


if __name__ == "__main__":
    main()
