"""Store private documents with tracked assets and liabilities."""

import sqlalchemy as sa
from alembic import op

revision = "0009_tracked_item_documents"
down_revision = "0008_ibkr_settled_cash"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tracked_items", sa.Column("category", sa.String(40), nullable=False, server_default="other"))
    op.create_table(
        "tracked_item_documents",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(120), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["tracked_items.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_tracked_document_item", "tracked_item_documents", ["item_id", "uploaded_at"])
def downgrade() -> None:
    raise RuntimeError("This migration preserves user documents and cannot be downgraded.")
