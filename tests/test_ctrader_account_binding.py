from common.ctrader_account_loader import load_ctrader_accounts
from features.strategy.common.config_loader import get_ctrader_config, get_master_config


def test_every_bound_strategy_is_in_the_strategy_list():
    symbols = load_ctrader_accounts()["symbols"]
    bound = [symbols[s]["strategy"] for s in symbols if "strategy" in symbols[s]]
    missing = [k for k in bound if k not in get_master_config()]
    assert missing == []


def test_every_bound_strategy_has_a_full_order_config():
    symbols = load_ctrader_accounts()["symbols"]
    for symbol in symbols:
        if "strategy" not in symbols[symbol]:
            continue
        cfg = get_ctrader_config(symbols[symbol]["strategy"])
        assert cfg["ctrader_symbol"] == symbol
        assert cfg["ctrader_account_id"] == int(symbols[symbol]["account"])
