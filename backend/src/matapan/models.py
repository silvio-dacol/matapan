"""Accounts, immutable financial records, and reviewed import provenance."""

from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from matapan.db import Base, ExactDecimal, UTCDateTime, utc_now


def new_id() -> str:
    return str(uuid4())


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 120", name="ck_account_name"),
        CheckConstraint("currency_code GLOB '[A-Z][A-Z][A-Z]'", name="ck_account_currency"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120))
    institution: Mapped[str | None] = mapped_column(String(120), nullable=True)
    currency_code: Mapped[str] = mapped_column(String(3))
    revolut_product: Mapped[str | None] = mapped_column(String(20), nullable=True)
    statement_timezone: Mapped[str | None] = mapped_column(String(100), nullable=True)
    cash_allocation: Mapped[str] = mapped_column(String(8), default="100")
    investment_allocation: Mapped[str] = mapped_column(String(8), default="0")
    personal_allocation: Mapped[str] = mapped_column(String(8), default="0")
    pension_allocation: Mapped[str] = mapped_column(String(8), default="0")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))


class AccountBalance(Base):
    __tablename__ = "account_balances"
    __table_args__ = (
        CheckConstraint("currency_code GLOB '[A-Z][A-Z][A-Z]'", name="ck_balance_currency"),
        CheckConstraint("length(amount) BETWEEN 1 AND 64", name="ck_balance_amount"),
        CheckConstraint("source IN ('manual', 'revolut')", name="ck_balance_source"),
        CheckConstraint(
            "status IN ('user_confirmed', 'source_reported')", name="ck_balance_status"
        ),
        UniqueConstraint(
            "account_id",
            "currency_code",
            "source",
            "source_timestamp",
            name="uq_balance_source_checkpoint",
        ),
        Index("ix_balance_account_currency_date", "account_id", "currency_code", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    currency_code: Mapped[str] = mapped_column(String(3))
    as_of_date: Mapped[date] = mapped_column(Date())
    amount: Mapped[Decimal] = mapped_column(ExactDecimal())
    source: Mapped[str] = mapped_column(String(20), default="manual")
    status: Mapped[str] = mapped_column(String(20), default="user_confirmed")
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    source_timestamp: Mapped[str | None] = mapped_column(String(19), nullable=True)
    effective_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    effective_offset: Mapped[str | None] = mapped_column(String(6), nullable=True)


class BalanceResolution(Base):
    """Append-only user selections for otherwise conflicting balance evidence."""

    __tablename__ = "balance_resolutions"
    __table_args__ = (
        Index("ix_balance_resolution_group", "account_id", "group_key", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    group_key: Mapped[str] = mapped_column(String(64))
    selected_balance_id: Mapped[str] = mapped_column(ForeignKey("account_balances.id"))
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class ImportDecisionAudit(Base):
    """Append-only history for changes to a committed import row's review decision."""

    __tablename__ = "import_decision_audit"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    row_id: Mapped[str] = mapped_column(ForeignKey("import_rows.id", ondelete="RESTRICT"))
    previous_action: Mapped[str | None] = mapped_column(String(24), nullable=True)
    previous_transaction_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    action: Mapped[str] = mapped_column(String(24))
    transaction_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    previous_posted_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    previous_posted_offset: Mapped[str | None] = mapped_column(String(6), nullable=True)
    posted_offset: Mapped[str | None] = mapped_column(String(6), nullable=True)
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class Reconciliation(Base):
    __tablename__ = "reconciliations"
    __table_args__ = (
        UniqueConstraint("opening_balance_id", "closing_balance_id", name="uq_reconciliation_pair"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    currency_code: Mapped[str] = mapped_column(String(3))
    opening_balance_id: Mapped[str] = mapped_column(ForeignKey("account_balances.id"))
    closing_balance_id: Mapped[str] = mapped_column(ForeignKey("account_balances.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class ReconciliationAdjustment(Base):
    __tablename__ = "reconciliation_adjustments"
    __table_args__ = (
        CheckConstraint(
            "state IN ('active', 'superseded', 'reversed')", name="ck_adjustment_state"
        ),
        Index(
            "uq_active_reconciliation_adjustment",
            "reconciliation_id",
            unique=True,
            sqlite_where=text("state = 'active'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    reconciliation_id: Mapped[str] = mapped_column(ForeignKey("reconciliations.id"))
    amount: Mapped[Decimal] = mapped_column(ExactDecimal())
    state: Mapped[str] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str] = mapped_column(String(500))
    actor: Mapped[str] = mapped_column(String(40), default="local_user")
    approved_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    replaces_id: Mapped[str | None] = mapped_column(
        ForeignKey("reconciliation_adjustments.id"),
        nullable=True,
    )
    evidence_signature: Mapped[str] = mapped_column(String(64))
    evidence: Mapped[dict] = mapped_column(JSON())


class ImportBatch(Base):
    __tablename__ = "import_batches"
    __table_args__ = (
        UniqueConstraint(
            "account_id", "file_hash", "parser_id", "parser_version", name="uq_import_file_context"
        ),
        CheckConstraint("status IN ('preview', 'committed', 'cancelled')", name="ck_import_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    currency_code: Mapped[str] = mapped_column(String(3))
    product: Mapped[str] = mapped_column(String(20))
    file_hash: Mapped[str] = mapped_column(String(64))
    parser_id: Mapped[str] = mapped_column(String(40))
    parser_version: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="preview")
    owner_hash: Mapped[str] = mapped_column(String(64))
    observed_start: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    observed_end: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    warnings: Mapped[list[str]] = mapped_column(JSON())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())
    committed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transaction_account_date", "account_id", "posted_at"),
        Index("ix_transaction_match", "account_id", "currency_code", "fingerprint"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    currency_code: Mapped[str] = mapped_column(String(3))
    product: Mapped[str] = mapped_column(String(20))
    transaction_type: Mapped[str] = mapped_column(String(64))
    posted_at: Mapped[datetime] = mapped_column(DateTime())
    posted_offset: Mapped[str | None] = mapped_column(String(6), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime())
    amount: Mapped[Decimal] = mapped_column(ExactDecimal())
    source_amount: Mapped[Decimal] = mapped_column(ExactDecimal())
    fee: Mapped[Decimal] = mapped_column(ExactDecimal())
    source_description: Mapped[str] = mapped_column(String(500))
    fingerprint: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class ImportRow(Base):
    __tablename__ = "import_rows"
    __table_args__ = (UniqueConstraint("batch_id", "row_number", name="uq_import_row_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.id", ondelete="RESTRICT"))
    row_number: Mapped[int] = mapped_column(Integer())
    classification: Mapped[str] = mapped_column(String(24))
    errors: Mapped[list[str]] = mapped_column(JSON())
    product: Mapped[str] = mapped_column(String(20))
    currency_code: Mapped[str] = mapped_column(String(3))
    source_state: Mapped[str] = mapped_column(String(20))
    transaction_type: Mapped[str] = mapped_column(String(64))
    source_description: Mapped[str] = mapped_column(String(500))
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    corrected_posted_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    corrected_offset: Mapped[str | None] = mapped_column(String(6), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(ExactDecimal(), nullable=True)
    source_amount: Mapped[Decimal | None] = mapped_column(ExactDecimal(), nullable=True)
    fee: Mapped[Decimal | None] = mapped_column(ExactDecimal(), nullable=True)
    balance: Mapped[Decimal | None] = mapped_column(ExactDecimal(), nullable=True)
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision: Mapped[str | None] = mapped_column(String(24), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    transaction_id: Mapped[str | None] = mapped_column(ForeignKey("transactions.id"), nullable=True)
    balance_id: Mapped[str | None] = mapped_column(ForeignKey("account_balances.id"), nullable=True)


class ManualTransactionSource(Base):
    __tablename__ = "manual_transaction_sources"
    transaction_id: Mapped[str] = mapped_column(
        ForeignKey("transactions.id", ondelete="RESTRICT"), primary_key=True
    )
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class Security(Base):
    """Provider-scoped security identity used by dated position observations."""

    __tablename__ = "securities"
    __table_args__ = (
        UniqueConstraint("provider", "identity_key", name="uq_security_provider_identity"),
        Index("ix_security_symbol", "symbol"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    provider: Mapped[str] = mapped_column(String(20))
    identity_key: Mapped[str] = mapped_column(String(300))
    symbol: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(200))
    asset_category: Mapped[str] = mapped_column(String(80))
    isin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    conid: Mapped[str | None] = mapped_column(String(40), nullable=True)


class BrokerageImportRow(Base):
    """Normalized source occurrence and review decision for a broker observation."""

    __tablename__ = "brokerage_import_rows"
    __table_args__ = (
        UniqueConstraint("batch_id", "row_number", name="uq_brokerage_row_number"),
        CheckConstraint(
            "record_type IN ('position', 'cash', 'aggregate')", name="ck_brokerage_row_type"
        ),
        CheckConstraint(
            "classification IN ('new', 'duplicate', 'conflict', 'invalid')",
            name="ck_brokerage_row_classification",
        ),
        CheckConstraint(
            "decision IS NULL OR decision IN ('import_new', 'link_duplicate', 'skip')",
            name="ck_brokerage_row_decision",
        ),
        Index("ix_brokerage_row_match", "record_type", "identity_key", "currency_code"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.id", ondelete="RESTRICT"))
    row_number: Mapped[int] = mapped_column(Integer())
    record_type: Mapped[str] = mapped_column(String(20))
    classification: Mapped[str] = mapped_column(String(20))
    decision: Mapped[str | None] = mapped_column(String(24), nullable=True)
    errors: Mapped[list[str]] = mapped_column(JSON())
    identity_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    currency_code: Mapped[str | None] = mapped_column(String(3), nullable=True)
    asset_category: Mapped[str | None] = mapped_column(String(80), nullable=True)
    symbol: Mapped[str | None] = mapped_column(String(80), nullable=True)
    description: Mapped[str | None] = mapped_column(String(200), nullable=True)
    isin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    conid: Mapped[str | None] = mapped_column(String(40), nullable=True)
    cash_measure: Mapped[str | None] = mapped_column(String(30), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(ExactDecimal(), nullable=True)
    amount: Mapped[Decimal | None] = mapped_column(ExactDecimal(), nullable=True)
    market_value: Mapped[Decimal | None] = mapped_column(ExactDecimal(), nullable=True)
    security_id: Mapped[str | None] = mapped_column(ForeignKey("securities.id"), nullable=True)
    duplicate_of_row_id: Mapped[str | None] = mapped_column(
        ForeignKey("brokerage_import_rows.id"), nullable=True
    )


class BrokerageImportDecisionAudit(Base):
    __tablename__ = "brokerage_import_decision_audit"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    row_id: Mapped[str] = mapped_column(ForeignKey("brokerage_import_rows.id", ondelete="RESTRICT"))
    previous_decision: Mapped[str | None] = mapped_column(String(24), nullable=True)
    decision: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class PositionSnapshot(Base):
    __tablename__ = "position_snapshots"
    __table_args__ = (
        Index("ix_position_account_date", "account_id", "as_of_date"),
        Index("ix_position_security_date", "security_id", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    security_id: Mapped[str] = mapped_column(ForeignKey("securities.id", ondelete="RESTRICT"))
    source_row_id: Mapped[str] = mapped_column(
        ForeignKey("brokerage_import_rows.id", ondelete="RESTRICT"), unique=True
    )
    as_of_date: Mapped[date] = mapped_column(Date())
    quantity: Mapped[Decimal] = mapped_column(ExactDecimal())
    market_value: Mapped[Decimal] = mapped_column(ExactDecimal())
    currency_code: Mapped[str] = mapped_column(String(3))


class BrokerageCashSnapshot(Base):
    __tablename__ = "brokerage_cash_snapshots"
    __table_args__ = (
        Index(
            "ix_brokerage_cash_account_currency_date", "account_id", "currency_code", "as_of_date"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    source_row_id: Mapped[str] = mapped_column(
        ForeignKey("brokerage_import_rows.id", ondelete="RESTRICT"), unique=True
    )
    currency_code: Mapped[str] = mapped_column(String(3))
    as_of_date: Mapped[date] = mapped_column(Date())
    amount: Mapped[Decimal] = mapped_column(ExactDecimal())


class BrokerageSettledCashSnapshot(Base):
    """Legacy settled-cash rows retained for migration and existing database history."""

    __tablename__ = "brokerage_settled_cash_snapshots"
    __table_args__ = (
        Index(
            "ix_brokerage_settled_cash_account_currency_date",
            "account_id",
            "currency_code",
            "as_of_date",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    source_row_id: Mapped[str] = mapped_column(
        ForeignKey("brokerage_import_rows.id", ondelete="RESTRICT"), unique=True
    )
    currency_code: Mapped[str] = mapped_column(String(3))
    as_of_date: Mapped[date] = mapped_column(Date())
    amount: Mapped[Decimal] = mapped_column(ExactDecimal())


class PortfolioAggregateSnapshot(Base):
    """Source NAV/equity retained as non-additive reconciliation evidence."""

    __tablename__ = "portfolio_aggregate_snapshots"
    __table_args__ = (Index("ix_portfolio_aggregate_account_date", "account_id", "as_of_date"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    source_row_id: Mapped[str] = mapped_column(
        ForeignKey("brokerage_import_rows.id", ondelete="RESTRICT"), unique=True
    )
    currency_code: Mapped[str] = mapped_column(String(3))
    as_of_date: Mapped[date] = mapped_column(Date())
    amount: Mapped[Decimal] = mapped_column(ExactDecimal())


class TrackedItem(Base):
    """A manually maintained asset or liability with dated value observations."""

    __tablename__ = "tracked_items"
    __table_args__ = (
        CheckConstraint("kind IN ('asset', 'liability')", name="ck_tracked_item_kind"),
        CheckConstraint(
            "currency_code GLOB '[A-Z][A-Z][A-Z]'", name="ck_tracked_item_currency"
        ),
        CheckConstraint("length(name) BETWEEN 1 AND 120", name="ck_tracked_item_name"),
        Index("ix_tracked_item_kind_name", "kind", "name"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(20))
    category: Mapped[str] = mapped_column(String(40), default="other")
    active: Mapped[bool] = mapped_column(default=True)
    name: Mapped[str] = mapped_column(String(120))
    currency_code: Mapped[str] = mapped_column(String(3))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class TrackedItemValue(Base):
    """Append-only manual valuation for one tracked asset or liability."""

    __tablename__ = "tracked_item_values"
    __table_args__ = (
        CheckConstraint("length(amount) BETWEEN 1 AND 64", name="ck_tracked_item_value_amount"),
        Index("ix_tracked_value_item_date", "item_id", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(
        ForeignKey("tracked_items.id", ondelete="RESTRICT")
    )
    as_of_date: Mapped[date] = mapped_column(Date())
    amount: Mapped[Decimal] = mapped_column(ExactDecimal())
    source: Mapped[str] = mapped_column(String(120), default="manual")
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class TrackedItemDocument(Base):
    """Private document stored with its asset or liability in SQLite."""

    __tablename__ = "tracked_item_documents"
    __table_args__ = (Index("ix_tracked_document_item", "item_id", "uploaded_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("tracked_items.id", ondelete="RESTRICT"))
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(120))
    content: Mapped[bytes] = mapped_column(LargeBinary())
    uploaded_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class TrackedItemTransaction(Base):
    """User tag connecting an account movement to a physical item."""

    __tablename__ = "tracked_item_transactions"
    __table_args__ = (UniqueConstraint("item_id", "transaction_id", name="uq_item_transaction"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("tracked_items.id", ondelete="RESTRICT"))
    transaction_id: Mapped[str] = mapped_column(ForeignKey("transactions.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class TrackedItemAccountLink(Base):
    """Optional reference from a physical item to its financing account."""

    __tablename__ = "tracked_item_account_links"
    __table_args__ = (UniqueConstraint("item_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(ForeignKey("tracked_items.id", ondelete="RESTRICT"))
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class TrackedValueResolution(Base):
    """Append-only selection of one value when same-date valuations conflict."""

    __tablename__ = "tracked_value_resolutions"
    __table_args__ = (Index("ix_tracked_value_resolution_group", "item_id", "group_key"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    item_id: Mapped[str] = mapped_column(
        ForeignKey("tracked_items.id", ondelete="RESTRICT")
    )
    group_key: Mapped[str] = mapped_column(String(64))
    selected_value_id: Mapped[str] = mapped_column(
        ForeignKey("tracked_item_values.id", ondelete="RESTRICT")
    )
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class FxRate(Base):
    """Dated source observation where one unit of base buys rate units of quote."""

    __tablename__ = "fx_rates"
    __table_args__ = (
        CheckConstraint(
            "base_currency GLOB '[A-Z][A-Z][A-Z]'", name="ck_fx_rate_base_currency"
        ),
        CheckConstraint(
            "quote_currency GLOB '[A-Z][A-Z][A-Z]'", name="ck_fx_rate_quote_currency"
        ),
        CheckConstraint("base_currency != quote_currency", name="ck_fx_rate_pair"),
        CheckConstraint("length(rate) BETWEEN 1 AND 64", name="ck_fx_rate_value"),
        Index("ix_fx_rate_pair_date", "base_currency", "quote_currency", "as_of_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    base_currency: Mapped[str] = mapped_column(String(3))
    quote_currency: Mapped[str] = mapped_column(String(3))
    as_of_date: Mapped[date] = mapped_column(Date())
    rate: Mapped[Decimal] = mapped_column(ExactDecimal())
    source: Mapped[str] = mapped_column(String(120))
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class FxRateResolution(Base):
    """Append-only source selection for conflicting rates on one pair and date."""

    __tablename__ = "fx_rate_resolutions"
    __table_args__ = (
        Index("ix_fx_rate_resolution_group", "base_currency", "quote_currency", "group_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    base_currency: Mapped[str] = mapped_column(String(3))
    quote_currency: Mapped[str] = mapped_column(String(3))
    as_of_date: Mapped[date] = mapped_column(Date())
    group_key: Mapped[str] = mapped_column(String(64))
    selected_rate_id: Mapped[str] = mapped_column(
        ForeignKey("fx_rates.id", ondelete="RESTRICT")
    )
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)
