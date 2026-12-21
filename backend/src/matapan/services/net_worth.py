"""Dated multi-currency net-worth reporting and manual valuation records."""

import hashlib
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from matapan import brokerage_reports
from matapan.models import (
    Account,
    AppSetting,
    FxRate,
    FxRateResolution,
    TrackedItem,
    TrackedItemAccountLink,
    TrackedItemValue,
    TrackedValueResolution,
)
from matapan.reports import account_report

RATE_MAX_AGE_DAYS = 7
MANUAL_VALUE_MAX_AGE_DAYS = 365
CASH_MAX_AGE_DAYS = 7
POSITION_MAX_AGE_DAYS = 7
REPORTING_CURRENCY_SETTING = "reporting_currency"


def _group_key(ids: list[str]) -> str:
    return hashlib.sha256(",".join(sorted(ids)).encode()).hexdigest()


def tracked_items(session: Session) -> list[dict]:
    items = session.scalars(select(TrackedItem).where(TrackedItem.active.is_(True)).order_by(TrackedItem.kind, TrackedItem.name)).all()
    if not items:
        return []
    values = session.scalars(
        select(TrackedItemValue)
        .where(TrackedItemValue.item_id.in_([item.id for item in items]))
        .order_by(TrackedItemValue.as_of_date.desc(), TrackedItemValue.recorded_at.desc())
    ).all()
    resolutions = session.scalars(
        select(TrackedValueResolution)
        .where(TrackedValueResolution.item_id.in_([item.id for item in items]))
        .order_by(TrackedValueResolution.created_at)
    ).all()
    account_links = session.scalars(
        select(TrackedItemAccountLink).where(
            TrackedItemAccountLink.item_id.in_([item.id for item in items])
        )
    ).all()
    by_item: dict[str, list[TrackedItemValue]] = defaultdict(list)
    resolution_by_value: dict[str, list[TrackedValueResolution]] = defaultdict(list)
    account_by_item = {link.item_id: link.account_id for link in account_links}
    for value in values:
        by_item[value.item_id].append(value)
    for resolution in resolutions:
        resolution_by_value[resolution.selected_value_id].append(resolution)
    return [
        {
            "id": item.id,
            "kind": item.kind,
            "category": item.category,
            "related_account_id": account_by_item.get(item.id),
            "name": item.name,
            "currency_code": item.currency_code,
            "created_at": item.created_at,
            "valuations": [
                {
                    "id": value.id,
                    "as_of_date": value.as_of_date,
                    "amount": format(value.amount, "f"),
                    "source": value.source,
                    "note": value.note,
                    "recorded_at": value.recorded_at,
                    "resolution_history": [
                        {
                            "reason": resolution.reason,
                            "created_at": resolution.created_at,
                        }
                        for resolution in resolution_by_value[value.id]
                    ],
                }
                for value in by_item[item.id]
            ],
        }
        for item in items
    ]


def fx_rates(
    session: Session, base_currency: str | None = None, quote_currency: str | None = None
) -> list[dict]:
    query = select(FxRate)
    if base_currency:
        query = query.where(FxRate.base_currency == base_currency)
    if quote_currency:
        query = query.where(FxRate.quote_currency == quote_currency)
    rates = session.scalars(
        query.order_by(FxRate.as_of_date.desc(), FxRate.base_currency, FxRate.id).limit(500)
    ).all()
    resolutions = session.scalars(
        select(FxRateResolution)
        .where(FxRateResolution.selected_rate_id.in_([rate.id for rate in rates]))
        .order_by(FxRateResolution.created_at)
    ).all() if rates else []
    resolution_by_rate: dict[str, list[FxRateResolution]] = defaultdict(list)
    for resolution in resolutions:
        resolution_by_rate[resolution.selected_rate_id].append(resolution)
    return [
        {
            "id": rate.id,
            "base_currency": rate.base_currency,
            "quote_currency": rate.quote_currency,
            "as_of_date": rate.as_of_date,
            "rate": format(rate.rate, "f"),
            "source": rate.source,
            "recorded_at": rate.recorded_at,
            "resolution_history": [
                {
                    "reason": resolution.reason,
                    "created_at": resolution.created_at,
                }
                for resolution in resolution_by_rate[rate.id]
            ],
        }
        for rate in rates
    ]


