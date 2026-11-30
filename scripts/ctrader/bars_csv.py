from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from features.strategy.nas100_cellophane_data import ctrader_feed as F

HEADER = ["open_time_ms", "open", "high", "low", "close", "volume"]


def day_s(text):
    out = int(dt.datetime.combine(dt.date.fromisoformat(text), dt.time(), dt.UTC).timestamp())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctid", type=int, required=True)
    ap.add_argument("--is-live", choices=["true", "false"], required=True)
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--from-day", required=True)
    ap.add_argument("--to-day", required=True)
    ap.add_argument("--timeout", type=float, required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rows = F.bars(a.ctid, a.is_live == "true", a.symbol, day_s(a.from_day), day_s(a.to_day), a.timeout)
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for t, o, h, l, c, v in rows:
            w.writerow([t * 1000, round(o, 5), round(h, 5), round(l, 5), round(c, 5), v])
    print(f"{a.symbol}  {a.from_day} ~ {a.to_day}  봉 {len(rows):,}")


if __name__ == "__main__":
    main()
