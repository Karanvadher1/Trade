"""Configurable swing high / swing low detection for closed candles only."""

from __future__ import annotations

from app.core.domain.entities.candle import Candle
from app.services.sr15m.types import SwingPoint


def find_swing_highs(
    candles: list[Candle],
    *,
    left_bars: int = 3,
    right_bars: int = 3,
) -> list[SwingPoint]:
    """Swing high at i when high[i] > highs of left_bars and right_bars neighbors.

    Requires ``right_bars`` closed candles after ``i`` — no look-ahead on forming bars.
    """
    left = max(1, int(left_bars))
    right = max(1, int(right_bars))
    out: list[SwingPoint] = []
    if len(candles) < left + right + 1:
        return out

    for i in range(left, len(candles) - right):
        h = candles[i].high
        if any(h <= candles[i - j].high for j in range(1, left + 1)):
            continue
        if any(h <= candles[i + j].high for j in range(1, right + 1)):
            continue
        out.append(
            SwingPoint(
                index=i,
                price=h,
                timestamp=candles[i].timestamp,
                is_high=True,
            )
        )
    return out


def find_swing_lows(
    candles: list[Candle],
    *,
    left_bars: int = 3,
    right_bars: int = 3,
) -> list[SwingPoint]:
    """Swing low at i when low[i] < lows of left_bars and right_bars neighbors."""
    left = max(1, int(left_bars))
    right = max(1, int(right_bars))
    out: list[SwingPoint] = []
    if len(candles) < left + right + 1:
        return out

    for i in range(left, len(candles) - right):
        lo = candles[i].low
        if any(lo >= candles[i - j].low for j in range(1, left + 1)):
            continue
        if any(lo >= candles[i + j].low for j in range(1, right + 1)):
            continue
        out.append(
            SwingPoint(
                index=i,
                price=lo,
                timestamp=candles[i].timestamp,
                is_high=False,
            )
        )
    return out
