from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from features.strategy.common import price_buffer as P

POLL_SECONDS = 5.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--minutes", type=float, required=True)
    a = ap.parse_args()
    stop = time.time() + a.minutes * 60
    seen = set()
    print(f"{'5분봉 끝 (UTC)':16s} {'끝난 뒤 보인 초':>14s}")
    while time.time() < stop:
        now = time.time()
        end_s = int(now // P.BAR) * P.BAR
        if end_s not in seen and P.complete(P.yfinance_bars(a.symbol, end_s), end_s):
            seen.add(end_s)
            stamp = dt.datetime.fromtimestamp(end_s, dt.timezone.utc).strftime("%m-%d %H:%M")
            print(f"{stamp:16s} {time.time() - end_s:14.1f}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
