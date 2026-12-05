from __future__ import annotations

import asyncio
import datetime as dt
import threading
import time
from zoneinfo import ZoneInfo

from features.strategy.nas100_cellophane_data import ctrader_feed

DAY = 86400
EPOCH = dt.date(1970, 1, 1)
LAST = {}


def week_second(ts, time_zone):
    local = dt.datetime.fromtimestamp(ts, ZoneInfo(time_zone))
    days = (local.weekday() + 1) % 7
    out = days * DAY + local.hour * 3600 + local.minute * 60 + local.second
    return out


def holiday_window(holiday):
    start = holiday["startSecond"] if "startSecond" in holiday else 0
    end = holiday["endSecond"] if "endSecond" in holiday else DAY
    return start, end


def in_holiday(holiday, ts):
    local = dt.datetime.fromtimestamp(ts, ZoneInfo(holiday["scheduleTimeZone"]))
    day = EPOCH + dt.timedelta(days=int(holiday["holidayDate"]))
    same_day = (local.month, local.day) == (day.month, day.day) if holiday["isRecurring"] else local.date() == day
    start, end = holiday_window(holiday)
    second = local.hour * 3600 + local.minute * 60 + local.second
    out = same_day and start <= second <= end
    return out


def in_schedule(symbol_spec, ts):
    second = week_second(ts, symbol_spec["scheduleTimeZone"])
    weekly = any(i["startSecond"] <= second < i["endSecond"] for i in symbol_spec["schedule"])
    holidays = symbol_spec["holiday"] if "holiday" in symbol_spec else []
    out = weekly and not any(in_holiday(h, ts) for h in holidays)
    return out


def is_open(price, ts):
    name = price["symbol_name"]
    out = in_schedule(ctrader_feed.spec(int(price["ctid"]), bool(price["is_live"]), name), ts)
    if name not in LAST or LAST[name] != out:
        word = "열림" if out else "닫힘. 봉을 요청하지 않는다"
        print(f"[price_buffer] {name} 장 {word} (cTrader 거래 시간표)")
    LAST[name] = out
    return out


BAR = ctrader_feed.BAR
LOOKBACK = 4 * DAY
WAIT_SECONDS = 60.0
RETRY_SECONDS = 5.0
PRIMARY = "ctrader"
NONE = "none"
SOURCE = {}


class NoBars(RuntimeError):
    pass


def ctrader_bars(price, end_s):
    out = ctrader_feed.bars(int(price["ctid"]), bool(price["is_live"]), price["symbol_name"], end_s - LOOKBACK, end_s)
    return out


def yfinance_bars(symbol, end_s):
    import yfinance as yf

    frame = yf.Ticker(symbol).history(period="5d", interval="5m", auto_adjust=False)
    frame = frame.dropna(subset=["Open", "High", "Low", "Close"])
    rows = [(int(t.timestamp()), float(r.Open), float(r.High), float(r.Low), float(r.Close), float(r.Volume))
            for t, r in zip(frame.index, frame.itertuples())]
    out = [r for r in rows if r[0] < end_s]
    return out


BACKUP = {"yfinance": yfinance_bars}


def tag(key):
    from features.strategy.common.config_loader import get_master_config

    out = get_master_config()[key]["price_buffer"]
    return out


def complete(bars, end_s):
    out = bool(bars) and bars[-1][0] == end_s - BAR
    return out


def attempt(name, fn, *args):
    try:
        out = fn(*args)
    except Exception as e:
        print(f"[price_buffer] {name} 요청 실패: {e}")
        out = []
    return out


def telegram(key, text):
    from features.notifications.alert_dispatcher import AlertDispatcher
    from features.strategy.common.config_loader import is_telegram_alerts_enabled

    if is_telegram_alerts_enabled(key):
        AlertDispatcher().send_message(text, strategy_key=key, send_telegram=True, send_discord=False)


def switch(key, source, text):
    if key not in SOURCE:
        SOURCE[key] = PRIMARY
    if SOURCE[key] != source:
        SOURCE[key] = source
        print(f"[price_buffer] {key}: {text}")
        threading.Thread(target=telegram, args=(key, f"[price_buffer] {key}: {text}"), daemon=True).start()


async def bars(key, price, end_s):
    backup = tag(key)
    label = f"{backup['source']} {backup['symbol']}"
    while True:
        got = await asyncio.to_thread(attempt, PRIMARY, ctrader_bars, price, end_s)
        source = PRIMARY
        if not complete(got, end_s):
            got = await asyncio.to_thread(attempt, label, BACKUP[backup["source"]], backup["symbol"], end_s)
            source = backup["source"]
        if complete(got, end_s):
            word = "cTrader 봉으로 돌아옴" if source == PRIMARY else f"cTrader 봉이 없다. 예비 봉 사용 ({label})"
            switch(key, source, word)
            return got, source
        if time.time() > end_s + WAIT_SECONDS:
            switch(key, NONE, f"cTrader 와 예비 ({label}) 둘 다 봉이 없다")
            raise NoBars(f"{key}: {end_s} 에 끝나는 봉이 cTrader 와 {label} 둘 다 없다")
        await asyncio.sleep(RETRY_SECONDS)
