from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

CHILE_TIMEZONE = ZoneInfo("America/Santiago")


def today_in_chile(now: datetime | None = None) -> date:
    """The business date quotes are issued and priced on.

    date.today() follows the server clock, which is UTC in production: from the
    evening on, a quote would carry tomorrow's date and tomorrow's prices.
    ``now`` must be timezone-aware.
    """
    moment = now or datetime.now(CHILE_TIMEZONE)
    return moment.astimezone(CHILE_TIMEZONE).date()
