"""Per-underlying StrategyEngine map — primary NIFTY today; add engines as underlyings grow."""

from __future__ import annotations

from app.core.domain.underlying import Underlying
from app.services.strategy_engine import StrategyEngine
from app.services.underlying_registry import UnderlyingRegistry


class StrategyEngineHub:
    """Keyed strategy engines so multi-instrument can share one monitor later."""

    def __init__(self, registry: UnderlyingRegistry) -> None:
        self._registry = registry
        self._engines: dict[str, StrategyEngine] = {}

    def register(self, underlying: Underlying, engine: StrategyEngine) -> StrategyEngine:
        self._engines[underlying.id] = engine
        return engine

    def get(self, underlying_id: str) -> StrategyEngine:
        try:
            return self._engines[underlying_id]
        except KeyError as exc:
            raise KeyError(f"No strategy engine for underlying {underlying_id!r}") from exc

    def primary(self) -> StrategyEngine:
        return self.get(self._registry.primary().id)

    def get_or_none(self, underlying_id: str) -> StrategyEngine | None:
        return self._engines.get(underlying_id)

    def all(self) -> list[StrategyEngine]:
        return list(self._engines.values())
