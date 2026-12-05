"""Synthetic fixtures for the ECB daily reference-rate parser."""

from decimal import Decimal

import pytest

from matapan.providers.ecb_fx import ECBFXParseError, parse_daily_reference_rates


def test_parses_eur_base_daily_reference_rates_without_float_conversion():
    payload = """CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE
USD,EUR,SP00,A,2026-01-30,1.087654321
CHF,EUR,SP00,A,2026-01-30,0.93125
JPY,EUR,SP00,A,2026-01-31,
GBP,USD,SP00,A,2026-01-30,0.75
"""

    result = parse_daily_reference_rates(payload)

    assert [(item.currency_code, item.rate) for item in result] == [
        ("USD", Decimal("1.087654321")),
        ("CHF", Decimal("0.93125")),
    ]
    assert all(item.as_of_date.isoformat() == "2026-01-30" for item in result)


@pytest.mark.parametrize(
    "payload",
    [
        "wrong,columns\n1,2\n",
        "CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE\n"
        "USD,EUR,SP00,A,not-a-date,1.1\n",
        "CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE\n"
        "USD,EUR,SP00,A,2026-01-30,-1\n",
    ],
)
def test_rejects_invalid_ecb_observations(payload):
    with pytest.raises(ECBFXParseError):
        parse_daily_reference_rates(payload)
