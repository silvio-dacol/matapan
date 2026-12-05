"""Fetch and store dated ECB EUR reference-rate observations."""

from datetime import date
from decimal import Decimal
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from sqlalchemy import select
from sqlalchemy.orm import Session

from matapan.models import FxRate
from matapan.providers.ecb_fx import (
    ECBFXObservation,
    ECBFXParseError,
    parse_daily_reference_rates,
)

ECB_DATA_URL = "https://data-api.ecb.europa.eu/service/data/EXR/D..EUR.SP00.A"
ECB_RATE_SOURCE = "ECB daily reference rate (EXR; EUR base)"
MAX_SYNC_DAYS = 366


class ECBFXProviderError(RuntimeError):
    """Raised when the ECB endpoint cannot provide a valid response."""


def fetch_daily_reference_rates(
    start_date: date, end_date: date
) -> list[ECBFXObservation]:
    if end_date < start_date:
        raise ValueError("End date must be on or after start date")
    if (end_date - start_date).days > MAX_SYNC_DAYS:
        raise ValueError(f"ECB rate sync is limited to {MAX_SYNC_DAYS} days per request")

    query = urlencode(
        {
            "startPeriod": start_date.isoformat(),
            "endPeriod": end_date.isoformat(),
            "format": "csvdata",
        }
    )
    request = Request(
        f"{ECB_DATA_URL}?{query}",
        headers={"Accept": "text/csv", "User-Agent": "Matapan/0.1"},
    )
    try:
        with urlopen(request, timeout=30) as response:
            payload = response.read().decode("utf-8-sig")
    except (OSError, URLError, TimeoutError, UnicodeDecodeError) as error:
        raise ECBFXProviderError("Could not retrieve exchange rates from the ECB") from error
    try:
        observations = parse_daily_reference_rates(payload)
    except ECBFXParseError as error:
        raise ECBFXProviderError("The ECB returned an invalid exchange-rate dataset") from error
    return [
        item
        for item in observations
        if start_date <= item.as_of_date <= end_date
    ]


def sync_daily_reference_rates(
    session: Session, start_date: date, end_date: date
) -> dict:
    observations = fetch_daily_reference_rates(start_date, end_date)
    if not observations:
        return {
            "source": ECB_RATE_SOURCE,
            "start_date": start_date,
            "end_date": end_date,
            "observations_added": 0,
            "observations_unchanged": 0,
            "currencies": [],
        }

    currencies = sorted({item.currency_code for item in observations})
    existing = session.scalars(
        select(FxRate).where(
            FxRate.base_currency == "EUR",
            FxRate.quote_currency.in_(currencies),
            FxRate.as_of_date >= start_date,
            FxRate.as_of_date <= end_date,
            FxRate.source == ECB_RATE_SOURCE,
        )
    ).all()
    known = {
        (rate.quote_currency, rate.as_of_date, rate.rate)
        for rate in existing
    }
    added = 0
    unchanged = 0
    for item in observations:
        key = (item.currency_code, item.as_of_date, item.rate)
        if key in known:
            unchanged += 1
            continue
        session.add(
            FxRate(
                base_currency="EUR",
                quote_currency=item.currency_code,
                as_of_date=item.as_of_date,
                rate=Decimal(item.rate),
                source=ECB_RATE_SOURCE,
            )
        )
        known.add(key)
        added += 1
    if added:
        session.commit()
    return {
        "source": ECB_RATE_SOURCE,
        "start_date": start_date,
        "end_date": end_date,
        "observations_added": added,
        "observations_unchanged": unchanged,
        "currencies": currencies,
    }
