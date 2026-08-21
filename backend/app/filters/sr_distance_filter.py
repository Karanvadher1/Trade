from decimal import Decimal

from app.core.interfaces.filters import FilterContext, FilterResult
from app.filters.base import BaseFilter


class SRDistanceFilter(BaseFilter):
    name = "S/R Distance Filter"
    enabled_key = "sr_distance"
    min_distance_points: Decimal = Decimal("20")

    async def _evaluate_enabled(self, context: FilterContext) -> FilterResult:
        if context.direction.value == "CE":
            distance = context.nifty_value - context.nearest_resistance
            passed = distance < -self.min_distance_points or distance > self.min_distance_points
            reason = f"CE entry {abs(distance):.2f} pts from resistance"
        else:
            distance = context.nearest_support - context.nifty_value
            passed = distance < -self.min_distance_points or distance > self.min_distance_points
            reason = f"PE entry {abs(distance):.2f} pts from support"

        return FilterResult(
            passed=passed,
            score_adjustment=5.0 if passed else -15.0,
            reason=reason,
        )
