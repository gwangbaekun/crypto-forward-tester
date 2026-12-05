from __future__ import annotations

from common.prop_sizing import order_plan
from features.strategy.nas100_cellophane_data import ctrader_feed

TIMEOUT = 30.0
PRICE_LOOKBACK = 4 * 86400


def is_live(cfg):
    out = cfg["ctrader_env"] == "live"
    return out


def symbol_id(cfg):
    out = ctrader_feed.symbol_id(cfg["ctrader_account_id"], is_live(cfg), cfg["ctrader_symbol"])
    return out


def spec(cfg):
    out = ctrader_feed.spec(cfg["ctrader_account_id"], is_live(cfg), cfg["ctrader_symbol"])
    return out


def last_price(cfg, now_s):
    end_s = int(now_s // ctrader_feed.BAR) * ctrader_feed.BAR
    bars = ctrader_feed.bars(cfg["ctrader_account_id"], is_live(cfg), cfg["ctrader_symbol"], end_s - PRICE_LOOKBACK, end_s,
                             TIMEOUT)
    if not bars:
        raise ValueError(f"{cfg['ctrader_symbol']}: 최근 {PRICE_LOOKBACK // 86400}일 봉이 없다")
    out = bars[-1][4]
    return out


def quote(cfg, price):
    s = spec(cfg)
    balance = ctrader_feed.balance(cfg["ctrader_account_id"], is_live(cfg), TIMEOUT)
    lot_size, step, low, high = int(s["lotSize"]), int(s["stepVolume"]), int(s["minVolume"]), int(s["maxVolume"])
    plan = order_plan(balance, cfg["ctrader_target_mdd"], cfg["ctrader_backtest_mdd"], price, lot_size, step, low,
                      high)
    out = {"account_id": cfg["ctrader_account_id"], "env": cfg["ctrader_env"], "symbol": cfg["ctrader_symbol"],
           "symbol_id": int(s["symbolId"]), "balance": balance, "target_mdd": cfg["ctrader_target_mdd"],
           "backtest_mdd": cfg["ctrader_backtest_mdd"], "price": price, "lot_size": lot_size, "step_volume": step,
           "min_volume": low, "max_volume": high, **plan}
    return out


def lot_size(cfg):
    out = int(spec(cfg)["lotSize"])
    return out


def executor_for(cfg):
    from common.ctrader_executor import get_executor

    out = get_executor(account_id=cfg["ctrader_account_id"], env=cfg["ctrader_env"], symbol_id=symbol_id(cfg), sizing=cfg)
    return out
