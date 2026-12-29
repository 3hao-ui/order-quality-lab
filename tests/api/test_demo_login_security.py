"""Security guard tests for the localhost-only demo quick-login endpoint."""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.services import identity


def test_demo_login_guards_and_short_ttl_revocation(base_url, http_session):
    # 1. Localhost demo-login issues a short-lived (900s) token and rejects extra fields with 422
    bad = http_session.post(
        f"{base_url}/api/v1/auth/demo-login",
        json={"account": "student_a", "password": "ignored"},
        timeout=10,
    )
    assert bad.status_code == 422

    ok = http_session.post(
        f"{base_url}/api/v1/auth/demo-login",
        json={"account": "admin"},
        timeout=10,
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["expires_in"] == 900
    assert body["user"]["role"] == "admin"
    assert ok.headers.get("Cache-Control") == "no-store"

    # 2. Ephemeral admin token works before logout and returns 401 after logout
    token = body["access_token"]
    hdr = {"Authorization": f"Bearer {token}"}
    assert http_session.get(f"{base_url}/api/v1/admin/reconciliation", headers=hdr, timeout=10).status_code == 200
    assert http_session.post(f"{base_url}/api/v1/auth/logout", headers=hdr, timeout=10).status_code == 200
    assert http_session.get(f"{base_url}/api/v1/admin/reconciliation", headers=hdr, timeout=10).status_code == 401


def test_demo_login_fail_closed_on_off_switch_production_and_remote_host(db_session_factory):
    with db_session_factory() as session:
        with patch.dict(os.environ, {"ORDERLAB_ENABLE_DEMO_LOGIN": "0"}, clear=False):
            with pytest.raises(HTTPException) as exc_off:
                identity.demo_login(session, "admin", client_host="127.0.0.1")
            assert exc_off.value.status_code == 403

        with patch.dict(os.environ, {"ORDERLAB_ENV": "production"}, clear=False):
            with pytest.raises(HTTPException) as exc_prod:
                identity.demo_login(session, "admin", client_host="127.0.0.1")
            assert exc_prod.value.status_code == 403

        with patch.dict(os.environ, {"ORDERLAB_ENV": "local-demo", "ORDERLAB_ENABLE_DEMO_LOGIN": "1"}, clear=False):
            with pytest.raises(HTTPException) as exc_remote:
                identity.demo_login(session, "admin", client_host="203.0.113.10")
            assert exc_remote.value.status_code == 403


def test_demo_login_public_demo_proxy_opt_in(db_session_factory):
    with db_session_factory() as session:
        # 1. public-demo without explicit ORDERLAB_DEMO_ALLOW_PROXY still blocks non-localhost
        with patch.dict(
            os.environ,
            {"ORDERLAB_ENV": "public-demo", "ORDERLAB_DEMO_ALLOW_PROXY": "0", "ORDERLAB_ENABLE_DEMO_LOGIN": "1"},
            clear=False,
        ):
            with pytest.raises(HTTPException) as exc_no_opt_in:
                identity.demo_login(session, "student_a", client_host="10.0.0.8")
            assert exc_no_opt_in.value.status_code == 403

        # 2. production overrides ORDERLAB_DEMO_ALLOW_PROXY=1 (fail-closed)
        with patch.dict(
            os.environ,
            {"ORDERLAB_ENV": "production", "ORDERLAB_DEMO_ALLOW_PROXY": "1", "ORDERLAB_ENABLE_DEMO_LOGIN": "1"},
            clear=False,
        ):
            with pytest.raises(HTTPException) as exc_prod:
                identity.demo_login(session, "student_a", client_host="10.0.0.8")
            assert exc_prod.value.status_code == 403

        # 3. off-switch overrides public-demo + ORDERLAB_DEMO_ALLOW_PROXY=1 (fail-closed)
        with patch.dict(
            os.environ,
            {"ORDERLAB_ENV": "public-demo", "ORDERLAB_DEMO_ALLOW_PROXY": "1", "ORDERLAB_ENABLE_DEMO_LOGIN": "0"},
            clear=False,
        ):
            with pytest.raises(HTTPException) as exc_off:
                identity.demo_login(session, "student_a", client_host="10.0.0.8")
            assert exc_off.value.status_code == 403

        # 4. Explicit dual opt-in allows reverse-proxy client host and issues a valid short-TTL token
        with patch.dict(
            os.environ,
            {"ORDERLAB_ENV": "public-demo", "ORDERLAB_DEMO_ALLOW_PROXY": "1", "ORDERLAB_ENABLE_DEMO_LOGIN": "1"},
            clear=False,
        ):
            token, user = identity.demo_login(session, "student_a", client_host="10.0.0.8")
            assert user.username == "student_a"
            assert identity.TOKEN_PATTERN.fullmatch(token) is not None
            current = identity.authenticate(session, token)
            assert current.user.username == "student_a"
            identity.logout(session, current)


def test_proxy_safe_token_header_fallback(base_url, http_session):
    login = http_session.post(
        f"{base_url}/api/v1/auth/demo-login",
        json={"account": "student_a"},
        timeout=10,
    )
    assert login.status_code == 200
    token = login.json()["access_token"]

    # 1. Only X-OrderLab-Token (simulates gateway stripping Authorization)
    r_only = http_session.get(
        f"{base_url}/api/v1/auth/me",
        headers={"X-OrderLab-Token": token},
        timeout=10,
    )
    assert r_only.status_code == 200
    assert r_only.json()["username"] == "student_a"

    # 2. X-OrderLab-Token takes precedence when Authorization is overwritten by gateway
    r_override = http_session.get(
        f"{base_url}/api/v1/auth/me",
        headers={
            "Authorization": "Bearer gateway-overwritten-token",
            "X-OrderLab-Token": token,
        },
        timeout=10,
    )
    assert r_override.status_code == 200
    assert r_override.json()["username"] == "student_a"

    # 3. Invalid X-OrderLab-Token fails with 401
    r_bad = http_session.get(
        f"{base_url}/api/v1/auth/me",
        headers={"X-OrderLab-Token": "invalid"},
        timeout=10,
    )
    assert r_bad.status_code == 401

    # 4. Logout via X-OrderLab-Token revokes the session
    r_out = http_session.post(
        f"{base_url}/api/v1/auth/logout",
        headers={"X-OrderLab-Token": token},
        timeout=10,
    )
    assert r_out.status_code == 200
    r_after = http_session.get(
        f"{base_url}/api/v1/auth/me",
        headers={"X-OrderLab-Token": token},
        timeout=10,
    )
    assert r_after.status_code == 401
