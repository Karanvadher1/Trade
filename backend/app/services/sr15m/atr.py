"""ATR helper for dynamic clustering / breakout buffers."""

from __future__ import annotations

from decimal import Decimal

from app.core.domain.entities.candle import Candle


def average_true_range(candles: list[Candle], period: int = 14) -> Decimal:
    """Wilder-style ATR from closed OHLC candles. Returns 0 if insufficient data."""
    n = max(1, int(period))
    if len(candles) < n + 1:
        if not candles:
            return Decimal("0")
        # Fallback: mean range of available bars
        ranges = [c.high - c.low for c in candles]
        return sum(ranges) / len(ranges)

    trs: list[Decimal] = []
    for i in range(1, len(candles)):
        prev_close = candles[i - 1].close
        c = candles[i]
        tr = max(c.high - c.low, abs(c.high - prev_close), abs(c.low - prev_close))
        trs.append(tr)

    if len(trs) < n:
        return sum(trs) / len(trs) if trs else Decimal("0")

    atr = sum(trs[:n]) / Decimal(n)
    for tr in trs[n:]:
        atr = (atr * (n - 1) + tr) / Decimal(n)
    return atr
