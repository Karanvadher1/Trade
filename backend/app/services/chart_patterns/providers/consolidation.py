"""Consolidation pattern provider — wraps existing detector/results, no rewrite."""

from __future__ import annotations

from typing import Any

from app.services.chart_patterns.base import PatternMeta, PatternProvider
from app.services.consolidation.defaults import SUPPORTED_TIMEFRAMES


class ConsolidationPatternProvider(PatternProvider):
    """Delegates list/detail to ConsolidationResultRepository via injected scanner."""

    ALGORITHM_VERSION = "consolidation-v1"

    def __init__(self, scanner_factory=None) -> None:
        self._scanner_factory = scanner_factory
        self._scanner = None

    def bind(self, scanner) -> "ConsolidationPatternProvider":
        """Bind a live scanner for the current request/session."""
        bound = ConsolidationPatternProvider(self._scanner_factory)
        bound._scanner = scanner
        return bound

    def get_meta(self) -> PatternMeta:
        return PatternMeta(
            key="consolidation",
            name="Consolidation",
            description="Range compression with support/resistance quality scoring",
            supported_timeframes=SUPPORTED_TIMEFRAMES,
            is_active=True,
        )

    def _require_scanner(self):
        if self._scanner is None:
            raise RuntimeError("ConsolidationPatternProvider requires bind(scanner)")
        return self._scanner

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
        scanner = self._require_scanner()
        payload = await scanner.results.list_results(
            timeframe=timeframe,
            consolidating_only=True,
            market_cap_min=market_cap_min,
            market_cap_max=market_cap_max,
            sort_by=sort_by,
            sort_dir=sort_dir,
            page=page,
            per_page=per_page,
        )
        for row in payload["data"]:
            row["pattern_key"] = "consolidation"
            row["pattern_name"] = "Consolidation"
            price = row.get("current_price")
            support = row.get("support")
            resistance = row.get("resistance")
            dist = None
            if price is not None:
                candidates = []
                if support is not None:
                    candidates.append(abs(price - support))
                if resistance is not None:
                    candidates.append(abs(resistance - price))
                if candidates:
                    dist = min(candidates)
            row["level_distance"] = dist
        return payload

    async def get_result(
        self,
        equity_id: Any,
        timeframe: str | None = None,
    ) -> dict[str, Any] | None:
        scanner = self._require_scanner()
        detail = await scanner.results.get_detail(equity_id, timeframe)
        if detail:
            detail["pattern_key"] = "consolidation"
            detail["pattern_name"] = "Consolidation"
        return detail
