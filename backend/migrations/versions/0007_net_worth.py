"""Add dated assets, liabilities, and explicit FX observations."""

import sqlalchemy as sa
from alembic import op

revision = "0007_net_worth"
down_revision = "0006_brokerage_observations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tracked_items",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("currency_code", sa.String(3), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("kind IN ('asset', 'liability')", name="ck_tracked_item_kind"),
        sa.CheckConstraint(
            "currency_code GLOB '[A-Z][A-Z][A-Z]'", name="ck_tracked_item_currency"
        ),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120", name="ck_tracked_item_name"),
    )
    op.create_index(
        "ix_tracked_item_kind_name", "tracked_items", ["kind", "name"], unique=False
    )
    op.create_table(
        "tracked_item_values",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.String(64), nullable=False),
        sa.Column("source", sa.String(120), nullable=False),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "length(amount) BETWEEN 1 AND 64", name="ck_tracked_item_value_amount"
        ),
        sa.ForeignKeyConstraint(["item_id"], ["tracked_items.id"], ondelete="RESTRICT"),
    )
    op.create_index(
        "ix_tracked_value_item_date",
        "tracked_item_values",
        ["item_id", "as_of_date"],
        unique=False,
    )
    op.create_table(
        "tracked_value_resolutions",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("item_id", sa.String(36), nullable=False),
        sa.Column("group_key", sa.String(64), nullable=False),
        sa.Column("selected_value_id", sa.String(36), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["tracked_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["selected_value_id"], ["tracked_item_values.id"], ondelete="RESTRICT"
        ),
    )
    op.create_index(
        "ix_tracked_value_resolution_group",
        "tracked_value_resolutions",
        ["item_id", "group_key"],
        unique=False,
    )
    op.create_table(
        "fx_rates",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("base_currency", sa.String(3), nullable=False),
        sa.Column("quote_currency", sa.String(3), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("rate", sa.String(64), nullable=False),
        sa.Column("source", sa.String(120), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "base_currency GLOB '[A-Z][A-Z][A-Z]'", name="ck_fx_rate_base_currency"
        ),
        sa.CheckConstraint(
            "quote_currency GLOB '[A-Z][A-Z][A-Z]'", name="ck_fx_rate_quote_currency"
        ),
        sa.CheckConstraint("base_currency != quote_currency", name="ck_fx_rate_pair"),
        sa.CheckConstraint("length(rate) BETWEEN 1 AND 64", name="ck_fx_rate_value"),
    )
    op.create_index(
        "ix_fx_rate_pair_date",
        "fx_rates",
        ["base_currency", "quote_currency", "as_of_date"],
        unique=False,
    )
    op.create_table(
        "fx_rate_resolutions",
        sa.Column("id", sa.String(36), primary_key=True, nullable=False),
        sa.Column("base_currency", sa.String(3), nullable=False),
        sa.Column("quote_currency", sa.String(3), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("group_key", sa.String(64), nullable=False),
        sa.Column("selected_rate_id", sa.String(36), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["selected_rate_id"], ["fx_rates.id"], ondelete="RESTRICT"
        ),
    )
    op.create_index(
        "ix_fx_rate_resolution_group",
        "fx_rate_resolutions",
        ["base_currency", "quote_currency", "group_key"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_fx_rate_resolution_group", table_name="fx_rate_resolutions")
    op.drop_table("fx_rate_resolutions")
    op.drop_index("ix_fx_rate_pair_date", table_name="fx_rates")
    op.drop_table("fx_rates")
    op.drop_index("ix_tracked_value_resolution_group", table_name="tracked_value_resolutions")
    op.drop_table("tracked_value_resolutions")
    op.drop_index("ix_tracked_value_item_date", table_name="tracked_item_values")
    op.drop_table("tracked_item_values")
    op.drop_index("ix_tracked_item_kind_name", table_name="tracked_items")
    op.drop_table("tracked_items")
