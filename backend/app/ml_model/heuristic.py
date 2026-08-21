"""Heuristic 0–1 success score when no trained model is available.

Transparent baseline so scoring works from day one; replaced after train.
"""

from __future__ import annotations

from typing import Any

from app.ml_model.features import enrich_derived


def heuristic_success_probability(features: dict[str, Any]) -> float:
    """Weighted rule score mapped to ~[0.15, 0.92]. Not a calibrated ML model."""
    f = enrich_derived(features)
    score = 0.50

    # Setup strength
    nifty_count = float(f.get("nifty_candle_count") or 0)
    opt_count = float(f.get("option_candle_count") or 0)
    score += min(0.08, max(0.0, (nifty_count - 3) * 0.025))
    score += min(0.05, max(0.0, (opt_count - 3) * 0.02))

    beyond = float(f.get("nifty_beyond_level_pct") or 0)
    if beyond > 0:
        score += min(0.08, beyond * 0.04)
    else:
        score -= 0.06

    vol = float(f.get("nifty_vol_ratio") or 1.0)
    if vol >= 1.3:
        score += 0.06
    elif vol < 0.7:
        score -= 0.05

    fav = f.get("sr_favorability")
    if fav is not None:
        score += min(0.08, max(-0.08, (float(fav) - 0.5) * 0.16))

    if f.get("breakout_into_resistance") and f.get("is_ce"):
        score -= 0.12
    if f.get("breakout_into_support") and not f.get("is_ce"):
        score -= 0.12

    if f.get("trend_aligned"):
        score += 0.05
    else:
        score -= 0.04

    age = float(f.get("nifty_breakout_age_min") or 0)
    if age > 20:
        score -= min(0.10, (age - 20) * 0.005)

    lag = abs(float(f.get("option_nifty_confirm_lag_sec") or 0))
    if lag > 180:
        score -= 0.06

    # Spike context: aligned momentum helps; opposing hurts
    aligned = float(f.get("spike_aligned_with_direction") or 0)
    spike_n = float(f.get("spike_nifty_count_5m") or 0)
    if spike_n > 0 and aligned > 0:
        score += min(0.08, 0.03 * spike_n)
    elif spike_n > 0 and aligned <= 0:
        score -= 0.05

    strength = float(f.get("signal_strength") or 50) / 100.0
    score = 0.65 * score + 0.35 * strength

    return float(min(0.92, max(0.15, score)))
