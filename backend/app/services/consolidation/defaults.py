"""Centralized consolidation scanner configuration defaults.

Runtime overrides live on Settings (pydantic / .env). Keep magic numbers here
only as documentation mirrors of those settings.
"""

from __future__ import annotations

from dataclasses import dataclass, field


SUPPORTED_TIMEFRAMES = ("5m", "15m", "30m", "1h", "4h", "1d")

TIMEFRAME_MINUTES = {
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "4h": 240,
    "1d": 375,  # NSE cash session length ≈ 6h15m
}


@dataclass(frozen=True)
class MarketCapCategory:
    name: str
    min_inr: float | None = None  # inclusive
    max_inr: float | None = None  # exclusive


DEFAULT_MARKET_CAP_CATEGORIES: tuple[MarketCapCategory, ...] = (
    MarketCapCategory("Large Cap", min_inr=20_000 * 10_000_000),  # >= 20,000 Cr
    MarketCapCategory("Mid Cap", min_inr=5_000 * 10_000_000, max_inr=20_000 * 10_000_000),
    MarketCapCategory("Small Cap", min_inr=500 * 10_000_000, max_inr=5_000 * 10_000_000),
    MarketCapCategory("Micro Cap", min_inr=None, max_inr=500 * 10_000_000),
)


@dataclass(frozen=True)
class ScoringWeights:
    range_compression: float = 0.18
    atr_compression: float = 0.18
    support_quality: float = 0.16
    resistance_quality: float = 0.16
    range_stability: float = 0.12
    trend_flatness: float = 0.12
    duration: float = 0.08


@dataclass(frozen=True)
class ConsolidationConfig:
    default_timeframe: str = "15m"
    lookback_candles: int = 40
    atr_period: int = 14
    atr_history_mult: float = 3.0
    minimum_score: float = 70.0
    minimum_support_touches: int = 2
    minimum_resistance_touches: int = 2
    minimum_duration_candles: int = 8
    support_tolerance_atr_mult: float = 0.35
    resistance_tolerance_atr_mult: float = 0.35
    swing_left: int = 2
    swing_right: int = 2
    max_range_width_atr_mult: float = 4.0
    max_trend_slope_atr: float = 0.08
    ema_period: int = 20
    scan_batch_size: int = 25
    candle_fetch_pause_ms: int = 350
    fundamentals_refresh_days: int = 90
    equity_sync_url: str = (
        "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
    )
    nse_equity_list_url: str = (
        "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
    )
    stale_result_minutes: int = 45
    recent_result_minutes: int = 20
    live_result_minutes: int = 5
    weights: ScoringWeights = field(default_factory=ScoringWeights)
    market_cap_categories: tuple[MarketCapCategory, ...] = DEFAULT_MARKET_CAP_CATEGORIES
