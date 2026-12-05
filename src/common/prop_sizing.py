import math


def target_notional_usd(balance: float, target_mdd: float, backtest_mdd: float) -> float:
    if balance <= 0:
        raise ValueError(f"balance={balance} 가 0 이하")
    if target_mdd <= 0 or backtest_mdd <= 0:
        raise ValueError(f"target_mdd={target_mdd}, backtest_mdd={backtest_mdd} 가 0 이하")
    notional = balance * target_mdd / backtest_mdd
    return notional


def order_plan(balance: float, target_mdd: float, backtest_mdd: float, price: float, fx_rate: float, lot_size: int,
               step_volume: int, min_volume: int, max_volume: int) -> dict:
    if price <= 0 or fx_rate <= 0:
        raise ValueError(f"price={price}, fx_rate={fx_rate} 가 0 이하")
    if lot_size <= 0 or step_volume <= 0:
        raise ValueError(f"lot_size={lot_size}, step_volume={step_volume} 가 0 이하")
    notional = target_notional_usd(balance, target_mdd, backtest_mdd)
    unit_value = price * fx_rate
    wanted = notional / unit_value * lot_size
    if wanted < min_volume:
        raise ValueError(f"원하는 수량 {wanted:.2f} 가 minVolume={min_volume} 보다 작다. 이 계좌에서 이 크기를 만들 수 없다")
    volume = math.ceil(round(wanted / step_volume, 9)) * step_volume
    if volume > max_volume:
        raise ValueError(f"volume={volume} 가 maxVolume={max_volume} 초과")
    out = {"notional_usd": notional, "volume": volume, "units": volume / lot_size, "order_usd": volume / lot_size * unit_value}
    return out
