"""Scoring-based consolidation detector (timeframe-agnostic)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from app.core.domain.entities.candle import Candle
from app.services.consolidation.defaults import ConsolidationConfig, TIMEFRAME_MINUTES
from app.services.consolidation.support_resistance import (
    ConsolidationSupportResistanceDetector,
)


@dataclass
class ConsolidationAnalysis:
    is_consolidating: bool
    score: float
    range_high: float | None = None
    range_low: float | None = None
    range_width_percent: float | None = None
    support: float | None = None
    resistance: float | None = None
    support_touches: int = 0
    resistance_touches: int = 0
    atr: float | None = None
    atr_compression: float | None = None
    trend_slope: float | None = None
    duration_candles: int = 0
    duration_minutes: int = 0
    current_price: float | None = None
    avg_volume: float | None = None
    traded_value: float | None = None
    pressure: str | None = None
    components: dict[str, float] = field(default_factory=dict)
    reason: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _true_ranges(candles: list[Candle]) -> list[float]:
    out: list[float] = []
    for i in range(1, len(candles)):
        h = float(candles[i].high)
        l = float(candles[i].low)
        pc = float(candles[i - 1].close)
        out.append(max(h - l, abs(h - pc), abs(l - pc)))
    return out


def _sma(values: list[float], period: int) -> float | None:
    if len(values) < period or period <= 0:
        return None
    window = values[-period:]
    return sum(window) / period


def _ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def _linreg_slope(values: list[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    xs = list(range(n))
    mean_x = (n - 1) / 2
    mean_y = sum(values) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, values))
    den = sum((x - mean_x) ** 2 for x in xs) or 1.0
    return num / den


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


class ConsolidationDetector:
    def __init__(
        self,
        config: ConsolidationConfig | None = None,
        sr_detector: ConsolidationSupportResistanceDetector | None = None,
    ) -> None:
        self._config = config or ConsolidationConfig()
        self._sr = sr_detector or ConsolidationSupportResistanceDetector()

    def analyze(self, candles: list[Candle], timeframe: str) -> ConsolidationAnalysis:
        cfg = self._config
        if len(candles) < max(cfg.atr_period + 2, cfg.minimum_duration_candles):
            return ConsolidationAnalysis(
                is_consolidating=False,
                score=0.0,
                reason="insufficient_candles",
            )

        lookback = candles[-cfg.lookback_candles :]
        closes = [float(c.close) for c in lookback]
        highs = [float(c.high) for c in lookback]
        lows = [float(c.low) for c in lookback]
        volumes = [float(c.volume or 0) for c in lookback]
        last = lookback[-1]
        current_price = float(last.close)

        trs = _true_ranges(lookback)
        atr = _sma(trs, cfg.atr_period) or (current_price * 0.01)
        hist_len = max(cfg.atr_period, int(cfg.atr_period * cfg.atr_history_mult))
        hist_atr = _sma(trs, hist_len) or atr
        atr_compression = (atr / hist_atr) if hist_atr > 0 else 1.0

        range_high = max(highs)
        range_low = min(lows)
        mid = (range_high + range_low) / 2 or current_price
        range_width_pct = ((range_high - range_low) / mid) * 100 if mid else 0.0

        sr = self._sr.detect(
            lookback,
            atr_period=cfg.atr_period,
            swing_left=cfg.swing_left,
            swing_right=cfg.swing_right,
            support_tol_atr=cfg.support_tolerance_atr_mult,
            resistance_tol_atr=cfg.resistance_tolerance_atr_mult,
        )
        support = sr.support.price if sr.support else range_low
        resistance = sr.resistance.price if sr.resistance else range_high
        support_touches = sr.support.touches if sr.support else 0
        resistance_touches = sr.resistance.touches if sr.resistance else 0

        # Prefer SR bounds when meaningful
        if sr.support and sr.resistance and support < resistance:
            range_high = resistance
            range_low = support
            mid = (range_high + range_low) / 2 or current_price
            range_width_pct = ((range_high - range_low) / mid) * 100

        ema = _ema(closes, cfg.ema_period)
        slope = _linreg_slope(closes[-min(len(closes), cfg.ema_period) :])
        # Normalize slope by ATR so ₹100 and ₹2000 stocks compare fairly
        trend_slope = (slope / atr) if atr > 0 else 0.0
        ema_drift = 0.0
        if len(ema) >= 2 and atr > 0:
            ema_drift = (ema[-1] - ema[0]) / (atr * max(len(ema) - 1, 1))

        duration = self._duration_inside_range(lookback, range_low, range_high, atr)
        tf_minutes = TIMEFRAME_MINUTES.get(timeframe, 15)
        duration_minutes = duration * tf_minutes

        # Component scores 0–100
        # Range compression: width relative to ATR
        width_in_atr = ((range_high - range_low) / atr) if atr > 0 else 99
        range_score = _clamp(100 * (1 - width_in_atr / max(cfg.max_range_width_atr_mult, 0.1)))

        atr_score = _clamp(100 * (1 - min(atr_compression, 1.5) / 1.5))

        support_score = _clamp(
            20 * support_touches
            + (30 if support_touches >= cfg.minimum_support_touches else 0)
        )
        resistance_score = _clamp(
            20 * resistance_touches
            + (30 if resistance_touches >= cfg.minimum_resistance_touches else 0)
        )

        # Stability: fraction of candles closing inside range
        inside = sum(1 for c in lookback if range_low <= float(c.close) <= range_high)
        stability_score = _clamp(100 * inside / len(lookback))

        flatness = _clamp(
            100 * (1 - min(abs(trend_slope), cfg.max_trend_slope_atr * 3) / (cfg.max_trend_slope_atr * 3))
        )
        # Penalize strong EMA drift
        flatness = _clamp(flatness * (1 - min(abs(ema_drift), 1.0) * 0.35))

        duration_score = _clamp(100 * duration / max(cfg.lookback_candles * 0.7, 1))

        w = cfg.weights
        score = (
            range_score * w.range_compression
            + atr_score * w.atr_compression
            + support_score * w.support_quality
            + resistance_score * w.resistance_quality
            + stability_score * w.range_stability
            + flatness * w.trend_flatness
            + duration_score * w.duration
        )
        score = round(_clamp(score), 2)

        # Hard vetoes for false positives
        reason = None
        atr_pct = (atr / current_price * 100) if current_price else 0.0
        if abs(trend_slope) > cfg.max_trend_slope_atr * 2.5:
            score = min(score, 45.0)
            reason = "strong_trend"
        if atr_compression > 1.05 or atr_pct > 3.5 or width_in_atr > cfg.max_range_width_atr_mult:
            score = min(score, 40.0)
            reason = reason or "high_volatility"
        if range_width_pct > 8.0 and atr_compression > 0.85:
            score = min(score, 48.0)
            reason = reason or "wide_range"
        if duration < cfg.minimum_duration_candles:
            score = min(score, 55.0)
            reason = reason or "short_duration"
        if support_touches < 1 and resistance_touches < 1:
            score = min(score, 50.0)
            reason = reason or "no_boundaries"

        is_consolidating = (
            score >= cfg.minimum_score
            and duration >= cfg.minimum_duration_candles
            and support_touches >= cfg.minimum_support_touches
            and resistance_touches >= cfg.minimum_resistance_touches
            and abs(trend_slope) <= cfg.max_trend_slope_atr * 2
            and atr_compression <= 1.0
            and range_width_pct <= 8.0
            and atr_pct <= 3.5
        )

        avg_volume = sum(volumes) / len(volumes) if volumes else 0.0
        traded_value = avg_volume * current_price

        # Optional pressure: position of close in range (not bullish classification)
        pressure = "neutral"
        if range_high > range_low:
            pos = (current_price - range_low) / (range_high - range_low)
            if pos >= 0.65:
                pressure = "bullish_pressure"
            elif pos <= 0.35:
                pressure = "bearish_pressure"

        return ConsolidationAnalysis(
            is_consolidating=is_consolidating,
            score=score,
            range_high=round(range_high, 4),
            range_low=round(range_low, 4),
            range_width_percent=round(range_width_pct, 4),
            support=round(support, 4),
            resistance=round(resistance, 4),
            support_touches=support_touches,
            resistance_touches=resistance_touches,
            atr=round(atr, 4),
            atr_compression=round(atr_compression, 4),
            trend_slope=round(trend_slope, 6),
            duration_candles=duration,
            duration_minutes=duration_minutes,
            current_price=round(current_price, 4),
            avg_volume=round(avg_volume, 2),
            traded_value=round(traded_value, 2),
            pressure=pressure,
            components={
                "range_compression": round(range_score, 2),
                "atr_compression": round(atr_score, 2),
                "support_quality": round(support_score, 2),
                "resistance_quality": round(resistance_score, 2),
                "range_stability": round(stability_score, 2),
                "trend_flatness": round(flatness, 2),
                "duration": round(duration_score, 2),
            },
            reason=reason,
        )

    def _duration_inside_range(
        self,
        candles: list[Candle],
        range_low: float,
        range_high: float,
        atr: float,
    ) -> int:
        """Count consecutive candles from the end that stayed inside the range."""
        pad = atr * 0.15
        lo = range_low - pad
        hi = range_high + pad
        count = 0
        for c in reversed(candles):
            if float(c.low) >= lo and float(c.high) <= hi:
                count += 1
            else:
                break
        return count
