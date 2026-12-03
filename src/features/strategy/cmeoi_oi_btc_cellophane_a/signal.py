from __future__ import annotations

from pathlib import Path

from features.strategy.btc_cellophane_data import config_loader as C

HERE = Path(__file__).resolve().parent
CFG = C.load_config(HERE / "config.yaml")
KEY = CFG["strategy_id"]
ATR_DAYS = int(CFG["atr_days"])
OPPOSITE = {"long": "short", "short": "long"}
BEYOND = {"high": lambda z, c: z >= c, "low": lambda z, c: z <= c}


def sheets_of(side):
    sheets = [{"id": s["id"], "term": int(s["term"]), "tail": s["tail"], "c_in": float(s["c_in"])}
              for s in CFG[side]["sheets"]]
    for s in sheets:
        if s["id"] not in C.BASE:
            raise ValueError(f"모르는 장 {s['id']}")
        if s["tail"] not in BEYOND:
            raise ValueError(f"{s['id']}: tail {s['tail']} 는 high · low 가 아니다")
    return sheets


def exit_of(side):
    ex = CFG[side]["exit"]
    if ex["mode"] != "atr":
        raise ValueError(f"{side}: exit mode {ex['mode']} 는 아직 없다. atr 만 있다")
    out = {"rr_ratio": float(ex["rr_ratio"]), "sl_atr_mult": float(ex["sl_atr_mult"])}
    return out


SHEETS = {side: sheets_of(side) for side in C.SIDES}
EXITS = {side: exit_of(side) for side in C.SIDES}


def is_on(zs, sheets):
    out = all(z is not None and BEYOND[s["tail"]](z, s["c_in"]) for z, s in zip(zs, sheets))
    return out


def decide(pairs):
    fired = []
    for side in C.SIDES:
        prev = is_on([p[0] for p in pairs[side]], SHEETS[side])
        now = is_on([p[1] for p in pairs[side]], SHEETS[side])
        if now and not prev:
            fired.append(side)
    if len(fired) == 2:
        raise ValueError("long 과 short 가 같은 5분봉에 켜졌다. 정한 규칙이 없다")
    signal = fired[0] if fired else None
    return signal


def compute_signal(buf):
    pairs = {side: [buf.z(s) for s in SHEETS[side]] for side in C.SIDES}
    z_now = {side: {s["id"]: p[1] for s, p in zip(SHEETS[side], pairs[side])} for side in C.SIDES}
    out = {"signal": decide(pairs), "z": z_now}
    return out


def atr_of(days):
    if len(days) != ATR_DAYS + 1:
        raise ValueError(f"일봉이 {len(days)}개다. {ATR_DAYS + 1}개가 필요하다")
    ranges = []
    for (_, _, _, prev_close), (_, high, low, _) in zip(days, days[1:]):
        ranges.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    out = sum(ranges) / len(ranges)
    return out


def stops(side, price, atr):
    ex = EXITS[side]
    sign = 1.0 if side == "long" else -1.0
    dist = atr * ex["sl_atr_mult"]
    sl = price - sign * dist
    tp = price + sign * dist * ex["rr_ratio"]
    return sl, tp
