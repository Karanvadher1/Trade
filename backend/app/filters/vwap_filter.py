from decimal import Decimal

from app.core.interfaces.filters import FilterContext, FilterResult
from app.filters.base import BaseFilter


class VWAPFilter(BaseFilter):
    name = "VWAP Filter"
    enabled_key = "vwap"

    async def _evaluate_enabled(self, context: FilterContext) -> FilterResult:
        candles = context.nifty_candles[-20:]
        if not candles:
            return FilterResult(passed=False, reason="Insufficient data for VWAP")

        total_pv = sum(
            (c.high + c.low + c.close) / Decimal("3") * c.volume for c in candles
        )
        total_vol = sum(c.volume for c in candles)
        if total_vol == 0:
            return FilterResult(passed=True, reason="No volume data")

        vwap = total_pv / total_vol
        if context.direction.value == "CE":
            passed = context.nifty_value > vwap
            reason = f"NIFTY {context.nifty_value} {'>' if passed else '<='} VWAP {vwap:.2f}"
        else:
            passed = context.nifty_value < vwap
            reason = f"NIFTY {context.nifty_value} {'<' if passed else '>='} VWAP {vwap:.2f}"

        return FilterResult(passed=passed, score_adjustment=5.0 if passed else -10.0, reason=reason)
