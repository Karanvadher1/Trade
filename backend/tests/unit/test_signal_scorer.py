from datetime import datetime
from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction
from app.core.interfaces.strategy import SignalContext
from app.strategy.signal_scorer import SignalScorer


def make_setup(candle_count: int = 3) -> TradeSetup:
    return TradeSetup(
        direction=Direction.CE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="3m",
        setup_high=Decimal("25150"),
        setup_low=Decimal("25050"),
        candle_count=candle_count,
    )


class TestSignalScorer:
    def setup_method(self):
        self.scorer = SignalScorer()

    def test_score_within_bounds(self):
        candles = [
            Candle("NIFTY", "3m", datetime.utcnow(), Decimal("25100"), Decimal("25150"), Decimal("25080"), Decimal("25140"), 5000)
            for _ in range(20)
        ]
        context = SignalContext(
            nifty_candles=candles,
            option_candles=[],
            nifty_setup=make_setup(4),
            option_setup=make_setup(3),
            nifty_value=Decimal("25140"),
            option_symbol="NIFTY25JUN25050CE",
            instrument_key="test",
            option_premium=Decimal("185"),
            nearest_support=Decimal("25080"),
            nearest_resistance=Decimal("25200"),
            timeframe="3m",
        )
        score = self.scorer.score(context)
        assert Decimal("0") <= score <= Decimal("100")
