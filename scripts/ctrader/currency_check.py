from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from common import ctrader_sizing as S
from features.strategy.nas100_cellophane_data import ctrader_feed as F

TIMEOUT = 30.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctid", type=int, required=True)
    ap.add_argument("--is-live", choices=["true", "false"], required=True)
    ap.add_argument("--symbols", nargs="+", required=True)
    a = ap.parse_args()
    live = a.is_live == "true"
    account = F.account(a.ctid, live, TIMEOUT)
    print(f"계좌 {a.ctid}  잔고 {account['balance']:,.2f}  계좌 통화 asset {account['deposit_asset_id']}")
    for name in a.symbols:
        cfg = {"ctrader_account_id": a.ctid, "ctrader_env": "live" if live else "demo", "ctrader_symbol": name, "ctrader_names": (name,)}
        s = F.symbol(a.ctid, live, name)
        same = s["quote_asset_id"] == account["deposit_asset_id"]
        legs = [] if same else F.conversion(a.ctid, live, s["quote_asset_id"], account["deposit_asset_id"])
        rate = S.fx_rate(cfg, account, time.time())
        names = [leg["name"] for leg in legs]
        print(f"{name:16s} id {s['symbol_id']:<8d} 가격 통화 asset {s['quote_asset_id']:<6d} 환율 종목 {names}  환율 {rate}")


if __name__ == "__main__":
    main()
