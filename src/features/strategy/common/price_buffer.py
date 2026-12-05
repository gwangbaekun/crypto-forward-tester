from __future__ import annotations

import datetime as dt
import functools
from zoneinfo import ZoneInfo

from features.strategy.nas100_cellophane_data import ctrader_feed

DAY = 86400
SPEC_TIMEOUT = 60.0
LAST = {}


@functools.lru_cache(maxsize=None)
def spec(ctid, is_live, symbol_name):
    out = ctrader_feed.spec(ctid, is_live, symbol_name, SPEC_TIMEOUT)
    return out


def week_second(ts, time_zone):
    local = dt.datetime.fromtimestamp(ts, ZoneInfo(time_zone))
    days = (local.weekday() + 1) % 7
    out = days * DAY + local.hour * 3600 + local.minute * 60 + local.second
    return out


def in_schedule(symbol_spec, ts):
    second = week_second(ts, symbol_spec["scheduleTimeZone"])
    out = any(i["startSecond"] <= second < i["endSecond"] for i in symbol_spec["schedule"])
    return out


def is_open(price, ts):
    name = price["symbol_name"]
    out = in_schedule(spec(int(price["ctid"]), bool(price["is_live"]), name), ts)
    if name not in LAST or LAST[name] != out:
        word = "열림" if out else "닫힘. 봉을 요청하지 않는다"
        print(f"[price_buffer] {name} 장 {word} (cTrader 거래 시간표)")
    LAST[name] = out
    return out
