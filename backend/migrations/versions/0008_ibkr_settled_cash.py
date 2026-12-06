"""Store IBKR settled cash as separate liquidity evidence."""

import sqlalchemy as sa
from alembic import op

revision = "0008_ibkr_settled_cash"
down_revision = "0007_net_worth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "brokerage_import_rows",
        sa.Column("cash_measure", sa.String(30), nullable=True),
    )
    op.create_table(
        "brokerage_settled_cash_snapshots",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("account_id", sa.String(36), nullable=False),
        sa.Column("source_row_id", sa.String(36), nullable=False),
        sa.Column("currency_code", sa.String(3), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["source_row_id"], ["brokerage_import_rows.id"], ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("source_row_id"),
    )
    op.create_index(
        "ix_brokerage_settled_cash_account_currency_date",
        "brokerage_settled_cash_snapshots",
        ["account_id", "currency_code", "as_of_date"],
    )


def downgrade() -> None:
    raise RuntimeError("This migration preserves brokerage evidence and cannot be downgraded.")
