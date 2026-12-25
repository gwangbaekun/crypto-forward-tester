from __future__ import annotations

import asyncio
import time

from fastapi.responses import HTMLResponse

from common.ctrader_account_loader import limits as account_limits
from common.ctrader_account_loader import has_account, price_of
from common.prop_sizing import order_plan, size_of
from common.utils import render_template
from features.strategy.common import price_buffer
from features.strategy.common.base_realtime_feed import (_execute_verify_notify, _fire_and_forget, _last_bar_time,
                                                         _signal_cache)
from features.strategy.common.router_factory import make_router
from features.strategy.common.signal_logger import log_signal_snapshot
from features.strategy.nas100_cellophane_data import config_loader as C
from features.strategy.nas100_cellophane_data import ctrader_feed

from .engine import engine_for
from .feeds import FEEDS
from .signal import compute_signal, exit_of, sheets_of, sides_of

BAR = price_buffer.BAR
PRE_ENTRY_SECONDS = 60.0
AFTER_CLOSE_SECONDS = 5.0
TEMPLATE = "cellophane_dashboard.html"


class Strategy:
    def __init__(self, path):
        cfg = C.load_config(path)
        self.cfg = cfg
        self.key = cfg["strategy_id"]
        if path.parent.name != self.key:
            raise ValueError(f"폴더 {path.parent.name} 와 strategy_id {self.key} 가 다르다")
        self.symbol = cfg["symbol"]
        self.has_account = has_account(self.symbol)
        if not self.has_account:
            print(f"[{self.key}] {self.symbol} 에 계좌가 없다. 돌리지 않는다")
        self.entry_tf = cfg["entry_tf"]
        self.preview_balance = float(cfg["preview_balance_usd"])
        sides = sides_of(cfg)
        self.exits = {side: exit_of(cfg, side) for side in sides}
        self.sheets = {side: sheets_of(cfg, side, self.exits[side]["mode"]) for side in sides}
        self.feed = FEEDS[cfg["feed"]](cfg, [s for side in sides for s in self.sheets[side]])
        self.sizing = self.sizing_plan()
        self.get_engine = engine_for(self.key, self.exits, self.entry_tf)
        self.router = self.make_router()

    def sizing_plan(self):
        mdd, worst = float(self.cfg["backtest"]["mdd_pct"]), float(self.cfg["backtest"]["worst_day_pct"])
        limits = account_limits()
        size = size_of(limits, mdd, worst)
        out = {"backtest_mdd_pct": mdd, "backtest_worst_day_pct": worst, "limits": limits, **limits, "size": size,
               "target_mdd_pct": mdd * size, "sized_worst_day_pct": worst * size}
        return out

    def make_router(self):
        router = make_router(self.key, default_tfs=self.entry_tf)
        path = f"/quant/{self.key}/dashboard"
        router.routes[:] = [r for r in router.routes if r.path != path]
        page = {"strategy_key": self.key, "strategy_name": self.cfg["strategy_name"], "symbol": self.symbol,
                "backtest_url": self.cfg["backtest_url"]}

        @router.get("/dashboard", response_class=HTMLResponse)
        async def dashboard():
            out = render_template(TEMPLATE, **page)
            return out

        return router

    def sizing_at(self, price):
        account = price_of(self.symbol)
        spec = ctrader_feed.spec(account["ctid"], account["is_live"], account["symbol_name"])
        s = self.sizing
        plan = order_plan(self.preview_balance, s["limits"], s["backtest_mdd_pct"], s["backtest_worst_day_pct"], price, 1.0,
                          int(spec["lotSize"]), int(spec["stepVolume"]), int(spec["minVolume"]), int(spec["maxVolume"]))
        out = {**s, "preview": {"balance": self.preview_balance, "price": price, **plan}}
        return out

    def signal(self, prev_s, now_s):
        out = compute_signal(self.feed, self.sheets, self.exits, prev_s, now_s)
        return out

    async def decide_at(self, symbol, end_s):
        key = self.key
        account = await asyncio.to_thread(price_of, self.symbol)
        if not await asyncio.to_thread(price_buffer.is_open, account, end_s - BAR):
            await self.feed.refresh(end_s)
            last = await asyncio.to_thread(price_buffer.ctrader_bars, account, end_s)
            sizing = await asyncio.to_thread(self.sizing_at, last[-1][4])
            closed = {"symbol": symbol, "signal": self.signal(end_s - BAR, end_s), "decision_s": end_s,
                      "entry_tf": self.entry_tf, "sizing": sizing}
            _signal_cache[f"{key}:{symbol}"] = {"state": closed, "ts": time.time()}
            return
        await asyncio.sleep(max(0.0, end_s + AFTER_CLOSE_SECONDS - time.time()))
        bars, source = await price_buffer.bars(key, account, end_s)
        await self.feed.refresh(end_s)
        atr = await self.feed.atr_at(end_s)
        prev_s = bars[-2][0] + BAR
        sig = self.signal(prev_s, end_s)
        sig["price_source"] = source
        price = bars[-1][4]
        sizing = await asyncio.to_thread(self.sizing_at, price)
        state = {"symbol": symbol, "current_price": price, "signal": sig, "bars": bars, "atr": atr, "decision_s": end_s,
                 "by_tf": {self.entry_tf: {"signal": sig}}, "entry_tf": self.entry_tf, "sizing": sizing}
        view = {k: v for k, v in state.items() if k != "bars"}
        _signal_cache[f"{key}:{symbol}"] = {"state": view, "ts": time.time()}
        _fire_and_forget(log_signal_snapshot(key, symbol, view))
        result = self.get_engine().tick(symbol, state)
        if result:
            await _execute_verify_notify(key, symbol, result["events"], price)

    async def get_state(self, symbol, tfs, ws_only=False):
        if not self.has_account:
            return {}
        cache_key = f"{self.key}:{symbol}"
        now = time.time()
        bar_start = int(now // BAR) * BAR
        sec_to_close = bar_start + BAR - now
        fresh = cache_key not in _last_bar_time or _last_bar_time[cache_key] < bar_start
        if 0 < sec_to_close <= PRE_ENTRY_SECONDS and fresh:
            _last_bar_time[cache_key] = bar_start
            if self.get_engine().get_position() is None:
                await self.decide_at(symbol, bar_start + BAR)
            else:
                _fire_and_forget(self.decide_at(symbol, bar_start + BAR))
        state = _signal_cache[cache_key]["state"] if cache_key in _signal_cache else {}
        return state


def build(path):
    out = Strategy(path)
    return out
