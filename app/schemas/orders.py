from typing import Literal

from pydantic import BaseModel

from app.schemas.quote import QuoteRequest, QuotedItem


class CreateOrderRequest(QuoteRequest):
    """Same strict item contract as quoting; never accept client-supplied money."""


class OrderResponse(BaseModel):
    id: int
    user_id: int
    status: Literal["pending", "paid", "cancelled", "refunded"]
    created_at: int
    currency: Literal["CNY"] = "CNY"
    items: list[QuotedItem]
    subtotal_cents: int
    discount_cents: int
    shipping_cents: int
    total_cents: int


class OrderListResponse(BaseModel):
    items: list[OrderResponse]
    total: int
    page: int
    page_size: int
