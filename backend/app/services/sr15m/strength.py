"""Configurable strength scoring for 15m S/R levels."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.services.sr15m.types import Sr15mLevel


def _as_naive(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def score_level(
    level: Sr15mLevel,
    candles: list[Candle],
    *,
    now: datetime | None = None,
    touch_weight: float = 12.0,
    rejection_weight: float = 8.0,
    recency_weight: float = 20.0,
    volume_weight: float = 15.0,
    recency_half_life_hours: float = 24.0,
) -> Sr15mLevel:
    """Mutates and returns ``level`` with strength_score / volume_score filled."""
    now = _as_naive(now) or datetime.utcnow()
    touches = max(1, int(level.touch_count))
    touch_score = min(40.0, touches * touch_weight)

    # Rejections: closes that bounce off the level (wick through, close back).
    rejections = 0
    zone = Decimal("5")
    vols_near: list[int] = []
    for c in candles:
        near = abs(c.high - level.price) <= zone or abs(c.low - level.price) <= zone
        if not near:
            continue
        vols_near.append(c.volume or 0)
        if level.is_resistance:
            if c.high >= level.price and c.close < level.price:
                rejections += 1
        else:
            if c.low <= level.price and c.close > level.price:
                rejections += 1
    rejection_score = min(25.0, rejections * rejection_weight)

    last = _as_naive(level.last_touched_at)
    if last is None:
        recency_score = 0.0
    else:
        age_h = max(0.0, (now - last).total_seconds() / 3600.0)
        # Exponential decay: full weight at age 0, half at half_life.
        half = max(1.0, float(recency_half_life_hours))
        recency_score = recency_weight * (0.5 ** (age_h / half))

    avg_near = sum(vols_near) / len(vols_near) if vols_near else 0.0
    all_vols = [c.volume for c in candles if c.volume and c.volume > 0]
    avg_all = sum(all_vols) / len(all_vols) if all_vols else 0.0
    if avg_all > 0 and avg_near > avg_all:
        volume_score = volume_weight
        level.volume_score = Decimal(str(min(100.0, (avg_near / avg_all) * 10)))
    else:
        volume_score = 0.0
        level.volume_score = Decimal("0")

    total = touch_score + rejection_score + recency_score + volume_score
    level.strength_score = Decimal(str(round(min(100.0, total), 2)))
    return level
