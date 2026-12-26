from typing import Literal

from pydantic import BaseModel


class RefundResponse(BaseModel):
    """One full local refund; the amount is positive and includes shipping."""

    id: int
    order_id: int
    amount_cents: int
    created_at: int
    currency: Literal["CNY"] = "CNY"
