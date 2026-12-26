"""One successful simulated full refund per order, recorded in integer cents."""
from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Refund(Base):
    __tablename__ = "refunds"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_refunds_order_id"),
        CheckConstraint("amount_cents > 0", name="positive_amount_cents"),
        CheckConstraint("created_at > 0", name="positive_created_at"),
        # SQLite integer affinity alone also permits fractional or text values.
        CheckConstraint("typeof(amount_cents) = 'integer'", name="integer_amount_cents").ddl_if(dialect="sqlite"),
        CheckConstraint("typeof(created_at) = 'integer'", name="integer_created_at").ddl_if(dialect="sqlite"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    amount_cents: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[int] = mapped_column(BigInteger)
