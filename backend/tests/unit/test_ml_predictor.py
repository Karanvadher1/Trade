"""Tests for heuristic + vectorizer."""

import pytest

from app.ml_model.features import FEATURE_COLUMNS, enrich_derived
from app.ml_model.heuristic import heuristic_success_probability


def test_vectorize_shape():
    pytest.importorskip("numpy")
    from app.ml_model.features import vectorize_features

    feats = {
        "direction": "CE",
        "session_bucket": "morning_1m",
        "nifty_candle_count": 4,
        "option_candle_count": 3,
        "signal_strength": 70,
        "side_of_vwap": "above",
        "trend_aligned": True,
        "breakout_into_resistance": False,
    }
    x = vectorize_features(feats)
    assert x.shape == (len(FEATURE_COLUMNS),)


def test_heuristic_in_range():
    feats = enrich_derived(
        {
            "direction": "CE",
            "session_bucket": "afternoon_3m",
            "nifty_candle_count": 5,
            "option_candle_count": 4,
            "nifty_beyond_level_pct": 0.05,
            "nifty_vol_ratio": 1.5,
            "sr_favorability": 0.7,
            "trend_aligned": True,
            "signal_strength": 65,
            "breakout_into_resistance": False,
        }
    )
    score = heuristic_success_probability(feats)
    assert 0.15 <= score <= 0.92


def test_heuristic_penalizes_resistance_wall():
    base = {
        "direction": "CE",
        "nifty_candle_count": 4,
        "option_candle_count": 3,
        "nifty_beyond_level_pct": 0.02,
        "nifty_vol_ratio": 1.0,
        "signal_strength": 55,
        "trend_aligned": True,
    }
    good = heuristic_success_probability({**base, "breakout_into_resistance": False})
    bad = heuristic_success_probability({**base, "breakout_into_resistance": True})
    assert bad < good
