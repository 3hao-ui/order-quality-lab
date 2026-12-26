"""R06, R09: Atomic rollback, independent SQL reconciliation, anomaly fixtures, and UI smoke."""
from __future__ import annotations

from sqlalchemy import text


def test_multi_item_partial_stock_shortage_rolls_back_all(base_url, http_session, login_as, db_engine):
    token = login_as("student_a", "Study-A-2027!")
    r = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "rb-partial"},
        json={"items": [{"product_id": 1, "quantity": 4}, {"product_id": 4, "quantity": 1}]},
        timeout=10,
    )
    assert r.status_code == 409
    with db_engine.connect() as conn:
        assert conn.execute(text("SELECT stock FROM products WHERE id=1")).scalar_one() == 20
        assert conn.execute(text("SELECT COUNT(*) FROM orders")).scalar_one() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM order_items")).scalar_one() == 0
        assert conn.execute(text("SELECT COUNT(*) FROM audit_events")).scalar_one() == 0


def test_reconciliation_matches_independent_sql_and_detects_anomalies(
    base_url, http_session, login_as, db_engine
):
    token_a = login_as("student_a", "Study-A-2027!")
    token_admin = login_as("admin", "Study-Admin-2027!")
    cust_hdr = {"Authorization": f"Bearer {token_a}"}
    adm_hdr = {"Authorization": f"Bearer {token_admin}"}

    o_pend = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={**cust_hdr, "Idempotency-Key": "rec-1"},
        json={"items": [{"product_id": 1, "quantity": 1}]},
        timeout=10,
    ).json()
    o_canc = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={**cust_hdr, "Idempotency-Key": "rec-2"},
        json={"items": [{"product_id": 2, "quantity": 1}]},
        timeout=10,
    ).json()
    http_session.post(f"{base_url}/api/v1/orders/{o_canc['id']}/cancel", headers=cust_hdr, timeout=10)

    o_paid = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={**cust_hdr, "Idempotency-Key": "rec-3"},
        json={"items": [{"product_id": 3, "quantity": 1}]},
        timeout=10,
    ).json()
    http_session.post(f"{base_url}/api/v1/orders/{o_paid['id']}/pay", headers=cust_hdr, timeout=10)

    o_ref = http_session.post(
        f"{base_url}/api/v1/orders",
        headers={**cust_hdr, "Idempotency-Key": "rec-4"},
        json={"items": [{"product_id": 1, "quantity": 2}]},
        timeout=10,
    ).json()
    http_session.post(f"{base_url}/api/v1/orders/{o_ref['id']}/pay", headers=cust_hdr, timeout=10)
    http_session.post(f"{base_url}/api/v1/orders/{o_ref['id']}/refund", headers=cust_hdr, timeout=10)

    rec = http_session.get(f"{base_url}/api/v1/admin/reconciliation", headers=adm_hdr, timeout=10)
    assert rec.status_code == 200
    rec_json = rec.json()
    assert rec_json["consistent"] is True
    assert rec_json["anomalies"] == []

    # Independent SQL aggregation (same logic as sql/02-mysql-reconciliation.sql)
    with db_engine.connect() as conn:
        sql_row = conn.execute(text(
            "SELECT "
            "(SELECT COUNT(*) FROM payments), "
            "(SELECT COALESCE(SUM(amount_cents), 0) FROM payments), "
            "(SELECT COUNT(*) FROM refunds), "
            "(SELECT COALESCE(SUM(amount_cents), 0) FROM refunds)"
        )).one()
    p_cnt, p_sum, r_cnt, r_sum = (int(v) for v in sql_row)
    assert rec_json["flows"]["payments"] == {"count": p_cnt, "total_cents": p_sum}
    assert rec_json["flows"]["refunds"] == {"count": r_cnt, "total_cents": r_sum}
    assert rec_json["flows"]["net_paid_cents"] == p_sum - r_sum

    # Isolated anomaly fixture injection inside disposable test DB
    with db_engine.begin() as conn:
        conn.execute(text("DELETE FROM payments WHERE order_id=:id"), {"id": o_paid["id"]})
        conn.execute(text("UPDATE refunds SET amount_cents = amount_cents - 1 WHERE order_id=:id"), {"id": o_ref["id"]})
        conn.execute(
            text("INSERT INTO payments (order_id, amount_cents, created_at) VALUES (:id, 500, 1700000000)"),
            {"id": o_pend["id"]},
        )

    bad = http_session.get(f"{base_url}/api/v1/admin/reconciliation", headers=adm_hdr, timeout=10)
    assert bad.status_code == 200
    bad_json = bad.json()
    assert bad_json["consistent"] is False
    categories = {(a["category"], a["order_id"]) for a in bad_json["anomalies"]}
    assert categories == {
        ("missing_payment", o_paid["id"]),
        ("refund_amount_mismatch", o_ref["id"]),
        ("unexpected_payment", o_pend["id"]),
    }


def test_demo_ui_assets_reachable(base_url, http_session):
    r_index = http_session.get(f"{base_url}/", timeout=10)
    assert r_index.status_code == 200
    assert "text/html" in r_index.headers.get("Content-Type", "")
    assert "Order Quality Lab" in r_index.text

    r_js = http_session.get(f"{base_url}/static/app.js", timeout=10)
    assert r_js.status_code == 200
    r_404 = http_session.get(f"{base_url}/not-found", timeout=10)
    assert r_404.status_code == 404
    assert r_404.json()["code"] == "HTTP_404"
