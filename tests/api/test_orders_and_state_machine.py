"""R03, R04, R05, R07: Strict input validation, idempotency, snapshots, and state machine."""
from __future__ import annotations

import pytest
from sqlalchemy import text

from app.models import Product


@pytest.mark.parametrize(
    "payload",
    [
        {"items": []},
        {"items": [{"product_id": True, "quantity": 1}]},
        {"items": [{"product_id": 1, "quantity": 1.5}]},
        {"items": [{"product_id": 1, "quantity": "2"}]},
        {"items": [{"product_id": 1, "quantity": 1}, {"product_id": 1, "quantity": 2}]},
        {"items": [{"product_id": 1, "quantity": 1, "unit_price_cents": 1}]},
    ],
)
def test_quote_rejects_invalid_inputs_with_422(base_url, http_session, login_as, payload):
    token = login_as("student_a", "Study-A-2027!")
    r = http_session.post(
        f"{base_url}/api/v1/orders/quote",
        headers={"Authorization": f"Bearer {token}"},
        json=payload,
        timeout=10,
    )
    assert r.status_code == 422
    assert r.json()["code"] == "VALIDATION_ERROR"


def test_idempotency_replay_conflict_cross_user_and_case_sensitivity(
    base_url, http_session, login_as, db_engine, db_session_factory
):
    token_a = login_as("student_a", "Study-A-2027!")
    token_b = login_as("student_b", "Study-B-2027!")

    # Missing/bad key -> 422
    assert http_session.post(
        f"{base_url}/api/v1/orders",
        headers={"Authorization": f"Bearer {token_a}"},
        json={"items": [{"product_id": 1, "quantity": 1}]},
        timeout=10,
    ).status_code == 422

    # First create -> 201
    r1 = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": "Key-A"},
        json={"items": [{"product_id": 1, "quantity": 2}]},
        timeout=10,
    )
    assert r1.status_code == 201
    o1 = r1.json()

    # Mutate product price/stock/name; replay must still return original snapshot & 200
    with db_session_factory.begin() as session:
        p1 = session.get(Product, 1)
        p1.name = "改名键盘"
        p1.price_cents = 55555
        p1.stock = 0

    r_replay = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": "Key-A"},
        json={"items": [{"product_id": 1, "quantity": 2}]},
        timeout=10,
    )
    assert r_replay.status_code == 200
    assert r_replay.json() == o1
    assert r_replay.json()["items"][0]["name"] == "标准键盘"
    assert r_replay.json()["items"][0]["unit_price_cents"] == 9900

    # Same key, different body -> 409
    assert http_session.post(
        f"{base_url}/api/v1/orders",
        headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": "Key-A"},
        json={"items": [{"product_id": 2, "quantity": 1}]},
        timeout=10,
    ).status_code == 409

    # Case-sensitive key ('key-a') and cross-user ('Key-A' by student_b) create separate orders
    r_case = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={"Authorization": f"Bearer {token_a}", "Idempotency-Key": "key-a"},
        json={"items": [{"product_id": 2, "quantity": 1}]},
        timeout=10,
    )
    r_other = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={"Authorization": f"Bearer {token_b}", "Idempotency-Key": "Key-A"},
        json={"items": [{"product_id": 2, "quantity": 1}]},
        timeout=10,
    )
    assert r_case.status_code == 201
    assert r_other.status_code == 201
    assert len({o1["id"], r_case.json()["id"], r_other.json()["id"]}) == 3

    with db_engine.connect() as conn:
        snap = conn.execute(
            text("SELECT name_snapshot, unit_price_cents, quantity FROM order_items WHERE order_id=:oid"),
            {"oid": o1["id"]},
        ).one()
        assert tuple(snap) == ("标准键盘", 9900, 2)


def test_state_machine_cancel_pay_and_full_refund(base_url, http_session, login_as, db_engine):
    token = login_as("student_a", "Study-A-2027!")
    hdrs = {"Authorization": f"Bearer {token}"}

    # Order 1: pending -> pay -> repeat pay -> cancel 409 -> refund -> repeat refund -> pay/cancel 409
    o1 = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={**hdrs, "Idempotency-Key": "sm-1"},
        json={"items": [{"product_id": 2, "quantity": 2}]},
        timeout=10,
    ).json()
    assert o1["total_cents"] == 10800  # 4900*2 + 1000 shipping

    p1 = http_session.post(f"{base_url}/api/v1/orders/{o1['id']}/pay", headers=hdrs, timeout=10)
    assert p1.status_code == 200
    assert p1.json()["amount_cents"] == 10800
    p1_rep = http_session.post(f"{base_url}/api/v1/orders/{o1['id']}/pay", headers=hdrs, timeout=10)
    assert p1_rep.status_code == 200
    assert p1_rep.json()["id"] == p1.json()["id"]
    assert http_session.post(f"{base_url}/api/v1/orders/{o1['id']}/cancel", headers=hdrs, timeout=10).status_code == 409

    rf1 = http_session.post(f"{base_url}/api/v1/orders/{o1['id']}/refund", headers=hdrs, timeout=10)
    assert rf1.status_code == 200
    assert rf1.json()["amount_cents"] == 10800
    rf1_rep = http_session.post(f"{base_url}/api/v1/orders/{o1['id']}/refund", headers=hdrs, timeout=10)
    assert rf1_rep.status_code == 200
    assert rf1_rep.json()["id"] == rf1.json()["id"]
    assert http_session.post(f"{base_url}/api/v1/orders/{o1['id']}/pay", headers=hdrs, timeout=10).status_code == 409
    assert http_session.post(f"{base_url}/api/v1/orders/{o1['id']}/cancel", headers=hdrs, timeout=10).status_code == 409

    # Order 2: pending -> cancel -> repeat cancel -> pay/refund 409
    o2 = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={**hdrs, "Idempotency-Key": "sm-2"},
        json={"items": [{"product_id": 1, "quantity": 3}]},
        timeout=10,
    ).json()
    c2 = http_session.post(f"{base_url}/api/v1/orders/{o2['id']}/cancel", headers=hdrs, timeout=10)
    assert c2.status_code == 200
    assert c2.json()["status"] == "cancelled"
    assert http_session.post(f"{base_url}/api/v1/orders/{o2['id']}/cancel", headers=hdrs, timeout=10).status_code == 200
    assert http_session.post(f"{base_url}/api/v1/orders/{o2['id']}/pay", headers=hdrs, timeout=10).status_code == 409
    assert http_session.post(f"{base_url}/api/v1/orders/{o2['id']}/refund", headers=hdrs, timeout=10).status_code == 409

    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT stock FROM products WHERE id=1")).scalar_one() == 20
        assert conn.execute(text("SELECT stock FROM products WHERE id=2")).scalar_one() == 30
        assert conn.execute(text("SELECT COUNT(*) FROM payments")).scalar_one() == 1
        assert conn.execute(text("SELECT COUNT(*) FROM refunds")).scalar_one() == 1
        events = conn.execute(text("SELECT event_type FROM audit_events ORDER BY id")).scalars().all()
        assert events == ["order_created", "order_paid", "order_refunded", "order_created", "order_cancelled"]
