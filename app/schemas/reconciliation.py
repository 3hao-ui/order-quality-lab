from typing import Literal

from pydantic import BaseModel

StatusName = Literal["pending", "paid", "cancelled", "refunded"]

AnomalyCategory = Literal[
    "missing_payment",
    "duplicate_payment",
    "payment_amount_mismatch",
    "unexpected_payment",
    "missing_refund",
    "duplicate_refund",
    "refund_amount_mismatch",
    "unexpected_refund",
    "orphan_payment",
    "orphan_refund",
]


class FlowTotals(BaseModel):
    count: int
    total_cents: int


class StatusCounts(BaseModel):
    pending: int = 0
    paid: int = 0
    cancelled: int = 0
    refunded: int = 0


class OrderStats(BaseModel):
    total: int
    by_status: StatusCounts


class FlowSummary(BaseModel):
    payments: FlowTotals
    refunds: FlowTotals
    net_paid_cents: int


class FlowExpectation(BaseModel):
    payment_count: int
    refund_count: int
    payment_cents: int
    refund_cents: int


class ReconciliationAnomaly(BaseModel):
    category: AnomalyCategory
    order_id: int | None
    flow_id: int | None
    expected: FlowExpectation
    actual: FlowExpectation


class ReconciliationResponse(BaseModel):
    """Read-only ledger reconciliation; inconsistencies are reported, never repaired."""

    generated_at: int
    currency: Literal["CNY"] = "CNY"
    orders: OrderStats
    flows: FlowSummary
    consistent: bool
    anomalies: list[ReconciliationAnomaly]
