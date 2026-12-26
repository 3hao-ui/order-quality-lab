"""Read-only reconciliation of orders against the payment and refund ledgers.

Payments and refunds are aggregated per order separately and only then joined
to orders in memory, so a joined SUM can never double count amounts.
"""
import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Order, Payment, Refund

EXPECTED_FLOWS = {
    "pending": (0, 0),
    "cancelled": (0, 0),
    "paid": (1, 0),
    "refunded": (1, 1),
}


def _groups(session: Session, model) -> dict[int, list]:
    rows = session.execute(
        select(model.order_id, func.count(model.id), func.sum(model.amount_cents), func.min(model.id))
        .group_by(model.order_id)
    ).all()
    return {
        order_id: [int(count), int(total or 0), first_id]
        for order_id, count, total, first_id in rows
    }


def _flow_ids(session: Session, model, order_id: int) -> list[int]:
    rows = session.execute(select(model.id).where(model.order_id == order_id).order_by(model.id)).all()
    return [row[0] for row in rows]


def _orphan_rows(session: Session, model, known_order_ids: set[int]) -> list[tuple[int, int]]:
    rows = session.execute(select(model.id, model.order_id).order_by(model.id)).all()
    return [(flow_id, order_id) for flow_id, order_id in rows if order_id not in known_order_ids]


def reconcile(session: Session) -> dict:
    orders = session.execute(
        select(Order.id, Order.status, Order.total_cents)
    ).all()
    known_order_ids = {order_id for order_id, _, _ in orders}
    payment_groups = _groups(session, Payment)
    refund_groups = _groups(session, Refund)

    by_status = {"pending": 0, "paid": 0, "cancelled": 0, "refunded": 0}
    for _, status, _ in orders:
        by_status[status] += 1

    payment_count, payment_total = session.execute(
        select(func.count(Payment.id), func.coalesce(func.sum(Payment.amount_cents), 0))
    ).one()
    refund_count, refund_total = session.execute(
        select(func.count(Refund.id), func.coalesce(func.sum(Refund.amount_cents), 0))
    ).one()
    payment_count, payment_total = int(payment_count), int(payment_total)
    refund_count, refund_total = int(refund_count), int(refund_total)

    anomalies = []
    for order_id, status, total_cents in orders:
        p_count, p_total, p_first = payment_groups.get(order_id, [0, 0, None])
        r_count, r_total, r_first = refund_groups.get(order_id, [0, 0, None])
        expected_payment_count, expected_refund_count = EXPECTED_FLOWS[status]
        expected_payment_cents = total_cents if expected_payment_count else 0
        expected_refund_cents = total_cents if expected_refund_count else 0
        expected = {
            "payment_count": expected_payment_count,
            "refund_count": expected_refund_count,
            "payment_cents": expected_payment_cents,
            "refund_cents": expected_refund_cents,
        }
        actual = {
            "payment_count": p_count,
            "refund_count": r_count,
            "payment_cents": p_total or 0,
            "refund_cents": r_total or 0,
        }

        def report(category, flow_id):
            anomalies.append({"category": category, "order_id": order_id, "flow_id": flow_id,
                              "expected": expected, "actual": actual})

        if status in ("paid", "refunded"):
            if p_count == 0:
                report("missing_payment", None)
            elif p_count > 1:
                report("duplicate_payment", _flow_ids(session, Payment, order_id)[1])
            elif p_total != total_cents:
                report("payment_amount_mismatch", p_first)
        elif p_count:
            report("unexpected_payment", p_first)

        if status == "refunded":
            if r_count == 0:
                report("missing_refund", None)
            elif r_count > 1:
                report("duplicate_refund", _flow_ids(session, Refund, order_id)[1])
            elif r_total != total_cents:
                report("refund_amount_mismatch", r_first)
        elif r_count:
            report("unexpected_refund", r_first)

    for model, category in ((Payment, "orphan_payment"), (Refund, "orphan_refund")):
        for flow_id, order_id in _orphan_rows(session, model, known_order_ids):
            amount = session.execute(
                select(model.amount_cents).where(model.id == flow_id)
            ).one()[0]
            is_payment = category == "orphan_payment"
            anomalies.append({
                "category": category,
                "order_id": None,
                "flow_id": flow_id,
                "expected": {"payment_count": 0, "refund_count": 0, "payment_cents": 0, "refund_cents": 0},
                "actual": {
                    "payment_count": 1 if is_payment else 0,
                    "refund_count": 0 if is_payment else 1,
                    "payment_cents": amount if is_payment else 0,
                    "refund_cents": 0 if is_payment else amount,
                },
            })

    anomalies.sort(key=lambda item: (item["category"], item["order_id"] is None,
                                     item["order_id"] or 0, item["flow_id"] or 0))
    return {
        "generated_at": int(time.time()),
        "currency": "CNY",
        "orders": {"total": len(orders), "by_status": by_status},
        "flows": {
            "payments": {"count": payment_count, "total_cents": payment_total},
            "refunds": {"count": refund_count, "total_cents": refund_total},
            "net_paid_cents": payment_total - refund_total,
        },
        "consistent": not anomalies,
        "anomalies": anomalies,
    }
