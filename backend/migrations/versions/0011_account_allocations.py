"""Add exact account allocation percentages for dashboard views."""

import sqlalchemy as sa
from alembic import op

revision = "0011_account_allocations"
down_revision = "0010_physical_item_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column("cash_allocation", sa.String(8), nullable=False, server_default="100"),
    )
    op.add_column(
        "accounts",
        sa.Column("investment_allocation", sa.String(8), nullable=False, server_default="0"),
    )
    op.add_column(
        "accounts",
        sa.Column("personal_allocation", sa.String(8), nullable=False, server_default="0"),
    )
    op.add_column(
        "accounts",
        sa.Column("pension_allocation", sa.String(8), nullable=False, server_default="0"),
    )
    op.execute(
        """UPDATE accounts
        SET cash_allocation = '0', investment_allocation = '100'
        WHERE lower(coalesce(institution, '')) LIKE '%interactive brokers%'
           OR lower(coalesce(institution, '')) LIKE '%ibkr%'"""
    )


def downgrade() -> None:
    raise RuntimeError("Account allocation settings are retained with financial account data.")
