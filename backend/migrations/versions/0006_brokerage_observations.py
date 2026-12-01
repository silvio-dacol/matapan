"""Add reviewed brokerage import rows and dated holdings observations."""

import sqlalchemy as sa
from alembic import op

revision = "0006_brokerage_observations"
down_revision = "0005_matapan_timezone"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "securities",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("identity_key", sa.String(300), nullable=False),
        sa.Column("symbol", sa.String(80), nullable=False),
        sa.Column("description", sa.String(200), nullable=False),
        sa.Column("asset_category", sa.String(80), nullable=False),
        sa.Column("isin", sa.String(20), nullable=True),
        sa.Column("conid", sa.String(40), nullable=True),
        sa.UniqueConstraint("provider", "identity_key", name="uq_security_provider_identity"),
    )
    op.create_index("ix_security_symbol", "securities", ["symbol"])

    op.create_table(
        "brokerage_import_rows",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("batch_id", sa.String(36), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("record_type", sa.String(20), nullable=False),
        sa.Column("classification", sa.String(20), nullable=False),
        sa.Column("decision", sa.String(24), nullable=True),
        sa.Column("errors", sa.JSON(), nullable=False),
        sa.Column("identity_key", sa.String(300), nullable=True),
        sa.Column("currency_code", sa.String(3), nullable=True),
        sa.Column("asset_category", sa.String(80), nullable=True),
        sa.Column("symbol", sa.String(80), nullable=True),
        sa.Column("description", sa.String(200), nullable=True),
        sa.Column("isin", sa.String(20), nullable=True),
        sa.Column("conid", sa.String(40), nullable=True),
        sa.Column("quantity", sa.String(64), nullable=True),
        sa.Column("amount", sa.String(64), nullable=True),
        sa.Column("market_value", sa.String(64), nullable=True),
        sa.Column("security_id", sa.String(36), nullable=True),
        sa.Column("duplicate_of_row_id", sa.String(36), nullable=True),
        sa.CheckConstraint(
            "record_type IN ('position', 'cash', 'aggregate')", name="ck_brokerage_row_type"
        ),
        sa.CheckConstraint(
            "classification IN ('new', 'duplicate', 'conflict', 'invalid')",
            name="ck_brokerage_row_classification",
        ),
        sa.CheckConstraint(
            "decision IS NULL OR decision IN ('import_new', 'link_duplicate', 'skip')",
            name="ck_brokerage_row_decision",
        ),
        sa.ForeignKeyConstraint(["batch_id"], ["import_batches.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["security_id"], ["securities.id"]),
        sa.ForeignKeyConstraint(["duplicate_of_row_id"], ["brokerage_import_rows.id"]),
        sa.UniqueConstraint("batch_id", "row_number", name="uq_brokerage_row_number"),
    )
    op.create_index(
        "ix_brokerage_row_match",
        "brokerage_import_rows",
        ["record_type", "identity_key", "currency_code"],
    )
    op.create_table(
        "brokerage_import_decision_audit",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("row_id", sa.String(36), nullable=False),
        sa.Column("previous_decision", sa.String(24), nullable=True),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["row_id"], ["brokerage_import_rows.id"], ondelete="RESTRICT"),
    )

    op.create_table(
        "position_snapshots",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("account_id", sa.String(36), nullable=False),
        sa.Column("security_id", sa.String(36), nullable=False),
        sa.Column("source_row_id", sa.String(36), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("quantity", sa.String(64), nullable=False),
        sa.Column("market_value", sa.String(64), nullable=False),
        sa.Column("currency_code", sa.String(3), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["security_id"], ["securities.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["source_row_id"], ["brokerage_import_rows.id"], ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("source_row_id"),
    )
    op.create_index("ix_position_account_date", "position_snapshots", ["account_id", "as_of_date"])
    op.create_index(
        "ix_position_security_date", "position_snapshots", ["security_id", "as_of_date"]
    )

    op.create_table(
        "brokerage_cash_snapshots",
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
        "ix_brokerage_cash_account_currency_date",
        "brokerage_cash_snapshots",
        ["account_id", "currency_code", "as_of_date"],
    )

    op.create_table(
        "portfolio_aggregate_snapshots",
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
        "ix_portfolio_aggregate_account_date",
        "portfolio_aggregate_snapshots",
        ["account_id", "as_of_date"],
    )


def downgrade() -> None:
    raise RuntimeError("This migration preserves brokerage evidence and cannot be downgraded.")
