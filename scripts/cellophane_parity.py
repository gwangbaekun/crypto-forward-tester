from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from features.strategy.btc_cellophane_data import cme_feed, config_loader as C
from features.strategy.btc_cellophane_data.buffer import Buffer
from features.strategy.cellophane.feeds import binance_rows, binance_z
from features.strategy.nas100_cellophane_data.buffer import Buffer as NasBuffer

PAST_CME_FILES = 20


def crypto_z(symbol, sheets, times):
    cme = {r["name"]: r for r in cme_feed.latest(symbol, PAST_CME_FILES, {})}
    for t, end_s in times:
        buf = Buffer(symbol, C.sizes([binance_rows(s) for s in sheets]))
        buf.cme = cme
        buf.refresh(end_s)
        cme = buf.cme
        yield t, [binance_z(buf, s)[1] for s in sheets]


def nas_z(sheets, times):
    files = None
    for t, end_s in times:
        buf = NasBuffer(sheets)
        if files is None:
            files = {r["name"]: r for r in cme_feed.latest_values(buf.cme_count + PAST_CME_FILES, {}, buf.cme_wanted)}
        buf.cme_files = files
        buf.refresh(end_s)
        yield t, [buf.z_at(s, end_s) for s in sheets]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    symbol = ap.parse_args().symbol
    backtest = json.loads(sys.stdin.read())
    crypto = symbol in cme_feed.CONTRACTS
    keys = ("id", "term", "d")
    sheets = [{k: b[k] for k in keys} for b in backtest]
    times = [(t, int(dt.datetime.fromisoformat(t).replace(tzinfo=dt.timezone.utc).timestamp())) for t in backtest[0]["z"]]
    rows = crypto_z(symbol, sheets, times) if crypto else nas_z(sheets, times)
    print(f"{'side':5s} {'sheet':45s} {'term':>4s} {'time (UTC)':16s} {'backtest z':>11s} {'forward z':>11s} {'diff':>9s}")
    for t, forward in rows:
        for b, fz in zip(backtest, forward):
            bz = b["z"][t]
            diff = "" if fz is None or bz is None else f"{fz - bz:+.4f}"
            print(f"{b['side']:5s} {b['id'][-45:]:45s} {b['term']:4d} {t:16s} {str(bz)[:11]:>11s} {str(fz)[:11]:>11s} {diff:>9s}")


if __name__ == "__main__":
    main()
