from decimal import Decimal

from app.core.domain.enums import Direction
from app.core.interfaces.filters import FilterContext, FilterResult
from app.filters.base import BaseFilter


class SRDistanceFilter(BaseFilter):
    """Blocks CE/PE when setup completion is too close to opposing S/R (< min gap)."""

    name = "S/R Distance Filter"
    enabled_key = "sr_distance"

    async def _evaluate_enabled(self, context: FilterContext) -> FilterResult:
        from app.api.v1.trade_helpers import sr_min_setup_sr_gap_points

        min_gap = Decimal(str(sr_min_setup_sr_gap_points()))

        if context.direction == Direction.CE:
            completion = context.nifty_setup.setup_high
            level_price = context.nearest_resistance
            gap = level_price - completion
            label = "resistance"
        else:
            completion = context.nifty_setup.setup_low
            level_price = context.nearest_support
            gap = completion - level_price
            label = "support"

        if gap >= min_gap:
            return FilterResult(
                passed=True,
                score_adjustment=5.0,
                reason=(
                    f"setup completion {completion} → {label} {level_price} "
                    f"gap={gap} pts (≥{min_gap})"
                ),
            )
        return FilterResult(
            passed=False,
            score_adjustment=-15.0,
            reason=(
                f"setup completion {completion} → {label} {level_price} "
                f"gap={gap} pts (<{min_gap} required)"
            ),
        )
