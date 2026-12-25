import datetime as dt

from features.strategy.nas100_cellophane_data import fred_feed


def test_a_revised_value_keeps_its_first_release(monkeypatch):
    vintages = [{"date": "2026-11-27", "realtime_start": "2026-11-27", "value": "23.81"},
                {"date": "2026-11-27", "realtime_start": "2026-12-03", "value": "23.76"}]
    monkeypatch.setenv("FRED_API_KEY", "test")
    monkeypatch.setattr(fred_feed, "observations", lambda series, key, a, b, rt_end: vintages)
    out = fred_feed.rows("VIXCLS", dt.date(2026, 11, 20))
    assert [(observed, value) for _, observed, value in out] == [(dt.date(2026, 11, 27), 23.81)]
