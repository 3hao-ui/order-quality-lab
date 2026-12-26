"""Enforce case-sensitive collation and character-based name checks on MySQL."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

revision = "0007_mysql_collation"
down_revision = "0006_refunds"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name != "mysql":
        return

    op.alter_column(
        "users",
        "username",
        existing_type=sa.String(64),
        type_=mysql.VARCHAR(64, collation="utf8mb4_bin"),
        existing_nullable=False,
    )
    op.alter_column(
        "sessions",
        "token_hash",
        existing_type=sa.String(64),
        type_=mysql.VARCHAR(64, collation="utf8mb4_bin"),
        existing_nullable=False,
    )
    op.alter_column(
        "orders",
        "request_key",
        existing_type=sa.String(64),
        type_=mysql.VARCHAR(64, collation="utf8mb4_bin"),
        existing_nullable=False,
    )
    op.alter_column(
        "orders",
        "request_hash",
        existing_type=sa.String(64),
        type_=mysql.VARCHAR(64, collation="utf8mb4_bin"),
        existing_nullable=False,
    )

    op.drop_constraint(op.f("ck_products_name_length"), "products", type_="check")
    op.create_check_constraint(
        op.f("ck_products_name_length"),
        "products",
        "char_length(name) BETWEEN 1 AND 120",
    )
    op.drop_constraint(op.f("ck_order_items_snapshot_name_length"), "order_items", type_="check")
    op.create_check_constraint(
        op.f("ck_order_items_snapshot_name_length"),
        "order_items",
        "char_length(name_snapshot) BETWEEN 1 AND 120",
    )


def downgrade():
    if op.get_bind().dialect.name != "mysql":
        return

    op.drop_constraint(op.f("ck_order_items_snapshot_name_length"), "order_items", type_="check")
    op.create_check_constraint(
        op.f("ck_order_items_snapshot_name_length"),
        "order_items",
        "length(name_snapshot) BETWEEN 1 AND 120",
    )
    op.drop_constraint(op.f("ck_products_name_length"), "products", type_="check")
    op.create_check_constraint(
        op.f("ck_products_name_length"),
        "products",
        "length(name) BETWEEN 1 AND 120",
    )

    op.alter_column(
        "orders",
        "request_hash",
        existing_type=mysql.VARCHAR(64, collation="utf8mb4_bin"),
        type_=sa.String(64),
        existing_nullable=False,
    )
    op.alter_column(
        "orders",
        "request_key",
        existing_type=mysql.VARCHAR(64, collation="utf8mb4_bin"),
        type_=sa.String(64),
        existing_nullable=False,
    )
    op.alter_column(
        "sessions",
        "token_hash",
        existing_type=mysql.VARCHAR(64, collation="utf8mb4_bin"),
        type_=sa.String(64),
        existing_nullable=False,
    )
    op.alter_column(
        "users",
        "username",
        existing_type=mysql.VARCHAR(64, collation="utf8mb4_bin"),
        type_=sa.String(64),
        existing_nullable=False,
    )
