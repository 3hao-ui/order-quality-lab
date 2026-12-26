"""Add one refund per order without changing existing business rows."""
from alembic import op
import sqlalchemy as sa

revision = "0006_refunds"
down_revision = "0005_payments"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "refunds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refunds")),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_refunds_order_id_orders")),
        sa.UniqueConstraint("order_id", name=op.f("uq_refunds_order_id")),
        sa.CheckConstraint("amount_cents > 0", name=op.f("ck_refunds_positive_amount_cents")),
        sa.CheckConstraint("created_at > 0", name=op.f("ck_refunds_positive_created_at")),
        sa.CheckConstraint("typeof(amount_cents) = 'integer'",
                           name=op.f("ck_refunds_integer_amount_cents")).ddl_if(dialect="sqlite"),
        sa.CheckConstraint("typeof(created_at) = 'integer'",
                           name=op.f("ck_refunds_integer_created_at")).ddl_if(dialect="sqlite"),
    )


def downgrade():
    op.drop_table("refunds")
