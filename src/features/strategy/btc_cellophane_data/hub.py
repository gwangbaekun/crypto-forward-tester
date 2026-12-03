from __future__ import annotations

import asyncio

from .buffer import Buffer
from .config_loader import sizes

STATE = {}


def register(symbol, sheets):
    state = STATE.setdefault(symbol, {"sheets": [], "buffer": None, "end_s": None, "lock": asyncio.Lock()})
    if state["buffer"] is not None:
        raise RuntimeError(f"{symbol}: 버퍼를 만든 뒤에는 장을 등록할 수 없다")
    state["sheets"] += sheets


async def refresh(symbol, end_s):
    state = STATE[symbol]
    async with state["lock"]:
        if state["buffer"] is None:
            state["buffer"] = Buffer(symbol, sizes(state["sheets"]))
        if state["end_s"] != end_s:
            await asyncio.to_thread(state["buffer"].refresh, end_s)
            state["end_s"] = end_s
    out = state["buffer"]
    return out
