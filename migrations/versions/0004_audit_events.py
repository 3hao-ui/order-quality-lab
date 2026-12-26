"""Add audit events without changing existing application tables."""
from alembic import op
import sqlalchemy as sa

revision = "0004_audit_events"
down_revision = "0003_orders_items"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("order_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("request_id", sa.String(32), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
        sa.ForeignKeyConstraint(["actor_id"], ["users.id"], name=op.f("fk_audit_events_actor_id_users")),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], name=op.f("fk_audit_events_order_id_orders")),
        sa.CheckConstraint("length(event_type) BETWEEN 1 AND 32", name=op.f("ck_audit_events_event_type_length")),
        sa.CheckConstraint("length(request_id) = 32", name=op.f("ck_audit_events_request_id_length")),
        sa.CheckConstraint("created_at > 0", name=op.f("ck_audit_events_positive_created_at")),
    )
    op.create_index(op.f("ix_audit_events_actor_id"), "audit_events", ["actor_id"])
    op.create_index(op.f("ix_audit_events_order_id"), "audit_events", ["order_id"])


def downgrade():
    op.drop_index(op.f("ix_audit_events_order_id"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_actor_id"), table_name="audit_events")
    op.drop_table("audit_events")
