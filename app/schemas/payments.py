from typing import Literal

from pydantic import BaseModel


class PaymentResponse(BaseModel):
    """One successful local simulation; no external money movement."""

    id: int
    order_id: int
    amount_cents: int
    created_at: int
    currency: Literal["CNY"] = "CNY"
