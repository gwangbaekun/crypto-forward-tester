from __future__ import annotations

import bisect
import datetime as dt

import numpy as np

from ..btc_cellophane_data import cme_feed
from ..btc_cellophane_data.buffer import CME_START_HOUR_UTC, NotReady, robust_z
from . import finra_feed, fred_feed
from .config_loader import ffd_weights, rows_needed

DAY = 86400
TOLERANCE = {"finra": 7 * DAY, "fred": 21 * DAY, "cme": 7 * DAY}
FRED = {"DGS10", "T10Y2Y", "VIXCLS", "RRPONTSYD", "SOFR"}
FINRA_COLUMNS = {"short_volume", "short_exempt_volume", "total_volume"}
CME_FIELDS = {"open_interest", "mtd_adv", "globex_volume", "otc_volume", "volume"}
CME_SPARE_FILES = 4
FINRA_DUE_HOUR_UTC = 20
BACKFILL_DAYS = 3


def source_of(sheet_id):
    parts = sheet_id.split(".")
    if parts[0] == "finra" and len(parts) == 3 and parts[2] in FINRA_COLUMNS:
        return "finra"
    if parts[0] == "macro" and len(parts) == 3 and parts[1] in FRED and parts[2] == "value":
        return "fred"
    if parts[0] == "cme" and len(parts) == 5 and parts[4] in CME_FIELDS:
        return "cme"
    raise ValueError(f"모르는 장 {sheet_id}")


def cme_key(sheet_id):
    _, symbol, fo, product, field = sheet_id.split(".")
    out = ((symbol, fo, product), field)
    return out


def dedupe(rows):
    ordered = sorted(rows, key=lambda r: (r[0], r[1]))
    last = {r[0]: r for r in ordered}
    out = [last[k] for k in sorted(last)]
    return out


class Buffer:
    def __init__(self, sheets):
        self.sheets = {s["id"]: s for s in sorted(sheets, key=lambda s: s["term"])}
        self.rows = {s["id"]: [] for s in sheets}
        self.checked = {s["id"]: dt.date.min for s in sheets}
        self.cme_files = {}
        cme = [s for s in sheets if source_of(s["id"]) == "cme"]
        self.cme_wanted = {}
        for s in cme:
            key, field = cme_key(s["id"])
            self.cme_wanted.setdefault(key, []).append(field)
        self.cme_count = max(rows_needed(s) for s in cme) + 2 + CME_SPARE_FILES if cme else 0

    def backfill_start(self, sheet, today):
        out = today - dt.timedelta(days=int(rows_needed(sheet) * 7 / 5) + 14 * BACKFILL_DAYS)
        return out

    def finra(self, sheet, now):
        _, symbol, column = sheet["id"].split(".")
        sid = sheet["id"]
        have = self.rows[sid]
        today = now.date()
        start = max(have[-1][1], self.checked[sid]) + dt.timedelta(days=1) if have else self.backfill_start(sheet, today)
        end = today if now.hour >= FINRA_DUE_HOUR_UTC else today - dt.timedelta(days=1)
        if start > end:
            return have
        fresh = finra_feed.rows(symbol, column, start, end)
        self.checked[sid] = end if fresh and fresh[-1][1] == end or end < today else end - dt.timedelta(days=1)
        out = have + fresh
        return out

    def fred(self, sheet, now):
        series = sheet["id"].split(".")[1]
        have = self.rows[sheet["id"]]
        today = now.date()
        start = have[-1][1] + dt.timedelta(days=1) if have else self.backfill_start(sheet, today)
        fresh = fred_feed.rows(series, start)
        out = have + fresh
        return out

    def cme_due(self, now):
        if not self.cme_files:
            return True
        if now.weekday() >= 5 or now.hour < CME_START_HOUR_UTC:
            return False
        newest = max(r["available_at"] for r in self.cme_files.values())
        out = dt.datetime.fromtimestamp(newest, dt.timezone.utc).date() < now.date()
        return out

    def cme(self, sheet, now):
        if self.cme_due(now):
            files = cme_feed.latest_values(self.cme_count, self.cme_files, self.cme_wanted)
            self.cme_files = {r["name"]: r for r in files}
        key, field = cme_key(sheet["id"])
        files = sorted(self.cme_files.values(), key=lambda r: r["available_at"])
        out = [(r["available_at"], dt.date.fromisoformat(r["trade_date"]), r["values"][key][field]) for r in files
               if key in r["values"]]
        return out

    def refresh(self, end_s):
        now = dt.datetime.fromtimestamp(end_s, dt.timezone.utc)
        fetch = {"finra": self.finra, "fred": self.fred, "cme": self.cme}
        for sid, sheet in self.sheets.items():
            got = fetch[source_of(sid)](sheet, now)
            kept = dedupe([r for r in got if r[0] <= end_s])
            if len(kept) < rows_needed(sheet):
                raise NotReady(f"{sid}: 값이 {len(kept)}개다. {rows_needed(sheet)}개가 필요하다")
            self.rows[sid] = kept[-rows_needed(sheet) - 2:]

    def native(self, sheet):
        rows = self.rows[sheet["id"]]
        weights = ffd_weights(sheet["d"])
        if len(weights) > len(rows):
            raise ValueError(f"{sheet['id']}: 분수 차분 가중치 {len(weights)}개가 값 {len(rows)}개보다 많다")
        values = np.convolve(np.array([v for _, _, v in rows], dtype="float64"), weights, mode="valid")
        z = robust_z(values, sheet["term"])
        out = [(r[0], float(x)) for r, x in zip(rows[len(weights) - 1:], z)]
        return out

    def z_at(self, sheet, ts):
        native = self.native(sheet)
        stamps = [t for t, _ in native]
        i = bisect.bisect_right(stamps, ts) - 1
        if i < 0 or ts - stamps[i] > TOLERANCE[source_of(sheet["id"])]:
            return None
        value = native[i][1]
        out = None if np.isnan(value) else value
        return out

    def z(self, sheet, prev_s, now_s):
        out = (self.z_at(sheet, prev_s), self.z_at(sheet, now_s))
        return out
