from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from app.core.domain.enums import LevelScope, LevelType


_SUPPORT_TYPES = {
    LevelType.SUPPORT,
    LevelType.STRONG_SUPPORT,
    LevelType.WEAK_SUPPORT,
}
_RESISTANCE_TYPES = {
    LevelType.RESISTANCE,
    LevelType.STRONG_RESISTANCE,
    LevelType.WEAK_RESISTANCE,
}
_STRONG_TYPES = {
    LevelType.STRONG_SUPPORT,
    LevelType.STRONG_RESISTANCE,
}


@dataclass(frozen=True)
class SupportResistanceLevel:
    symbol: str
    level_type: LevelType
    price: Decimal
    touch_count: int
    volume_score: Decimal
    scope: LevelScope = LevelScope.GLOBAL
    strength: Decimal = Decimal("0")
    swing_type: str | None = None
    source_data_timeframe: str | None = None
    calculation_version: str | None = None
    period_start: datetime | None = None
    period_end: datetime | None = None
    active_from: datetime | None = None
    active_until: datetime | None = None
    id: int | None = None

    @property
    def is_support(self) -> bool:
        return self.level_type in _SUPPORT_TYPES

    @property
    def is_resistance(self) -> bool:
        return self.level_type in _RESISTANCE_TYPES

    @property
    def is_strong(self) -> bool:
        if self.level_type in _STRONG_TYPES:
            return True
        if self.scope == LevelScope.GLOBAL:
            return True
        return self.strength >= Decimal("50") or self.touch_count >= 3

    @property
    def chart_label(self) -> str:
        if self.scope == LevelScope.GLOBAL:
            return "GS" if self.is_support else "GR"
        return "LS" if self.is_support else "LR"
