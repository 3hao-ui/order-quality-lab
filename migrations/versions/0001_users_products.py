"""Initial user and product schema. No sessions or order tables yet."""
from alembic import op
import sqlalchemy as sa

revision = "0001_users_products"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("active", sa.Boolean(create_constraint=True, name="valid_active"),
                  nullable=False, server_default=sa.true()),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("username", name="uq_users_username"),
        sa.CheckConstraint("role IN ('customer', 'admin')", name=op.f("ck_users_valid_role")),
        sa.CheckConstraint("length(username) BETWEEN 1 AND 64", name=op.f("ck_users_username_length")),
    )
    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("stock", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(create_constraint=True, name="valid_active"),
                  nullable=False, server_default=sa.true()),
        sa.PrimaryKeyConstraint("id", name="pk_products"),
        sa.CheckConstraint("price_cents > 0", name=op.f("ck_products_positive_price")),
        sa.CheckConstraint("stock >= 0", name=op.f("ck_products_nonnegative_stock")),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120", name=op.f("ck_products_name_length")),
    )


def downgrade():
    op.drop_table("products")
    op.drop_table("users")
