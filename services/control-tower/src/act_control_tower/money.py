"""Money and the business day for the spend cap (UC-4, ADR-0018).

Amounts are whole **nano-USD** (10^-9 USD) integers, never floats, so the cap check is exact.
A price of USD p per million tokens is p * 1000 nano-USD per token; prices are rounded **up** so
the cap errs on the safe side.

The business day is Asia/Dubai, a fixed UTC+4 (no daylight saving). A fixed offset is used on
both sides because the gateway's minimal image has no time-zone database.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import ROUND_CEILING, Decimal

DUBAI = timezone(timedelta(hours=4), "Asia/Dubai")
NANO_PER_USD = 1_000_000_000


def dubai_day(moment: datetime) -> date:
    return moment.astimezone(DUBAI).date()


def today() -> date:
    return dubai_day(datetime.now(UTC))


def nano_per_token(price_per_mtok_usd: float) -> int:
    """USD per million tokens → nano-USD per token, rounded up."""
    exact = Decimal(str(price_per_mtok_usd)) * 1000
    return int(exact.to_integral_value(rounding=ROUND_CEILING))


def usd_to_nano(usd: float) -> int:
    return int((Decimal(str(usd)) * NANO_PER_USD).to_integral_value(rounding=ROUND_CEILING))


def nano_to_usd(nano: int) -> float:
    return nano / NANO_PER_USD
