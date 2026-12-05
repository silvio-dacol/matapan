"""Parser for the ECB Data Portal daily EUR reference-rate CSV series."""

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from io import StringIO


class ECBFXParseError(ValueError):
    """Raised when an ECB CSV response is not a usable exchange-rate dataset."""


@dataclass(frozen=True)
class ECBFXObservation:
    currency_code: str
    as_of_date: date
    rate: Decimal


REQUIRED_COLUMNS = {
    "CURRENCY",
    "CURRENCY_DENOM",
    "EXR_TYPE",
    "EXR_SUFFIX",
    "TIME_PERIOD",
    "OBS_VALUE",
}


def parse_daily_reference_rates(payload: str) -> list[ECBFXObservation]:
    """Read daily ECB rates quoted as units of foreign currency per EUR."""
    try:
        reader = csv.DictReader(StringIO(payload))
        if not reader.fieldnames or not REQUIRED_COLUMNS.issubset(reader.fieldnames):
            raise ECBFXParseError("ECB response is missing required CSV columns")

        observations: list[ECBFXObservation] = []
        for row in reader:
            # Pin the dataflow dimensions; never silently ingest another ECB series.
            if (
                row["CURRENCY_DENOM"] != "EUR"
                or row["EXR_TYPE"] != "SP00"
                or row["EXR_SUFFIX"] != "A"
            ):
                continue
            value = (row["OBS_VALUE"] or "").strip()
            if not value:
                continue  # ECB omits rates on non-publication days.
            currency = (row["CURRENCY"] or "").strip()
            if len(currency) != 3 or not currency.isalpha() or currency.upper() != currency:
                raise ECBFXParseError("ECB response contains an invalid currency code")
            try:
                observation_date = date.fromisoformat(row["TIME_PERIOD"])
                rate = Decimal(value)
            except (ValueError, InvalidOperation) as error:
                raise ECBFXParseError("ECB response contains an invalid observation") from error
            if currency == "EUR" or not rate.is_finite() or rate <= 0:
                raise ECBFXParseError("ECB response contains an invalid positive rate")
            observations.append(ECBFXObservation(currency, observation_date, rate))
        return observations
    except csv.Error as error:
        raise ECBFXParseError("ECB response is not valid CSV") from error
