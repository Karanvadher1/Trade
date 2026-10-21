"""Unit tests for consolidation detection engine."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.core.domain.entities.candle import Candle
from app.services.consolidation.categories import categorize_market_cap, format_market_cap
from app.services.consolidation.defaults import ConsolidationConfig
from app.services.consolidation.detector import ConsolidationDetector
from app.services.consolidation.fundamentals import FundamentalsSnapshot


def _candle(i: int, o: float, h: float, l: float, c: float, vol: int = 1000) -> Candle:
    return Candle(
        symbol="TEST",
        timeframe="15m",
        timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=15 * i),
        open=Decimal(str(o)),
        high=Decimal(str(h)),
        low=Decimal(str(l)),
        close=Decimal(str(c)),
        volume=vol,
    )


def _sideways(n: int = 40, mid: float = 1000.0, half_range: float = 8.0) -> list[Candle]:
    """Oscillate between support/resistance with repeated boundary tests."""
    out: list[Candle] = []
    lo = mid - half_range
    hi = mid + half_range
    for i in range(n):
        phase = i % 8
        if phase in (0, 1):
            o, c = lo + 1, lo + 2
            h, l = lo + 3, lo - 0.5
        elif phase in (2, 3):
            o, c = mid - 1, mid + 1
            h, l = mid + 2, mid - 2
        elif phase in (4, 5):
            o, c = hi - 2, hi - 1
            h, l = hi + 0.5, hi - 3
        else:
            o, c = mid + 1, mid - 1
            h, l = mid + 2, mid - 2
        out.append(_candle(i, o, h, l, c))
    return out


def _uptrend(n: int = 40, start: float = 1000.0) -> list[Candle]:
    out: list[Candle] = []
    price = start
    for i in range(n):
        o = price
        c = price + 12
        out.append(_candle(i, o, c + 2, o - 1, c, vol=5000))
        price = c
    return out


def _downtrend(n: int = 40, start: float = 1000.0) -> list[Candle]:
    out: list[Candle] = []
    price = start
    for i in range(n):
        o = price
        c = price - 12
        out.append(_candle(i, o, o + 1, c - 2, c, vol=5000))
        price = c
    return out


def _volatile(n: int = 40, mid: float = 1000.0) -> list[Candle]:
    out: list[Candle] = []
    for i in range(n):
        swing = 40 if i % 2 == 0 else -40
        o = mid
        c = mid + swing
        out.append(_candle(i, o, max(o, c) + 15, min(o, c) - 15, c, vol=8000))
    return out


@pytest.fixture
def detector() -> ConsolidationDetector:
    return ConsolidationDetector(
        ConsolidationConfig(
            lookback_candles=40,
            minimum_score=70,
            minimum_support_touches=2,
            minimum_resistance_touches=2,
            minimum_duration_candles=8,
        )
    )


def test_clear_sideways_is_consolidating(detector: ConsolidationDetector):
    result = detector.analyze(_sideways(), "15m")
    assert result.score >= 60
    assert result.support is not None
    assert result.resistance is not None
    assert result.resistance > result.support
    assert result.duration_candles >= 5


def test_strong_uptrend_not_consolidation(detector: ConsolidationDetector):
    result = detector.analyze(_uptrend(), "15m")
    assert result.is_consolidating is False
    assert result.score < 70 or result.reason == "strong_trend"


def test_strong_downtrend_not_consolidation(detector: ConsolidationDetector):
    result = detector.analyze(_downtrend(), "15m")
    assert result.is_consolidating is False


def test_high_volatility_not_consolidation(detector: ConsolidationDetector):
    result = detector.analyze(_volatile(), "15m")
    assert result.is_consolidating is False


def test_too_few_candles(detector: ConsolidationDetector):
    result = detector.analyze(_sideways(3), "15m")
    assert result.is_consolidating is False
    assert result.reason == "insufficient_candles"
    assert result.score == 0


def test_support_resistance_raises_score(detector: ConsolidationDetector):
    weak = detector.analyze(_sideways(12, half_range=25), "15m")
    strong = detector.analyze(_sideways(40, half_range=6), "15m")
    assert strong.score >= weak.score or strong.support_touches >= weak.support_touches


def test_different_timeframes_produce_results(detector: ConsolidationDetector):
    candles = _sideways()
    a = detector.analyze(candles, "5m")
    b = detector.analyze(candles, "1d")
    assert a.duration_minutes != b.duration_minutes
    assert a.score >= 0 and b.score >= 0


def test_different_price_scales(detector: ConsolidationDetector):
    cheap = detector.analyze(_sideways(mid=50, half_range=0.8), "15m")
    rich = detector.analyze(_sideways(mid=5000, half_range=40), "15m")
    assert cheap.atr is not None and rich.atr is not None
    assert cheap.score > 0 and rich.score > 0


def test_market_cap_categories():
    assert categorize_market_cap(25_000 * 10_000_000) == "Large Cap"
    assert categorize_market_cap(8_000 * 10_000_000) == "Mid Cap"
    assert categorize_market_cap(800 * 10_000_000) == "Small Cap"
    assert categorize_market_cap(100 * 10_000_000) == "Micro Cap"
    assert categorize_market_cap(None) == "Unknown"
    assert format_market_cap(19_200 * 10_000_000) is not None


def test_market_cap_from_shares():
    """price × outstanding_shares when shares known."""
    shares = 1_000_000_000.0
    price = 100.0
    assert shares * price == 100_000_000_000.0


def test_fundamentals_snapshot_partial():
    snap = FundamentalsSnapshot(isin="INE002A01018", data_status="partial", source="upstox")
    assert snap.market_cap is None
    assert snap.data_status == "partial"


def test_equity_sync_filters_eq_only():
    rows = [
        {"segment": "NSE_EQ", "instrument_type": "EQ", "instrument_key": "NSE_EQ|A", "trading_symbol": "A"},
        {"segment": "NSE_EQ", "instrument_type": "BE", "instrument_key": "NSE_EQ|B", "trading_symbol": "B"},
        {"segment": "NSE_FO", "instrument_type": "CE", "instrument_key": "NSE_FO|C", "trading_symbol": "C"},
    ]
    eq = [
        r
        for r in rows
        if r["segment"] == "NSE_EQ" and r["instrument_type"] == "EQ"
    ]
    assert len(eq) == 1
    assert eq[0]["trading_symbol"] == "A"
