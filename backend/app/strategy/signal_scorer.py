from decimal import Decimal

from app.core.interfaces.strategy import ISignalScorer, SignalContext


class SignalScorer(ISignalScorer):
    def score(self, context: SignalContext) -> Decimal:
        score = Decimal("50")

        if context.nifty_setup:
            extra_candles = max(0, context.nifty_setup.candle_count - 3)
            score += Decimal(str(min(extra_candles * 3, 15)))

        if context.option_setup:
            extra_candles = max(0, context.option_setup.candle_count - 3)
            score += Decimal(str(min(extra_candles * 2, 10)))

        if context.nifty_candles and context.nifty_setup:
            last = context.nifty_candles[-1]
            if context.nifty_setup.direction.value == "CE":
                breakout_pct = (last.close - context.nifty_setup.setup_high) / context.nifty_setup.setup_high
            else:
                breakout_pct = (context.nifty_setup.setup_low - last.close) / context.nifty_setup.setup_low
            score += Decimal(str(min(float(breakout_pct) * 1000, 20)))

        if context.nifty_candles:
            volumes = [c.volume for c in context.nifty_candles[-20:]]
            if volumes:
                avg_vol = sum(volumes) / len(volumes)
                if avg_vol > 0:
                    vol_ratio = context.nifty_candles[-1].volume / avg_vol
                    score += Decimal(str(min(vol_ratio * 5, 15)))

        if context.nearest_support and context.nearest_resistance:
            range_size = context.nearest_resistance - context.nearest_support
            if range_size > 0:
                if context.nifty_setup and context.nifty_setup.direction.value == "CE":
                    dist = context.nifty_value - context.nearest_support
                else:
                    dist = context.nearest_resistance - context.nifty_value
                favorability = dist / range_size
                score += Decimal(str(min(float(favorability) * 15, 15)))

        return min(max(score, Decimal("0")), Decimal("100"))
