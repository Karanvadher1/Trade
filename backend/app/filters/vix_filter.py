from app.core.interfaces.filters import FilterContext, FilterResult
from app.filters.base import BaseFilter


class VIXFilter(BaseFilter):
    """Design stub — requires India VIX data feed."""

    name = "India VIX Filter"
    enabled_key = "vix"

    async def _evaluate_enabled(self, context: FilterContext) -> FilterResult:
        # Placeholder: CE trades prefer VIX below threshold
        return FilterResult(passed=True, reason="VIX data not yet integrated (stub)")
