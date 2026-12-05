from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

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
        s = F.symbol(a.ctid, live, name)
        same = "같음" if s["quote_asset_id"] == account["deposit_asset_id"] else "다름 → 주문하지 않음"
        print(f"{name:16s} id {s['symbol_id']:<8d} 가격 통화 asset {s['quote_asset_id']:<6d} {same}")


if __name__ == "__main__":
    main()
