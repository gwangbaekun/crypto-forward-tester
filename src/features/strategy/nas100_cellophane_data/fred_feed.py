from __future__ import annotations

import datetime as dt
import os
from zoneinfo import ZoneInfo

import httpx
import pandas as pd
from pandas.tseries.holiday import AbstractHolidayCalendar, GoodFriday, USFederalHolidayCalendar

API = "https://api.stlouisfed.org/fred/series/observations"
ET = ZoneInfo("America/New_York")
FRED_TZ = ZoneInfo("America/Chicago")
DAY_END = dt.time(23, 59)


class UsCalendar(AbstractHolidayCalendar):
    rules = USFederalHolidayCalendar.rules + [GoodFriday]


def holidays(a, b):
    idx = UsCalendar().holidays(pd.Timestamp(a), pd.Timestamp(b))
    out = {x.date() for x in idx}
    return out


def next_business(day, off):
    day += dt.timedelta(days=1)
    while day.weekday() >= 5 or day in off:
        day += dt.timedelta(days=1)
    return day


def day_end_s(day):
    out = int(dt.datetime.combine(day, DAY_END, tzinfo=ET).timestamp())
    return out


def year_chunks(start, today):
    out = []
    y = start.year
    while dt.date(y, 1, 1) <= today:
        a = max(dt.date(y, 1, 1), start)
        b = min(dt.date(y, 12, 31), today)
        rt_end = min(dt.date(y + 1, 2, 15), today)
        out.append((a, b, rt_end))
        y += 1
    return out


def observations(series, key, a, b, rt_end):
    params = {"series_id": series, "api_key": key, "file_type": "json", "observation_start": a.isoformat(),
              "observation_end": b.isoformat(), "realtime_start": a.isoformat(), "realtime_end": rt_end.isoformat()}
    r = httpx.get(API, params=params, timeout=60)
    if r.status_code != 200:
        raise ValueError(f"{series}: FRED API {r.status_code} {r.text[:200]}")
    out = r.json()["observations"]
    return out


def rows(series, start):
    key = os.environ["FRED_API_KEY"]
    today = dt.datetime.now(FRED_TZ).date()
    if start > today:
        return []
    first, value = {}, {}
    for a, b, rt_end in year_chunks(start, today):
        for o in observations(series, key, a, b, rt_end):
            if o["value"] == ".":
                continue
            first.setdefault(o["date"], o["realtime_start"])
            value.setdefault(o["date"], float(o["value"]))
    out = []
    off = holidays(start, today + dt.timedelta(days=14))
    for day in sorted(value):
        observed, released = dt.date.fromisoformat(day), dt.date.fromisoformat(first[day])
        if released < observed:
            released = next_business(observed, off)
        out.append((day_end_s(released), observed, value[day]))
    return out
