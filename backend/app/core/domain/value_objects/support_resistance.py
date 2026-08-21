from dataclasses import dataclass
from decimal import Decimal

from app.core.domain.enums import LevelType


@dataclass(frozen=True)
class SupportResistanceLevel:
    symbol: str
    level_type: LevelType
    price: Decimal
    touch_count: int
    volume_score: Decimal

    @property
    def is_support(self) -> bool:
        return self.level_type in (LevelType.STRONG_SUPPORT, LevelType.WEAK_SUPPORT)

    @property
    def is_resistance(self) -> bool:
        return self.level_type in (LevelType.STRONG_RESISTANCE, LevelType.WEAK_RESISTANCE)

    @property
    def is_strong(self) -> bool:
        return self.level_type in (LevelType.STRONG_SUPPORT, LevelType.STRONG_RESISTANCE)
