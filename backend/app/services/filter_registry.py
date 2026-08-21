from app.core.interfaces.filters import ChainResult, FilterContext, IFilterPlugin


class FilterRegistry:
    def __init__(self) -> None:
        self._plugins: list[IFilterPlugin] = []

    def register(self, plugin: IFilterPlugin) -> None:
        self._plugins.append(plugin)

    def get_plugins(self) -> list[IFilterPlugin]:
        return list(self._plugins)

    async def run_chain(self, context: FilterContext) -> ChainResult:
        results = []
        total_adjustment = 0.0
        all_passed = True

        from app.core.interfaces.filters import FilterResult

        for plugin in self._plugins:
            enabled = context.filters_enabled.get(plugin.enabled_key, False)
            if not enabled:
                results.append(FilterResult(passed=True, reason=f"{plugin.name} disabled"))
                continue

            result = await plugin.evaluate(context)
            results.append(result)
            total_adjustment += result.score_adjustment
            if not result.passed:
                all_passed = False

        return ChainResult(
            passed=all_passed,
            total_score_adjustment=total_adjustment,
            results=results,
        )
