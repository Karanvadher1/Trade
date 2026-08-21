from app.core.interfaces.filters import FilterContext, FilterResult
from app.filters.base import BaseFilter


class MarketBreadthFilter(BaseFilter):
    """Design stub — requires external breadth data feed."""

    name = "Market Breadth Filter"
    enabled_key = "breadth"

    async def _evaluate_enabled(self, context: FilterContext) -> FilterResult:
        # Placeholder: integrate NIFTY advance/decline ratio when data source available
        return FilterResult(passed=True, reason="Breadth data not yet integrated (stub)")
