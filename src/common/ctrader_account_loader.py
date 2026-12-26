from __future__ import annotations

import pathlib
from functools import lru_cache
from typing import Any, Dict

import yaml

_CONFIG_PATH = pathlib.Path(__file__).resolve().parent / "ctrader_accounts.yaml"


@lru_cache(maxsize=1)
def load_ctrader_accounts() -> Dict[str, Any]:
    """전체 계좌 목록 반환 (프로세스당 1회 캐시)."""
    if not _CONFIG_PATH.exists():
        return {}
    return yaml.safe_load(_CONFIG_PATH.read_text(encoding="utf-8")) or {}


def entry_of(symbol):
    out = load_ctrader_accounts()["symbols"][symbol]
    return out


def has_account(symbol):
    out = "account" in entry_of(symbol)
    return out


def is_live(symbol):
    out = entry_of(symbol)["env"] == "live"
    return out


def limits():
    cfg = load_ctrader_accounts()
    out = {"max_mdd_pct": cfg["max_mdd_pct"], "max_day_loss_pct": cfg["max_day_loss_pct"]}
    return out


def request_limit():
    out = int(load_ctrader_accounts()["max_requests_per_day"])
    return out


def bound_to(strategy_id):
    symbols = load_ctrader_accounts()["symbols"]
    hits = [symbol for symbol in symbols if "strategy" in symbols[symbol] and symbols[symbol]["strategy"] == strategy_id]
    if len(hits) > 1:
        raise ValueError(f"{strategy_id} 가 종목 {hits} 에 묶여 있다. 전략 하나는 종목 하나에만 묶는다")
    return hits


def account_ids():
    symbols = load_ctrader_accounts()["symbols"]
    out = {str(symbols[symbol]["account"]) for symbol in symbols if "account" in symbols[symbol]}
    return out


@lru_cache(maxsize=None)
def price_of(symbol):
    from features.strategy.nas100_cellophane_data import ctrader_feed
    entry = entry_of(symbol)
    ctid, live = int(entry["account"]), is_live(symbol)
    out = {"ctid": ctid, "is_live": live, "symbol_name": ctrader_feed.name_of(ctid, live, tuple(entry["names"]))}
    return out
