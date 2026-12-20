from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

SESSION_TZ = ZoneInfo("America/New_York")
SESSION_END_HOUR = 17
SIDES = ("long", "short")
OPPOSITE = {"long": "short", "short": "long"}
BEYOND = {"high": lambda z, c: z >= c, "low": lambda z, c: z <= c}
INSIDE = {"high": lambda z, c: z < c, "low": lambda z, c: z > c}


def sides_of(cfg):
    sides = [side for side in SIDES if side in cfg]
    if not sides:
        raise ValueError("config 에 long 도 short 도 없다")
    return sides


def exit_of(cfg, side):
    ex = cfg[side]["exit"]
    if ex["mode"] == "decay":
        out = {"mode": "decay", "sl_pct": float(ex["sl_pct"])}
    elif ex["mode"] == "atr":
        out = {"mode": "atr", "rr_ratio": float(ex["rr_ratio"]), "sl_atr_mult": float(ex["sl_atr_mult"])}
    elif ex["mode"] == "fixed":
        out = {"mode": "fixed", "sl_pct": float(ex["sl_pct"]), "rr_ratio": float(ex["rr_ratio"])}
    else:
        raise ValueError(f"{side}: exit mode {ex['mode']} 는 없다. decay · atr · fixed 만 있다")
    return out


def sheets_of(cfg, side, mode):
    sheets = []
    for s in cfg[side]["sheets"]:
        sheet = {"id": s["id"], "term": int(s["term"]), "d": float(s["d"]), "tail": s["tail"], "c_in": float(s["c_in"])}
        if mode == "decay":
            sheet["c_out"] = float(s["c_out"])
        if sheet["tail"] not in BEYOND:
            raise ValueError(f"{sheet['id']}: tail {sheet['tail']} 는 high · low 가 아니다")
        sheets.append(sheet)
    return sheets


def is_on(zs, sheets):
    out = all(z is not None and BEYOND[s["tail"]](z, s["c_in"]) for z, s in zip(zs, sheets))
    return out


def is_decay(zs, sheets):
    out = any(z is not None and INSIDE[s["tail"]](z, s["c_out"]) for z, s in zip(zs, sheets))
    return out


def decide(pairs, sheets):
    fired = []
    for side in sheets:
        prev = is_on([p[0] for p in pairs[side]], sheets[side])
        now = is_on([p[1] for p in pairs[side]], sheets[side])
        if now and not prev:
            fired.append(side)
    if len(fired) == 2:
        raise ValueError("long 과 short 가 같은 5분봉에 켜졌다. 정한 규칙이 없다")
    signal = fired[0] if fired else None
    return signal


def compute_signal(buf, sheets, exits, prev_s, now_s):
    pairs = {side: [buf.z(s, prev_s, now_s) for s in sheets[side]] for side in sheets}
    z_now = {side: {s["id"]: p[1] for s, p in zip(sheets[side], pairs[side])} for side in sheets}
    decay = {side: is_decay([p[1] for p in pairs[side]], sheets[side]) for side in sheets if exits[side]["mode"] == "decay"}
    cuts = {side: {s["id"]: {"tail": s["tail"], "c_in": s["c_in"]} for s in sheets[side]} for side in sheets}
    out = {"signal": decide(pairs, sheets), "decay": decay, "z": z_now, "cuts": cuts}
    return out


def session_end_s(start_s):
    wall = dt.datetime.fromtimestamp(start_s, SESSION_TZ)
    day = (wall + dt.timedelta(hours=24 - SESSION_END_HOUR)).date()
    out = int(dt.datetime.combine(day, dt.time(SESSION_END_HOUR), tzinfo=SESSION_TZ).timestamp())
    return out


def session_days(bars, end_s):
    days = {}
    for bar in bars:
        start, high, low, close = bar[0], bar[2], bar[3], bar[4]
        key = session_end_s(start)
        if key > end_s:
            continue
        if key not in days:
            days[key] = [key, high, low, close]
            continue
        day = days[key]
        day[1], day[2], day[3] = max(day[1], high), min(day[2], low), close
    out = [tuple(days[k]) for k in sorted(days)]
    return out


def atr_of(days, atr_days):
    if len(days) != atr_days + 1:
        raise ValueError(f"일봉이 {len(days)}개다. {atr_days + 1}개가 필요하다")
    ranges = []
    for (_, _, _, prev_close), (_, high, low, _) in zip(days, days[1:]):
        ranges.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    out = sum(ranges) / len(ranges)
    return out


def stops(ex, side, price, atr):
    sign = 1.0 if side == "long" else -1.0
    if ex["mode"] == "atr":
        dist = atr * ex["sl_atr_mult"]
        tp = price + sign * dist * ex["rr_ratio"]
    elif ex["mode"] == "fixed":
        dist = price * ex["sl_pct"] / 100.0
        tp = price + sign * dist * ex["rr_ratio"]
    else:
        dist = price * ex["sl_pct"] / 100.0
        tp = None
    sl = price - sign * dist
    return sl, tp
