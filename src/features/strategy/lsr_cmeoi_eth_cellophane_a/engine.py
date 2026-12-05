from __future__ import annotations

from features.strategy.common.base_forward_test import BaseForwardTest, get_engine_for as _make_engine

from .signal import CFG, EXITS, KEY, OPPOSITE, stops


class LsrCmeoiEthCellophaneAForwardTest(BaseForwardTest):
    STRATEGY_TAG = KEY

    def _extra_db_fields(self, row):
        return {}

    def _check_exit_signal(self, position, current_price, sig, bar_high=None, bar_low=None, m1_highs=None,
                           m1_lows=None, m1_closes=None):
        raise RuntimeError(f"{KEY}: 청산은 tick 의 5분 봉으로만 판단한다")

    def bar_exit(self, bars):
        p = self._position
        for start, _, high, low, _ in bars:
            if start < p["entry_time"]:
                continue
            if p["side"] == "long":
                if low <= p["sl"]:
                    return p["sl"], "closed_sl_loss", start
                if p["tp"] is not None and high >= p["tp"]:
                    return p["tp"], "closed_tp1", start
            else:
                if high >= p["sl"]:
                    return p["sl"], "closed_sl_loss", start
                if p["tp"] is not None and low <= p["tp"]:
                    return p["tp"], "closed_tp1", start
        return None

    def decayed(self, sig, decision_s):
        side = self._position["side"]
        out = EXITS[side]["mode"] == "decay" and decision_s > self._position["entry_time"] and sig["decay"][side]
        return out

    def close_with(self, result):
        exit_price, reason, at = result
        trade = self._close(exit_price, reason, self._position, f"bar {at}")
        self._position = None
        out = {"event": "close", "trade": trade}
        return out

    def exit_on_bars(self, bars):
        result = self.bar_exit(bars) if self._position is not None else None
        out = {"events": [self.close_with(result)]} if result is not None else None
        return out

    def tick(self, symbol, state, report_text=None):
        if state.get("intrabar"):
            raise RuntimeError(f"{KEY}: intrabar tick 을 받았다. strategies_master.yaml 의 intrabar_exit 를 확인한다")
        price = float(state["current_price"])
        sig = state["signal"]
        direction = sig["signal"]
        decision_s = float(state["decision_s"])
        events = []
        blocked = False
        if self._position is not None:
            result = self.bar_exit(state["bars"])
            if result is None and direction == OPPOSITE[self._position["side"]]:
                result = (price, "closed_flip", state["decision_s"])
            if result is None and self.decayed(sig, decision_s):
                result = (price, "closed_decay", state["decision_s"])
                blocked = True
            if result is not None:
                events.append(self.close_with(result))
        if self._position is None and not blocked and direction in OPPOSITE:
            sl, tp = stops(direction, price)
            pos = {"side": direction, "entry_price": price, "entry_time": decision_s, "entry_tf": CFG["entry_tf"],
                   "confidence": 1, "tp": tp, "sl": sl, "tp_levels": [tp] if tp is not None else [],
                   "sl_levels": [sl], "entry_state": str(sig["z"]), "reasons": [str(sig["z"])]}
            pos["trade_id"] = self._persist_open(symbol, pos, report_text or "")
            self._position = pos
            events.append({"event": "entry", "position": pos})
        out = {"events": events} if events else None
        return out


get_engine = _make_engine(LsrCmeoiEthCellophaneAForwardTest)
