"""Pure builders for trade feature snapshots (no DB / no trade side effects)."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.core.domain.entities.candle import Candle, OptionCandle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.filters.ema_filter import compute_ema
from app.services.option_selector import SelectedOption
from app.services.strategy_timeframe import AFTERNOON_ALGO_TF, MORNING_ALGO_TF, MORNING_END
from app.services.support_resistance import SupportResistanceEngine

LOCAL_SR_LOOKBACK = 50


def _f(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _age_minutes(ts: datetime | None, now: datetime) -> float | None:
    if ts is None:
        return None
    a, b = ts, now
    if a.tzinfo is None and b.tzinfo is not None:
        a = a.replace(tzinfo=b.tzinfo)
    elif a.tzinfo is not None and b.tzinfo is None:
        b = b.replace(tzinfo=a.tzinfo)
    return max(0.0, (b - a).total_seconds() / 60.0)


def _session_bucket(triggered_at: datetime, timeframe: str) -> str:
    settings = get_settings()
    tz = ZoneInfo(settings.timezone)
    local = triggered_at if triggered_at.tzinfo else triggered_at.replace(tzinfo=tz)
    if triggered_at.tzinfo is not None:
        local = triggered_at.astimezone(tz)
    t = local.time()
    open_parts = settings.market_open_time.split(":")
    open_t = datetime.strptime(
        f"{int(open_parts[0]):02d}:{int(open_parts[1]):02d}", "%H:%M"
    ).time()
    if open_t <= t < MORNING_END or timeframe == MORNING_ALGO_TF:
        return "morning_1m"
    if timeframe == AFTERNOON_ALGO_TF:
        return "afternoon_3m"
    return "afternoon_3m"


def _minutes_since_open(triggered_at: datetime) -> float | None:
    settings = get_settings()
    tz = ZoneInfo(settings.timezone)
    local = (
        triggered_at.astimezone(tz)
        if triggered_at.tzinfo
        else triggered_at.replace(tzinfo=tz)
    )
    open_parts = settings.market_open_time.split(":")
    open_dt = local.replace(
        hour=int(open_parts[0]),
        minute=int(open_parts[1]),
        second=0,
        microsecond=0,
    )
    return max(0.0, (local - open_dt).total_seconds() / 60.0)


def _candle_fields(prefix: str, candle: Candle | OptionCandle | None) -> dict[str, Any]:
    if candle is None:
        return {}
    body = float(candle.close - candle.open)
    full = float(candle.high - candle.low) or 1.0
    out: dict[str, Any] = {
        f"{prefix}_open": _f(candle.open),
        f"{prefix}_high": _f(candle.high),
        f"{prefix}_low": _f(candle.low),
        f"{prefix}_close": _f(candle.close),
        f"{prefix}_volume": int(candle.volume or 0),
        f"{prefix}_body_pts": body,
        f"{prefix}_body_pct": body / float(candle.close) * 100 if candle.close else None,
        f"{prefix}_upper_wick": _f(candle.high - max(candle.open, candle.close)),
        f"{prefix}_lower_wick": _f(min(candle.open, candle.close) - candle.low),
        f"{prefix}_range_pts": full,
    }
    if isinstance(candle, OptionCandle):
        out[f"{prefix}_oi"] = int(candle.oi or 0)
        out[f"{prefix}_strike"] = _f(candle.strike_price)
    return out


def _vol_ratio(candles: list[Any], lookback: int = 20) -> tuple[float | None, float | None]:
    if not candles:
        return None, None
    window = candles[-lookback:]
    vols = [int(c.volume or 0) for c in window]
    if not vols:
        return None, None
    avg = sum(vols) / len(vols)
    last = float(candles[-1].volume or 0)
    if avg <= 0:
        return float(avg), None
    return float(avg), last / avg


def _atr14(candles: list[Candle]) -> float | None:
    window = candles[-15:]
    if len(window) < 2:
        return None
    true_ranges: list[Decimal] = []
    for i in range(1, len(window)):
        tr = max(
            window[i].high - window[i].low,
            abs(window[i].high - window[i - 1].close),
            abs(window[i].low - window[i - 1].close),
        )
        true_ranges.append(tr)
    if not true_ranges:
        return None
    return float(sum(true_ranges) / len(true_ranges))


def _vwap(candles: list[Candle], lookback: int = 20) -> float | None:
    window = candles[-lookback:]
    if not window:
        return None
    total_pv = sum(
        (c.high + c.low + c.close) / Decimal("3") * Decimal(str(c.volume or 0))
        for c in window
    )
    total_vol = sum(Decimal(str(c.volume or 0)) for c in window)
    if total_vol <= 0:
        return None
    return float(total_pv / total_vol)


def _nearest_level(
    price: Decimal,
    levels: list[SupportResistanceLevel],
    *,
    want_support: bool,
) -> SupportResistanceLevel | None:
    if want_support:
        cands = [l for l in levels if l.is_support and l.price < price]
        return max(cands, key=lambda l: l.price) if cands else None
    cands = [l for l in levels if l.is_resistance and l.price > price]
    return min(cands, key=lambda l: l.price) if cands else None


def _level_fields(prefix: str, level: SupportResistanceLevel | None, spot: float) -> dict[str, Any]:
    if level is None:
        return {
            prefix: None,
            f"{prefix}_type": None,
            f"{prefix}_touch_count": None,
            f"{prefix}_volume_score": None,
            f"dist_to_{prefix}": None,
        }
    px = float(level.price)
    return {
        prefix: px,
        f"{prefix}_type": level.level_type.value,
        f"{prefix}_touch_count": level.touch_count,
        f"{prefix}_volume_score": _f(level.volume_score),
        f"dist_to_{prefix}": abs(spot - px),
    }


def _setup_fields(prefix: str, setup: TradeSetup, spot_or_premium: Decimal, now: datetime) -> dict[str, Any]:
    high = float(setup.setup_high)
    low = float(setup.setup_low)
    direction = setup.direction.value
    breakout = high if direction == "CE" else low
    value = float(spot_or_premium)
    if direction == "CE":
        beyond_pts = value - high
        beyond_pct = (value - high) / high * 100 if high else None
    else:
        beyond_pts = low - value
        beyond_pct = (low - value) / low * 100 if low else None
    return {
        f"{prefix}_setup_id": str(setup.id),
        f"{prefix}_setup_high": high,
        f"{prefix}_setup_low": low,
        f"{prefix}_setup_range": high - low,
        f"{prefix}_candle_count": setup.candle_count,
        f"{prefix}_breakout_price": breakout,
        f"{prefix}_beyond_level_pts": beyond_pts,
        f"{prefix}_beyond_level_pct": beyond_pct,
        f"{prefix}_setup_age_min": _age_minutes(setup.detected_at, now),
        f"{prefix}_breakout_age_min": _age_minutes(setup.confirmed_at, now),
        f"{prefix}_confirmed_at": setup.confirmed_at.isoformat() if setup.confirmed_at else None,
    }


def build_signal_features(
    *,
    signal: TradeSignal,
    nifty_setup: TradeSetup,
    option_setup: TradeSetup,
    option: SelectedOption,
    nifty_candles: list[Candle],
    option_candles: list[OptionCandle],
    sr_levels: list[SupportResistanceLevel],
    sr_engine: SupportResistanceEngine,
    itm_depth: int,
    target_pts: float,
    stop_pts: float,
    paper_trading: bool,
    auto_execute: bool,
) -> dict[str, Any]:
    """Freeze all buy-time features for ML (algo does not read this)."""
    now = signal.triggered_at or datetime.utcnow()
    spot = float(signal.nifty_value)
    premium = float(signal.option_premium)
    direction = signal.direction.value

    local_levels = sr_engine.compute_levels(nifty_candles[-LOCAL_SR_LOOKBACK:])
    global_levels = sr_levels or sr_engine.compute_levels(nifty_candles)

    local_sup = _nearest_level(signal.nifty_value, local_levels, want_support=True)
    local_res = _nearest_level(signal.nifty_value, local_levels, want_support=False)
    global_sup = _nearest_level(signal.nifty_value, global_levels, want_support=True)
    global_res = _nearest_level(signal.nifty_value, global_levels, want_support=False)
    nearest_sup = _nearest_level(signal.nifty_value, global_levels, want_support=True)
    nearest_res = _nearest_level(signal.nifty_value, global_levels, want_support=False)

    # Fall back to signal prices if engine had no levels
    nearest_sup_px = float(nearest_sup.price) if nearest_sup else float(signal.nearest_support)
    nearest_res_px = float(nearest_res.price) if nearest_res else float(signal.nearest_resistance)
    sr_range = nearest_res_px - nearest_sup_px if nearest_res_px > nearest_sup_px else None
    sr_position = (
        (spot - nearest_sup_px) / sr_range if sr_range and sr_range > 0 else None
    )

    vol_sma, vol_ratio = _vol_ratio(nifty_candles)
    opt_vol_sma, opt_vol_ratio = _vol_ratio(option_candles)
    atr = _atr14(nifty_candles)
    vwap = _vwap(nifty_candles)
    ema20 = compute_ema([c.close for c in nifty_candles], 20)
    ema_f = float(ema20) if ema20 is not None else None

    nifty_range = float(nifty_setup.setup_high - nifty_setup.setup_low)
    setup_vs_atr = (nifty_range / atr) if atr and atr > 0 else None
    target_vs_atr = (target_pts / atr) if atr and atr > 0 else None

    if direction == "CE":
        breakout_into_resistance = (
            nearest_res_px - spot < target_pts if nearest_res_px else None
        )
        breakout_into_support = False
        trend_aligned = (spot > ema_f) if ema_f is not None else None
        side_of_vwap = "above" if vwap is not None and spot > vwap else ("below" if vwap else None)
        scorer_beyond = (
            (spot - float(nifty_setup.setup_high)) / float(nifty_setup.setup_high)
            if nifty_setup.setup_high
            else None
        )
    else:
        breakout_into_support = (
            spot - nearest_sup_px < target_pts if nearest_sup_px else None
        )
        breakout_into_resistance = False
        trend_aligned = (spot < ema_f) if ema_f is not None else None
        side_of_vwap = "below" if vwap is not None and spot < vwap else ("above" if vwap else None)
        scorer_beyond = (
            (float(nifty_setup.setup_low) - spot) / float(nifty_setup.setup_low)
            if nifty_setup.setup_low
            else None
        )

    features: dict[str, Any] = {
        "direction": direction,
        "algo_timeframe": signal.timeframe,
        "session_bucket": _session_bucket(now, signal.timeframe),
        "triggered_at": now.isoformat(),
        "minutes_since_open": _minutes_since_open(now),
        "day_of_week": now.weekday(),
        "nifty_value": spot,
        "option_symbol": signal.option_symbol,
        "instrument_key": signal.instrument_key,
        "option_premium_signal": premium,
        "entry_price_intended": _f(signal.entry_price),
        "strike_price": _f(option.strike_price),
        "itm_depth": itm_depth,
        "strike_vs_spot": _f(option.strike_price) - spot if option.strike_price else None,
        "lot_size": option.lot_size,
        "target_points": target_pts,
        "stop_loss_points": stop_pts,
        "target_price": premium + target_pts,
        "sl_price": max(0.05, premium - stop_pts),
        "paper_trading": paper_trading,
        "auto_execute": auto_execute,
        "signal_strength": _f(signal.signal_strength),
        "scorer_breakout_pct": (scorer_beyond * 100) if scorer_beyond is not None else None,
        "scorer_vol_ratio": vol_ratio,
        "scorer_extra_nifty_candles": max(0, nifty_setup.candle_count - 3),
        "scorer_extra_option_candles": max(0, option_setup.candle_count - 3),
        "nifty_vol_sma20": vol_sma,
        "nifty_vol_ratio": vol_ratio,
        "option_vol_sma20": opt_vol_sma,
        "option_vol_ratio": opt_vol_ratio,
        "vwap": vwap,
        "dist_to_vwap": (spot - vwap) if vwap is not None else None,
        "side_of_vwap": side_of_vwap,
        "ema20": ema_f,
        "dist_to_ema20": (spot - ema_f) if ema_f is not None else None,
        "trend_aligned": trend_aligned,
        "atr14": atr,
        "atr_pct": (atr / spot * 100) if atr and spot else None,
        "setup_range_vs_atr": setup_vs_atr,
        "target_vs_atr": target_vs_atr,
        "india_vix": None,  # not ingested yet — placeholder for future feed
        "nearest_support": nearest_sup_px,
        "nearest_resistance": nearest_res_px,
        "sr_range": sr_range,
        "sr_position": sr_position,
        "breakout_into_resistance": breakout_into_resistance,
        "breakout_into_support": breakout_into_support,
        "option_nifty_confirm_lag_sec": None,
    }

    if nifty_setup.confirmed_at and option_setup.confirmed_at:
        features["option_nifty_confirm_lag_sec"] = (
            option_setup.confirmed_at - nifty_setup.confirmed_at
        ).total_seconds()

    features.update(_setup_fields("nifty", nifty_setup, signal.nifty_value, now))
    features.update(_setup_fields("option", option_setup, signal.option_premium, now))
    features.update(_level_fields("local_support", local_sup, spot))
    features.update(_level_fields("local_resistance", local_res, spot))
    features.update(_level_fields("global_support", global_sup, spot))
    features.update(_level_fields("global_resistance", global_res, spot))
    features.update(_level_fields("nearest_support_level", nearest_sup, spot))
    features.update(_level_fields("nearest_resistance_level", nearest_res, spot))

    if nifty_candles:
        features.update(_candle_fields("nifty_last", nifty_candles[-1]))
        features["nifty_last_is_closed"] = bool(getattr(nifty_candles[-1], "is_closed", True))
    if option_candles:
        features.update(_candle_fields("option_last", option_candles[-1]))

    if sr_range and sr_range > 0:
        if direction == "CE":
            favorability = (spot - nearest_sup_px) / sr_range
        else:
            favorability = (nearest_res_px - spot) / sr_range
        features["sr_favorability"] = favorability
        features["scorer_sr_favorability"] = favorability
    else:
        features["sr_favorability"] = None
        features["scorer_sr_favorability"] = None

    return features
