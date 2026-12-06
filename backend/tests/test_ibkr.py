"""Synthetic Interactive Brokers Activity Statement parser and import coverage."""

import csv
import io
from decimal import Decimal

import pytest

from matapan.importers.parsers.ibkr import StatementError, parse_statement


def statement_csv(
    *,
    period_start="October 1, 2025",
    quantity="10",
    position_value="1000.00",
    cash="250.50",
    nav="1250.50",
    position_currency="EUR",
    cash_currency="EUR",
    nav_currency="EUR",
    cash_report_layout="per_currency",
    settled_cash=None,
) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["Statement", "Header", "Field Name", "Field Value"])
    writer.writerow(["Statement", "Data", "Period", f"{period_start} - October 31, 2025"])
    writer.writerow(["Account Information", "Data", "Account", "SYNTHETIC-ACCOUNT"])
    writer.writerow(["Account Information", "Data", "Base Currency", "EUR"])
    writer.writerow(
        [
            "Open Positions",
            "Header",
            "DataDiscriminator",
            "Asset Category",
            "Currency",
            "Symbol",
            "Description",
            "Quantity",
            "Value",
            "ISIN",
            "Conid",
        ]
    )
    writer.writerow(
        [
            "Open Positions",
            "Data",
            "Summary",
            "Stocks",
            position_currency,
            "SYNTH",
            "Synthetic Security",
            quantity,
            position_value,
            "XSYNTH000001",
            "123456",
        ]
    )
    if cash_report_layout == "summary":
        writer.writerow(
            [
                "Cash Report",
                "Header",
                "Currency Summary",
                "Currency",
                "Total",
                "Securities",
                "Futures",
                "Month to Date",
                "Year to Date",
            ]
        )
        if cash:
            writer.writerow(
                [
                    "Cash Report",
                    "Data",
                    "Ending Cash",
                    "Base Currency Summary",
                    cash,
                    "",
                    "",
                    "",
                    "",
                ]
            )
        if settled_cash is not None:
            writer.writerow(
                [
                    "Cash Report",
                    "Data",
                    "Ending Settled Cash",
                    "Base Currency Summary",
                    settled_cash,
                    "",
                    "",
                    "",
                    "",
                ]
            )
    else:
        writer.writerow(["Cash Report", "Header", "Currency Summary", "Currency", "Ending Cash"])
        if cash:
            writer.writerow(["Cash Report", "Data", "Total", cash_currency, cash])
    writer.writerow(["Net Asset Value", "Header", "Asset Class", "Currency", "Current Total"])
    writer.writerow(["Net Asset Value", "Data", "Total", nav_currency, nav])
    return output.getvalue().encode("utf-8-sig")


