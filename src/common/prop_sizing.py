import math

VOLUME_PER_UNIT = 100


def size_of(limits: dict, backtest_mdd: float, backtest_worst_day: float) -> float:
    if backtest_mdd <= 0 or backtest_worst_day >= 0:
        raise ValueError(f"backtest_mdd={backtest_mdd} 는 0 보다 크고 backtest_worst_day={backtest_worst_day} 는 0 보다 작아야 한다")
    max_mdd, max_day = limits["max_mdd_pct"], limits["max_day_loss_pct"]
    if max_mdd <= 0 or max_day <= 0:
        raise ValueError(f"max_mdd_pct={max_mdd}, max_day_loss_pct={max_day} 가 0 이하")
    size = min(max_mdd / backtest_mdd, max_day / -backtest_worst_day)
    return size


def target_notional_usd(balance: float, limits: dict, backtest_mdd: float, backtest_worst_day: float) -> float:
    if balance <= 0:
        raise ValueError(f"balance={balance} 가 0 이하")
    notional = balance * size_of(limits, backtest_mdd, backtest_worst_day)
    return notional


def order_plan(balance: float, limits: dict, backtest_mdd: float, backtest_worst_day: float, price: float, fx_rate: float,
               lot_size: int, step_volume: int, min_volume: int, max_volume: int) -> dict:
    if price <= 0 or fx_rate <= 0:
        raise ValueError(f"price={price}, fx_rate={fx_rate} 가 0 이하")
    if lot_size <= 0 or step_volume <= 0:
        raise ValueError(f"lot_size={lot_size}, step_volume={step_volume} 가 0 이하")
    notional = target_notional_usd(balance, limits, backtest_mdd, backtest_worst_day)
    unit_value = price * fx_rate
    wanted = notional / unit_value * VOLUME_PER_UNIT
    if wanted < min_volume:
        raise ValueError(f"원하는 수량 {wanted:.2f} 가 minVolume={min_volume} 보다 작다. 이 계좌에서 이 크기를 만들 수 없다")
    volume = math.ceil(round(wanted / step_volume, 9)) * step_volume
    if volume > max_volume:
        raise ValueError(f"volume={volume} 가 maxVolume={max_volume} 초과")
    units = volume / VOLUME_PER_UNIT
    out = {"notional_usd": notional, "volume": volume, "units": units, "lots": volume / lot_size,
           "order_usd": units * unit_value}
    return out
