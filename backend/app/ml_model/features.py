"""Feature schema for trade success prediction (tabular ML)."""

from __future__ import annotations

from typing import Any

FEATURE_COLUMNS: list[str] = [
    # Setup quality
    "nifty_candle_count",
    "option_candle_count",
    "nifty_setup_range",
    "option_setup_range",
    "nifty_beyond_level_pts",
    "nifty_beyond_level_pct",
    "option_beyond_level_pts",
    "option_beyond_level_pct",
    "nifty_setup_age_min",
    "nifty_breakout_age_min",
    "option_breakout_age_min",
    "option_nifty_confirm_lag_sec",
    # Contract / risk
    "option_premium_signal",
    "itm_depth",
    "strike_vs_spot",
    "target_points",
    "stop_loss_points",
    "signal_strength",
    # Session
    "minutes_since_open",
    "day_of_week",
    "is_ce",
    "is_morning_1m",
    # S/R
    "dist_to_nearest_support",
    "dist_to_nearest_resistance",
    "dist_to_local_support",
    "dist_to_local_resistance",
    "dist_to_global_support",
    "dist_to_global_resistance",
    "sr_range",
    "sr_position",
    "sr_favorability",
    "breakout_into_resistance",
    "breakout_into_support",
    "nearest_support_touch_count",
    "nearest_resistance_touch_count",
    # Volume / volatility / trend
    "nifty_vol_ratio",
    "option_vol_ratio",
    "atr14",
    "atr_pct",
    "setup_range_vs_atr",
    "target_vs_atr",
    "dist_to_vwap",
    "dist_to_ema20",
    "trend_aligned",
    "side_of_vwap_above",
    # Candle shape
    "nifty_last_body_pts",
    "nifty_last_body_pct",
    "nifty_last_upper_wick",
    "nifty_last_lower_wick",
    "nifty_last_range_pts",
    # Recent spike context
    "spike_nifty_count_5m",
    "spike_option_count_5m",
    "spike_nifty_max_abs_pts_5m",
    "spike_option_max_abs_pct_5m",
    "spike_aligned_with_direction",
]


def enrich_derived(features: dict[str, Any]) -> dict[str, Any]:
    """Add derived one-hot / alias fields expected by FEATURE_COLUMNS."""
    out = dict(features)
    direction = str(out.get("direction") or "").upper()
    out["is_ce"] = 1.0 if direction == "CE" else 0.0
    bucket = str(out.get("session_bucket") or "")
    out["is_morning_1m"] = 1.0 if bucket == "morning_1m" else 0.0
    side = out.get("side_of_vwap")
    out["side_of_vwap_above"] = 1.0 if side == "above" else 0.0

    if out.get("dist_to_nearest_support") is None:
        out["dist_to_nearest_support"] = out.get("dist_to_nearest_support_level")
    if out.get("dist_to_nearest_resistance") is None:
        out["dist_to_nearest_resistance"] = out.get("dist_to_nearest_resistance_level")
    if out.get("nearest_support_touch_count") is None:
        out["nearest_support_touch_count"] = out.get("nearest_support_level_touch_count")
    if out.get("nearest_resistance_touch_count") is None:
        out["nearest_resistance_touch_count"] = out.get(
            "nearest_resistance_level_touch_count"
        )

    for bool_key in (
        "breakout_into_resistance",
        "breakout_into_support",
        "trend_aligned",
    ):
        if bool_key in out and out[bool_key] is not None:
            out[bool_key] = 1.0 if out[bool_key] else 0.0

    for k in (
        "spike_nifty_count_5m",
        "spike_option_count_5m",
        "spike_nifty_max_abs_pts_5m",
        "spike_option_max_abs_pct_5m",
        "spike_aligned_with_direction",
    ):
        out.setdefault(k, 0.0)
    return out


def _cell(enriched: dict[str, Any], col: str) -> float:
    v = enriched.get(col)
    if v is None:
        return float("nan")
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def vectorize_features(features: dict[str, Any]):
    """Return shape (n_features,) array; NaN for missing (HGB handles NaN)."""
    import numpy as np

    enriched = enrich_derived(features)
    return np.asarray([_cell(enriched, c) for c in FEATURE_COLUMNS], dtype=np.float64)


def vectorize_many(feature_dicts: list[dict[str, Any]]):
    import numpy as np

    if not feature_dicts:
        return np.zeros((0, len(FEATURE_COLUMNS)), dtype=np.float64)
    return np.vstack([vectorize_features(f) for f in feature_dicts])
