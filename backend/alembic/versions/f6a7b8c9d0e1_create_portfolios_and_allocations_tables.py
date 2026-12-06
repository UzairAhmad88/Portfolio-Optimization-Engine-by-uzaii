"""create_portfolios_and_allocations_tables

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-12-06 00:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f6a7b8c9d0e1'
down_revision: Union[str, Sequence[str], None] = 'e5f6a7b8c9d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: create portfolios and portfolio_allocations tables."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    if "portfolios" not in existing_tables:
        op.create_table(
            "portfolios",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("dataset_id", sa.String(length=36), nullable=True),
            sa.Column("name", sa.String(length=120), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("constraints_json", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_portfolios_id", "portfolios", ["id"], unique=False)
        op.create_index("ix_portfolios_user_id", "portfolios", ["user_id"], unique=False)
        op.create_index("ix_portfolios_dataset_id", "portfolios", ["dataset_id"], unique=False)
        op.create_index("ix_portfolios_user_updated", "portfolios", ["user_id", "updated_at"], unique=False)

    if "portfolio_allocations" not in existing_tables:
        op.create_table(
            "portfolio_allocations",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("portfolio_id", sa.String(length=36), nullable=False),
            sa.Column("symbol", sa.String(length=100), nullable=False),
            sa.Column("weight", sa.Numeric(precision=12, scale=8), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["portfolio_id"], ["portfolios.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("portfolio_id", "symbol", name="uq_portfolio_allocation_symbol"),
        )
        op.create_index("ix_portfolio_allocations_id", "portfolio_allocations", ["id"], unique=False)
        op.create_index("ix_portfolio_allocations_portfolio_id", "portfolio_allocations", ["portfolio_id"], unique=False)
        op.create_index("ix_portfolio_allocations_symbol", "portfolio_allocations", ["symbol"], unique=False)
        op.create_index("ix_portfolio_allocations_portfolio_symbol", "portfolio_allocations", ["portfolio_id", "symbol"], unique=False)


def downgrade() -> None:
    """Downgrade schema: drop portfolio_allocations and portfolios tables."""
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    if "portfolio_allocations" in existing_tables:
        op.drop_index("ix_portfolio_allocations_portfolio_symbol", table_name="portfolio_allocations")
        op.drop_index("ix_portfolio_allocations_symbol", table_name="portfolio_allocations")
        op.drop_index("ix_portfolio_allocations_portfolio_id", table_name="portfolio_allocations")
        op.drop_index("ix_portfolio_allocations_id", table_name="portfolio_allocations")
        op.drop_table("portfolio_allocations")

    if "portfolios" in existing_tables:
        op.drop_index("ix_portfolios_user_updated", table_name="portfolios")
        op.drop_index("ix_portfolios_dataset_id", table_name="portfolios")
        op.drop_index("ix_portfolios_user_id", table_name="portfolios")
        op.drop_index("ix_portfolios_id", table_name="portfolios")
        op.drop_table("portfolios")
