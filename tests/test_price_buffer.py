import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from features.strategy.common import price_buffer

NY = ZoneInfo("America/New_York")
SPEC = {"scheduleTimeZone": "America/New_York",
        "schedule": [{"startSecond": 64800, "endSecond": 147595}, {"startSecond": 151200, "endSecond": 233995},
                     {"startSecond": 237600, "endSecond": 320395}, {"startSecond": 324000, "endSecond": 406795},
                     {"startSecond": 410400, "endSecond": 493195}]}


def at(text):
    out = dt.datetime.fromisoformat(text).replace(tzinfo=NY).timestamp()
    return out


@pytest.mark.parametrize("text,expected", [
    ("2026-12-04T16:55", True),
    ("2026-12-04T17:00", False),
    ("2026-12-05T12:00", False),
    ("2026-12-06T17:55", False),
    ("2026-12-06T18:00", True),
    ("2026-12-07T16:55", True),
    ("2026-12-07T17:30", False),
    ("2026-12-07T18:00", True),
    ("2026-07-06T17:30", False),
    ("2026-07-06T18:00", True),
])
def test_in_schedule(text, expected):
    assert price_buffer.in_schedule(SPEC, at(text)) is expected


def test_last_real_bar_is_open():
    assert price_buffer.in_schedule(SPEC, 1796421300) is True
    assert price_buffer.in_schedule(SPEC, 1796421600) is False
