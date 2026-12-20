from __future__ import annotations

import asyncio
import math
import time

import numpy as np

from common.ctrader_account_loader import price_of
from features.strategy.btc_cellophane_data import binance_feed, hub
from features.strategy.btc_cellophane_data.buffer import NotReady, robust_z
from features.strategy.btc_cellophane_data.config_loader import BASE, needed
from features.strategy.nas100_cellophane_data import ctrader_feed
from features.strategy.nas100_cellophane_data.buffer import Buffer, source_of
from features.strategy.nas100_cellophane_data.config_loader import ffd_weights

from .signal import atr_of, session_days, session_end_s

ATR_LOOKBACK = 35 * 86400
WAIT_SECONDS = 60.0
RETRY_SECONDS = 3.0


class DailyFeed:
    def __init__(self, cfg, sheets):
        for s in sheets:
            source_of(s["id"])
        self.symbol = cfg["symbol"]
        self.atr_days = int(cfg["atr_days"])
        self.buffer = Buffer(sheets)
        self.atr = {}

    async def refresh(self, end_s):
        await asyncio.to_thread(self.buffer.refresh, end_s)

    def z(self, sheet, prev_s, now_s):
        out = self.buffer.z(sheet, prev_s, now_s)
        return out

    def atr_now(self, end_s):
        session = session_end_s(end_s)
        if "session" not in self.atr or self.atr["session"] != session:
            account = price_of(self.symbol)
            bars = ctrader_feed.bars(account["ctid"], account["is_live"], account["symbol_name"], end_s - ATR_LOOKBACK, end_s)
            days = session_days(bars, end_s)
            self.atr["value"] = atr_of(days[-(self.atr_days + 1):], self.atr_days)
            self.atr["session"] = session
        out = self.atr["value"]
        return out

    async def atr_at(self, end_s):
        out = await asyncio.to_thread(self.atr_now, end_s)
        return out


def binance_rows(sheet):
    extra = len(ffd_weights(sheet["d"])) - 1
    out = {"id": sheet["id"], "term": sheet["term"] + math.ceil(extra / 2)}
    return out


def binance_z(buffer, sheet):
    values = np.convolve(buffer.values(sheet["id"]), ffd_weights(sheet["d"]), mode="valid")
    need = needed(sheet["term"])
    if len(values) < need:
        raise ValueError(f"{sheet['id']}: 값이 {len(values)}개다. {need}개가 필요하다")
    pair = robust_z(values[-need:], sheet["term"])[-2:]
    out = tuple(None if np.isnan(z) else float(z) for z in pair)
    return out


class BinanceFeed:
    def __init__(self, cfg, sheets):
        for s in sheets:
            if s["id"] not in BASE:
                raise ValueError(f"모르는 장 {s['id']}")
        self.binance_symbol = cfg["binance_symbol"]
        self.atr_days = int(cfg["atr_days"])
        self.buffer = None
        hub.register(self.binance_symbol, [binance_rows(s) for s in sheets])

    async def refresh(self, end_s):
        while True:
            try:
                self.buffer = await hub.refresh(self.binance_symbol, end_s)
                return
            except NotReady:
                if time.time() > end_s + WAIT_SECONDS:
                    raise
                await asyncio.sleep(RETRY_SECONDS)

    def z(self, sheet, prev_s, now_s):
        out = binance_z(self.buffer, sheet)
        return out

    async def atr_at(self, end_s):
        days = await asyncio.to_thread(binance_feed.futures_days, self.binance_symbol, self.atr_days + 1, end_s)
        out = atr_of(days, self.atr_days)
        return out


FEEDS = {"daily": DailyFeed, "binance": BinanceFeed}
