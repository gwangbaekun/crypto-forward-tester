from __future__ import annotations

import csv
import datetime as dt
import io
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import httpx

URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}&cosd={start}"
ET = ZoneInfo("America/New_York")
DAY_END = dt.time(23, 59)


def release_s(day):
    nxt = day + dt.timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += dt.timedelta(days=1)
    out = int(dt.datetime.combine(nxt, DAY_END, tzinfo=ET).timestamp())
    return out


def rows(series, start):
    r = httpx.get(URL.format(series=series, start=start.isoformat()), timeout=30)
    r.raise_for_status()
    stamp = r.headers.get("Last-Modified")
    if stamp is None:
        raise ValueError(f"{series}: Last-Modified 가 없다")
    published = int(parsedate_to_datetime(stamp).timestamp())
    table = list(csv.reader(io.StringIO(r.text)))
    if table[0] != ["observation_date", series]:
        raise ValueError(f"{series}: 헤더가 다르다: {table[0]}")
    days = [(dt.date.fromisoformat(d), float(v)) for d, v in table[1:] if v != ""]
    return days, published
