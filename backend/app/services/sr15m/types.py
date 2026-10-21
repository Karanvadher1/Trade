"""Domain types for 15m Support/Resistance."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum


class LevelStatus(str, Enum):
    ACTIVE = "active"
    TESTING = "testing"
    BROKEN = "broken"
    FLIPPED = "flipped"
    ARCHIVED = "archived"


@dataclass
class SwingPoint:
    index: int
    price: Decimal
    timestamp: datetime
    is_high: bool  # True = swing high (resistance seed), False = swing low


@dataclass
class Sr15mLevel:
    """One clustered support or resistance zone on the 15m timeframe.

    ``price`` is the display level = touch-weighted median of source swings
    (reaction center after combining nearby candidates).

    ``zone_low`` / ``zone_high`` preserve the full merged band.
    """

    price: Decimal
    level_type: str  # "support" | "resistance"
    timeframe: str = "15m"
    touch_count: int = 1
    strength_score: Decimal = Decimal("0")
    status: LevelStatus = LevelStatus.ACTIVE
    first_detected_at: datetime | None = None
    last_touched_at: datetime | None = None
    volume_score: Decimal = Decimal("0")
    source_swing_count: int = 1
    source_prices: list[Decimal] = field(default_factory=list)
    flipped_from: str | None = None  # previous type after role flip
    zone_low: Decimal | None = None
    zone_high: Decimal | None = None

    @property
    def is_support(self) -> bool:
        return self.level_type == "support"

    @property
    def is_resistance(self) -> bool:
        return self.level_type == "resistance"

    @property
    def zone_span(self) -> Decimal:
        """Width of the zone band (0 when unset / single-point)."""
        lo = self.zone_low if self.zone_low is not None else self.price
        hi = self.zone_high if self.zone_high is not None else self.price
        return hi - lo
