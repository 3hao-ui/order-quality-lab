"""R01, R02, R10: Authentication, token hashing, session revocation, roles, and ownership."""
from __future__ import annotations

import hashlib

from sqlalchemy import text


def test_login_stores_sha256_hash_only_and_logout_revokes_single_session(
    base_url, http_session, login_as, db_engine
):
    token_1 = login_as("student_a", "Study-A-2027!")
    token_2 = login_as("student_a", "Study-A-2027!")
    assert token_1 != token_2

    expected_digest = hashlib.sha256(token_1.encode("ascii")).hexdigest()
    with db_engine.connect() as conn:
        hashes = [row[0] for row in conn.execute(text("SELECT token_hash FROM sessions")).all()]
    assert expected_digest in hashes
    assert token_1 not in hashes

    out_resp = http_session.post(
        f"{base_url}/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {token_1}"},
        timeout=10,
    )
    assert out_resp.status_code == 200
    assert out_resp.headers.get("Cache-Control") == "no-store"
    assert len(out_resp.headers.get("X-Request-ID", "")) == 32

    assert http_session.get(
        f"{base_url}/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token_1}"},
        timeout=10,
    ).status_code == 401
    assert http_session.get(
        f"{base_url}/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token_2}"},
        timeout=10,
    ).status_code == 200


def test_bad_credentials_and_role_isolation(base_url, http_session, login_as):
    for username, password in [
        ("student_a", "Wrong-Pass!"),
        ("no_such_user", "Study-A-2027!"),
    ]:
        r = http_session.post(
            f"{base_url}/api/v1/auth/login",
            json={"username": username, "password": password},
            timeout=10,
        )
        assert r.status_code == 401
        assert r.json()["message"] == "Invalid credentials"

    cust_token = login_as("student_a", "Study-A-2027!")
    admin_token = login_as("admin", "Study-Admin-2027!")

    for admin_path in ("/api/v1/admin/products", "/api/v1/admin/orders", "/api/v1/admin/reconciliation"):
        r = http_session.get(f"{base_url}{admin_path}", headers={"Authorization": f"Bearer {cust_token}"}, timeout=10)
        assert r.status_code == 403

    r_quote = http_session.post(
        f"{base_url}/api/v1/orders/quote",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"items": [{"product_id": 1, "quantity": 1}]},
        timeout=10,
    )
    assert r_quote.status_code == 403


def test_cross_user_order_access_and_mutations_return_404(base_url, http_session, login_as):
    token_a = login_as("student_a", "Study-A-2027!")
    token_b = login_as("student_b", "Study-B-2027!")

    created = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": "own-1"},
        json={"items": [{"product_id": 1, "quantity": 1}]},
        timeout=10,
    )
    assert created.status_code == 201
    oid = created.json()["id"]

    assert http_session.get(
        f"{base_url}/api/v1/orders/{oid}",
        headers={"Authorization": f"Bearer {token_b}"},
        timeout=10,
    ).status_code == 404

    for action in ("cancel", "pay", "refund"):
        assert http_session.post(
            f"{base_url}/api/v1/orders/{oid}/{action}",
            headers={"Authorization": f"Bearer {token_b}"},
            timeout=10,
        ).status_code == 404
