"""Local HTTP API for reviewed account imports and cash reconciliation."""

import hashlib
import re
import secrets
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import (
    Depends,
    FastAPI,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)
from sqlalchemy import or_, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.trustedhost import TrustedHostMiddleware

from matapan import __version__, brokerage_imports, brokerage_reports, imports
from matapan.db import database_url, make_engine, require_current_schema, utc_now
from matapan.importers.parsers import ibkr
from matapan.importers.parsers.revolut import MAX_FILE_BYTES, StatementError
from matapan.models import (
    Account,
    AccountBalance,
    AppSetting,
    BalanceResolution,
    BrokerageImportDecisionAudit,
    BrokerageImportRow,
    FxRate,
    ImportBatch,
    ImportDecisionAudit,
    ImportRow,
    ManualTransactionSource,
    TrackedItem,
    TrackedItemAccountLink,
    TrackedItemDocument,
    TrackedItemTransaction,
    TrackedItemValue,
    Transaction,
)
from matapan.reports import account_report, balance_group_key
from matapan.services import ecb_fx as ecb_fx_service
from matapan.services import net_worth as net_worth_service
from matapan.services import reconciliation_service as reconciliation
from matapan.services.import_locks import import_batch_lock


def calendar_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Send a calendar date in YYYY-MM-DD format")
    return date.fromisoformat(value)


CalendarDate = Annotated[date, BeforeValidator(calendar_date)]


def instant(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(Z|[+-][0-9]{2}:[0-9]{2})", value
    ):
        raise ValueError("Send an ISO timestamp with seconds and an explicit UTC offset")
    parsed = datetime.fromisoformat(value)
    if value[-1] != "Z" and int(value[-2:]) > 59:
        raise ValueError("UTC offset minutes must be between 00 and 59")
    if abs(parsed.utcoffset().total_seconds()) > 14 * 3600:
        raise ValueError("UTC offset must be between -14:00 and +14:00")
    return parsed


Instant = Annotated[AwareDatetime, BeforeValidator(instant)]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AccountCreate(RequestModel):
    name: str = Field(min_length=1, max_length=120)
    institution: str | None = Field(default=None, min_length=1, max_length=120)
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    revolut_product: Literal["Current", "Savings"] | None = None

    @field_validator("currency_code", mode="before")
    @classmethod
    def normalize_currency(cls, value):
        return value.strip().upper() if isinstance(value, str) else value


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    institution: str | None
    currency_code: str
    revolut_product: Literal["Current", "Savings"] | None
    created_at: datetime
    statement_timezone: str | None
    cash_allocation: str
    investment_allocation: str
    personal_allocation: str
    pension_allocation: str


class AccountAllocationUpdate(RequestModel):
    cash_allocation: Decimal = Field(max_digits=5, decimal_places=2, allow_inf_nan=False)
    investment_allocation: Decimal = Field(max_digits=5, decimal_places=2, allow_inf_nan=False)
    personal_allocation: Decimal = Field(max_digits=5, decimal_places=2, allow_inf_nan=False)
    pension_allocation: Decimal = Field(max_digits=5, decimal_places=2, allow_inf_nan=False)

    @field_validator(
        "cash_allocation", "investment_allocation", "personal_allocation", "pension_allocation",
        mode="before", json_schema_input_type=str,
    )
    @classmethod
    def exact_percentage(cls, value):
        if not isinstance(value, str) or not re.fullmatch(
            r"(?:100(?:\.0{1,2})?|[0-9]{1,2}(?:\.[0-9]{1,2})?)", value
        ):
            raise ValueError("Send an allocation percentage from 0 to 100 with up to two decimals")
        return Decimal(value)

    @model_validator(mode="after")
    def allocations_total_100(self):
        total = sum((getattr(self, field) for field in (
            "cash_allocation", "investment_allocation", "personal_allocation", "pension_allocation"
        )), Decimal(0))
        if total != Decimal(100):
            raise ValueError("Account allocation percentages must add up to 100")
        return self


