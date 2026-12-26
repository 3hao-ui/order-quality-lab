"""One successful simulated payment per order, recorded in integer cents."""
from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("order_id", name="uq_payments_order_id"),
        CheckConstraint("amount_cents > 0", name="positive_amount_cents"),
        CheckConstraint("created_at > 0", name="positive_created_at"),
        # SQLite's integer affinity alone also permits fractional or text values.
        # Keep these storage-class guards out of future non-SQLite DDL.
        CheckConstraint("typeof(amount_cents) = 'integer'", name="integer_amount_cents").ddl_if(dialect="sqlite"),
        CheckConstraint("typeof(created_at) = 'integer'", name="integer_created_at").ddl_if(dialect="sqlite"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    amount_cents: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[int] = mapped_column(BigInteger)
