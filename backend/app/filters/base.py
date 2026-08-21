from app.core.interfaces.filters import FilterContext, FilterResult, IFilterPlugin


class BaseFilter(IFilterPlugin):
    """Base filter that passes when disabled."""

    async def evaluate(self, context: FilterContext) -> FilterResult:
        if not context.filters_enabled.get(self.enabled_key, False):
            return FilterResult(passed=True, reason=f"{self.name} disabled")
        return await self._evaluate_enabled(context)

    async def _evaluate_enabled(self, context: FilterContext) -> FilterResult:
        raise NotImplementedError