def account(client) -> dict:
    response = client.post(
        "/api/v1/accounts",
        json={
            "name": "Synthetic brokerage",
            "institution": "Interactive Brokers",
            "currency_code": "EUR",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def preview(client, target: dict, source: bytes) -> dict:
    response = client.post(
        "/api/v1/imports/preview",
        data={"account_id": target["id"]},
        files={"file": ("synthetic-ibkr.csv", source, "text/csv")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_parser_reads_dated_holdings_cash_and_nonadditive_nav():
    statement = parse_statement(statement_csv())
    assert statement.base_currency == "EUR"
    assert statement.period_end.isoformat() == "2025-10-31"
    assert len(statement.positions) == 1
    position = statement.positions[0]
    assert position.symbol == "SYNTH"
    assert position.quantity == Decimal("10")
    assert position.market_value == Decimal("1000.00")
    assert statement.cash_balances[0].amount == Decimal("250.50")
    assert statement.aggregate.amount == Decimal("1250.50")


def test_parser_uses_ending_cash_and_ignores_duplicate_settled_cash():
    statement = parse_statement(
        statement_csv(cash_report_layout="summary", settled_cash="249.75")
    )
    assert len(statement.cash_balances) == 1
    assert statement.cash_balances[0].currency_code == "EUR"
    assert statement.cash_balances[0].amount == Decimal("250.50")


def test_summary_settled_cash_is_not_imported_twice(client):
    target = account(client)
    source = statement_csv(cash_report_layout="summary", settled_cash="249.75")
    plan = preview(client, target, source)
    assert plan["counts"] == {"new": 3}
    assert sum(row["record_type"] == "cash" for row in plan["rows"]) == 1

    committed = client.post(f"/api/v1/imports/{plan['id']}/commit", json={"decisions": []})
    assert committed.status_code == 200, committed.text
    report = client.get(
        f"/api/v1/accounts/{target['id']}/brokerage-report", params={"as_of": "2025-10-31"}
    ).json()
    assert report["cash_balances"][0]["amount"] == "250.50"
    assert "settled_cash_balances" not in report
    assert report["reconciliation"]["component_total"] == "1250.50"
    assert report["reconciliation"]["status"] == "matched"

    changed = preview(
        client,
        target,
        statement_csv(
            period_start="September 1, 2025",
            cash_report_layout="summary",
            settled_cash="248.75",
        ),
    )
    assert changed["counts"] == {"duplicate": 3}


def test_position_only_statement_can_be_previewed_with_missing_cash_warning(client):
    target = account(client)
    statement = parse_statement(statement_csv(cash=""))
    assert len(statement.positions) == 1
    assert not statement.cash_balances

    plan = preview(client, target, statement_csv(cash=""))
    assert plan["counts"] == {"new": 2}
    assert any("No per-currency ending cash balances" in warning for warning in plan["warnings"])


def test_summary_only_position_export_is_rejected_without_treating_nav_as_assets():
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["Statement", "Header", "Field Name", "Field Value"])
    writer.writerow(["Statement", "Data", "Period", "October 1, 2025 - October 31, 2025"])
    writer.writerow(["Account Information", "Data", "Base Currency", "EUR"])
    writer.writerow(["Open Positions", "Header", "DataDiscriminator", "Asset Category"])
    writer.writerow(["Open Positions", "Data", "Summary", "Stocks"])
    writer.writerow(["Cash Report", "Header", "Currency Summary", "Currency"])
    writer.writerow(["Cash Report", "Data", "Ending Cash", "EUR"])
    writer.writerow(["Net Asset Value", "Header", "Asset Class", "Current Total"])
    writer.writerow(["Net Asset Value", "Data", "Total", "1250.50"])
    with pytest.raises(StatementError, match="no importable holdings or per-currency ending cash"):
        parse_statement(output.getvalue().encode("utf-8"))


def test_reviewed_import_report_and_overlapping_snapshot_idempotence(client):
    target = account(client)
    first = preview(client, target, statement_csv())
    assert first["counts"] == {"new": 3}
    assert (
        client.get(
            f"/api/v1/accounts/{target['id']}/brokerage-report", params={"as_of": "2025-10-31"}
        ).json()["positions"]
        == []
    )

    committed = client.post(f"/api/v1/imports/{first['id']}/commit", json={"decisions": []})
    assert committed.status_code == 200, committed.text
    report = client.get(
        f"/api/v1/accounts/{target['id']}/brokerage-report", params={"as_of": "2025-10-31"}
    ).json()
    assert report["positions"][0]["market_value"] == "1000.00"
    assert report["cash_balances"][0]["amount"] == "250.50"
    assert report["aggregate"]["amount"] == "1250.50"
    assert report["reconciliation"]["status"] == "matched"
    assert report["reconciliation"]["component_total"] == "1250.50"
    assert report["reconciliation"]["difference"] == "0.00"

    overlap = preview(
        client,
        target,
        statement_csv(period_start="September 1, 2025"),
    )
    assert overlap["counts"] == {"duplicate": 3}
    repeated = client.post(f"/api/v1/imports/{overlap['id']}/commit", json={"decisions": []})
    assert repeated.status_code == 200, repeated.text
    report = client.get(
        f"/api/v1/accounts/{target['id']}/brokerage-report", params={"as_of": "2025-10-31"}
    ).json()
    assert len(report["positions"]) == 1
    assert len(report["cash_balances"]) == 1


def test_conflicting_snapshot_requires_review_and_preserves_both_values(client):
    target = account(client)
    first = preview(client, target, statement_csv())
    assert (
        client.post(f"/api/v1/imports/{first['id']}/commit", json={"decisions": []}).status_code
        == 200
    )

    changed = preview(
        client,
        target,
        statement_csv(period_start="September 1, 2025", cash="260.50", nav="1260.50"),
    )
    assert changed["counts"] == {"duplicate": 1, "conflict": 2}
    rejected = client.post(f"/api/v1/imports/{changed['id']}/commit", json={"decisions": []})
    assert rejected.status_code == 409
    decisions = [
        {"row_id": row["id"], "action": "skip", "reason": "Keep the existing statement value"}
        for row in changed["rows"]
        if row["classification"] == "conflict"
    ]
    committed = client.post(
        f"/api/v1/imports/{changed['id']}/commit", json={"decisions": decisions}
    )
    assert committed.status_code == 200, committed.text
    report = client.get(
        f"/api/v1/accounts/{target['id']}/brokerage-report", params={"as_of": "2025-10-31"}
    ).json()
    assert report["cash_balances"][0]["amount"] == "250.50"
    assert report["aggregate"]["amount"] == "1250.50"
    history = client.get(f"/api/v1/accounts/{target['id']}/import-history").json()
    saved = next(batch for batch in history if batch["id"] == changed["id"])
    reviewed = [row for row in saved["rows"] if row["decision_history"]]
    assert len(reviewed) == 2
    assert all(
        row["decision_history"][0]["reason"] == "Keep the existing statement value"
        for row in reviewed
    )


def test_multicurrency_components_reconcile_to_nav_only_after_fx_and_nav_is_not_added(client):
    target = account(client)
    source = statement_csv(
        position_currency="USD",
        cash_currency="EUR",
        nav_currency="EUR",
        position_value="1000.00",
        cash="250.00",
        nav="1150.00",
    )
    plan = preview(client, target, source)
    committed = client.post(f"/api/v1/imports/{plan['id']}/commit", json={"decisions": []})
    assert committed.status_code == 200, committed.text

    brokerage = client.get(
        f"/api/v1/accounts/{target['id']}/brokerage-report",
        params={"as_of": "2025-10-31"},
    ).json()
    assert brokerage["reconciliation"]["status"] == "unavailable"
    assert "currencies" in brokerage["reconciliation"]["note"]

    settings = client.put(
        "/api/v1/settings/reporting-currency", json={"reporting_currency": "EUR"}
    )
    assert settings.status_code == 200
    rate = client.post(
        "/api/v1/fx-rates",
        json={
            "base_currency": "USD",
            "quote_currency": "EUR",
            "as_of_date": "2025-10-31",
            "rate": "0.9",
            "source": "Synthetic test rate",
        },
    )
    assert rate.status_code == 201, rate.text

    report = client.get(
        "/api/v1/net-worth", params={"as_of": "2025-10-31"}
    ).json()
    assert report["status"] == "complete"
    assert report["known_assets_total"] == "1150.00"
    assert report["net_worth"] == "1150.00"
    assert {item["kind"] for item in report["components"]} == {"cash", "investment"}
    assert all(item["kind"] != "aggregate" for item in report["components"])
