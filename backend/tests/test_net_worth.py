"""Acceptance coverage for dated, exact multi-currency net-worth reporting."""

from datetime import date
from decimal import Decimal

from matapan.providers.ecb_fx import ECBFXObservation
from matapan.services import ecb_fx


def create_account(client, currency="CHF", institution=None):
    response = client.post(
        "/api/v1/accounts",
        json={
            "name": "Synthetic " + currency + " account",
            "currency_code": currency,
            "institution": institution,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def save_balance(client, account, amount, as_of):
    response = client.post(
        "/api/v1/accounts/" + account["id"] + "/cash-balances",
        json={"currency_code": account["currency_code"], "amount": amount, "as_of_date": as_of},
    )
    assert response.status_code == 201, response.text
    return response.json()


def set_reporting_currency(client, currency="CHF"):
    response = client.put(
        "/api/v1/settings/reporting-currency", json={"reporting_currency": currency}
    )
    assert response.status_code == 200, response.text
    return response.json()


def add_rate(client, base, quote, as_of, rate, source="Synthetic rate source"):
    response = client.post(
        "/api/v1/fx-rates",
        json={
            "base_currency": base,
            "quote_currency": quote,
            "as_of_date": as_of,
            "rate": rate,
            "source": source,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def add_item(client, kind, name, currency, as_of, amount, note=None):
    response = client.post(
        "/api/v1/tracked-items",
        json={
            "kind": kind,
            "name": name,
            "currency_code": currency,
            "as_of_date": as_of,
            "amount": amount,
            "note": note,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_create_physical_vehicle_with_category(client):
    response = client.post(
        "/api/v1/tracked-items",
        json={
            "kind": "asset",
            "category": "vehicle",
            "name": "Synthetic car",
            "currency_code": "CHF",
            "as_of_date": "2026-12-06",
            "amount": "12500.00",
            "note": "Synthetic fixture",
        },
    )
    assert response.status_code == 201, response.text
    item = response.json()
    assert item["category"] == "vehicle"
    assert item["kind"] == "asset"
    assert item["valuations"][0]["amount"] == "12500.00"


def add_value(client, item_id, as_of, amount, note=None):
    response = client.post(
        "/api/v1/tracked-items/" + item_id + "/valuations",
        json={"as_of_date": as_of, "amount": amount, "note": note},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_reporting_currency_is_required_and_normalized(client):
    account = create_account(client)
    save_balance(client, account, "100.00", "2026-01-31")

    unset = client.get("/api/v1/net-worth", params={"as_of": "2026-01-31"}).json()
    assert unset["status"] == "unavailable"
    assert unset["net_worth"] is None
    assert unset["issues"][0]["code"] == "reporting_currency_required"

    setting = set_reporting_currency(client, "chf")
    assert setting["reporting_currency"] == "CHF"
    report = client.get("/api/v1/net-worth", params={"as_of": "2026-01-31"}).json()
    assert report["status"] == "complete"
    assert report["net_worth"] == "100.00"


def test_dated_fx_manual_values_and_historical_comparison(client):
    cash_account = create_account(client, "EUR")
    save_balance(client, cash_account, "80.00", "2026-01-30")
    save_balance(client, cash_account, "100.00", "2026-01-31")
    set_reporting_currency(client)

    asset = add_item(
        client, "asset", "Synthetic fund", "USD", "2026-01-30", "90.00", "Manual statement"
    )
    add_value(client, asset["id"], "2026-01-31", "100.00", "Current statement")
    liability = add_item(
        client, "liability", "Synthetic loan", "CHF", "2026-01-30", "25.00", "Manual statement"
    )
    add_value(client, liability["id"], "2026-01-31", "20.00", "Current statement")
    add_rate(client, "EUR", "CHF", "2026-01-30", "0.95")
    add_rate(client, "EUR", "CHF", "2026-01-31", "0.96")
    add_rate(client, "USD", "CHF", "2026-01-30", "0.90")
    add_rate(client, "USD", "CHF", "2026-01-31", "0.92")

    response = client.get(
        "/api/v1/net-worth",
        params={"as_of": "2026-01-31", "compare_to": "2026-01-30"},
    )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["status"] == "complete"
    assert report["known_assets_total"] == "188.00"
    assert report["known_liabilities_total"] == "20.00"
    assert report["net_worth"] == "168.00"
    assert report["comparison"]["status"] == "complete"
    assert report["comparison"]["net_worth"] == "132.00"
    assert report["comparison"]["change"] == "36.00"
    assert all(
        isinstance(component["amount"], (str, type(None)))
        for component in report["components"]
    )


def test_ecb_import_is_idempotent_and_derives_cross_rate_via_eur(client, monkeypatch):
    account = create_account(client, "USD")
    save_balance(client, account, "110.00", "2026-01-31")
    set_reporting_currency(client, "CHF")
    ecb_observations = [
        ECBFXObservation("USD", date(2026, 1, 31), Decimal("1.10")),
        ECBFXObservation("CHF", date(2026, 1, 31), Decimal("0.95")),
    ]
    monkeypatch.setattr(
        ecb_fx,
        "fetch_daily_reference_rates",
        lambda start, end: ecb_observations,
    )

    first = client.post("/api/v1/fx-rates/ecb/sync", params={"as_of": "2026-01-31"})
    second = client.post("/api/v1/fx-rates/ecb/sync", params={"as_of": "2026-01-31"})

    assert first.status_code == 200, first.text
    assert first.json()["observations_added"] == 2
    assert second.status_code == 200, second.text
    assert second.json()["observations_added"] == 0
    assert second.json()["observations_unchanged"] == 2
    rates = client.get("/api/v1/fx-rates").json()
    assert {(item["base_currency"], item["quote_currency"]) for item in rates} == {
        ("EUR", "USD"),
        ("EUR", "CHF"),
    }

    report = client.get("/api/v1/net-worth", params={"as_of": "2026-01-31"}).json()
    component = report["components"][0]
    assert report["status"] == "complete"
    assert Decimal(component["rate"]).quantize(Decimal("0.000001")) == Decimal("0.863636")
    assert component["rate_as_of_date"] == "2026-01-31"
    assert component["rate_source"].startswith("EUR cross via")
    assert component["converted_amount"] == "95.00"


def test_half_up_rounding_applies_to_each_converted_component(client):
    account = create_account(client, "USD")
    save_balance(client, account, "1.005", "2026-01-31")
    set_reporting_currency(client, "CHF")
    add_rate(client, "USD", "CHF", "2026-01-31", "1")

    report = client.get("/api/v1/net-worth", params={"as_of": "2026-01-31"}).json()
    assert report["components"][0]["amount"] == "1.005"
    assert report["components"][0]["converted_amount"] == "1.01"
    assert report["net_worth"] == "1.01"
    assert report["rounding_rule"].startswith("Each converted component")


def test_same_date_value_and_fx_conflicts_require_audited_selections(client):
    cash_account = create_account(client)
    save_balance(client, cash_account, "10.00", "2026-01-31")
    set_reporting_currency(client)
    asset = add_item(client, "asset", "Synthetic car", "EUR", "2026-01-31", "100.00")
    second_value = add_value(client, asset["id"], "2026-01-31", "110.00", "Second estimate")
    add_item(client, "asset", "Synthetic shares", "USD", "2026-01-31", "100.00")
    first_rate = add_rate(client, "USD", "CHF", "2026-01-31", "0.90", "Source A")
    add_rate(client, "USD", "CHF", "2026-01-31", "0.91", "Source B")
    add_rate(client, "EUR", "CHF", "2026-01-31", "1.00")

    report = client.get("/api/v1/net-worth", params={"as_of": "2026-01-31"}).json()
    assert report["status"] == "partial"
    assert any(component["status"] == "conflict" for component in report["components"])
    assert any(component["status"] == "fx_conflict" for component in report["components"])

    chosen_value = asset["valuations"][0]["id"]
    value_resolution = client.post(
        "/api/v1/tracked-items/" + asset["id"] + "/valuation-resolution",
        json={"selected_value_id": chosen_value, "reason": "Use the documented estimate"},
    )
    assert value_resolution.status_code == 200, value_resolution.text
    rate_resolution = client.post(
        "/api/v1/fx-rates/resolution",
        json={
            "base_currency": "USD",
            "quote_currency": "CHF",
            "as_of_date": "2026-01-31",
            "selected_rate_id": first_rate["id"],
            "reason": "Use the statement rate",
        },
    )
    assert rate_resolution.status_code == 200, rate_resolution.text

    resolved = client.get("/api/v1/net-worth", params={"as_of": "2026-01-31"}).json()
    assert resolved["status"] == "complete"
    assert resolved["net_worth"] == "200.00"
    assert second_value["id"] != chosen_value
    items = client.get("/api/v1/tracked-items").json()
    saved_asset = next(item for item in items if item["id"] == asset["id"])
    selected_value = next(
        value for value in saved_asset["valuations"] if value["id"] == chosen_value
    )
    assert selected_value["resolution_history"][0]["reason"] == "Use the documented estimate"
    rates = client.get(
        "/api/v1/fx-rates",
        params={"base_currency": "USD", "quote_currency": "CHF"},
    ).json()
    selected_rate = next(rate for rate in rates if rate["id"] == first_rate["id"])
    assert selected_rate["resolution_history"][0]["reason"] == "Use the statement rate"


def test_missing_and_stale_fx_are_explicit_and_do_not_invent_values(client):
    account = create_account(client, "USD")
    save_balance(client, account, "50.00", "2026-01-01")
    set_reporting_currency(client)

    missing = client.get("/api/v1/net-worth", params={"as_of": "2026-01-31"}).json()
    assert missing["status"] == "unavailable"
    assert missing["net_worth"] is None
    assert missing["components"][0]["status"] == "missing_fx"

    add_rate(client, "USD", "CHF", "2026-01-01", "0.90")
    stale = client.get("/api/v1/net-worth", params={"as_of": "2026-01-31"}).json()
    assert stale["status"] == "partial"
    assert stale["net_worth"] == "45.00"
    assert {issue["code"] for issue in stale["issues"]} >= {"stale_valuation", "stale_fx"}
