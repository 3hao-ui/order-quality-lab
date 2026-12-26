"""Order headers and immutable-by-business-API purchase snapshots."""
from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key", name="uq_orders_user_request_key"),
        CheckConstraint("status IN ('pending', 'paid', 'cancelled', 'refunded')", name="valid_status"),
        CheckConstraint("subtotal_cents BETWEEN 1 AND 1000000", name="subtotal_range"),
        CheckConstraint("discount_cents IN (0, 2000) AND discount_cents <= subtotal_cents", name="valid_discount"),
        CheckConstraint("shipping_cents IN (0, 1000)", name="valid_shipping"),
        CheckConstraint("total_cents > 0 AND total_cents = subtotal_cents - discount_cents + shipping_cents",
                        name="total_balance"),
        CheckConstraint("length(request_key) BETWEEN 1 AND 64", name="request_key_length"),
        CheckConstraint("length(request_hash) = 64", name="request_hash_length"),
        CheckConstraint("created_at > 0", name="positive_created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    subtotal_cents: Mapped[int] = mapped_column(Integer)
    discount_cents: Mapped[int] = mapped_column(Integer)
    shipping_cents: Mapped[int] = mapped_column(Integer)
    total_cents: Mapped[int] = mapped_column(Integer)
    request_key: Mapped[str] = mapped_column(
        String(64).with_variant(mysql.VARCHAR(64, collation="utf8mb4_bin"), "mysql"),
    )
    request_hash: Mapped[str] = mapped_column(
        String(64).with_variant(mysql.VARCHAR(64, collation="utf8mb4_bin"), "mysql"),
    )
    created_at: Mapped[int] = mapped_column(BigInteger)


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        UniqueConstraint("order_id", "product_id", name="uq_order_items_order_product"),
        CheckConstraint("length(name_snapshot) BETWEEN 1 AND 120",
                        name="snapshot_name_length").ddl_if(dialect="sqlite"),
        CheckConstraint("char_length(name_snapshot) BETWEEN 1 AND 120",
                        name="snapshot_name_length").ddl_if(dialect="mysql"),
        CheckConstraint("unit_price_cents BETWEEN 1 AND 1000000", name="unit_price_range"),
        CheckConstraint("quantity BETWEEN 1 AND 99", name="quantity_range"),
        CheckConstraint("unit_price_cents * quantity <= 1000000", name="line_amount_range"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    name_snapshot: Mapped[str] = mapped_column(String(120))
    unit_price_cents: Mapped[int] = mapped_column(Integer)
    quantity: Mapped[int] = mapped_column(Integer)
