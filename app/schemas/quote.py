from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class QuoteItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    # Bound SQL parameters and fit the planned MySQL signed INT identifiers.
    product_id: int = Field(ge=1, le=2_147_483_647)
    quantity: int = Field(ge=1, le=99)


class QuoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    items: list[QuoteItemRequest] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def distinct_products(self):
        ids = [item.product_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Each product_id must appear only once")
        return self


class QuotedItem(BaseModel):
    product_id: int
    name: str
    unit_price_cents: int
    quantity: int
    line_total_cents: int


class QuoteResponse(BaseModel):
    currency: Literal["CNY"] = "CNY"
    items: list[QuotedItem]
    subtotal_cents: int
    discount_cents: int
    shipping_cents: int
    total_cents: int
