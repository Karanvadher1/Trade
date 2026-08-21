from app.core.interfaces.filters import FilterContext, FilterResult
from app.filters.base import BaseFilter


class VolumeFilter(BaseFilter):
    name = "Volume Filter"
    enabled_key = "volume"

    async def _evaluate_enabled(self, context: FilterContext) -> FilterResult:
        candles = context.nifty_candles
        if len(candles) < 2:
            return FilterResult(passed=False, reason="Insufficient volume data")

        last_vol = candles[-1].volume
        avg_vol = sum(c.volume for c in candles[-20:]) / min(len(candles), 20)
        passed = last_vol > avg_vol * 1.5 if avg_vol > 0 else False

        return FilterResult(
            passed=passed,
            score_adjustment=8.0 if passed else -5.0,
            reason=f"Breakout vol {last_vol} vs avg {avg_vol:.0f}",
        )
