from __future__ import annotations

import asyncio
import datetime as dt
import threading
import time
from zoneinfo import ZoneInfo

import httpx

from features.strategy.btc_cellophane_data import binance_feed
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
    end = holiday["endSecond"] if "endSecond" in holiday and holiday["endSecond"] > start else DAY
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
NONE = "none"
BYBIT = "https://api.bybit.com/v5/market/kline"
BYBIT_PAGE = 1000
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


def binance_bars(request, end_s):
    out = binance_feed.futures_bars(request["symbol"], request["need"], end_s)
    return out


def bybit_bars(symbol, end_s):
    rows = {}
    last_ms = end_s * 1000
    while len(rows) * BAR < LOOKBACK:
        r = httpx.get(BYBIT, params={"category": "linear", "symbol": symbol, "interval": "5", "end": last_ms,
                                     "limit": BYBIT_PAGE}, timeout=15)
        r.raise_for_status()
        body = r.json()
        if body["retCode"] != 0:
            raise RuntimeError(f"bybit {symbol}: {body['retCode']} {body['retMsg']}")
        page = body["result"]["list"]
        if not page:
            break
        for k in page:
            rows[int(k[0]) // 1000] = (int(k[0]) // 1000, float(k[1]), float(k[2]), float(k[3]), float(k[4]))
        last_ms = int(page[-1][0]) - 1
    out = [rows[t] for t in sorted(rows) if t + BAR <= end_s]
    return out


PRIMARIES = {"ctrader": ctrader_bars, "binance": binance_bars}
BACKUP = {"yfinance": yfinance_bars, "bybit": bybit_bars}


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


def switch(key, primary, source, text):
    if key not in SOURCE:
        SOURCE[key] = primary
    if SOURCE[key] != source:
        SOURCE[key] = source
        print(f"[price_buffer] {key}: {text}")
        threading.Thread(target=telegram, args=(key, f"[price_buffer] {key}: {text}"), daemon=True).start()


async def bars(key, request, end_s):
    cfg = tag(key)
    primary = cfg["primary"]
    label = f"{cfg['source']} {cfg['symbol']}"
    while True:
        got = await asyncio.to_thread(attempt, primary, PRIMARIES[primary], request, end_s)
        source = primary
        if not complete(got, end_s):
            got = await asyncio.to_thread(attempt, label, BACKUP[cfg["source"]], cfg["symbol"], end_s)
            source = cfg["source"]
        if complete(got, end_s):
            word = f"{primary} 봉으로 돌아옴" if source == primary else f"{primary} 봉이 없다. 예비 봉 사용 ({label})"
            switch(key, primary, source, word)
            return got, source
        if time.time() > end_s + WAIT_SECONDS:
            switch(key, primary, NONE, f"{primary} 와 예비 ({label}) 둘 다 봉이 없다")
            raise NoBars(f"{key}: {end_s} 에 끝나는 봉이 {primary} 와 {label} 둘 다 없다")
        await asyncio.sleep(RETRY_SECONDS)
