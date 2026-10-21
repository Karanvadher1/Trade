"""Breakout / breakdown confirmation and support↔resistance flips."""

from __future__ import annotations

from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.services.sr15m.types import LevelStatus, Sr15mLevel


def is_resistance_breakout_confirmed(
    level: Sr15mLevel,
    candles: list[Candle],
    *,
    buffer: Decimal,
    confirmation_candles: int = 1,
) -> bool:
    """True when the last N closed candles close above resistance + buffer."""
    if not level.is_resistance or not candles:
        return False
    n = max(1, int(confirmation_candles))
    if len(candles) < n:
        return False
    threshold = level.price + max(Decimal("0"), buffer)
    return all(c.close > threshold for c in candles[-n:])


def is_support_breakdown_confirmed(
    level: Sr15mLevel,
    candles: list[Candle],
    *,
    buffer: Decimal,
    confirmation_candles: int = 1,
) -> bool:
    """True when the last N closed candles close below support − buffer."""
    if not level.is_support or not candles:
        return False
    n = max(1, int(confirmation_candles))
    if len(candles) < n:
        return False
    threshold = level.price - max(Decimal("0"), buffer)
    return all(c.close < threshold for c in candles[-n:])


def apply_breakouts(
    levels: list[Sr15mLevel],
    candles: list[Candle],
    *,
    buffer: Decimal,
    confirmation_candles: int = 1,
    enable_flip: bool = True,
) -> list[Sr15mLevel]:
    """Mark broken levels; optionally flip role (R→S / S→R) instead of deleting."""
    if not candles:
        return levels

    updated: list[Sr15mLevel] = []
    for level in levels:
        if level.status in (LevelStatus.ARCHIVED, LevelStatus.BROKEN):
            updated.append(level)
            continue

        if level.is_resistance and is_resistance_breakout_confirmed(
            level,
            candles,
            buffer=buffer,
            confirmation_candles=confirmation_candles,
        ):
            if enable_flip:
                level.flipped_from = "resistance"
                level.level_type = "support"
                level.status = LevelStatus.FLIPPED
            else:
                level.status = LevelStatus.BROKEN
        elif level.is_support and is_support_breakdown_confirmed(
            level,
            candles,
            buffer=buffer,
            confirmation_candles=confirmation_candles,
        ):
            if enable_flip:
                level.flipped_from = "support"
                level.level_type = "resistance"
                level.status = LevelStatus.FLIPPED
            else:
                level.status = LevelStatus.BROKEN
        else:
            # Testing: last candle wicked through but did not close beyond.
            last = candles[-1]
            if level.is_resistance and last.high > level.price >= last.close:
                level.status = LevelStatus.TESTING
            elif level.is_support and last.low < level.price <= last.close:
                level.status = LevelStatus.TESTING
            elif level.status == LevelStatus.TESTING:
                level.status = LevelStatus.ACTIVE

        updated.append(level)
    return updated
