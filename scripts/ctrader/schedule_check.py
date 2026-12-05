from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from features.strategy.common import price_buffer as P
from features.strategy.nas100_cellophane_data import ctrader_feed as F

SHOW = 20


def day_s(text):
    out = int(dt.datetime.combine(dt.date.fromisoformat(text), dt.time(), dt.UTC).timestamp())
    return out


def stamp(ts):
    out = dt.datetime.fromtimestamp(ts, dt.UTC).strftime("%m-%d %H:%M")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctid", type=int, required=True)
    ap.add_argument("--is-live", choices=["true", "false"], required=True)
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--from-day", required=True)
    ap.add_argument("--to-day", required=True)
    a = ap.parse_args()
    live = a.is_live == "true"
    spec = F.spec(a.ctid, live, a.symbol)
    start, end = day_s(a.from_day), day_s(a.to_day)
    bars = {b[0] for b in F.bars(a.ctid, live, a.symbol, start, end, 120.0)}
    slots = range(start, end, F.BAR)
    opened = [t for t in slots if P.in_schedule(spec, t)]
    bar_while_closed = [t for t in slots if t in bars and not P.in_schedule(spec, t)]
    open_without_bar = [t for t in opened if t not in bars]
    print(f"{a.symbol}  {a.from_day} ~ {a.to_day} (UTC)")
    print(f"5분 칸 {len(slots):,}  봉 {len(bars):,}  시간표로 열린 칸 {len(opened):,}")
    print(f"닫힘인데 봉이 있음 {len(bar_while_closed):,}: {[stamp(t) for t in bar_while_closed[:SHOW]]}")
    print(f"열림인데 봉이 없음 {len(open_without_bar):,}: {[stamp(t) for t in open_without_bar[:SHOW]]}")


if __name__ == "__main__":
    main()