def fx_rate_view(rate: FxRate) -> dict:
    return {
        "id": rate.id,
        "base_currency": rate.base_currency,
        "quote_currency": rate.quote_currency,
        "as_of_date": rate.as_of_date,
        "rate": format(rate.rate, "f"),
        "source": rate.source,
        "recorded_at": rate.recorded_at,
        "resolution_history": [],
    }


def resolve_tracked_value(
    session: Session, item_id: str, selected_value_id: str, reason: str
) -> dict:
    values = session.scalars(
        select(TrackedItemValue)
        .where(
            TrackedItemValue.item_id == item_id,
            TrackedItemValue.as_of_date
            == select(TrackedItemValue.as_of_date)
            .where(TrackedItemValue.id == selected_value_id)
            .scalar_subquery(),
        )
        .order_by(TrackedItemValue.id)
    ).all()
    if len({value.amount for value in values}) < 2:
        raise ValueError("These valuations do not contain a conflict to resolve")
    if selected_value_id not in {value.id for value in values}:
        raise ValueError("Selected valuation is not part of this conflict")
    group_key = _group_key([value.id for value in values])
    resolution = TrackedValueResolution(
        item_id=item_id,
        group_key=group_key,
        selected_value_id=selected_value_id,
        reason=reason,
    )
    session.add(resolution)
    session.commit()
    return {
        "id": resolution.id,
        "item_id": item_id,
        "selected_value_id": selected_value_id,
        "reason": reason,
        "created_at": resolution.created_at,
    }


def resolve_fx_rate(
    session: Session,
    base_currency: str,
    quote_currency: str,
    as_of_date: date,
    selected_rate_id: str,
    reason: str,
) -> dict:
    rates = session.scalars(
        select(FxRate)
        .where(
            FxRate.base_currency == base_currency,
            FxRate.quote_currency == quote_currency,
            FxRate.as_of_date == as_of_date,
        )
        .order_by(FxRate.id)
    ).all()
    if len({rate.rate for rate in rates}) < 2:
        raise ValueError("These FX rates do not contain a conflict to resolve")
    if selected_rate_id not in {rate.id for rate in rates}:
        raise ValueError("Selected FX rate is not part of this conflict")
    resolution = FxRateResolution(
        base_currency=base_currency,
        quote_currency=quote_currency,
        as_of_date=as_of_date,
        group_key=_group_key([rate.id for rate in rates]),
        selected_rate_id=selected_rate_id,
        reason=reason,
    )
    session.add(resolution)
    session.commit()
    return {
        "id": resolution.id,
        "base_currency": base_currency,
        "quote_currency": quote_currency,
        "as_of_date": as_of_date,
        "selected_rate_id": selected_rate_id,
        "reason": reason,
        "created_at": resolution.created_at,
    }


