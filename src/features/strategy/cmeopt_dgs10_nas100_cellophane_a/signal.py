from __future__ import annotations

from pathlib import Path

from features.strategy.nas100_cellophane_data import config_loader as C
from features.strategy.nas100_cellophane_data.buffer import source_of

HERE = Path(__file__).resolve().parent
CFG = C.load_config(HERE / "config.yaml")
KEY = CFG["strategy_id"]
SIDES = ("long", "short")
OPPOSITE = {"long": "short", "short": "long"}
BEYOND = {"high": lambda z, c: z >= c, "low": lambda z, c: z <= c}
INSIDE = {"high": lambda z, c: z < c, "low": lambda z, c: z > c}


def exit_of(side):
    ex = CFG[side]["exit"]
    if ex["mode"] == "fixed":
        out = {"mode": "fixed", "sl_pct": float(ex["sl_pct"]), "rr_ratio": float(ex["rr_ratio"])}
    elif ex["mode"] == "decay":
        out = {"mode": "decay", "sl_pct": float(ex["sl_pct"])}
    else:
        raise ValueError(f"{side}: exit mode {ex['mode']} 는 아직 없다. fixed · decay 만 있다")
    return out


EXITS = {side: exit_of(side) for side in SIDES}


def sheets_of(side):
    sheets = []
    for s in CFG[side]["sheets"]:
        sheet = {"id": s["id"], "term": int(s["term"]), "d": float(s["d"]), "tail": s["tail"], "c_in": float(s["c_in"])}
        if EXITS[side]["mode"] == "decay":
            sheet["c_out"] = float(s["c_out"])
        source_of(sheet["id"])
        if sheet["tail"] not in BEYOND:
            raise ValueError(f"{sheet['id']}: tail {sheet['tail']} 는 high · low 가 아니다")
        sheets.append(sheet)
    return sheets


SHEETS = {side: sheets_of(side) for side in SIDES}


def is_on(zs, sheets):
    out = all(z is not None and BEYOND[s["tail"]](z, s["c_in"]) for z, s in zip(zs, sheets))
    return out


def is_decay(zs, sheets):
    out = any(z is not None and INSIDE[s["tail"]](z, s["c_out"]) for z, s in zip(zs, sheets))
    return out


def decide(pairs):
    fired = []
    for side in SIDES:
        prev = is_on([p[0] for p in pairs[side]], SHEETS[side])
        now = is_on([p[1] for p in pairs[side]], SHEETS[side])
        if now and not prev:
            fired.append(side)
    if len(fired) == 2:
        raise ValueError("long 과 short 가 같은 5분봉에 켜졌다. 정한 규칙이 없다")
    signal = fired[0] if fired else None
    return signal


def compute_signal(buf, prev_s, now_s):
    pairs = {side: [buf.z(s, prev_s, now_s) for s in SHEETS[side]] for side in SIDES}
    z_now = {side: {s["id"]: p[1] for s, p in zip(SHEETS[side], pairs[side])} for side in SIDES}
    decay = {side: is_decay([p[1] for p in pairs[side]], SHEETS[side]) for side in SIDES if EXITS[side]["mode"] == "decay"}
    out = {"signal": decide(pairs), "decay": decay, "z": z_now}
    return out


def stops(side, price):
    ex = EXITS[side]
    sign = 1.0 if side == "long" else -1.0
    dist = price * ex["sl_pct"] / 100.0
    sl = price - sign * dist
    tp = price + sign * dist * ex["rr_ratio"] if ex["mode"] == "fixed" else None
    return sl, tp
