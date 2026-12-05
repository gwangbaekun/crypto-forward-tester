from unittest import mock

import pytest

from common import ctrader_sizing as S

CFG = {"ctrader_account_id": 49831646, "ctrader_env": "live", "ctrader_symbol": "US100.cash", "ctrader_target_mdd": 7,
       "ctrader_backtest_mdd": 12.2}
SPEC = {"symbolId": "275", "lotSize": "100", "stepVolume": "1", "minVolume": "1", "maxVolume": "100000"}
USD, EUR = 15, 14


def quote(quote_asset, deposit_asset):
    with mock.patch.object(S.ctrader_feed, "spec", return_value=SPEC), \
            mock.patch.object(S.ctrader_feed, "symbol", return_value={"symbol_id": 275, "quote_asset_id": quote_asset}), \
            mock.patch.object(S.ctrader_feed, "account", return_value={"balance": 100000.0, "deposit_asset_id": deposit_asset}):
        out = S.quote(CFG, 26900.0)
    return out


def test_quote_uses_live_balance_and_spec():
    q = quote(USD, USD)
    assert (q["volume"], q["balance"], q["symbol_id"], q["lot_size"]) == (214, 100000.0, 275, 100)


def test_price_in_another_currency_is_an_error():
    with pytest.raises(ValueError, match="통화"):
        quote(EUR, USD)
