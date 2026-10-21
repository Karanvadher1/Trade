from app.core.domain.entities.candle import Candle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction
from app.core.interfaces.strategy import ConfirmationResult, IConfirmationChecker, ISetupDetector, SetupResult
from app.strategy.candle_analyzer import CandleAnalyzer


class PESetupDetector(ISetupDetector):
    direction = Direction.PE

    def __init__(self, analyzer: CandleAnalyzer | None = None) -> None:
        self._analyzer = analyzer or CandleAnalyzer()

    def detect_setup(self, candles: list[Candle], symbol: str, timeframe: str) -> SetupResult:
        # NIFTY PE: green consolidation → break below.
        # PE *premium* (long put): same as CE premium — red run → break above.
        asset_type = AssetType.NIFTY if symbol == "NIFTY" else AssetType.OPTION
        if asset_type == AssetType.OPTION:
            return self._analyzer.detect_red_setup(
                candles=candles,
                symbol=symbol,
                timeframe=timeframe,
                direction=Direction.PE,
                asset_type=AssetType.OPTION,
            )
        return self._analyzer.detect_green_setup(
            candles=candles,
            symbol=symbol,
            timeframe=timeframe,
            direction=Direction.PE,
            asset_type=AssetType.NIFTY,
        )


class PEConfirmationChecker(IConfirmationChecker):
    direction = Direction.PE

    def __init__(self, analyzer: CandleAnalyzer | None = None) -> None:
        self._analyzer = analyzer or CandleAnalyzer()

    def check_breakout(self, candle: Candle, setup: TradeSetup) -> ConfirmationResult:
        if setup.asset_type == AssetType.OPTION:
            return self._analyzer.check_ce_breakout(candle, setup)
        return self._analyzer.check_pe_breakout(candle, setup)
