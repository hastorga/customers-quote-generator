from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quote_generator.utils.dates import today_in_chile  # noqa: E402


@pytest.mark.parametrize(
    ("utc_moment", "expected"),
    [
        # Summer time (UTC-3): 23:30 in Chile is already the next day in UTC.
        (datetime(2026, 12, 5, 2, 30, tzinfo=timezone.utc), date(2026, 12, 4)),
        (datetime(2026, 12, 5, 3, 0, tzinfo=timezone.utc), date(2026, 12, 5)),
        # Winter time (UTC-4).
        (datetime(2026, 7, 10, 3, 30, tzinfo=timezone.utc), date(2026, 7, 9)),
        (datetime(2026, 7, 10, 4, 0, tzinfo=timezone.utc), date(2026, 7, 10)),
    ],
)
def test_today_in_chile(utc_moment, expected):
    assert today_in_chile(utc_moment) == expected
