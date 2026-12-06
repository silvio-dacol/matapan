"""Reviewed, overlap-aware persistence for dated brokerage observations."""

from collections import Counter
from datetime import datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from matapan.db import utc_now
from matapan.importers.parsers import ibkr
from matapan.models import (
    Account,
    BrokerageCashSnapshot,
    BrokerageImportDecisionAudit,
    BrokerageImportRow,
    BrokerageSettledCashSnapshot,
    ImportBatch,
    PortfolioAggregateSnapshot,
    PositionSnapshot,
    Security,
)
from matapan.services.import_locks import import_batch_lock

PREVIEW_LIFETIME = timedelta(minutes=30)


class ImportProblem(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _rows(session: Session, batch_id: str) -> list[BrokerageImportRow]:
    return list(
        session.scalars(
            select(BrokerageImportRow)
            .where(BrokerageImportRow.batch_id == batch_id)
            .order_by(BrokerageImportRow.row_number, BrokerageImportRow.id)
        )
    )


def _date(batch: ImportBatch):
    return batch.observed_end.date()


def _matches(session: Session, batch: ImportBatch, row: BrokerageImportRow):
    snapshot_date = _date(batch)
    if row.record_type == "position":
        snapshots = session.scalars(
            select(PositionSnapshot)
            .join(Security, PositionSnapshot.security_id == Security.id)
            .where(
                PositionSnapshot.account_id == batch.account_id,
                PositionSnapshot.as_of_date == snapshot_date,
                Security.provider == "ibkr",
                Security.identity_key == row.identity_key,
            )
            .order_by(PositionSnapshot.id)
        ).all()
        equivalent = [
            item
            for item in snapshots
            if item.currency_code == row.currency_code
            and item.quantity == row.quantity
            and item.market_value == row.market_value
        ]
    elif row.record_type == "cash":
        snapshot_model = (
            BrokerageSettledCashSnapshot
            if row.cash_measure == "ending_settled_cash"
            else BrokerageCashSnapshot
        )
        snapshots = session.scalars(
            select(snapshot_model)
            .where(
                snapshot_model.account_id == batch.account_id,
                snapshot_model.as_of_date == snapshot_date,
                snapshot_model.currency_code == row.currency_code,
            )
            .order_by(snapshot_model.id)
        ).all()
        equivalent = [item for item in snapshots if item.amount == row.amount]
    else:
        snapshots = session.scalars(
            select(PortfolioAggregateSnapshot)
            .where(
                PortfolioAggregateSnapshot.account_id == batch.account_id,
                PortfolioAggregateSnapshot.as_of_date == snapshot_date,
                PortfolioAggregateSnapshot.currency_code == row.currency_code,
            )
            .order_by(PortfolioAggregateSnapshot.id)
        ).all()
        equivalent = [item for item in snapshots if item.amount == row.amount]

    if snapshots and equivalent:
        if len(equivalent) == len(snapshots):
            return "duplicate", snapshots[0].source_row_id
        return "conflict", None
    if snapshots:
        return "conflict", None
    return "new", None


def _same_source_value(left: BrokerageImportRow, right: BrokerageImportRow) -> bool:
    if left.record_type == "position":
        return (
            left.currency_code == right.currency_code
            and left.quantity == right.quantity
            and left.market_value == right.market_value
        )
    return left.currency_code == right.currency_code and left.amount == right.amount


def _reclassify_rows(session: Session, batch: ImportBatch, rows: list[BrokerageImportRow]) -> bool:
    changed = False
    earlier: dict[tuple[str, str | None, str | None], BrokerageImportRow] = {}
    for row in rows:
        classification, duplicate_of = _matches(session, batch, row)
        key = (row.record_type, row.identity_key, row.cash_measure)
        parent = earlier.get(key)
        if parent is not None:
            if _same_source_value(row, parent):
                classification, duplicate_of = "duplicate", parent.id
            else:
                classification, duplicate_of = "conflict", None
        if classification != row.classification:
            row.classification = classification
            row.decision = (
                None
                if classification == "conflict"
                else ("link_duplicate" if classification == "duplicate" else "import_new")
            )
            changed = True
        row.duplicate_of_row_id = duplicate_of
        if row.decision != "skip":
            earlier.setdefault(key, row)
    return changed


def _row_view(row: BrokerageImportRow) -> dict:
    return {
        "id": row.id,
        "row_number": row.row_number,
        "record_type": row.record_type,
        "cash_measure": row.cash_measure,
        "classification": row.classification,
        "decision": row.decision,
        "currency_code": row.currency_code,
        "asset_category": row.asset_category,
        "symbol": row.symbol,
        "description": row.description,
        "quantity": format(row.quantity, "f") if row.quantity is not None else None,
        "amount": format(row.amount, "f") if row.amount is not None else None,
        "market_value": (format(row.market_value, "f") if row.market_value is not None else None),
        "errors": row.errors,
        "duplicate_of_row_id": row.duplicate_of_row_id,
    }


def preview_view(session: Session, batch: ImportBatch, *, rows_visible: bool = True) -> dict:
    rows = _rows(session, batch.id)
    return {
        "id": batch.id,
        "account_id": batch.account_id,
        "currency_code": batch.currency_code,
        "parser_id": batch.parser_id,
        "parser_version": batch.parser_version,
        "status": batch.status,
        "already_imported": batch.status == "committed",
        "expires_at": batch.expires_at,
        "observed_start": batch.observed_start,
        "observed_end": batch.observed_end,
        "counts": dict(Counter(row.classification for row in rows)),
        "warnings": batch.warnings,
        "rows": [_row_view(row) for row in rows] if rows_visible else [],
    }


def _make_row(
    session: Session,
    batch: ImportBatch,
    *,
    row_number: int,
    record_type: str,
    identity_key: str,
    currency_code: str,
    asset_category: str | None = None,
    symbol: str | None = None,
    description: str | None = None,
    isin: str | None = None,
    conid: str | None = None,
    cash_measure: str | None = None,
    quantity: Decimal | None = None,
    amount: Decimal | None = None,
    market_value: Decimal | None = None,
) -> BrokerageImportRow:
    row = BrokerageImportRow(
        batch_id=batch.id,
        row_number=row_number,
        record_type=record_type,
        classification="new",
        decision="import_new",
        errors=[],
        identity_key=identity_key,
        currency_code=currency_code,
        asset_category=asset_category,
        symbol=symbol,
        description=description,
        isin=isin,
        conid=conid,
        cash_measure=cash_measure,
        quantity=quantity,
        amount=amount,
        market_value=market_value,
    )
    classification, duplicate_of = _matches(session, batch, row)
    row.classification = classification
    row.duplicate_of_row_id = duplicate_of
    row.decision = (
        "link_duplicate"
        if classification == "duplicate"
        else (None if classification == "conflict" else "import_new")
    )
    session.add(row)
    session.flush()
    return row


def create_preview(session: Session, account_id: str, content: bytes, owner_hash: str) -> dict:
    statement = ibkr.parse_statement(content)
    session.execute(update(Account).where(Account.id == account_id).values(name=Account.name))
    account = session.get(Account, account_id)
    if account is None:
        raise ImportProblem(404, "Account not found")
    if account.revolut_product is not None:
        raise ImportProblem(422, "Create a separate Interactive Brokers brokerage account.")
    if account.institution and not any(
        token in account.institution.casefold() for token in ("interactive brokers", "ibkr")
    ):
        raise ImportProblem(422, "This account is configured for a different institution.")
    if account.currency_code != statement.base_currency:
        raise ImportProblem(
            422,
            f"The statement base currency is {statement.base_currency}; create the account "
            "with that currency and upload the statement again.",
        )

    existing = session.scalar(
        select(ImportBatch).where(
            ImportBatch.account_id == account.id,
            ImportBatch.file_hash == statement.file_hash,
            ImportBatch.parser_id == ibkr.PARSER_ID,
            ImportBatch.parser_version == ibkr.PARSER_VERSION,
        )
    )
    if existing:
        if existing.status == "committed":
            return preview_view(session, existing, rows_visible=existing.owner_hash == owner_hash)
        if existing.status == "preview" and existing.expires_at > utc_now():
            if existing.owner_hash != owner_hash:
                raise ImportProblem(
                    409, "This file has an active preview in another browser session."
                )
        else:
            existing.status = "preview"
            existing.owner_hash = owner_hash
            existing.expires_at = utc_now() + PREVIEW_LIFETIME
        session.commit()
        return preview_view(session, existing)

    batch = ImportBatch(
        account_id=account.id,
        currency_code=statement.base_currency,
        product="Brokerage",
        file_hash=statement.file_hash,
        parser_id=ibkr.PARSER_ID,
        parser_version=ibkr.PARSER_VERSION,
        owner_hash=owner_hash,
        observed_start=(
            datetime.combine(statement.period_start, time.min) if statement.period_start else None
        ),
        observed_end=datetime.combine(statement.period_end, time.min),
        warnings=list(statement.warnings),
        expires_at=utc_now() + PREVIEW_LIFETIME,
    )
    session.add(batch)
    session.flush()

    pending: dict[tuple, BrokerageImportRow] = {}
    for position in statement.positions:
        identity = ("position", position.identity_key)
        existing_row = pending.get(identity)
        if existing_row:
            same = (
                existing_row.currency_code == position.currency_code
                and existing_row.quantity == position.quantity
                and existing_row.market_value == position.market_value
            )
            classification = "duplicate" if same else "conflict"
            row = BrokerageImportRow(
                batch_id=batch.id,
                row_number=position.row_number,
                record_type="position",
                classification=classification,
                decision="link_duplicate" if same else None,
                errors=[],
                identity_key=position.identity_key,
                currency_code=position.currency_code,
                asset_category=position.asset_category,
                symbol=position.symbol,
                description=position.description,
                isin=position.isin,
                conid=position.conid,
                quantity=position.quantity,
                market_value=position.market_value,
                duplicate_of_row_id=existing_row.id if same else None,
            )
            session.add(row)
            session.flush()
        else:
            row = _make_row(
                session,
                batch,
                row_number=position.row_number,
                record_type="position",
                identity_key=position.identity_key,
                currency_code=position.currency_code,
                asset_category=position.asset_category,
                symbol=position.symbol,
                description=position.description,
                isin=position.isin,
                conid=position.conid,
                quantity=position.quantity,
                market_value=position.market_value,
            )
            pending[identity] = row

    for cash in statement.cash_balances:
        identity = ("cash", cash.currency_code)
        existing_row = pending.get(identity)
        if existing_row:
            same = existing_row.amount == cash.amount
            row = BrokerageImportRow(
                batch_id=batch.id,
                row_number=cash.row_number,
                record_type="cash",
                classification="duplicate" if same else "conflict",
                decision="link_duplicate" if same else None,
                errors=[],
                identity_key=cash.currency_code,
                currency_code=cash.currency_code,
                amount=cash.amount,
                duplicate_of_row_id=existing_row.id if same else None,
            )
            session.add(row)
            session.flush()
        else:
            row = _make_row(
                session,
                batch,
                row_number=cash.row_number,
                record_type="cash",
                identity_key=cash.currency_code,
                currency_code=cash.currency_code,
                amount=cash.amount,
            )
            pending[identity] = row

    if statement.aggregate:
        aggregate = statement.aggregate
        identity = ("aggregate", aggregate.currency_code)
        existing_row = pending.get(identity)
        if existing_row:
            same = existing_row.amount == aggregate.amount
            row = BrokerageImportRow(
                batch_id=batch.id,
                row_number=aggregate.row_number,
                record_type="aggregate",
                classification="duplicate" if same else "conflict",
                decision="link_duplicate" if same else None,
                errors=[],
                identity_key=aggregate.currency_code,
                currency_code=aggregate.currency_code,
                amount=aggregate.amount,
                duplicate_of_row_id=existing_row.id if same else None,
            )
            session.add(row)
            session.flush()
        else:
            _make_row(
                session,
                batch,
                row_number=aggregate.row_number,
                record_type="aggregate",
                identity_key=aggregate.currency_code,
                currency_code=aggregate.currency_code,
                amount=aggregate.amount,
            )

    session.commit()
    return preview_view(session, batch)


def _owned_batch(session: Session, batch_id: str, owner_hash: str) -> ImportBatch:
    batch = session.get(ImportBatch, batch_id)
    if batch is None or batch.parser_id != ibkr.PARSER_ID or batch.owner_hash != owner_hash:
        raise ImportProblem(404, "Brokerage import preview not found in this browser session")
    return batch


def read_preview(session: Session, batch_id: str, owner_hash: str) -> dict:
    batch = _owned_batch(session, batch_id, owner_hash)
    if batch.status == "preview" and batch.expires_at <= utc_now():
        raise ImportProblem(410, "This preview expired. Upload the statement again to review it.")
    return preview_view(
        session, batch, rows_visible=batch.status != "committed" or batch.owner_hash == owner_hash
    )


def refresh_preview(session: Session, batch_id: str, owner_hash: str) -> dict:
    batch = _owned_batch(session, batch_id, owner_hash)
    if batch.status != "preview" or batch.expires_at <= utc_now():
        raise ImportProblem(410, "This preview expired. Upload the statement again to review it.")
    _reclassify_rows(session, batch, _rows(session, batch.id))
    batch.expires_at = utc_now() + PREVIEW_LIFETIME
    session.commit()
    return preview_view(session, batch)


def commit_preview(
    session: Session,
    batch_id: str,
    owner_hash: str,
    decisions: list[dict],
) -> dict:
    with import_batch_lock(batch_id):
        return _commit_preview(session, batch_id, owner_hash, decisions)


def _commit_preview(
    session: Session,
    batch_id: str,
    owner_hash: str,
    decisions: list[dict],
) -> dict:
    batch = _owned_batch(session, batch_id, owner_hash)
    if batch.status == "committed":
        rows = _rows(session, batch.id)
        return _commit_result(batch, rows, already_imported=True)
    if batch.status != "preview" or batch.expires_at <= utc_now():
        raise ImportProblem(410, "This preview expired. Upload the statement again to review it.")

    account = session.execute(
        update(Account).where(Account.id == batch.account_id).values(name=Account.name)
    )
    if account.rowcount != 1:
        raise ImportProblem(404, "Account not found")
    batch = session.get(ImportBatch, batch_id)
    rows = _rows(session, batch.id)
    changes = _reclassify_rows(session, batch, rows)
    if changes:
        session.commit()
        raise ImportProblem(
            409, "The matching records changed. Refresh the preview and review it again."
        )

    requested = {item["row_id"]: item for item in decisions}
    row_ids = {row.id for row in rows}
    if requested.keys() - row_ids:
        raise ImportProblem(422, "A review decision refers to a row outside this preview.")
    for row in rows:
        choice = requested.get(row.id)
        action = choice["action"] if choice else row.decision
        if row.classification == "invalid":
            action = "skip"
        if action is None:
            raise ImportProblem(
                409, "Resolve each conflicting row as import or skip before confirmation."
            )
        if action == "link_duplicate" and row.classification != "duplicate":
            raise ImportProblem(
                422, "Only proven duplicate rows can link to an existing observation."
            )
        if action == "import_new" and row.classification not in {"new", "conflict"}:
            raise ImportProblem(422, "This row cannot create another observation.")
        if action not in {"import_new", "link_duplicate", "skip"}:
            raise ImportProblem(
                422, "Choose import, link duplicate, or skip for each reviewed row."
            )
        if choice:
            reason = choice.get("reason", "").strip()
            if not reason:
                raise ImportProblem(422, "Add a reason for each explicit brokerage row decision.")
            if action != row.decision:
                session.add(
                    BrokerageImportDecisionAudit(
                        row_id=row.id,
                        previous_decision=row.decision,
                        decision=action,
                        reason=reason[:500],
                    )
                )
        row.decision = action
        if action == "link_duplicate" and row.duplicate_of_row_id is None:
            raise ImportProblem(
                409, "The matching source observation changed. Refresh the preview."
            )
        if action == "link_duplicate":
            target = session.get(BrokerageImportRow, row.duplicate_of_row_id)
            if target is None or (target.batch_id == batch.id and target.decision == "skip"):
                raise ImportProblem(
                    409,
                    "The source row linked by this duplicate is not being imported. "
                    "Refresh the preview.",
                )

    created = 0
    for row in rows:
        if row.decision != "import_new":
            continue
        snapshot_date = _date(batch)
        if row.record_type == "position":
            security = session.scalar(
                select(Security).where(
                    Security.provider == "ibkr", Security.identity_key == row.identity_key
                )
            )
            if security is None:
                security = Security(
                    provider="ibkr",
                    identity_key=row.identity_key,
                    symbol=row.symbol,
                    description=row.description or row.symbol,
                    asset_category=row.asset_category or "Unknown",
                    isin=row.isin,
                    conid=row.conid,
                )
                session.add(security)
                session.flush()
            row.security_id = security.id
            session.add(
                PositionSnapshot(
                    account_id=batch.account_id,
                    security_id=security.id,
                    source_row_id=row.id,
                    as_of_date=snapshot_date,
                    quantity=row.quantity,
                    market_value=row.market_value,
                    currency_code=row.currency_code,
                )
            )
        elif row.record_type == "cash":
            snapshot_model = (
                BrokerageSettledCashSnapshot
                if row.cash_measure == "ending_settled_cash"
                else BrokerageCashSnapshot
            )
            session.add(
                snapshot_model(
                    account_id=batch.account_id,
                    source_row_id=row.id,
                    currency_code=row.currency_code,
                    as_of_date=snapshot_date,
                    amount=row.amount,
                )
            )
        else:
            session.add(
                PortfolioAggregateSnapshot(
                    account_id=batch.account_id,
                    source_row_id=row.id,
                    currency_code=row.currency_code,
                    as_of_date=snapshot_date,
                    amount=row.amount,
                )
            )
        created += 1

    batch.status = "committed"
    batch.committed_at = utc_now()
    session.commit()
    return _commit_result(batch, rows, created=created)


def _commit_result(
    batch: ImportBatch,
    rows: list[BrokerageImportRow],
    *,
    created: int = 0,
    already_imported: bool = False,
) -> dict:
    return {
        "id": batch.id,
        "status": batch.status,
        "created_observations": created,
        "linked_duplicates": sum(row.decision == "link_duplicate" for row in rows),
        "skipped_rows": sum(row.decision == "skip" for row in rows),
        "already_imported": already_imported,
    }


def cancel_preview(session: Session, batch_id: str, owner_hash: str) -> dict:
    batch = _owned_batch(session, batch_id, owner_hash)
    if batch.status != "preview" or batch.expires_at <= utc_now():
        raise ImportProblem(410, "This preview expired or is already finalized.")
    batch.status = "cancelled"
    session.commit()
    return {"status": batch.status}
