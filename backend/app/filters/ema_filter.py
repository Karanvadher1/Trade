from decimal import Decimal

from app.core.interfaces.filters import FilterContext, FilterResult
from app.filters.base import BaseFilter


def compute_ema(prices: list[Decimal], period: int = 20) -> Decimal | None:
    if len(prices) < period:
        return None
    multiplier = Decimal("2") / Decimal(str(period + 1))
    ema = sum(prices[:period]) / period
    for price in prices[period:]:
        ema = (price - ema) * multiplier + ema
    return ema


class EMATrendFilter(BaseFilter):
    name = "EMA Trend Filter"
    enabled_key = "ema"

    async def _evaluate_enabled(self, context: FilterContext) -> FilterResult:
        closes = [c.close for c in context.nifty_candles]
        ema = compute_ema(closes)
        if ema is None:
            return FilterResult(passed=False, reason="Insufficient data for EMA")

        if context.direction.value == "CE":
            passed = context.nifty_value > ema
        else:
            passed = context.nifty_value < ema

        return FilterResult(
            passed=passed,
            score_adjustment=5.0 if passed else -10.0,
            reason=f"EMA20={ema:.2f}, trend {'aligned' if passed else 'against'}",
        )
