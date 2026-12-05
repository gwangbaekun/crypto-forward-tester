from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from features.strategy.nas100_cellophane_data import ctrader_feed as F


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctid", type=int, required=True)
    ap.add_argument("--is-live", choices=["true", "false"], required=True)
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--timeout", type=float, required=True)
    a = ap.parse_args()
    spec = F.spec(a.ctid, a.is_live == "true", a.symbol, a.timeout)
    print(json.dumps(spec, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
