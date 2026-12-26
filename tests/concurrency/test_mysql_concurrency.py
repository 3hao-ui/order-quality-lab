"""R08: Real MySQL 8 InnoDB concurrency races (requires ORDERLAB_PYTEST_BACKEND=mysql)."""
from __future__ import annotations

import threading

import pytest
import requests
from sqlalchemy import text

from app.models import Product

pytestmark = pytest.mark.mysql


def _barrier_run(count: int, fn):
    barrier = threading.Barrier(count)
    results = [None] * count
    errors = []

    def worker(idx: int):
        session = requests.Session()
        session.trust_env = False
        try:
            barrier.wait(timeout=10)
            results[idx] = fn(idx, session)
        except BaseException as exc:
            errors.append((idx, repr(exc)))
        finally:
            session.close()

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == [], f"Thread failures: {errors}"
    return results


def test_concurrent_same_idempotency_key_creates_single_order(base_url, login_as, db_engine):
    token = login_as("student_a", "Study-A-2027!")
    results = _barrier_run(
        6,
        lambda _i, s: s.post(
            f"{base_url}/api/v1/orders",
            headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "pytest-race-same"},
            json={"items": [{"product_id": 1, "quantity": 2}]},
            timeout=15,
        ),
    )
    statuses = [r.status_code for r in results]
    assert statuses.count(201) == 1
    assert all(st in (200, 201) for st in statuses)
    assert len({r.json()["id"] for r in results}) == 1
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT stock FROM products WHERE id=1")).scalar_one() == 18
        assert conn.execute(text("SELECT COUNT(*) FROM orders")).scalar_one() == 1


def test_concurrent_last_stock_race_permits_single_winner(base_url, login_as, db_engine, db_session_factory):
    with db_session_factory.begin() as session:
        session.get(Product, 6).stock = 1

    token_a = login_as("student_a", "Study-A-2027!")
    token_b = login_as("student_b", "Study-B-2027!")
    results = _barrier_run(
        6,
        lambda i, s: s.post(
            f"{base_url}/api/v1/orders",
            headers={
                "Authorization": f"Bearer {token_a if i % 2 == 0 else token_b}",
                "Idempotency-Key": f"pytest-last-{i}",
            },
            json={"items": [{"product_id": 6, "quantity": 1}]},
            timeout=15,
        ),
    )
    statuses = [r.status_code for r in results]
    assert statuses.count(201) == 1
    assert statuses.count(409) == 5
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT stock FROM products WHERE id=6")).scalar_one() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM orders")).scalar_one() == 1


def test_concurrent_pay_vs_pay_and_pay_vs_cancel(base_url, http_session, login_as, db_engine):
    token = login_as("student_a", "Study-A-2027!")
    hdrs = {"Authorization": f"Bearer {token}"}

    o1 = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={**hdrs, "Idempotency-Key": "pytest-pp"},
        json={"items": [{"product_id": 2, "quantity": 1}]},
        timeout=10,
    ).json()
    pay_res = _barrier_run(
        6, lambda _i, s: s.post(f"{base_url}/api/v1/orders/{o1['id']}/pay", headers=hdrs, timeout=15)
    )
    assert all(r.status_code == 200 for r in pay_res)
    assert len({r.json()["id"] for r in pay_res}) == 1

    o2 = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={**hdrs, "Idempotency-Key": "pytest-pc"},
        json={"items": [{"product_id": 3, "quantity": 2}]},
        timeout=10,
    ).json()
    _barrier_run(
        6,
        lambda i, s: s.post(
            f"{base_url}/api/v1/orders/{o2['id']}/{'pay' if i % 2 == 0 else 'cancel'}",
            headers=hdrs,
            timeout=15,
        ),
    )
    with db_engine.connect() as conn:
        status = conn.execute(text("SELECT status FROM orders WHERE id=:id"), {"id": o2["id"]}).scalar_one()
        p_cnt = conn.execute(text("SELECT COUNT(*) FROM payments WHERE order_id=:id"), {"id": o2["id"]}).scalar_one()
        stock_p3 = conn.execute(text("SELECT stock FROM products WHERE id=3")).scalar_one()
    assert status in ("paid", "cancelled")
    assert (p_cnt, stock_p3) == ((1, 8) if status == "paid" else (0, 10))


def test_concurrent_refund_vs_refund_and_refund_vs_pay(base_url, http_session, login_as, db_engine):
    token = login_as("student_b", "Study-B-2027!")
    hdrs = {"Authorization": f"Bearer {token}"}

    o1 = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={**hdrs, "Idempotency-Key": "pytest-rr"},
        json={"items": [{"product_id": 1, "quantity": 3}]},
        timeout=10,
    ).json()
    assert http_session.post(f"{base_url}/api/v1/orders/{o1['id']}/pay", headers=hdrs, timeout=10).status_code == 200

    ref_res = _barrier_run(
        6, lambda _i, s: s.post(f"{base_url}/api/v1/orders/{o1['id']}/refund", headers=hdrs, timeout=15)
    )
    assert all(r.status_code == 200 for r in ref_res)
    assert len({r.json()["id"] for r in ref_res}) == 1
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM refunds WHERE order_id=:id"), {"id": o1["id"]}).scalar_one() == 1
        assert conn.execute(text("SELECT stock FROM products WHERE id=1")).scalar_one() == 20

    o2 = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={**hdrs, "Idempotency-Key": "pytest-rp"},
        json={"items": [{"product_id": 2, "quantity": 4}]},
        timeout=10,
    ).json()
    assert http_session.post(f"{base_url}/api/v1/orders/{o2['id']}/pay", headers=hdrs, timeout=10).status_code == 200
    _barrier_run(
        6,
        lambda i, s: s.post(
            f"{base_url}/api/v1/orders/{o2['id']}/{'refund' if i % 2 == 0 else 'pay'}",
            headers=hdrs,
            timeout=15,
        ),
    )
    with db_engine.connect() as conn:
        st = conn.execute(text("SELECT status FROM orders WHERE id=:id"), {"id": o2["id"]}).scalar_one()
        p_cnt = conn.execute(text("SELECT COUNT(*) FROM payments WHERE order_id=:id"), {"id": o2["id"]}).scalar_one()
        r_cnt = conn.execute(text("SELECT COUNT(*) FROM refunds WHERE order_id=:id"), {"id": o2["id"]}).scalar_one()
        stock_p2 = conn.execute(text("SELECT stock FROM products WHERE id=2")).scalar_one()
    assert (st, p_cnt, r_cnt, stock_p2) == ("refunded", 1, 1, 30)
