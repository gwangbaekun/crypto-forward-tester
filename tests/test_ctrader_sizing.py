from unittest import mock

import pytest

from common import ctrader_sizing as S

CFG = {"ctrader_account_id": 49831646, "ctrader_env": "live", "ctrader_symbol": "DAX", "ctrader_names": ("GERMANY 40", "GER40.cash"),
       "ctrader_limits": {"max_mdd_pct": 6, "max_day_loss_pct": 3}, "ctrader_backtest_mdd": 12.0, "ctrader_backtest_worst_day": -3.0}
SPEC = {"symbolId": "279", "lotSize": "100", "stepVolume": "1", "minVolume": "1", "maxVolume": "100000"}
USD, EUR, JPY = 15, 5, 9
EURUSD = {"symbol_id": 1, "name": "EURUSD", "base": EUR, "quote": USD}
USDJPY = {"symbol_id": 4, "name": "USDJPY", "base": USD, "quote": JPY}
CLOSE = {1: 1.16, 4: 150.0}


def quote(quote_asset, legs, price):
    bars = lambda account_id, live, sid, from_s, to_s, timeout: [(0, 0.0, 0.0, 0.0, CLOSE[sid], 0)]
    with mock.patch.object(S.ctrader_feed, "symbol_names", return_value=frozenset({"GER40.cash", "EURUSD", "USDJPY"})), \
            mock.patch.object(S.ctrader_feed, "spec", return_value=SPEC) as spec, \
            mock.patch.object(S.ctrader_feed, "symbol", return_value={"symbol_id": 279, "quote_asset_id": quote_asset}), \
            mock.patch.object(S.ctrader_feed, "account", return_value={"balance": 100000.0, "deposit_asset_id": USD}), \
            mock.patch.object(S.ctrader_feed, "conversion", return_value=legs) as conversion, \
            mock.patch.object(S.ctrader_feed, "bars_of", bars):
        out = S.quote(CFG, price)
        spec.assert_called_with(49831646, True, "GER40.cash")
    return out, conversion


def test_same_currency_needs_no_conversion():
    q, conversion = quote(USD, [], 26900.0)
    assert (q["volume"], q["fx_rate"], q["balance"]) == (186, 1.0, 100000.0)
    conversion.assert_not_called()


def test_quote_currency_as_base_multiplies():
    q, _ = quote(EUR, [EURUSD], 24000.0)
    assert (q["fx_rate"], q["volume"]) == (1.16, 180)


def test_quote_currency_as_quote_divides():
    q, _ = quote(JPY, [USDJPY], 50000.0)
    assert q["fx_rate"] == pytest.approx(1 / 150.0)
    assert q["volume"] == 15000


def test_broken_chain_is_an_error():
    with pytest.raises(ValueError, match="이어지지 않는다"):
        quote(JPY, [EURUSD], 50000.0)


def test_no_chain_is_an_error():
    with pytest.raises(ValueError, match="환율 종목이 없다"):
        quote(EUR, [], 24000.0)


def test_order_symbol_missing_from_account_is_an_error():
    with mock.patch.object(S.ctrader_feed, "symbol_names", return_value=frozenset({"EURUSD"})):
        with pytest.raises(ValueError, match="0개"):
            S.symbol_name(CFG)
