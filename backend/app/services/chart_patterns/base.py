"""Pattern provider abstraction for the Chart Patterns screener."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class PatternMeta:
    key: str
    name: str
    description: str = ""
    supported_timeframes: tuple[str, ...] = ()
    is_active: bool = True


@dataclass
class PatternDetectionResult:
    """Normalized detection output shared across pattern providers."""

    matched: bool
    score: float
    timeframe: str
    pattern_data: dict[str, Any] = field(default_factory=dict)
    candle_timestamp: datetime | None = None
    valid_until: datetime | None = None
    algorithm_version: str = "1"
    reason: str | None = None


class PatternProvider(ABC):
    """Implement and register to add a new chart pattern to the screener."""

    @abstractmethod
    def get_meta(self) -> PatternMeta:
        ...

    def get_pattern_key(self) -> str:
        return self.get_meta().key

    def get_pattern_name(self) -> str:
        return self.get_meta().name

    def get_supported_timeframes(self) -> tuple[str, ...]:
        return self.get_meta().supported_timeframes

    @abstractmethod
    async def list_results(
        self,
        *,
        timeframe: str | None = None,
        market_cap_min: float | None = None,
        market_cap_max: float | None = None,
        page: int = 1,
        per_page: int = 50,
        sort_by: str = "score",
        sort_dir: str = "desc",
    ) -> dict[str, Any]:
        """Return paginated screener rows (already computed / cached)."""

    @abstractmethod
    async def get_result(
        self,
        equity_id: Any,
        timeframe: str | None = None,
    ) -> dict[str, Any] | None:
        ...
