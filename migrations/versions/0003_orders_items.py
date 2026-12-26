"""Add order headers and item snapshots; preserve existing users/catalog/sessions."""
from alembic import op
import sqlalchemy as sa

revision = "0003_orders_items"
down_revision = "0002_auth_sessions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "orders",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("subtotal_cents", sa.Integer(), nullable=False),
        sa.Column("discount_cents", sa.Integer(), nullable=False),
        sa.Column("shipping_cents", sa.Integer(), nullable=False),
        sa.Column("total_cents", sa.Integer(), nullable=False),
        sa.Column("request_key", sa.String(64), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_orders_user_id_users")),
        sa.UniqueConstraint("user_id", "request_key", name="uq_orders_user_request_key"),
        sa.CheckConstraint("status IN ('pending', 'paid', 'cancelled', 'refunded')", name=op.f("ck_orders_valid_status")),
        sa.CheckConstraint("subtotal_cents BETWEEN 1 AND 1000000", name=op.f("ck_orders_subtotal_range")),
        sa.CheckConstraint("discount_cents IN (0, 2000) AND discount_cents <= subtotal_cents", name=op.f("ck_orders_valid_discount")),
        sa.CheckConstraint("shipping_cents IN (0, 1000)", name=op.f("ck_orders_valid_shipping")),
        sa.CheckConstraint("total_cents > 0 AND total_cents = subtotal_cents - discount_cents + shipping_cents",
                           name=op.f("ck_orders_total_balance")),
        sa.CheckConstraint("length(request_key) BETWEEN 1 AND 64", name=op.f("ck_orders_request_key_length")),
        sa.CheckConstraint("length(request_hash) = 64", name=op.f("ck_orders_request_hash_length")),
        sa.CheckConstraint("created_at > 0", name=op.f("ck_orders_positive_created_at")),
    )
    op.create_table(
        "order_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("name_snapshot", sa.String(120), nullable=False),
        sa.Column("unit_price_cents", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_items")),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_order_items_order_id_orders")),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], name=op.f("fk_order_items_product_id_products")),
        sa.UniqueConstraint("order_id", "product_id", name="uq_order_items_order_product"),
        sa.CheckConstraint("length(name_snapshot) BETWEEN 1 AND 120", name=op.f("ck_order_items_snapshot_name_length")),
        sa.CheckConstraint("unit_price_cents BETWEEN 1 AND 1000000", name=op.f("ck_order_items_unit_price_range")),
        sa.CheckConstraint("quantity BETWEEN 1 AND 99", name=op.f("ck_order_items_quantity_range")),
        sa.CheckConstraint("unit_price_cents * quantity <= 1000000", name=op.f("ck_order_items_line_amount_range")),
    )
    op.create_index(op.f("ix_order_items_product_id"), "order_items", ["product_id"])


def downgrade():
    # Used only by isolated migration checks; not exposed by the demo DB CLI.
    op.drop_index(op.f("ix_order_items_product_id"), table_name="order_items")
    op.drop_table("order_items")
    op.drop_table("orders")
