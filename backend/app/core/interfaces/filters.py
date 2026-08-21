from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import Direction


@dataclass
class FilterContext:
    direction: Direction
    nifty_candles: list[Candle]
    option_candles: list[Candle]
    nifty_setup: TradeSetup
    option_setup: TradeSetup
    nifty_value: Decimal
    nearest_support: Decimal
    nearest_resistance: Decimal
    filters_enabled: dict[str, bool] = field(default_factory=dict)


@dataclass
class FilterResult:
    passed: bool
    score_adjustment: float = 0.0
    reason: str = ""


@dataclass
class ChainResult:
    passed: bool
    total_score_adjustment: float = 0.0
    results: list[FilterResult] = field(default_factory=list)


class IFilterPlugin(ABC):
    name: str
    enabled_key: str

    @abstractmethod
    async def evaluate(self, context: FilterContext) -> FilterResult: ...