def _round_reporting(value: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = max(64, len(value.as_tuple().digits) + 4, value.adjusted() + 4)
        context.rounding = ROUND_HALF_UP
        return value.quantize(Decimal("0.01"))


def _reporting_text(value: Decimal) -> str:
    return format(_round_reporting(value), "f")


def _resolve_value(
    session: Session, values: list[TrackedItemValue], item_id: str
) -> tuple[TrackedItemValue | None, list[dict], bool]:
    candidate_ids = [value.id for value in values]
    candidates = [
        {"id": value.id, "amount": format(value.amount, "f"), "note": value.note}
        for value in values
    ]
    if len({value.amount for value in values}) == 1:
        return values[0], candidates, False
    group_key = _group_key(candidate_ids)
    resolution = session.scalar(
        select(TrackedValueResolution)
        .where(
            TrackedValueResolution.item_id == item_id,
            TrackedValueResolution.group_key == group_key,
        )
        .order_by(TrackedValueResolution.created_at.desc(), TrackedValueResolution.id.desc())
    )
    selected = next(
        (
            value
            for value in values
            if resolution and value.id == resolution.selected_value_id
        ),
        None,
    )
    return selected, candidates, selected is None


def _select_pair_rate(
    session: Session,
    base_currency: str,
    quote_currency: str,
    as_of: date,
    *,
    exact_date: bool = False,
) -> tuple[FxRate | None, list[dict], bool]:
    date_filter = FxRate.as_of_date == as_of if exact_date else FxRate.as_of_date <= as_of
    rows = session.scalars(
        select(FxRate)
        .where(
            FxRate.base_currency == base_currency,
            FxRate.quote_currency == quote_currency,
            date_filter,
        )
        .order_by(FxRate.as_of_date.desc(), FxRate.recorded_at, FxRate.id)
    ).all()
    if not rows:
        return None, [], False
    latest_date = rows[0].as_of_date
    latest = [rate for rate in rows if rate.as_of_date == latest_date]
    candidates = [
        {
            "id": rate.id,
            "rate": format(rate.rate, "f"),
            "source": rate.source,
            "as_of_date": rate.as_of_date,
            "base_currency": base_currency,
            "quote_currency": quote_currency,
        }
        for rate in latest
    ]
    if len({rate.rate for rate in latest}) == 1:
        return latest[0], candidates, False
    group_key = _group_key([rate.id for rate in latest])
    resolution = session.scalar(
        select(FxRateResolution)
        .where(
            FxRateResolution.base_currency == base_currency,
            FxRateResolution.quote_currency == quote_currency,
            FxRateResolution.group_key == group_key,
        )
        .order_by(FxRateResolution.created_at.desc(), FxRateResolution.id.desc())
    )
    selected = next(
        (rate for rate in latest if resolution and rate.id == resolution.selected_rate_id), None
    )
    return selected, candidates, selected is None


def _select_rate(
    session: Session, base_currency: str, quote_currency: str, as_of: date
) -> tuple[FxRate | SimpleNamespace | None, list[dict], bool, str | None, str | None]:
    direct, candidates, conflict = _select_pair_rate(
        session, base_currency, quote_currency, as_of
    )
    if base_currency == "EUR":
        return direct, candidates, conflict, base_currency, quote_currency
    # ECB observations are EUR-base. Use the latest date common to both legs so
    # that a cross rate never combines observations from different days.
    if quote_currency == "EUR":
        if direct is not None or conflict:
            return direct, candidates, conflict, base_currency, quote_currency
        selected, candidates, conflict = _select_pair_rate(
            session, "EUR", base_currency, as_of
        )
        if conflict:
            return None, candidates, True, "EUR", base_currency
        if selected is None:
            return None, [], False, None, None
        with localcontext() as context:
            context.prec = 40
            rate = Decimal(1) / selected.rate
        return (
            SimpleNamespace(
                rate=rate,
                as_of_date=selected.as_of_date,
                source=f"EUR inverse via {selected.source}",
            ),
            [],
            False,
            None,
            None,
        )

    base_dates = set(
        session.scalars(
            select(FxRate.as_of_date).where(
                FxRate.base_currency == "EUR",
                FxRate.quote_currency == base_currency,
                FxRate.as_of_date <= as_of,
            )
        ).all()
    )
    quote_dates = set(
        session.scalars(
            select(FxRate.as_of_date).where(
                FxRate.base_currency == "EUR",
                FxRate.quote_currency == quote_currency,
                FxRate.as_of_date <= as_of,
            )
        ).all()
    )
    common_dates = base_dates & quote_dates
    if not common_dates:
        return direct, candidates if conflict else [], conflict, (
            base_currency if conflict else None
        ), (quote_currency if conflict else None)
    rate_date = max(common_dates)
    base_rate, base_candidates, base_conflict = _select_pair_rate(
        session, "EUR", base_currency, rate_date, exact_date=True
    )
    if base_conflict:
        if direct is not None and direct.as_of_date >= base_candidates[0]["as_of_date"]:
            return direct, [], False, None, None
        return None, base_candidates, True, "EUR", base_currency
    quote_rate, quote_candidates, quote_conflict = _select_pair_rate(
        session, "EUR", quote_currency, rate_date, exact_date=True
    )
    if quote_conflict:
        if direct is not None and direct.as_of_date >= quote_candidates[0]["as_of_date"]:
            return direct, [], False, None, None
        return None, quote_candidates, True, "EUR", quote_currency
    if base_rate is None or quote_rate is None:
        return direct, [], False, None, None
    with localcontext() as context:
        context.prec = 40
        cross_rate = quote_rate.rate / base_rate.rate
    cross = SimpleNamespace(
        rate=cross_rate,
        as_of_date=rate_date,
        source=f"EUR cross via {base_rate.source} and {quote_rate.source}",
    )
    if direct is not None and direct.as_of_date >= cross.as_of_date:
        return direct, [], False, None, None
    if conflict and candidates and candidates[0]["as_of_date"] >= cross.as_of_date:
        return None, candidates, True, base_currency, quote_currency
    return (
        cross,
        [],
        False,
        None,
        None,
    )


def _is_brokerage(account: Account) -> bool:
    return bool(
        account.institution
        and any(
            token in account.institution.casefold()
            for token in ("interactive brokers", "ibkr")
        )
    )


def _component(
    session: Session,
    *,
    as_of: date,
    reporting_currency: str,
    kind: str,
    name: str,
    currency: str,
    amount: Decimal | None,
    observation_date: date | None,
    source: str | None,
    source_ids: list[str],
    component_status: str = "available",
    note: str | None = None,
    freshness_days: int = CASH_MAX_AGE_DAYS,
    account_id: str | None = None,
    item_id: str | None = None,
    valuation_candidates: list[dict] | None = None,
) -> tuple[dict, list[dict]]:
    issues: list[dict] = []
    age = (as_of - observation_date).days if observation_date else None
    component = {
        "kind": kind,
        "name": name,
        "account_id": account_id,
        "item_id": item_id,
        "currency_code": currency,
        "amount": format(amount, "f") if amount is not None else None,
        "as_of_date": observation_date,
        "age_days": age,
        "source": source,
        "source_ids": source_ids,
        "note": note,
        "status": component_status,
        "carried_forward": bool(age and age > 0),
        "reporting_currency": reporting_currency,
        "rate": None,
        "rate_as_of_date": None,
        "rate_source": None,
        "fx_resolution_base_currency": None,
        "fx_resolution_quote_currency": None,
        "converted_amount": None,
        "signed_converted_amount": None,
        "fx_candidates": [],
        "valuation_candidates": valuation_candidates or [],
        "issues": issues,
    }

    def add_issue(code: str, severity: str, message: str, action: str) -> None:
        issue = {
            "code": code,
            "severity": severity,
            "target": name,
            "message": message,
            "action": action,
        }
        issues.append(issue)

    if component_status == "conflict":
        add_issue(
            "valuation_conflict",
            "blocker",
            f"{name} has conflicting values for {observation_date}.",
            "Review the saved observations and select the value to use.",
        )
    elif amount is None:
        add_issue(
            "valuation_missing",
            "blocker",
            f"{name} has no usable value on or before {as_of}.",
            "Save a dated value or import the relevant statement.",
        )
    elif observation_date is not None and age is not None and age > freshness_days:
        add_issue(
            "stale_valuation",
            "warning",
            f"{name} was last valued {age} days before the report date.",
            "Confirm a newer dated value.",
        )

    if amount is not None and component_status == "available":
        if currency == reporting_currency:
            rate = Decimal(1)
            converted = _round_reporting(amount)
            component.update(
                rate="1",
                rate_as_of_date=observation_date,
                rate_source="same currency",
            )
        else:
            valuation_date = observation_date or as_of
            selected_rate, candidates, conflict, resolution_base, resolution_quote = _select_rate(
                session, currency, reporting_currency, valuation_date
            )
            component["fx_candidates"] = candidates if conflict else []
            if conflict:
                component["status"] = "fx_conflict"
                component["fx_resolution_base_currency"] = resolution_base
                component["fx_resolution_quote_currency"] = resolution_quote
                add_issue(
                    "fx_conflict",
                    "blocker",
                    f"Conflicting {resolution_base}/{resolution_quote} rates exist for "
                    f"{candidates[0]['as_of_date']}.",
                    "Select the source observation to use for this currency pair and date.",
                )
                selected_rate = None
            if selected_rate is None:
                if not conflict:
                    component["status"] = "missing_fx"
                    add_issue(
                        "missing_fx",
                        "blocker",
                        f"No dated {currency}/{reporting_currency} rate is available.",
                        f"Import ECB rates or add a rate with base {currency} and quote "
                        f"{reporting_currency}.",
                    )
            else:
                rate = selected_rate.rate
                rate_age = (as_of - selected_rate.as_of_date).days
                component.update(
                    rate=format(rate, "f"),
                    rate_as_of_date=selected_rate.as_of_date,
                    rate_source=selected_rate.source,
                )
                if rate_age > RATE_MAX_AGE_DAYS:
                    add_issue(
                        "stale_fx",
                        "warning",
                        f"The {currency}/{reporting_currency} rate is {rate_age} days old.",
                        "Fetch ECB rates or add a more recent direct rate.",
                    )
                with localcontext() as context:
                    context.prec = 64
                    converted = _round_reporting(amount * rate)

        if component["status"] == "available":
            sign = Decimal(-1) if kind == "liability" else Decimal(1)
            component["converted_amount"] = _reporting_text(converted)
            with localcontext() as context:
                context.prec = max(
                    64,
                    len(converted.as_tuple().digits) + 2,
                    converted.adjusted() + 4,
                )
                component["signed_converted_amount"] = _reporting_text(converted * sign)
    return component, issues


def transaction_conversion(
    session: Session,
    amount: Decimal,
    currency: str,
    reporting_currency: str | None,
    posted_on: date,
) -> dict:
    """Convert a movement using the latest available rate on its posting date."""
    result = {
        "reporting_currency": reporting_currency,
        "reporting_amount": None,
        "fx_rate": None,
        "fx_rate_as_of_date": None,
        "fx_source": None,
        "fx_status": "reporting_currency_required",
    }
    if reporting_currency is None:
        return result
    if currency == reporting_currency:
        result.update(
            reporting_amount=_reporting_text(amount),
            fx_rate="1",
            fx_rate_as_of_date=posted_on,
            fx_source="same currency",
            fx_status="same_currency",
        )
        return result

    rate, _, conflict, _, _ = _select_rate(session, currency, reporting_currency, posted_on)
    if conflict:
        result["fx_status"] = "fx_conflict"
    elif rate is None:
        result["fx_status"] = "missing_fx"
    else:
        with localcontext() as context:
            context.prec = 64
            converted = _round_reporting(amount * rate.rate)
        result.update(
            reporting_amount=_reporting_text(converted),
            fx_rate=format(rate.rate, "f"),
            fx_rate_as_of_date=rate.as_of_date,
            fx_source=rate.source,
            fx_status=(
                "stale_fx"
                if (posted_on - rate.as_of_date).days > RATE_MAX_AGE_DAYS
                else "available"
            ),
        )
    return result


def _build_report(session: Session, as_of: date, reporting_currency: str) -> dict:
    components: list[dict] = []
    issues: list[dict] = []
    accounts = session.scalars(select(Account).order_by(Account.created_at, Account.id)).all()

    for account in accounts:
        if _is_brokerage(account):
            report = brokerage_reports.brokerage_report(session, account, as_of)
            if not report["positions"] and not report["cash_balances"]:
                component, found = _component(
                    session,
                    as_of=as_of,
                    reporting_currency=reporting_currency,
                    kind="investment",
                    name=f"{account.name} (brokerage evidence)",
                    currency=account.currency_code,
                    amount=None,
                    observation_date=None,
                    source=account.institution,
                    source_ids=[],
                    component_status="missing",
                    freshness_days=POSITION_MAX_AGE_DAYS,
                    account_id=account.id,
                )
                components.append(component)
                issues.extend(found)
            for position in report["positions"]:
                component, found = _component(
                    session,
                    as_of=as_of,
                    reporting_currency=reporting_currency,
                    kind="investment",
                    name=f"{account.name}: {position['symbol']}",
                    currency=position["currency_code"],
                    amount=Decimal(position["market_value"])
                    if position["market_value"] is not None
                    else None,
                    observation_date=position["as_of_date"],
                    source=account.institution or "brokerage import",
                    source_ids=position["source_row_ids"],
                    component_status="conflict" if position["conflict"] else "available",
                    note=position["description"],
                    freshness_days=POSITION_MAX_AGE_DAYS,
                    account_id=account.id,
                )
                components.append(component)
                issues.extend(found)
            for cash in report["cash_balances"]:
                component, found = _component(
                    session,
                    as_of=as_of,
                    reporting_currency=reporting_currency,
                    kind="cash",
                    name=f"{account.name}: cash",
                    currency=cash["currency_code"],
                    amount=Decimal(cash["amount"]) if cash["amount"] is not None else None,
                    observation_date=cash["as_of_date"],
                    source=account.institution or "brokerage import",
                    source_ids=cash["source_row_ids"],
                    component_status="conflict" if cash["conflict"] else "available",
                    freshness_days=CASH_MAX_AGE_DAYS,
                    account_id=account.id,
                )
                components.append(component)
                issues.extend(found)
            for message in report["issues"]:
                if "No dated security position" in message or "No dated brokerage cash" in message:
                    issues.append(
                        {
                            "code": "brokerage_component_coverage",
                            "severity": "warning",
                            "target": account.name,
                            "message": message,
                            "action": (
                                "Import a statement that includes this component, or confirm "
                                "that it is absent."
                            ),
                        }
                    )
        else:
            report = account_report(session, account, as_of)
            status = "available"
            if report["balance_status"] == "conflicted":
                status = "conflict"
            elif report["amount"] is None:
                status = "missing"
            component, found = _component(
                session,
                as_of=as_of,
                reporting_currency=reporting_currency,
                kind="cash",
                name=f"{account.name}: cash",
                currency=account.currency_code,
                amount=report["amount"],
                observation_date=report["balance_as_of_date"],
                source=report["source"],
                source_ids=report["observation_ids"],
                component_status=status,
                freshness_days=CASH_MAX_AGE_DAYS,
                account_id=account.id,
            )
            components.append(component)
            issues.extend(found)
            if report["balance_status"] == "source_reported" and report["amount"] is not None:
                issues.append(
                    {
                        "code": "source_running_balance",
                        "severity": "warning",
                        "target": account.name,
                        "message": (
                            "The bank value is a source-reported running balance, not a verified "
                            "statement-end balance."
                        ),
                        "action": "Confirm the dated balance when you can verify it.",
                    }
                )

    items = session.scalars(select(TrackedItem).where(TrackedItem.active.is_(True)).order_by(TrackedItem.kind, TrackedItem.name)).all()
    item_links = session.scalars(
        select(TrackedItemAccountLink).where(
            TrackedItemAccountLink.item_id.in_([item.id for item in items])
        )
    ).all() if items else []
    related_account_by_item = {link.item_id: link.account_id for link in item_links}
    for item in items:
        values = session.scalars(
            select(TrackedItemValue)
            .where(
                TrackedItemValue.item_id == item.id,
                TrackedItemValue.as_of_date <= as_of,
            )
            .order_by(TrackedItemValue.as_of_date.desc(), TrackedItemValue.id)
        ).all()
        if not values:
            continue
        latest_date = values[0].as_of_date
        latest = [value for value in values if value.as_of_date == latest_date]
        selected, candidates, conflict = _resolve_value(session, latest, item.id)
        component, found = _component(
            session,
            as_of=as_of,
            reporting_currency=reporting_currency,
            kind=item.kind,
            name=item.name,
            currency=item.currency_code,
            amount=selected.amount if selected else None,
            observation_date=latest_date,
            source=selected.source if selected else "manual",
            source_ids=[value.id for value in latest],
            component_status="conflict" if conflict else "available",
            note=selected.note if selected else None,
            freshness_days=MANUAL_VALUE_MAX_AGE_DAYS,
            account_id=related_account_by_item.get(item.id),
            item_id=item.id,
            valuation_candidates=candidates if conflict else [],
        )
        components.append(component)
        issues.extend(found)

    converted = [
        Decimal(component["signed_converted_amount"])
        for component in components
        if component["signed_converted_amount"] is not None
    ]
    has_known_value = bool(converted)
    if has_known_value:
        with localcontext() as context:
            context.prec = 64
            net_worth = sum(converted, Decimal(0))
            assets = sum(
                (
                    Decimal(component["converted_amount"])
                    for component in components
                    if component["kind"] != "liability"
                    and component["converted_amount"] is not None
                ),
                Decimal(0),
            )
            liabilities = sum(
                (
                    Decimal(component["converted_amount"])
                    for component in components
                    if component["kind"] == "liability"
                    and component["converted_amount"] is not None
                ),
                Decimal(0),
            )
        has_issues = any(
            issue["severity"] in ("warning", "blocker") for issue in issues
        )
        status = "partial" if has_issues else "complete"
    else:
        net_worth = assets = liabilities = None
        status = "unavailable"
        if not issues:
            issues.append(
                {
                    "code": "no_tracked_components",
                    "severity": "information",
                    "target": "report",
                    "message": (
                        "No account balances or dated asset and liability values are available."
                    ),
                    "action": "Import an account statement or add a dated value.",
                }
            )

    return {
        "as_of_date": as_of,
        "reporting_currency": reporting_currency,
        "status": status,
        "net_worth": _reporting_text(net_worth) if net_worth is not None else None,
        "known_assets_total": _reporting_text(assets) if assets is not None else None,
        "known_liabilities_total": (
            _reporting_text(liabilities) if liabilities is not None else None
        ),
        "rounding_rule": (
            "Each converted component is rounded half up to two decimal places before summing."
        ),
        "fx_max_age_days": RATE_MAX_AGE_DAYS,
        "components": components,
        "issues": issues,
    }


def net_worth_report(session: Session, as_of: date, compare_to: date | None = None) -> dict:
    setting = session.get(AppSetting, REPORTING_CURRENCY_SETTING)
    reporting_currency = setting.value if setting else None
    if reporting_currency is None:
        return {
            "as_of_date": as_of,
            "reporting_currency": None,
            "status": "unavailable",
            "net_worth": None,
            "known_assets_total": None,
            "known_liabilities_total": None,
            "rounding_rule": (
                "Each converted component is rounded half up to two decimal places before summing."
            ),
            "fx_max_age_days": RATE_MAX_AGE_DAYS,
            "components": [],
            "issues": [
                {
                    "code": "reporting_currency_required",
                    "severity": "blocker",
                    "target": "settings",
                    "message": "A reporting currency has not been selected.",
                    "action": "Choose the currency for consolidated net-worth reporting.",
                }
            ],
            "comparison": None,
        }

    report = _build_report(session, as_of, reporting_currency)
    report["comparison"] = None
    if compare_to is not None:
        if compare_to >= as_of:
            report["comparison"] = {
                "as_of_date": compare_to,
                "status": "unavailable",
                "net_worth": None,
                "change": None,
                "message": "Choose a comparison date earlier than the report date.",
            }
        else:
            previous = _build_report(session, compare_to, reporting_currency)
            comparison_status = (
                "complete"
                if report["status"] == "complete" and previous["status"] == "complete"
                else "partial"
                if report["net_worth"] is not None or previous["net_worth"] is not None
                else "unavailable"
            )
            comparison = {
                "as_of_date": compare_to,
                "status": comparison_status,
                "net_worth": previous["net_worth"],
                "change": None,
                "message": None,
            }
            if report["status"] == "complete" and previous["status"] == "complete":
                with localcontext() as context:
                    context.prec = 64
                    change = Decimal(report["net_worth"]) - Decimal(previous["net_worth"])
                comparison["change"] = _reporting_text(change)
            else:
                comparison["message"] = (
                    "Change is unavailable because one or both dates have incomplete evidence."
                )
            report["comparison"] = comparison
    return report
