"""Unit and parameterized boundary checks (independent of app pricing logic)."""
from __future__ import annotations

import os
from unittest.mock import patch

import pytest
from sqlalchemy.exc import OperationalError

from app.core.config import load_settings, safe_database_label
from app.db.errors import is_db_busy
from app.models import Product


# Independent hand-calculated expectations (never computed via app.services.pricing):
# - Discount rule: subtotal >= 20000 -> -2000 once
# - Shipping rule: (subtotal - discount) >= 9900 -> 0 else 1000
@pytest.mark.parametrize(
    "unit_price, quantity, exp_subtotal, exp_discount, exp_shipping, exp_total",
    [
        (1, 1, 1, 0, 1000, 1001),
        (9899, 1, 9899, 0, 1000, 10899),
        (9900, 1, 9900, 0, 0, 9900),
        (9901, 1, 9901, 0, 0, 9901),
        (19999, 1, 19999, 0, 0, 19999),
        (20000, 1, 20000, 2000, 0, 18000),
        (20001, 1, 20001, 2000, 0, 18001),
        (20000, 50, 1000000, 2000, 0, 998000),
    ],
)
def test_quote_hand_calculated_boundaries(
    base_url,
    http_session,
    login_as,
    db_session_factory,
    unit_price,
    quantity,
    exp_subtotal,
    exp_discount,
    exp_shipping,
    exp_total,
):
    with db_session_factory.begin() as session:
        session.add(Product(id=200, name="边界夹具商品", price_cents=unit_price, stock=99, active=True))

    token = login_as("student_a", "Study-A-2027!")
    resp = http_session.post(
        f"{base_url}/api/v1/orders/quote",
        headers={"Authorization": f"Bearer {token}"},
        json={"items": [{"product_id": 200, "quantity": quantity}]},
        timeout=10,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["subtotal_cents"] == exp_subtotal
    assert body["discount_cents"] == exp_discount
    assert body["shipping_cents"] == exp_shipping
    assert body["total_cents"] == exp_total


def test_config_redacts_mysql_password_and_rejects_bad_urls():
    with patch.dict(
        os.environ,
        {"ORDERLAB_DATABASE_URL": "mysql+pymysql://orderlab:Secret-Pass!@127.0.0.1:3306/orderlab_test"},
        clear=True,
    ):
        settings = load_settings()
        assert settings.database_path is None
        label = safe_database_label(settings.database_url)
        assert "Secret-Pass!" not in label
        assert "mysql+pymysql://orderlab:***@127.0.0.1:3306/orderlab_test" == label

    for bad_url in ("   ", "postgresql://u:p@localhost/db", "mysql+pymysql:///missing_host"):
        with patch.dict(os.environ, {"ORDERLAB_DATABASE_URL": bad_url}, clear=True):
            with pytest.raises(ValueError):
                load_settings()


def test_is_db_busy_recognizes_lock_codes_only():
    class FakeOrig:
        def __init__(self, sqlite_code=None, args=()):
            self.sqlite_errorcode = sqlite_code
            self.args = args

    assert is_db_busy(OperationalError("stmt", {}, FakeOrig(sqlite_code=5))) is True
    assert is_db_busy(OperationalError("stmt", {}, FakeOrig(sqlite_code=517))) is True
    assert is_db_busy(OperationalError("stmt", {}, FakeOrig(args=(1205, "Lock wait timeout")))) is True
    assert is_db_busy(OperationalError("stmt", {}, FakeOrig(args=(1213, "Deadlock")))) is True
    assert is_db_busy(OperationalError("stmt", {}, FakeOrig(args=(1045, "Access denied")))) is False
