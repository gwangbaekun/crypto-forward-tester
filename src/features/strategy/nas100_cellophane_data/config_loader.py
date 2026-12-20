from __future__ import annotations

import numpy as np
import yaml

FFD_THRESHOLD = 1e-4


def load_config(path):
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    return cfg


def sheets_of(cfg, side):
    sheets = [{"id": s["id"], "term": int(s["term"]), "d": float(s["d"]), "c_in": float(s["c_in"]),
               "c_out": float(s["c_out"])} for s in cfg[side]["sheets"]]
    return sheets


def needed(term):
    out = 2 * term
    return out


def ffd_weights(d):
    w = [1.0]
    k = 1
    while True:
        nxt = -w[-1] * (d - k + 1) / k
        if abs(nxt) < FFD_THRESHOLD:
            break
        w.append(nxt)
        k += 1
    out = np.array(w)
    return out


def rows_needed(sheet):
    out = needed(sheet["term"]) + len(ffd_weights(sheet["d"])) - 1
    return out
