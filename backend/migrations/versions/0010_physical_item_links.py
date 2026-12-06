"""Archive legacy liabilities and add physical item references."""

import sqlalchemy as sa
from alembic import op

revision = "0010_physical_item_links"
down_revision = "0009_tracked_item_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tracked_items",
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.execute("UPDATE tracked_items SET active = 0 WHERE kind = 'liability'")
    op.create_table(
        "tracked_item_account_links",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("account_id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["tracked_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("item_id", name="uq_item_account_link"),
    )
    op.create_table(
        "tracked_item_transactions",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("transaction_id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["tracked_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["transaction_id"], ["transactions.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("item_id", "transaction_id", name="uq_item_transaction"),
    )


def downgrade() -> None:
    raise RuntimeError("This migration preserves financial records and cannot be downgraded.")
