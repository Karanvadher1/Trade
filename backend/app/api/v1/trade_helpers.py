from decimal import Decimal

from app.config import get_settings
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import Direction


def breakout_price(setup: TradeSetup) -> float:
    if setup.direction == Direction.CE:
        return float(setup.setup_high)
    return float(setup.setup_low)


def target_points() -> float:
    from app.services.app_settings import get_effective_settings

    value = get_effective_settings().target_points
    if value is not None:
        return float(value)
    return get_settings().default_target_points


def stop_loss_points() -> float:
    from app.services.app_settings import get_effective_settings

    value = get_effective_settings().stop_loss_points
    if value is not None:
        return float(value)
    return get_settings().default_stop_loss_points


def sr_min_setup_sr_gap_points() -> float:
    """Min NIFTY points between setup completion and opposing S/R."""
    from app.services.app_settings import get_effective_settings

    value = get_effective_settings().sr_min_setup_sr_gap_points
    if value is not None:
        return float(value)
    return get_settings().sr_min_setup_sr_gap_points


def sr_max_favorable_sr_gap_points() -> float:
    """Max NIFTY points for CE-near-support / PE-near-resistance."""
    from app.services.app_settings import get_effective_settings

    value = get_effective_settings().sr_max_favorable_sr_gap_points
    if value is not None:
        return float(value)
    return get_settings().sr_max_favorable_sr_gap_points


def target_price_for_entry(entry: Decimal | float) -> float:
    return float(entry) + target_points()


def stop_loss_price_for_entry(entry: Decimal | float) -> float:
    return max(0.05, float(entry) - stop_loss_points())


def setup_to_dict(
    setup: TradeSetup,
    setup_event: str | None = None,
    *,
    setup_start_time: int | None = None,
    setup_end_time: int | None = None,
) -> dict:
    return {
        "setup_event": setup_event,
        "id": setup.id,
        "direction": setup.direction.value,
        "asset_type": setup.asset_type.value,
        "symbol": setup.symbol,
        "timeframe": setup.timeframe,
        "setup_high": float(setup.setup_high),
        "setup_low": float(setup.setup_low),
        "breakout_price": breakout_price(setup),
        "setup_start_time": setup_start_time,
        "setup_end_time": setup_end_time,
        "status": setup.status.value,
        "detected_at": setup.detected_at.isoformat(),
        "confirmed_at": setup.confirmed_at.isoformat() if setup.confirmed_at else None,
    }


def signal_to_dict(signal: TradeSignal, nifty_setup: TradeSetup | None = None) -> dict:
    breakout = breakout_price(nifty_setup) if nifty_setup else None
    return {
        "id": signal.id,
        "direction": signal.direction.value,
        "timeframe": signal.timeframe,
        "nifty_value": float(signal.nifty_value),
        "option_symbol": signal.option_symbol,
        "instrument_key": signal.instrument_key,
        "option_premium": float(signal.option_premium),
        "entry_price": float(signal.entry_price),
        "target_price": target_price_for_entry(signal.entry_price),
        "target_points": target_points(),
        "breakout_price": breakout,
        "nearest_support": float(signal.nearest_support),
        "nearest_resistance": float(signal.nearest_resistance),
        "signal_strength": float(signal.signal_strength),
        "status": signal.status.value,
        "triggered_at": signal.triggered_at.isoformat(),
        "user_action": signal.user_action,
    }
