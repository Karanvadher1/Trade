"""In-process pattern registry. Register providers at import / startup."""

from __future__ import annotations

from typing import Iterable

from app.services.chart_patterns.base import PatternMeta, PatternProvider

_REGISTRY: "PatternRegistry | None" = None


class PatternRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, PatternProvider] = {}

    def register(self, provider: PatternProvider) -> None:
        meta = provider.get_meta()
        self._providers[meta.key] = provider

    def get(self, key: str) -> PatternProvider | None:
        return self._providers.get(key)

    def list_active(self) -> list[PatternMeta]:
        return [p.get_meta() for p in self._providers.values() if p.get_meta().is_active]

    def keys(self) -> Iterable[str]:
        return self._providers.keys()


def get_pattern_registry() -> PatternRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = PatternRegistry()
        _register_defaults(_REGISTRY)
    return _REGISTRY


def _register_defaults(registry: PatternRegistry) -> None:
    from app.services.chart_patterns.providers.consolidation import ConsolidationPatternProvider

    registry.register(ConsolidationPatternProvider())
