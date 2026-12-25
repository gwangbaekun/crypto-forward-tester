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


END = 1796421600
GOOD = [(END - 600, 1.0, 1.0, 1.0, 1.0, 1.0), (END - 300, 2.0, 2.0, 2.0, 2.0, 1.0)]
STALE = [(END - 600, 1.0, 1.0, 1.0, 1.0, 1.0)]


def run(monkeypatch, primary, backup):
    import asyncio

    sent = []
    monkeypatch.setattr(price_buffer, "SOURCE", {})
    monkeypatch.setattr(price_buffer, "WAIT_SECONDS", -10 ** 12)
    monkeypatch.setattr(price_buffer, "tag", lambda key: {"primary": "ctrader", "source": "yfinance", "symbol": "NQ=F"})
    monkeypatch.setattr(price_buffer, "PRIMARIES", {"ctrader": primary})
    monkeypatch.setattr(price_buffer, "BACKUP", {"yfinance": backup})
    monkeypatch.setattr(price_buffer, "telegram", lambda key, text: sent.append(text))
    out = asyncio.run(price_buffer.bars("s", {}, END))
    return out, sent


def boom(*args):
    raise RuntimeError("연결 종료")


def test_primary_bar_is_used_without_alert(monkeypatch):
    (bars, source), sent = run(monkeypatch, lambda price, end_s: GOOD, boom)
    assert (bars, source, sent) == (GOOD, "ctrader", [])


def test_backup_is_tried_at_once_when_primary_has_no_bar(monkeypatch):
    (bars, source), sent = run(monkeypatch, lambda price, end_s: STALE, lambda symbol, end_s: GOOD)
    assert (bars, source) == (GOOD, "yfinance")


def test_backup_is_tried_when_primary_raises(monkeypatch):
    (bars, source), sent = run(monkeypatch, boom, lambda symbol, end_s: GOOD)
    assert (bars, source) == (GOOD, "yfinance")


def test_error_when_both_have_no_bar(monkeypatch):
    with pytest.raises(price_buffer.NoBars):
        run(monkeypatch, lambda price, end_s: STALE, lambda symbol, end_s: STALE)


FTMO = {"scheduleTimeZone": "Europe/Bucharest",
        "schedule": [{"startSecond": 90300, "endSecond": 172200}, {"startSecond": 176700, "endSecond": 258600},
                     {"startSecond": 263100, "endSecond": 345000}, {"startSecond": 349500, "endSecond": 431400},
                     {"startSecond": 435900, "endSecond": 517800}],
        "holiday": [{"name": "26 Nov Thanksgiving Early-Close", "scheduleTimeZone": "UTC", "holidayDate": "20783",
                     "isRecurring": False, "startSecond": 64800, "endSecond": 79199},
                    {"name": "27 Nov Thanksgiving Early-Close", "scheduleTimeZone": "UTC", "holidayDate": "20784",
                     "isRecurring": False, "startSecond": 65700, "endSecond": 79199},
                    {"name": "whole day", "scheduleTimeZone": "UTC", "holidayDate": "20812", "isRecurring": True},
                    {"name": "whole day as zeros", "scheduleTimeZone": "UTC", "holidayDate": "20819", "isRecurring": False,
                     "startSecond": 0, "endSecond": 0}]}


def utc(text):
    out = dt.datetime.fromisoformat(text).replace(tzinfo=dt.timezone.utc).timestamp()
    return out


@pytest.mark.parametrize("text,expected", [
    ("2026-11-25T18:30", True),
    ("2026-11-26T17:55", True),
    ("2026-11-26T18:00", False),
    ("2026-11-26T21:55", False),
    ("2026-11-27T18:10", True),
    ("2026-11-27T18:15", False),
    ("2026-12-03T18:30", True),
    ("2026-12-25T15:00", False),
    ("2027-12-25T15:00", False),
    ("2026-12-24T15:00", True),
    ("2026-12-31T15:00", True),
    ("2027-01-01T15:00", False),
])
def test_holidays_close_the_weekly_schedule(text, expected):
    assert price_buffer.in_schedule(FTMO, utc(text)) is expected
