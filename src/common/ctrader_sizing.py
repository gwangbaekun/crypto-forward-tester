from __future__ import annotations

import time

from common.prop_sizing import order_plan, size_of
from features.strategy.nas100_cellophane_data import ctrader_feed

TIMEOUT = 30.0
PRICE_LOOKBACK = 4 * 86400


def is_live(cfg):
    out = cfg["ctrader_env"] == "live"
    return out


def symbol_name(cfg):
    out = ctrader_feed.name_of(cfg["ctrader_account_id"], is_live(cfg), cfg["ctrader_names"])
    return out


def symbol_id(cfg):
    out = ctrader_feed.symbol_id(cfg["ctrader_account_id"], is_live(cfg), symbol_name(cfg))
    return out


def spec(cfg):
    out = ctrader_feed.spec(cfg["ctrader_account_id"], is_live(cfg), symbol_name(cfg))
    return out


def last_close(account_id, live, sid, name, now_s):
    end_s = int(now_s // ctrader_feed.BAR) * ctrader_feed.BAR
    bars = ctrader_feed.bars_of(account_id, live, sid, end_s - PRICE_LOOKBACK, end_s, TIMEOUT)
    if not bars:
        raise ValueError(f"{name}: 최근 {PRICE_LOOKBACK // 86400}일 봉이 없다")
    out = bars[-1][4]
    return out


def last_price(cfg, now_s):
    out = last_close(cfg["ctrader_account_id"], is_live(cfg), symbol_id(cfg), cfg["ctrader_symbol"], now_s)
    return out


def fx_rate(cfg, account, now_s):
    account_id, live = cfg["ctrader_account_id"], is_live(cfg)
    asset = ctrader_feed.symbol(account_id, live, symbol_name(cfg))["quote_asset_id"]
    target = account["deposit_asset_id"]
    legs = ctrader_feed.conversion(account_id, live, asset, target) if asset != target else []
    rate = 1.0
    for leg in legs:
        price = last_close(account_id, live, leg["symbol_id"], leg["name"], now_s)
        if leg["base"] == asset:
            rate, asset = rate * price, leg["quote"]
        elif leg["quote"] == asset:
            rate, asset = rate / price, leg["base"]
        else:
            raise ValueError(f"{cfg['ctrader_symbol']}: 환율 종목 {leg['name']} 이 asset {asset} 에 이어지지 않는다")
    if asset != target:
        raise ValueError(f"{cfg['ctrader_symbol']}: 가격의 통화에서 계좌의 통화 (asset {target}) 로 가는 환율 종목이 없다")
    return rate


def quote(cfg, price):
    s = spec(cfg)
    account = ctrader_feed.account(cfg["ctrader_account_id"], is_live(cfg), TIMEOUT)
    rate = fx_rate(cfg, account, time.time())
    balance = account["balance"]
    lot_size, step, low, high = int(s["lotSize"]), int(s["stepVolume"]), int(s["minVolume"]), int(s["maxVolume"])
    mdd, worst = cfg["ctrader_backtest_mdd"], cfg["ctrader_backtest_worst_day"]
    limits = cfg["ctrader_limits"]
    plan = order_plan(balance, limits, mdd, worst, price, rate, lot_size, step, low, high)
    out = {"account_id": cfg["ctrader_account_id"], "env": cfg["ctrader_env"], "symbol": cfg["ctrader_symbol"],
           "symbol_id": int(s["symbolId"]), "balance": balance, "size": size_of(limits, mdd, worst), **limits, "backtest_mdd": mdd,
           "backtest_worst_day": worst, "price": price, "fx_rate": rate, "lot_size": lot_size,
           "step_volume": step, "min_volume": low, "max_volume": high, **plan}
    return out


def lot_size(cfg):
    out = int(spec(cfg)["lotSize"])
    return out


def executor_for(cfg):
    from common.ctrader_executor import get_executor

    out = get_executor(account_id=cfg["ctrader_account_id"], env=cfg["ctrader_env"], symbol_id=symbol_id(cfg), sizing=cfg)
    return out
