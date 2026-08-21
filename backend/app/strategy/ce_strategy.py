from app.core.domain.entities.candle import Candle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction
from app.core.interfaces.strategy import ConfirmationResult, IConfirmationChecker, ISetupDetector, SetupResult
from app.strategy.candle_analyzer import CandleAnalyzer


class CESetupDetector(ISetupDetector):
    direction = Direction.CE

    def __init__(self, analyzer: CandleAnalyzer | None = None) -> None:
        self._analyzer = analyzer or CandleAnalyzer()

    def detect_setup(self, candles: list[Candle], symbol: str, timeframe: str) -> SetupResult:
        return self._analyzer.detect_red_setup(
            candles=candles,
            symbol=symbol,
            timeframe=timeframe,
            direction=Direction.CE,
            asset_type=AssetType.NIFTY if symbol == "NIFTY" else AssetType.OPTION,
        )


class CEConfirmationChecker(IConfirmationChecker):
    direction = Direction.CE

    def __init__(self, analyzer: CandleAnalyzer | None = None) -> None:
        self._analyzer = analyzer or CandleAnalyzer()

    def check_breakout(self, candle: Candle, setup: TradeSetup) -> ConfirmationResult:
        return self._analyzer.check_ce_breakout(candle, setup)
