from decimal import Decimal

from app.core.interfaces.filters import FilterContext, FilterResult
from app.filters.base import BaseFilter


class ATRFilter(BaseFilter):
    name = "ATR Filter"
    enabled_key = "atr"

    async def _evaluate_enabled(self, context: FilterContext) -> FilterResult:
        candles = context.nifty_candles[-14:]
        if len(candles) < 2:
            return FilterResult(passed=False, reason="Insufficient data for ATR")

        true_ranges = []
        for i in range(1, len(candles)):
            tr = max(
                candles[i].high - candles[i].low,
                abs(candles[i].high - candles[i - 1].close),
                abs(candles[i].low - candles[i - 1].close),
            )
            true_ranges.append(tr)

        atr = sum(true_ranges) / len(true_ranges)
        last = candles[-1]
        breakout_size = abs(last.close - last.open)
        passed = breakout_size > atr * Decimal("0.5")

        return FilterResult(
            passed=passed,
            score_adjustment=5.0 if passed else -5.0,
            reason=f"Breakout {breakout_size:.2f} vs ATR*0.5 {atr * Decimal('0.5'):.2f}",
        )