class BalanceCreate(RequestModel):
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    as_of_date: CalendarDate
    amount: Decimal = Field(max_digits=28, decimal_places=8, allow_inf_nan=False)
    note: str | None = Field(default=None, max_length=500)
    effective_at: Instant | None = None

    @model_validator(mode="after")
    def matching_date(self):
        if self.effective_at and self.effective_at.date() != self.as_of_date:
            raise ValueError("as_of_date must match the local date of effective_at")
        return self

    @field_validator("currency_code", mode="before")
    @classmethod
    def normalize_currency(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("amount", mode="before", json_schema_input_type=str)
    @classmethod
    def exact_amount(cls, value):
        if not isinstance(value, str) or not re.fullmatch(
            r"-?(0|[1-9][0-9]*)(\.[0-9]{1,8})?", value
        ):
            raise ValueError("Send amount as a decimal string, for example '1234.50'")
        return Decimal(value)


class BalanceConflictDecision(RequestModel):
    selected_balance_id: UUID
    reason: str = Field(min_length=1, max_length=500)


class ImportRowReview(RequestModel):
    action: Literal["keep_separate", "link_duplicate", "skip"]
    transaction_id: UUID | None = None
    reason: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def require_target(self):
        if (self.action == "link_duplicate") != (self.transaction_id is not None):
            raise ValueError("transaction_id is required only for link_duplicate")
        return self


class ManualMovementCreate(RequestModel):
    posted_at: Instant
    amount: Decimal = Field(max_digits=28, decimal_places=8, allow_inf_nan=False)
    description: str = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("amount", mode="before", json_schema_input_type=str)
    @classmethod
    def exact_amount(cls, value):
        if not isinstance(value, str) or not re.fullmatch(
            r"-?(0|[1-9][0-9]*)(\.[0-9]{1,8})?", value
        ):
            raise ValueError("Send amount as a decimal string, for example '12.50'")
        if Decimal(value) == 0:
            raise ValueError("Manual movement amount must be non-zero")
        return Decimal(value)


class ImportTimeCorrection(RequestModel):
    posted_at: Instant
    reason: str = Field(min_length=1, max_length=500)


class BalanceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_id: UUID
    currency_code: str
    as_of_date: date
    amount: Decimal
    source: Literal["manual", "revolut"]
    status: Literal["user_confirmed", "source_reported"]
    source_timestamp: str | None
    note: str | None
    recorded_at: datetime
    effective_at: datetime | None
    effective_offset: str | None
    reporting_currency: str | None = None
    reporting_amount: Decimal | None = None
    fx_rate: Decimal | None = None
    fx_rate_as_of_date: date | None = None
    fx_source: str | None = None
    fx_status: str = "missing_fx"


class StatementTimezone(RequestModel):
    statement_timezone: str | None = Field(default=None, max_length=100)

    @field_validator("statement_timezone", mode="before")
    @classmethod
    def blank_override_is_unset(cls, value):
        return value.strip() or None if isinstance(value, str) else value


class MatapanTimezoneRead(BaseModel):
    default_statement_timezone: str | None


class MatapanTimezoneUpdate(RequestModel):
    default_statement_timezone: str = Field(min_length=1, max_length=100)


class ReportingCurrencyRead(BaseModel):
    reporting_currency: str | None
    fx_rates_cached_for_reporting_currency: str | None = None


class ReportingCurrencyUpdate(RequestModel):
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")

    @field_validator("reporting_currency", mode="before")
    @classmethod
    def normalize_currency(cls, value):
        return value.strip().upper() if isinstance(value, str) else value


class TrackedItemCreate(RequestModel):
    kind: Literal["asset", "liability"]
    category: Literal[
        "home", "vehicle", "jewellery", "personal_item", "mortgage", "loan", "credit", "other"
    ] = "other"
    name: str = Field(min_length=1, max_length=120)
    currency_code: str = Field(pattern=r"^[A-Z]{3}$")
    as_of_date: CalendarDate
    amount: Decimal = Field(max_digits=28, decimal_places=8, allow_inf_nan=False)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("currency_code", mode="before")
    @classmethod
    def normalize_currency(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("amount", mode="before", json_schema_input_type=str)
    @classmethod
    def exact_amount(cls, value):
        if not isinstance(value, str) or not re.fullmatch(
            r"(0|[1-9][0-9]*)(\.[0-9]{1,8})?", value
        ):
            raise ValueError("Send a non-negative amount as a decimal string")
        return Decimal(value)


class TrackedValueCreate(RequestModel):
    as_of_date: CalendarDate
    amount: Decimal = Field(max_digits=28, decimal_places=8, allow_inf_nan=False)
    note: str | None = Field(default=None, max_length=500)

    @field_validator("amount", mode="before", json_schema_input_type=str)
    @classmethod
    def exact_amount(cls, value):
        if not isinstance(value, str) or not re.fullmatch(
            r"(0|[1-9][0-9]*)(\.[0-9]{1,8})?", value
        ):
            raise ValueError("Send a non-negative amount as a decimal string")
        return Decimal(value)


class TrackedValueResolutionCreate(RequestModel):
    selected_value_id: UUID
    reason: str = Field(min_length=1, max_length=500)


class TrackedItemAccountLink(RequestModel):
    account_id: UUID | None


class TrackedItemTransactionLink(RequestModel):
    transaction_id: UUID


class FxRateCreate(RequestModel):
    base_currency: str = Field(pattern=r"^[A-Z]{3}$")
    quote_currency: str = Field(pattern=r"^[A-Z]{3}$")
    as_of_date: CalendarDate
    rate: Decimal = Field(max_digits=32, decimal_places=16, allow_inf_nan=False)
    source: str = Field(min_length=1, max_length=120)

    @field_validator("base_currency", "quote_currency", mode="before")
    @classmethod
    def normalize_currency(cls, value):
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator("rate", mode="before", json_schema_input_type=str)
    @classmethod
    def exact_rate(cls, value):
        if not isinstance(value, str) or not re.fullmatch(
            r"(0|[1-9][0-9]*)(\.[0-9]{1,16})?", value
        ):
            raise ValueError("Send the FX rate as a positive decimal string")
        rate = Decimal(value)
        if rate <= 0:
            raise ValueError("FX rate must be greater than zero")
        return rate

    @model_validator(mode="after")
    def currencies_must_differ(self):
        if self.base_currency == self.quote_currency:
            raise ValueError("Base and quote currencies must differ")
        return self


class FxRateResolutionCreate(RequestModel):
    base_currency: str = Field(pattern=r"^[A-Z]{3}$")
    quote_currency: str = Field(pattern=r"^[A-Z]{3}$")
    as_of_date: CalendarDate
    selected_rate_id: UUID
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("base_currency", "quote_currency", mode="before")
    @classmethod
    def normalize_currency(cls, value):
        return value.strip().upper() if isinstance(value, str) else value


class AdjustmentDecision(RequestModel):
    signature: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(min_length=1, max_length=500)


class AccountReport(BaseModel):
    account_id: UUID
    currency_code: str
    as_of_date: date
    scope: Literal["account_cash"]
    status: Literal["partial", "unavailable"]
    amount: Decimal | None
    balance_as_of_date: date | None
    balance_status: Literal["user_confirmed", "source_reported", "missing", "conflicted"]
    source: Literal["manual", "revolut"] | None
    source_timestamp: str | None
    balance_effective_at: datetime | None
    observation_ids: list[UUID]
    carried_forward: bool
    issues: list[str]
    resolution: dict | None = None
    reporting_currency: str | None = None
    reporting_amount: Decimal | None = None
    fx_rate: Decimal | None = None
    fx_rate_as_of_date: date | None = None
    fx_source: str | None = None
    fx_status: str = "missing_fx"


class HealthRead(BaseModel):
    status: Literal["ok"]
    database: Literal["ok"]
    version: str


class RowDecision(RequestModel):
    row_id: UUID
    action: Literal["keep_separate", "link_duplicate", "skip"]
    transaction_id: UUID | None = None

    @model_validator(mode="after")
    def require_target(self):
        if (self.action == "link_duplicate") != (self.transaction_id is not None):
            raise ValueError("transaction_id is required only for link_duplicate")
        return self


class ImportCommit(RequestModel):
    decisions: list[RowDecision] = Field(default_factory=list, max_length=10_000)
    include_balance: bool = True


class BrokerageRowDecision(RequestModel):
    row_id: UUID
    action: Literal["import_new", "link_duplicate", "skip"]
    reason: str = Field(min_length=1, max_length=500)


class BrokerageImportCommit(RequestModel):
    decisions: list[BrokerageRowDecision] = Field(default_factory=list, max_length=10_000)


class TransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_id: UUID
    currency_code: str
    product: str
    transaction_type: str
    posted_at: datetime
    posted_offset: str | None = None
    started_at: datetime
    amount: Decimal
    source_amount: Decimal
    fee: Decimal
    source_description: str
    import_row_ids: list[UUID] = Field(default_factory=list)
    source: Literal["import", "manual"] = "import"
    manual_reason: str | None = None
    reporting_currency: str | None = None
    reporting_amount: Decimal | None = None
    fx_rate: Decimal | None = None
    fx_rate_as_of_date: date | None = None
    fx_source: str | None = None
    fx_status: str = "missing_fx"


SESSION_COOKIE = "matapan_import_session"


def import_owner(request: Request, response: Response | None = None) -> str:
    token = request.cookies.get(SESSION_COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        if response is None:
            raise imports.ImportProblem(404, "Import preview not found in this browser session")
        token = secrets.token_urlsafe(32)
        response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="strict", max_age=86_400)
    return hashlib.sha256(token.encode()).hexdigest()


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.sessions() as session:
        yield session


DatabaseSession = Annotated[Session, Depends(get_session)]
PageLimit = Annotated[int, Query(ge=1, le=100)]
PageOffset = Annotated[int, Query(ge=0)]


def get_account(session: Session, account_id: UUID) -> Account:
    account = session.get(Account, str(account_id))
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


def _add_transaction_conversion(
    session: Session, result: TransactionRead, reporting_currency: str | None = None
) -> TransactionRead:
    if reporting_currency is None:
        setting = session.get(AppSetting, net_worth_service.REPORTING_CURRENCY_SETTING)
        reporting_currency = setting.value if setting else None
    converted = net_worth_service.transaction_conversion(
        session,
        result.amount,
        result.currency_code,
        reporting_currency,
        result.posted_at.date(),
    )
    for field, value in converted.items():
        setattr(result, field, value)
    return result


def _conversion_for_value(
    session: Session, amount: Decimal | str | None, currency: str, as_of: date
) -> dict:
    setting = session.get(AppSetting, net_worth_service.REPORTING_CURRENCY_SETTING)
    reporting_currency = setting.value if setting else None
    if amount is None:
        return {
            "reporting_currency": reporting_currency,
            "reporting_amount": None,
            "fx_rate": None,
            "fx_rate_as_of_date": None,
            "fx_source": None,
            "fx_status": "missing_value",
        }
    return net_worth_service.transaction_conversion(
        session, Decimal(amount), currency, reporting_currency, as_of
    )


def _add_account_report_conversion(session: Session, report: dict) -> dict:
    if report.get("amount") is None or report.get("balance_as_of_date") is None:
        setting = session.get(AppSetting, net_worth_service.REPORTING_CURRENCY_SETTING)
        report.update(
            reporting_currency=setting.value if setting else None,
            reporting_amount=None,
            fx_rate=None,
            fx_rate_as_of_date=None,
            fx_source=None,
            fx_status="missing_value",
        )
        return report
    report.update(
        _conversion_for_value(
            session,
            report["amount"],
            report["currency_code"],
            report["balance_as_of_date"],
        )
    )
    return report


def create_app(url: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        engine = make_engine(url or database_url())
        try:
            require_current_schema(engine)
            application.state.sessions = sessionmaker(engine, expire_on_commit=False)
            yield
        finally:
            engine.dispose()

    application = FastAPI(
        title="Matapan API",
        version=__version__,
        description=(
            "Local accounts, dated balance evidence, and timed cash reconciliation. "
            "Revolut CSV imports require a preview and explicit confirmation. "
            "Send monetary amounts as decimal strings."
        ),
        lifespan=lifespan,
    )
    application.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"]
    )

    @application.exception_handler(imports.ImportProblem)
    async def handle_import_problem(request: Request, error: imports.ImportProblem):
        return JSONResponse(status_code=error.status_code, content={"detail": error.detail})

    @application.exception_handler(brokerage_imports.ImportProblem)
    async def handle_brokerage_import_problem(
        request: Request, error: brokerage_imports.ImportProblem
    ):
        return JSONResponse(status_code=error.status_code, content={"detail": error.detail})

    @application.exception_handler(StatementError)
    async def handle_statement_error(request: Request, error: StatementError):
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @application.exception_handler(ibkr.StatementError)
    async def handle_ibkr_statement_error(request: Request, error: ibkr.StatementError):
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @application.get("/health", response_model=HealthRead, tags=["Health"])
    def health(session: DatabaseSession):
        try:
            session.execute(text("SELECT 1"))
        except SQLAlchemyError as error:
            raise HTTPException(status_code=503, detail="Database unavailable") from error
        return {"status": "ok", "database": "ok", "version": __version__}

    @application.post(
        "/api/v1/accounts",
        response_model=AccountRead,
        status_code=status.HTTP_201_CREATED,
        tags=["Accounts"],
    )
    def create_account(payload: AccountCreate, session: DatabaseSession):
        values = payload.model_dump()
        allocations = {
            "cash_allocation": "100",
            "investment_allocation": "0",
            "personal_allocation": "0",
            "pension_allocation": "0",
        }
        if values["institution"] and any(
            token in values["institution"].casefold()
            for token in ("interactive brokers", "ibkr")
        ):
            allocations = {
                "cash_allocation": "0",
                "investment_allocation": "100",
                "personal_allocation": "0",
                "pension_allocation": "0",
            }
        account = Account(**values, **allocations)
        session.add(account)
        session.commit()
        return account

    @application.get("/api/v1/accounts", response_model=list[AccountRead], tags=["Accounts"])
    def list_accounts(session: DatabaseSession, limit: PageLimit = 100, offset: PageOffset = 0):
        return session.scalars(
            select(Account).order_by(Account.created_at, Account.id).limit(limit).offset(offset)
        ).all()

    @application.get("/api/v1/accounts/{account_id}", response_model=AccountRead, tags=["Accounts"])
    def read_account(account_id: UUID, session: DatabaseSession):
        return get_account(session, account_id)

    @application.put(
        "/api/v1/accounts/{account_id}/allocation",
        response_model=AccountRead,
        tags=["Accounts"],
    )
    def update_account_allocation(
        account_id: UUID, payload: AccountAllocationUpdate, session: DatabaseSession
    ):
        account = get_account(session, account_id)
        for field, value in payload.model_dump().items():
            normalized = format(value.normalize(), "f")
            setattr(account, field, normalized)
        session.commit()
        return account

    @application.delete(
        "/api/v1/accounts/{account_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["Accounts"],
        summary="Delete an empty account",
        description=(
            "Permanently delete an account only when it has no balances, transactions, "
            "or import history (including cancelled or expired previews). "
            "Linked records are preserved and block deletion."
        ),
        responses={
            404: {"description": "Account not found"},
            409: {"description": "Account has linked records and cannot be deleted"},
        },
    )
    def delete_account(account_id: UUID, session: DatabaseSession):
        account = get_account(session, account_id)
        session.delete(account)
        try:
            # Database RESTRICT constraints protect linked data, including concurrent writes.
            session.commit()
        except IntegrityError as error:
            session.rollback()
            raise HTTPException(
                status_code=409,
                detail=(
                    "Account has balances, transactions, or import history and cannot be deleted."
                ),
            ) from error
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @application.post(
        "/api/v1/accounts/{account_id}/cash-balances",
        response_model=BalanceRead,
        status_code=status.HTTP_201_CREATED,
        tags=["Balances"],
        summary="Confirm a cash balance, optionally at a precise instant",
    )
    def create_balance(account_id: UUID, payload: BalanceCreate, session: DatabaseSession):
        account = reconciliation.lock_account(session, str(account_id))
        if payload.currency_code != account.currency_code:
            raise HTTPException(
                status_code=422, detail="Balance currency must match account currency"
            )
        values = payload.model_dump()
        if payload.effective_at:
            offset = payload.effective_at.strftime("%z")
            values["effective_offset"] = f"{offset[:3]}:{offset[3:]}"
        observation = AccountBalance(account_id=account.id, **values)
        session.add(observation)
        session.flush()
        reconciliation.sync_periods(session, account)
        session.commit()
        session.refresh(observation)
        result = BalanceRead.model_validate(observation)
        for field, value in _conversion_for_value(
            session, observation.amount, observation.currency_code, observation.as_of_date
        ).items():
            setattr(result, field, value)
        return result

    @application.post("/api/v1/accounts/{account_id}/transactions/manual", tags=["Transactions"])
    def create_manual_movement(
        account_id: UUID, payload: ManualMovementCreate, session: DatabaseSession
    ):
        account = reconciliation.lock_account(session, str(account_id))
        local_time = payload.posted_at.replace(tzinfo=None)
        offset = payload.posted_at.strftime("%z")
        offset = f"{offset[:3]}:{offset[3:]}"
        transaction = Transaction(
            account_id=account.id,
            currency_code=account.currency_code,
            product=account.revolut_product or "Manual",
            transaction_type="manual_movement",
            posted_at=local_time,
            posted_offset=offset,
            started_at=local_time,
            amount=payload.amount,
            source_amount=payload.amount,
            fee=Decimal(0),
            source_description=payload.description,
            fingerprint=hashlib.sha256(f"manual:{secrets.token_urlsafe(24)}".encode()).hexdigest(),
        )
        session.add(transaction)
        session.flush()
        session.add(ManualTransactionSource(transaction_id=transaction.id, reason=payload.reason))
        reconciliation.sync_periods(session, account)
        session.commit()
        result = TransactionRead.model_validate(transaction)
        result.source = "manual"
        result.manual_reason = payload.reason
        return _add_transaction_conversion(session, result)

    @application.put(
        "/api/v1/accounts/{account_id}/statement-timezone",
        response_model=AccountRead,
        tags=["Reconciliation"],
    )
    def set_statement_timezone(
        account_id: UUID, payload: StatementTimezone, session: DatabaseSession
    ):
        if payload.statement_timezone:
            reconciliation.timezone(payload.statement_timezone)
        account = reconciliation.lock_account(session, str(account_id))
        account.statement_timezone = payload.statement_timezone
        session.commit()
        return account

    @application.get(
        "/api/v1/settings/timezone", response_model=MatapanTimezoneRead, tags=["Settings"]
    )
    def read_matapan_timezone(session: DatabaseSession):
        setting = session.get(AppSetting, "default_statement_timezone")
        return {"default_statement_timezone": setting.value if setting else None}

    @application.put(
        "/api/v1/settings/timezone", response_model=MatapanTimezoneRead, tags=["Settings"]
    )
    def set_matapan_timezone(payload: MatapanTimezoneUpdate, session: DatabaseSession):
        reconciliation.timezone(payload.default_statement_timezone)
        setting = session.get(AppSetting, "default_statement_timezone")
        if setting is None:
            setting = AppSetting(
                key="default_statement_timezone", value=payload.default_statement_timezone
            )
            session.add(setting)
        else:
            setting.value = payload.default_statement_timezone
        session.commit()
        return {"default_statement_timezone": setting.value}

    @application.get(
        "/api/v1/settings/reporting-currency",
        response_model=ReportingCurrencyRead,
        tags=["Settings"],
    )
    def read_reporting_currency(session: DatabaseSession):
        setting = session.get(AppSetting, net_worth_service.REPORTING_CURRENCY_SETTING)
        cached = (
            session.get(
                AppSetting,
                ecb_fx_service.cache_currency_setting_key(setting.value),
            )
            if setting
            else None
        )
        return {
            "reporting_currency": setting.value if setting else None,
            "fx_rates_cached_for_reporting_currency": cached.value if cached else None,
        }

    @application.put(
        "/api/v1/settings/reporting-currency",
        response_model=ReportingCurrencyRead,
        tags=["Settings"],
    )
    def set_reporting_currency(
        payload: ReportingCurrencyUpdate, session: DatabaseSession
    ):
        setting = session.get(AppSetting, net_worth_service.REPORTING_CURRENCY_SETTING)
        if setting is None:
            setting = AppSetting(
                key=net_worth_service.REPORTING_CURRENCY_SETTING,
                value=payload.reporting_currency,
            )
            session.add(setting)
        else:
            setting.value = payload.reporting_currency
        session.commit()
        cached = session.get(
            AppSetting,
            ecb_fx_service.cache_currency_setting_key(setting.value),
        )
        return {
            "reporting_currency": setting.value,
            "fx_rates_cached_for_reporting_currency": cached.value if cached else None,
        }

    @application.get("/api/v1/net-worth", tags=["Reports"])
    def read_net_worth(
        as_of: CalendarDate,
        session: DatabaseSession,
        compare_to: CalendarDate | None = None,
    ):
        return net_worth_service.net_worth_report(session, as_of, compare_to)

    @application.get("/api/v1/tracked-items", tags=["Assets and liabilities"])
    def list_tracked_items(session: DatabaseSession):
        return net_worth_service.tracked_items(session)

    @application.get("/api/v1/tracked-items/{item_id}/documents", tags=["Assets and liabilities"])
    def list_tracked_item_documents(item_id: UUID, session: DatabaseSession):
        if session.get(TrackedItem, str(item_id)) is None:
            raise HTTPException(status_code=404, detail="Tracked item not found")
        documents = session.scalars(select(TrackedItemDocument).where(
            TrackedItemDocument.item_id == str(item_id)
        ).order_by(TrackedItemDocument.uploaded_at.desc())).all()
        return [{"id": doc.id, "filename": doc.filename, "content_type": doc.content_type,
                 "size": len(doc.content), "uploaded_at": doc.uploaded_at} for doc in documents]

    @application.post("/api/v1/tracked-items/{item_id}/documents", status_code=201, tags=["Assets and liabilities"])
    async def upload_tracked_item_document(item_id: UUID, file: UploadFile, session: DatabaseSession):
        if session.get(TrackedItem, str(item_id)) is None:
            raise HTTPException(status_code=404, detail="Tracked item not found")
        filename = (file.filename or "document").replace("\\", "/").split("/")[-1].strip()
        if not filename or len(filename) > 255:
            raise HTTPException(status_code=400, detail="Document filename is invalid")
        content = await file.read(15 * 1024 * 1024 + 1)
        if not content or len(content) > 15 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Documents must be between 1 byte and 15 MiB")
        document = TrackedItemDocument(item_id=str(item_id), filename=filename,
            content_type=(file.content_type or "application/octet-stream")[:120], content=content)
        session.add(document); session.commit()
        return {"id": document.id, "filename": document.filename, "content_type": document.content_type,
                "size": len(content), "uploaded_at": document.uploaded_at}

    @application.get("/api/v1/tracked-items/{item_id}/documents/{document_id}", tags=["Assets and liabilities"])
    def download_tracked_item_document(item_id: UUID, document_id: UUID, session: DatabaseSession):
        document = session.get(TrackedItemDocument, str(document_id))
        if document is None or document.item_id != str(item_id):
            raise HTTPException(status_code=404, detail="Document not found")
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", document.filename)
        return Response(content=document.content, media_type=document.content_type,
                        headers={"Content-Disposition": f'attachment; filename="{safe_name}"',
                                 "X-Content-Type-Options": "nosniff"})

    @application.delete("/api/v1/tracked-items/{item_id}/documents/{document_id}", status_code=204, tags=["Assets and liabilities"])
    def delete_tracked_item_document(item_id: UUID, document_id: UUID, session: DatabaseSession):
        document = session.get(TrackedItemDocument, str(document_id))
        if document is None or document.item_id != str(item_id):
            raise HTTPException(status_code=404, detail="Document not found")
        session.delete(document); session.commit()
        return Response(status_code=204)

    @application.post(
        "/api/v1/tracked-items",
        status_code=status.HTTP_201_CREATED,
        tags=["Assets and liabilities"],
    )
    def create_tracked_item(payload: TrackedItemCreate, session: DatabaseSession):
        item = TrackedItem(
            kind=payload.kind,
            category=payload.category,
            active=True,
            name=payload.name,
            currency_code=payload.currency_code,
        )
        session.add(item)
        session.flush()
        session.add(
            TrackedItemValue(
                item_id=item.id,
                as_of_date=payload.as_of_date,
                amount=payload.amount,
                source="manual",
                note=payload.note,
            )
        )
        session.commit()
        return next(
            value for value in net_worth_service.tracked_items(session) if value["id"] == item.id
        )

    @application.post(
        "/api/v1/tracked-items/{item_id}/valuations",
        status_code=status.HTTP_201_CREATED,
        tags=["Assets and liabilities"],
    )
    def add_tracked_value(
        item_id: UUID, payload: TrackedValueCreate, session: DatabaseSession
    ):
        item = session.get(TrackedItem, str(item_id))
        if item is None:
            raise HTTPException(status_code=404, detail="Tracked item not found")
        value = TrackedItemValue(
            item_id=item.id,
            as_of_date=payload.as_of_date,
            amount=payload.amount,
            source="manual",
            note=payload.note,
        )
        session.add(value)
        session.commit()
        return {
            "id": value.id,
            "item_id": value.item_id,
            "as_of_date": value.as_of_date,
            "amount": format(value.amount, "f"),
            "source": value.source,
            "note": value.note,
            "recorded_at": value.recorded_at,
        }

    @application.post(
        "/api/v1/tracked-items/{item_id}/valuation-resolution",
        tags=["Assets and liabilities"],
    )
    def select_tracked_value(
        item_id: UUID,
        payload: TrackedValueResolutionCreate,
        session: DatabaseSession,
    ):
        if session.get(TrackedItem, str(item_id)) is None:
            raise HTTPException(status_code=404, detail="Tracked item not found")
        try:
            return net_worth_service.resolve_tracked_value(
                session, str(item_id), str(payload.selected_value_id), payload.reason
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @application.put("/api/v1/tracked-items/{item_id}/related-account", tags=["Physical items"])
    def link_physical_item_account(item_id: UUID, payload: TrackedItemAccountLink, session: DatabaseSession):
        item = session.get(TrackedItem, str(item_id))
        if item is None or not item.active:
            raise HTTPException(status_code=404, detail="Physical item not found")
        account = session.get(Account, str(payload.account_id)) if payload.account_id else None
        if payload.account_id and account is None:
            raise HTTPException(status_code=404, detail="Account not found")
        link = session.scalar(select(TrackedItemAccountLink).where(
            TrackedItemAccountLink.item_id == item.id
        ))
        if account is None:
            if link is not None:
                session.delete(link)
        elif link is None:
            session.add(TrackedItemAccountLink(item_id=item.id, account_id=account.id))
        else:
            link.account_id = account.id
        session.commit()
        return {"item_id": item.id, "related_account_id": account.id if account else None}

    @application.get("/api/v1/tracked-items/{item_id}/transactions", tags=["Physical items"])
    def list_physical_item_transactions(item_id: UUID, session: DatabaseSession):
        item = session.get(TrackedItem, str(item_id))
        if item is None or not item.active:
            raise HTTPException(status_code=404, detail="Physical item not found")
        rows = session.execute(select(TrackedItemTransaction, Transaction, Account)
            .join(Transaction, Transaction.id == TrackedItemTransaction.transaction_id)
            .join(Account, Account.id == Transaction.account_id)
            .where(TrackedItemTransaction.item_id == item.id)
            .order_by(Transaction.posted_at.desc())).all()
        return [{"id": link.id, "transaction_id": tx.id, "account_id": tx.account_id,
                 "account_name": account.name, "description": tx.source_description,
                 "posted_at": tx.posted_at, "amount": format(tx.amount, "f"),
                 "currency_code": tx.currency_code} for link, tx, account in rows]

    @application.post("/api/v1/tracked-items/{item_id}/transactions", status_code=201, tags=["Physical items"])
    def link_physical_item_transaction(item_id: UUID, payload: TrackedItemTransactionLink, session: DatabaseSession):
        item = session.get(TrackedItem, str(item_id))
        tx = session.get(Transaction, str(payload.transaction_id))
        if item is None or not item.active:
            raise HTTPException(status_code=404, detail="Physical item not found")
        if tx is None:
            raise HTTPException(status_code=404, detail="Transaction not found")
        existing = session.scalar(select(TrackedItemTransaction).where(
            TrackedItemTransaction.item_id == item.id,
            TrackedItemTransaction.transaction_id == tx.id))
        if existing:
            return {"id": existing.id, "item_id": item.id, "transaction_id": tx.id}
        link = TrackedItemTransaction(item_id=item.id, transaction_id=tx.id)
        session.add(link); session.commit()
        return {"id": link.id, "item_id": item.id, "transaction_id": tx.id}

    @application.delete("/api/v1/tracked-items/{item_id}/transactions/{link_id}", status_code=204, tags=["Physical items"])
    def unlink_physical_item_transaction(item_id: UUID, link_id: UUID, session: DatabaseSession):
        link = session.get(TrackedItemTransaction, str(link_id))
        if link is None or link.item_id != str(item_id):
            raise HTTPException(status_code=404, detail="Expense tag not found")
        session.delete(link); session.commit()
        return Response(status_code=204)

    @application.get("/api/v1/fx-rates", tags=["FX"])
    def list_fx_rates(
        session: DatabaseSession,
        base_currency: str | None = Query(default=None, pattern=r"^[A-Z]{3}$"),
        quote_currency: str | None = Query(default=None, pattern=r"^[A-Z]{3}$"),
    ):
        return net_worth_service.fx_rates(session, base_currency, quote_currency)

    @application.post("/api/v1/fx-rates/ecb/sync", tags=["FX"])
    def sync_ecb_fx_rates(as_of: CalendarDate, session: DatabaseSession):
        try:
            return ecb_fx_service.sync_daily_reference_rates(
                session, as_of - timedelta(days=7), as_of
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except ecb_fx_service.ECBFXProviderError as error:
            raise HTTPException(status_code=502, detail=str(error)) from error

    @application.post("/api/v1/fx-rates/ecb/backfill", tags=["FX"])
    def backfill_ecb_fx_rates(session: DatabaseSession):
        setting = session.get(AppSetting, net_worth_service.REPORTING_CURRENCY_SETTING)
        if setting is None:
            raise HTTPException(status_code=409, detail="Choose a reporting currency first")
        try:
            return ecb_fx_service.sync_historical_reference_rates(session, setting.value)
        except ecb_fx_service.ECBFXProviderError as error:
            raise HTTPException(status_code=502, detail=str(error)) from error

    @application.post(
        "/api/v1/fx-rates",
        status_code=status.HTTP_201_CREATED,
        tags=["FX"],
    )
    def create_fx_rate(payload: FxRateCreate, session: DatabaseSession):
        rate = FxRate(
            base_currency=payload.base_currency,
            quote_currency=payload.quote_currency,
            as_of_date=payload.as_of_date,
            rate=payload.rate,
            source=payload.source,
        )
        session.add(rate)
        session.commit()
        return net_worth_service.fx_rate_view(rate)

    @application.post("/api/v1/fx-rates/resolution", tags=["FX"])
    def select_fx_rate(payload: FxRateResolutionCreate, session: DatabaseSession):
        try:
            return net_worth_service.resolve_fx_rate(
                session,
                payload.base_currency,
                payload.quote_currency,
                payload.as_of_date,
                str(payload.selected_rate_id),
                payload.reason,
            )
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @application.get("/api/v1/accounts/{account_id}/reconciliations", tags=["Reconciliation"])
    def list_reconciliations(account_id: UUID, session: DatabaseSession):
        return reconciliation.list_periods(session, get_account(session, account_id))

    @application.post(
        "/api/v1/reconciliations/{reconciliation_id}/accept-adjustment", tags=["Reconciliation"]
    )
    def accept_adjustment(
        reconciliation_id: UUID, payload: AdjustmentDecision, session: DatabaseSession
    ):
        return reconciliation.decide(
            session, str(reconciliation_id), payload.signature, payload.reason
        )

    @application.post(
        "/api/v1/reconciliations/{reconciliation_id}/reverse-adjustment", tags=["Reconciliation"]
    )
    def reverse_adjustment(
        reconciliation_id: UUID, payload: AdjustmentDecision, session: DatabaseSession
    ):
        return reconciliation.decide(
            session, str(reconciliation_id), payload.signature, payload.reason, reverse=True
        )

    @application.get("/api/v1/accounts/{account_id}/projection", tags=["Reports"])
    def read_projection(account_id: UUID, at: Instant, session: DatabaseSession):
        return reconciliation.projection(session, get_account(session, account_id), at)

    @application.get(
        "/api/v1/accounts/{account_id}/cash-balances",
        response_model=list[BalanceRead],
        tags=["Balances"],
    )
    def list_balances(
        account_id: UUID, session: DatabaseSession, limit: PageLimit = 100, offset: PageOffset = 0
    ):
        get_account(session, account_id)
        balances = session.scalars(
            select(AccountBalance)
            .where(AccountBalance.account_id == str(account_id))
            .order_by(
                AccountBalance.as_of_date.desc(), AccountBalance.recorded_at, AccountBalance.id
            )
            .limit(limit)
            .offset(offset)
        ).all()
        result = []
        for balance in balances:
            item = BalanceRead.model_validate(balance)
            for field, value in _conversion_for_value(
                session, balance.amount, balance.currency_code, balance.as_of_date
            ).items():
                setattr(item, field, value)
            result.append(item)
        return result

    @application.post(
        "/api/v1/accounts/{account_id}/balance-resolution",
        response_model=AccountReport,
        tags=["Balances"],
    )
    def resolve_balance_conflict(
        account_id: UUID, payload: BalanceConflictDecision, session: DatabaseSession
    ):
        account = reconciliation.lock_account(session, str(account_id))
        selected = session.get(AccountBalance, str(payload.selected_balance_id))
        if selected is None or selected.account_id != account.id:
            raise HTTPException(status_code=422, detail="Select evidence for this account.")
        observations = session.scalars(
            select(AccountBalance).where(
                AccountBalance.account_id == account.id,
                AccountBalance.currency_code == account.currency_code,
                AccountBalance.as_of_date == selected.as_of_date,
            )
        ).all()
        manual = [item for item in observations if item.source == "manual"]
        if manual and all(item.effective_at is not None for item in manual):
            latest = max(item.effective_at for item in manual)
            observations = [item for item in manual if item.effective_at == latest]
        elif not manual:
            latest = max(item.source_timestamp or "" for item in observations)
            observations = [
                item for item in observations if (item.source_timestamp or "") == latest
            ]
        if len({item.amount for item in observations}) < 2:
            raise HTTPException(status_code=409, detail="These observations do not conflict.")
        if selected.id not in {item.id for item in observations}:
            raise HTTPException(
                status_code=422, detail="Select one of the conflicting observations."
            )
        session.add(
            BalanceResolution(
                account_id=account.id,
                group_key=balance_group_key(account.id, observations),
                selected_balance_id=selected.id,
                reason=payload.reason,
            )
        )
        session.commit()
        return _add_account_report_conversion(
            session, account_report(session, account, selected.as_of_date)
        )

    @application.get(
        "/api/v1/accounts/{account_id}/report", response_model=AccountReport, tags=["Reports"]
    )
    def read_report(account_id: UUID, as_of: CalendarDate, session: DatabaseSession):
        return _add_account_report_conversion(
            session, account_report(session, get_account(session, account_id), as_of)
        )

    @application.get("/api/v1/accounts/{account_id}/brokerage-report", tags=["Reports"])
    def read_brokerage_report(account_id: UUID, as_of: CalendarDate, session: DatabaseSession):
        account = get_account(session, account_id)
        report = brokerage_reports.brokerage_report(session, account, as_of)
        for collection, amount_field in (
            (report["positions"], "market_value"),
            (report["cash_balances"], "amount"),
        ):
            for item in collection:
                item.update(
                    _conversion_for_value(
                        session,
                        item[amount_field],
                        item["currency_code"],
                        item["as_of_date"],
                    )
                )
        if report["aggregate"]:
            report["aggregate"].update(
                _conversion_for_value(
                    session,
                    report["aggregate"]["amount"],
                    report["aggregate"]["currency_code"],
                    report["aggregate"]["as_of_date"],
                )
            )
        # Match net worth: calculate brokerage equity from the selected dated
        # cash and position components, converting each observation individually.
        components = report["positions"] + report["cash_balances"]
        calculated = None
        if report["positions"] and report["cash_balances"] and all(
            not item["conflict"] and item["reporting_amount"] is not None
            for item in components
        ):
            calculated = {
                "amount": format(
                    sum((Decimal(item["reporting_amount"]) for item in components), Decimal(0)),
                    "f",
                ),
                "currency_code": components[0]["reporting_currency"],
            }
        report["calculated_equity"] = calculated
        return report

    @application.post("/api/v1/imports/preview", tags=["Imports"])
    def preview_import(
        account_id: Annotated[UUID, Form()],
        file: UploadFile,
        request: Request,
        response: Response,
        session: DatabaseSession,
    ):
        content = file.file.read(MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            raise HTTPException(status_code=413, detail="Statement exceeds the 10 MiB file limit")
        owner_hash = import_owner(request, response)
        account = get_account(session, account_id)
        if account.institution and any(
            token in account.institution.casefold() for token in ("interactive brokers", "ibkr")
        ):
            return brokerage_imports.create_preview(session, str(account_id), content, owner_hash)
        return imports.create_preview(session, str(account_id), content, owner_hash)

    @application.get("/api/v1/accounts/{account_id}/import-history", tags=["Imports"])
    def import_history(account_id: UUID, session: DatabaseSession):
        get_account(session, account_id)
        batches = session.scalars(
            select(ImportBatch)
            .where(ImportBatch.account_id == str(account_id))
            .order_by(ImportBatch.created_at.desc(), ImportBatch.id.desc())
        ).all()
        history = []
        for batch in batches:
            if batch.parser_id == ibkr.PARSER_ID:
                brokerage_rows = session.scalars(
                    select(BrokerageImportRow)
                    .where(BrokerageImportRow.batch_id == batch.id)
                    .order_by(BrokerageImportRow.row_number)
                ).all()
                rows = []
                for row in brokerage_rows:
                    audit = session.scalars(
                        select(BrokerageImportDecisionAudit)
                        .where(BrokerageImportDecisionAudit.row_id == row.id)
                        .order_by(
                            BrokerageImportDecisionAudit.created_at,
                            BrokerageImportDecisionAudit.id,
                        )
                    ).all()
                    rows.append(
                        {
                            "id": row.id,
                            "row_number": row.row_number,
                            "classification": row.classification,
                            "decision": row.decision,
                            "transaction_id": None,
                            "record_type": row.record_type,
                            "cash_measure": row.cash_measure,
                            "currency_code": row.currency_code,
                            "quantity": format(row.quantity, "f")
                            if row.quantity is not None
                            else None,
                            "market_value": (
                                format(row.market_value, "f")
                                if row.market_value is not None
                                else None
                            ),
                            "description": row.symbol
                            or row.description
                            or row.currency_code
                            or row.record_type,
                            "posted_at": batch.observed_end,
                            "corrected_posted_at": None,
                            "corrected_offset": None,
                            "amount": (
                                format(row.market_value, "f")
                                if row.market_value is not None
                                else format(row.amount, "f")
                                if row.amount is not None
                                else None
                            ),
                            "candidates": [],
                            "decision_history": [
                                {
                                    "id": item.id,
                                    "previous_decision": item.previous_decision,
                                    "decision": item.decision,
                                    "reason": item.reason,
                                    "created_at": item.created_at,
                                }
                                for item in audit
                            ],
                        }
                    )
            else:
                rows = [
                    {
                        "id": row.id,
                        "row_number": row.row_number,
                        "classification": row.classification,
                        "decision": row.decision,
                        "transaction_id": row.transaction_id,
                        "description": row.source_description,
                        "posted_at": row.posted_at,
                        "corrected_posted_at": row.corrected_posted_at,
                        "corrected_offset": row.corrected_offset,
                        "amount": format(row.amount, "f") if row.amount is not None else None,
                        "candidates": [
                            {
                                "id": item.id,
                                "description": item.source_description,
                                "amount": format(item.amount, "f"),
                            }
                            for item in imports.match_candidates(session, batch, [row]).get(
                                row.fingerprint, []
                            )
                        ],
                    }
                    for row in session.scalars(
                        select(ImportRow)
                        .where(ImportRow.batch_id == batch.id)
                        .order_by(ImportRow.row_number)
                    )
                ]
            history.append(
                {
                    "id": batch.id,
                    "status": batch.status,
                    "created_at": batch.created_at,
                    "committed_at": batch.committed_at,
                    "observed_start": batch.observed_start,
                    "observed_end": batch.observed_end,
                    "parser_id": batch.parser_id,
                    "warnings": batch.warnings,
                    "rows": rows,
                }
            )
        return history

    @application.get("/api/v1/import-rows/{row_id}/decision-history", tags=["Imports"])
    def import_decision_history(row_id: UUID, session: DatabaseSession):
        if session.get(ImportRow, str(row_id)) is None:
            raise HTTPException(status_code=404, detail="Import row not found")
        return session.scalars(
            select(ImportDecisionAudit)
            .where(ImportDecisionAudit.row_id == str(row_id))
            .order_by(ImportDecisionAudit.created_at, ImportDecisionAudit.id)
        ).all()

    @application.post("/api/v1/import-rows/{row_id}/review", tags=["Imports"])
    def review_import_row(row_id: UUID, payload: ImportRowReview, session: DatabaseSession):
        row = session.get(ImportRow, str(row_id))
        if row is None:
            raise HTTPException(status_code=404, detail="Import row not found")
        batch = session.get(ImportBatch, row.batch_id)
        account = reconciliation.lock_account(session, batch.account_id)
        row = session.get(ImportRow, str(row_id))
        if batch.status != "committed":
            raise HTTPException(
                status_code=409, detail="Only committed import decisions can be revised."
            )
        if row.classification in {"invalid", "excluded"} and payload.action != "skip":
            raise HTTPException(status_code=422, detail="This row cannot create a movement.")
        target = str(payload.transaction_id) if payload.transaction_id else None
        if payload.action == "link_duplicate":
            candidates = imports.match_candidates(session, batch, [row]).get(row.fingerprint, [])
            if target not in {item.id for item in candidates}:
                raise HTTPException(
                    status_code=422, detail="Target is not a matching transaction in this account."
                )
        previous_action, previous_target = row.decision, row.transaction_id
        if payload.action == "keep_separate":
            reusable = (
                row.transaction_id if row.decision in {"import_new", "keep_separate"} else None
            )
            if row.decision == "skip":
                last_audit = session.scalar(
                    select(ImportDecisionAudit)
                    .where(ImportDecisionAudit.row_id == row.id)
                    .order_by(ImportDecisionAudit.created_at.desc(), ImportDecisionAudit.id.desc())
                )
                if last_audit and last_audit.previous_action in {"import_new", "keep_separate"}:
                    reusable = last_audit.previous_transaction_id
            if reusable:
                target = reusable
            else:
                transaction = Transaction(
                    account_id=batch.account_id,
                    currency_code=row.currency_code,
                    product=row.product,
                    transaction_type=row.transaction_type,
                    posted_at=row.posted_at,
                    started_at=row.started_at,
                    amount=row.amount,
                    source_amount=row.source_amount,
                    fee=row.fee,
                    source_description=row.source_description,
                    fingerprint=row.fingerprint,
                )
                session.add(transaction)
                session.flush()
                target = transaction.id
        session.add(
            ImportDecisionAudit(
                row_id=row.id,
                previous_action=previous_action,
                previous_transaction_id=previous_target,
                action=payload.action,
                transaction_id=target,
                reason=payload.reason,
            )
        )
        row.decision = payload.action
        row.decided_at = utc_now()
        row.transaction_id = target if payload.action != "skip" else previous_target
        reconciliation.sync_periods(session, account)
        session.commit()
        return {"row_id": row.id, "decision": row.decision, "transaction_id": row.transaction_id}

    @application.post("/api/v1/import-rows/{row_id}/correct-time", tags=["Imports"])
    def correct_import_time(row_id: UUID, payload: ImportTimeCorrection, session: DatabaseSession):
        row = session.get(ImportRow, str(row_id))
        if row is None:
            raise HTTPException(status_code=404, detail="Import row not found")
        batch = session.get(ImportBatch, row.batch_id)
        account = reconciliation.lock_account(session, batch.account_id)
        row = session.get(ImportRow, str(row_id))
        if batch.status != "committed" or row.decision == "skip" or not row.transaction_id:
            raise HTTPException(
                status_code=409, detail="Only an accepted movement can be corrected."
            )
        linked_rows = session.scalars(
            select(ImportRow.id).where(
                ImportRow.transaction_id == row.transaction_id, ImportRow.decision != "skip"
            )
        ).all()
        if len(linked_rows) > 1:
            raise HTTPException(
                status_code=409,
                detail="Separate this linked source row before correcting its time.",
            )
        transaction = session.get(Transaction, row.transaction_id)
        local_time = payload.posted_at.replace(tzinfo=None)
        offset = payload.posted_at.strftime("%z")
        offset = f"{offset[:3]}:{offset[3:]}"
        session.add(
            ImportDecisionAudit(
                row_id=row.id,
                previous_action=row.decision,
                previous_transaction_id=row.transaction_id,
                action="time_correction",
                transaction_id=row.transaction_id,
                reason=payload.reason,
                previous_posted_at=transaction.posted_at,
                posted_at=local_time,
                previous_posted_offset=transaction.posted_offset,
                posted_offset=offset,
            )
        )
        row.corrected_posted_at = local_time
        row.corrected_offset = offset
        transaction.posted_at = local_time
        transaction.posted_offset = offset
        reconciliation.sync_periods(session, account)
        session.commit()
        return {
            "row_id": row.id,
            "source_posted_at": row.posted_at,
            "corrected_posted_at": row.corrected_posted_at,
            "corrected_offset": row.corrected_offset,
        }

    @application.get("/api/v1/imports/{preview_id}", tags=["Imports"])
    def read_import(preview_id: UUID, request: Request, session: DatabaseSession):
        batch = session.get(ImportBatch, str(preview_id))
        if batch and batch.parser_id == ibkr.PARSER_ID:
            return brokerage_imports.refresh_preview(
                session, str(preview_id), import_owner(request)
            )
        return imports.read_preview(session, str(preview_id), import_owner(request))

    @application.post("/api/v1/imports/{preview_id}/commit", tags=["Imports"])
    def commit_import(
        preview_id: UUID,
        payload: ImportCommit | BrokerageImportCommit,
        request: Request,
        session: DatabaseSession,
    ):
        with import_batch_lock(str(preview_id)):
            batch = session.get(ImportBatch, str(preview_id))
            if batch and batch.parser_id == ibkr.PARSER_ID:
                if isinstance(payload, BrokerageImportCommit):
                    decisions = payload.decisions
                elif isinstance(payload, ImportCommit) and not payload.decisions:
                    decisions = []
                else:
                    raise HTTPException(
                        status_code=422,
                        detail=(
                            "Brokerage decisions require import_new, link_duplicate, or skip "
                            "with a reason."
                        ),
                    )
                return brokerage_imports.commit_preview(
                    session,
                    str(preview_id),
                    import_owner(request),
                    [decision.model_dump(mode="json") for decision in decisions],
                )
            if not isinstance(payload, ImportCommit):
                raise HTTPException(status_code=422, detail="Invalid bank import decisions.")
            return imports.commit_preview(
                session,
                str(preview_id),
                import_owner(request),
                [decision.model_dump() for decision in payload.decisions],
                payload.include_balance,
            )

    @application.post("/api/v1/imports/{preview_id}/cancel", tags=["Imports"])
    def cancel_import(preview_id: UUID, request: Request, session: DatabaseSession):
        batch = session.get(ImportBatch, str(preview_id))
        if batch and batch.parser_id == ibkr.PARSER_ID:
            return brokerage_imports.cancel_preview(session, str(preview_id), import_owner(request))
        return imports.cancel_preview(session, str(preview_id), import_owner(request))

    @application.get(
        "/api/v1/accounts/{account_id}/transactions",
        response_model=list[TransactionRead],
        tags=["Transactions"],
    )
    def list_transactions(
        account_id: UUID,
        session: DatabaseSession,
        limit: PageLimit = 100,
        offset: PageOffset = 0,
    ):
        get_account(session, account_id)
        transactions = session.scalars(
            select(Transaction)
            .where(Transaction.account_id == str(account_id))
            .where(
                or_(
                    Transaction.product == "Manual",
                    Transaction.id.in_(
                        select(ImportRow.transaction_id)
                        .where(ImportRow.transaction_id.is_not(None), ImportRow.decision != "skip")
                        .distinct()
                    ),
                )
            )
            .order_by(Transaction.posted_at.desc(), Transaction.id)
            .limit(limit)
            .offset(offset)
        ).all()
        provenance = {}
        setting = session.get(AppSetting, net_worth_service.REPORTING_CURRENCY_SETTING)
        reporting_currency = setting.value if setting else None
        if transactions:
            for row_id, transaction_id in session.execute(
                select(ImportRow.id, ImportRow.transaction_id).where(
                    ImportRow.transaction_id.in_([item.id for item in transactions]),
                    ImportRow.decision != "skip",
                )
            ):
                provenance.setdefault(transaction_id, []).append(row_id)
        result = []
        for transaction in transactions:
            item = TransactionRead.model_validate(transaction)
            item.import_row_ids = [UUID(row_id) for row_id in provenance.get(transaction.id, [])]
            manual_source = session.get(ManualTransactionSource, transaction.id)
            if manual_source:
                item.source = "manual"
                item.manual_reason = manual_source.reason
            item = _add_transaction_conversion(session, item, reporting_currency)
            result.append(item)
        return result

    return application


app = create_app()
