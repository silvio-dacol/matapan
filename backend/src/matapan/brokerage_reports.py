"""Dated brokerage cash and holding observations with non-additive NAV evidence."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from matapan.models import (
    Account,
    BrokerageCashSnapshot,
    PortfolioAggregateSnapshot,
    PositionSnapshot,
    Security,
)


def brokerage_report(session: Session, account: Account, as_of: date) -> dict:
    position_rows = session.execute(
        select(PositionSnapshot, Security)
        .join(Security, PositionSnapshot.security_id == Security.id)
        .where(PositionSnapshot.account_id == account.id, PositionSnapshot.as_of_date <= as_of)
        .order_by(PositionSnapshot.as_of_date.desc(), Security.symbol, PositionSnapshot.id)
    ).all()
    positions_by_security = defaultdict(list)
    for snapshot, security in position_rows:
        positions_by_security[security.id].append((snapshot, security))

    positions = []
    for values in positions_by_security.values():
        latest_date = values[0][0].as_of_date
        latest = [
            (snapshot, security)
            for snapshot, security in values
            if snapshot.as_of_date == latest_date
        ]
        identities = {
            (snapshot.quantity, snapshot.market_value, snapshot.currency_code)
            for snapshot, _ in latest
        }
        selected, security = latest[0]
        conflict = len(identities) > 1
        source_row_ids = [snapshot.source_row_id for snapshot, _ in latest]
        positions.append(
            {
                "security_id": security.id,
                "symbol": security.symbol,
                "description": security.description,
                "asset_category": security.asset_category,
                "quantity": None if conflict else format(selected.quantity, "f"),
                "market_value": None if conflict else format(selected.market_value, "f"),
                "currency_code": selected.currency_code,
                "as_of_date": latest_date,
                "carried_forward": latest_date < as_of,
                "conflict": conflict,
                "source_row_ids": source_row_ids,
            }
        )
    positions.sort(key=lambda item: (item["asset_category"], item["symbol"], item["security_id"]))

    cash_rows = session.scalars(
        select(BrokerageCashSnapshot)
        .where(
            BrokerageCashSnapshot.account_id == account.id,
            BrokerageCashSnapshot.as_of_date <= as_of,
        )
        .order_by(BrokerageCashSnapshot.currency_code, BrokerageCashSnapshot.as_of_date.desc())
    ).all()
    cash_by_currency = defaultdict(list)
    for snapshot in cash_rows:
        cash_by_currency[snapshot.currency_code].append(snapshot)
    cash_balances = []
    for currency, observations in sorted(cash_by_currency.items()):
        latest_date = observations[0].as_of_date
        latest = [item for item in observations if item.as_of_date == latest_date]
        amounts = {item.amount for item in latest}
        conflict = len(amounts) > 1
        cash_balances.append(
            {
                "currency_code": currency,
                "amount": None if conflict else format(latest[0].amount, "f"),
                "as_of_date": latest_date,
                "carried_forward": latest_date < as_of,
                "conflict": conflict,
                "source_row_ids": [item.source_row_id for item in latest],
            }
        )

    aggregate_rows = session.scalars(
        select(PortfolioAggregateSnapshot)
        .where(
            PortfolioAggregateSnapshot.account_id == account.id,
            PortfolioAggregateSnapshot.as_of_date <= as_of,
        )
        .order_by(PortfolioAggregateSnapshot.as_of_date.desc(), PortfolioAggregateSnapshot.id)
    ).all()
    aggregate = None
    if aggregate_rows:
        latest_date = aggregate_rows[0].as_of_date
        latest = [item for item in aggregate_rows if item.as_of_date == latest_date]
        amounts = {(item.amount, item.currency_code) for item in latest}
        conflict = len(amounts) > 1
        selected = latest[0]
        aggregate = {
            "amount": None if conflict else format(selected.amount, "f"),
            "currency_code": selected.currency_code,
            "as_of_date": latest_date,
            "carried_forward": latest_date < as_of,
            "conflict": conflict,
            "source_row_ids": [item.source_row_id for item in latest],
        }

    issues = []
    if not positions:
        issues.append("No dated security position snapshots are available on or before this date.")
    if not cash_balances:
        issues.append("No dated brokerage cash snapshots are available on or before this date.")
    if any(item["conflict"] for item in positions) or any(
        item["conflict"] for item in cash_balances
    ):
        issues.append(
            "Conflicting observations exist. No value was selected for affected components."
        )
    if any(item["carried_forward"] for item in positions) or any(
        item["carried_forward"] for item in cash_balances
    ):
        issues.append("Some component observations are carried forward from an earlier date.")

    reconciliation = {
        "status": "unavailable",
        "component_total": None,
        "difference": None,
        "currency_code": aggregate["currency_code"] if aggregate else None,
        "note": "NAV is reconciliation evidence only and is never added to cash or positions.",
    }
    if aggregate and aggregate["amount"] is not None:
        component_rows = [
            (item["market_value"], item["currency_code"], item["conflict"], item["as_of_date"])
            for item in positions
        ] + [
            (item["amount"], item["currency_code"], item["conflict"], item["as_of_date"])
            for item in cash_balances
        ]
        if (
            component_rows
            and positions
            and cash_balances
            and all(
                amount is not None
                and currency == aggregate["currency_code"]
                and not conflict
                and component_date == aggregate["as_of_date"]
                for amount, currency, conflict, component_date in component_rows
            )
        ):
            component_total = sum(
                (Decimal(amount) for amount, _, _, _ in component_rows), Decimal(0)
            )
            difference = Decimal(aggregate["amount"]) - component_total
            reconciliation.update(
                status="matched" if difference == 0 else "difference",
                component_total=format(component_total, "f"),
                difference=format(difference, "f"),
            )
        else:
            reconciliation["note"] = (
                "NAV is retained as reconciliation evidence only. Component currencies or "
                "observations do not support a safe comparison; NAV is never added to them."
            )

    return {
        "account_id": account.id,
        "base_currency": account.currency_code,
        "as_of_date": as_of,
        "status": "partial" if positions or cash_balances else "unavailable",
        "positions": positions,
        "cash_balances": cash_balances,
        "aggregate": aggregate,
        "reconciliation": reconciliation,
        "issues": issues,
    }
