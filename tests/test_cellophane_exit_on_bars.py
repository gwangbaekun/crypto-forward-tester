import pytest

from features.strategy.cmeoi_oi_btc_cellophane_a.engine import CmeoiOiBtcCellophaneAForwardTest
from features.strategy.lsr_cmeoi_eth_cellophane_a.engine import LsrCmeoiEthCellophaneAForwardTest

LONG = {"side": "long", "entry_price": 100.0, "entry_time": 600.0, "sl": 97.0, "tp": 104.5}
BEFORE = (300, 100.0, 100.0, 90.0, 100.0)
QUIET = (600, 100.0, 101.0, 99.0, 100.5)
STOP = (900, 100.0, 100.5, 96.0, 97.5)
TARGET = (900, 100.0, 105.0, 99.5, 104.0)


def engine(cls, position):
    e = cls.__new__(cls)
    e._position = dict(position) if position else None
    e.closed = []
    e._close = lambda price, reason, pos, note: e.closed.append((price, reason, note)) or {"price": price, "reason": reason}
    return e


@pytest.mark.parametrize("cls", [CmeoiOiBtcCellophaneAForwardTest, LsrCmeoiEthCellophaneAForwardTest])
class TestExitOnBars:
    def test_stop_closes_the_position_without_a_signal(self, cls):
        e = engine(cls, LONG)
        out = e.exit_on_bars([BEFORE, QUIET, STOP])
        assert out == {"events": [{"event": "close", "trade": {"price": 97.0, "reason": "closed_sl_loss"}}]}
        assert e._position is None
        assert e.closed == [(97.0, "closed_sl_loss", "bar 900")]

    def test_target_closes_the_position(self, cls):
        e = engine(cls, LONG)
        out = e.exit_on_bars([BEFORE, QUIET, TARGET])
        assert out["events"][0]["trade"] == {"price": 104.5, "reason": "closed_tp1"}

    def test_bars_before_entry_and_quiet_bars_keep_the_position(self, cls):
        e = engine(cls, LONG)
        assert e.exit_on_bars([BEFORE, QUIET]) is None
        assert e._position is not None

    def test_no_position_does_nothing(self, cls):
        e = engine(cls, None)
        assert e.exit_on_bars([STOP]) is None
