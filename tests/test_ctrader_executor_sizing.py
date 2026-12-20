import asyncio
import os
import unittest
from unittest import mock

from ctrader_open_api.messages.OpenApiModelMessages_pb2 import ProtoOAOrderType, ProtoOATradeSide

from common import ctrader_executor

ENV = {"CTRADER_CLIENT_ID": "cid", "CTRADER_CLIENT_SECRET": "secret"}

SIZING = {"ctrader_account_id": 49831646, "ctrader_env": "live", "ctrader_symbol": "US100.cash",
          "ctrader_limits": {"max_mdd_pct": 6, "max_day_loss_pct": 3}, "ctrader_backtest_mdd": 12.2,
          "ctrader_backtest_worst_day": -3.2}

QUOTE = {"balance": 100000.0, "size": 0.4918, "backtest_mdd": 12.2, "backtest_worst_day": -3.2, "notional_usd": 57377.05, "volume": 214,
         "order_usd": 57566.0}

FILL = {"avgPrice": 26900.0, "positionId": 1}


def _executor(sizing, responses, env=ENV):
    with mock.patch.dict(os.environ, env), \
            mock.patch.object(ctrader_executor, "get_tokens", return_value=("access", "refresh")), \
            mock.patch.object(ctrader_executor, "_ensure_reactor", return_value=mock.Mock()):
        ex = ctrader_executor.CTraderExecutor(account_id=49831646, env="live", symbol_id=275, sizing=sizing)
    ex._send_and_wait = mock.Mock(side_effect=responses)
    return ex


def _open(ex, quote, side="long", volume=None):
    with mock.patch("common.ctrader_sizing.quote", quote):
        out = asyncio.run(ex.open_position("US100.cash", side, 26900.0, volume=volume))
    return out


class OpenPositionSizingTests(unittest.TestCase):
    def test_volume_comes_from_the_live_quote(self):
        ex = _executor(SIZING, [FILL])
        quote = mock.Mock(return_value=QUOTE)
        _open(ex, quote)
        quote.assert_called_once_with(SIZING, 26900.0)
        self.assertEqual(ex._send_and_wait.call_args.args[0].volume, 214)

    def test_quote_error_raises_before_order(self):
        ex = _executor(SIZING, [FILL])
        with self.assertRaisesRegex(ValueError, "minVolume"):
            _open(ex, mock.Mock(side_effect=ValueError("원하는 수량 21.33 가 minVolume=100 보다 작다")))
        ex._send_and_wait.assert_not_called()

    def test_explicit_volume_is_sent_as_is(self):
        ex = _executor(SIZING, [FILL])
        quote = mock.Mock(return_value=QUOTE)
        _open(ex, quote, volume=10)
        quote.assert_not_called()
        self.assertEqual(ex._send_and_wait.call_args.args[0].volume, 10)

    def test_without_sizing_and_volume_is_an_error(self):
        ex = _executor(None, [FILL])
        with self.assertRaisesRegex(RuntimeError, "사이징 설정도 없다"):
            _open(ex, mock.Mock(return_value=QUOTE))
        ex._send_and_wait.assert_not_called()

    def test_order_fields(self):
        ex = _executor(SIZING, [FILL])
        _open(ex, mock.Mock(return_value=QUOTE), side="short")
        req = ex._send_and_wait.call_args.args[0]
        self.assertEqual(req.ctidTraderAccountId, 49831646)
        self.assertEqual(req.symbolId, 275)
        self.assertEqual(req.orderType, ProtoOAOrderType.MARKET)
        self.assertEqual(req.tradeSide, ProtoOATradeSide.SELL)

    def test_not_ready_sends_nothing(self):
        ex = _executor(SIZING, [FILL], env={"CTRADER_CLIENT_ID": "", "CTRADER_CLIENT_SECRET": ""})
        result = _open(ex, mock.Mock(return_value=QUOTE))
        self.assertIsNone(result)
        ex._send_and_wait.assert_not_called()


if __name__ == "__main__":
    unittest.main()
