from datetime import datetime
from decimal import Decimal

import pytest

from app.core.domain.entities.candle import Candle
from app.core.domain.enums import AssetType, Direction
from app.strategy.candle_analyzer import CandleAnalyzer


def make_candle(open_: float, close: float, high: float | None = None, low: float | None = None) -> Candle:
    return Candle(
        symbol="NIFTY",
        timeframe="3m",
        timestamp=datetime.utcnow(),
        open=Decimal(str(open_)),
        high=Decimal(str(high or max(open_, close) + 5)),
        low=Decimal(str(low or min(open_, close) - 5)),
        close=Decimal(str(close)),
        volume=1000,
    )


class TestCandleAnalyzer:
    def setup_method(self):
        self.analyzer = CandleAnalyzer()

    def test_detect_red_setup_with_3_candles(self):
        candles = [
            make_candle(100, 95),
            make_candle(95, 90),
            make_candle(90, 85),
        ]
        result = self.analyzer.detect_red_setup(
            candles, "NIFTY", "3m", Direction.CE, AssetType.NIFTY
        )
        assert result.setup is not None
        assert result.setup.candle_count == 3
        assert result.setup.setup_high == max(c.high for c in candles)
        assert result.setup.setup_low == min(c.low for c in candles)

    def test_no_setup_with_only_2_red_candles(self):
        candles = [make_candle(100, 95), make_candle(95, 90)]
        result = self.analyzer.detect_red_setup(
            candles, "NIFTY", "3m", Direction.CE, AssetType.NIFTY
        )
        assert result.setup is None

    def test_detect_green_setup_with_4_candles(self):
        candles = [
            make_candle(100, 105),
            make_candle(105, 110),
            make_candle(110, 115),
            make_candle(115, 120),
        ]
        result = self.analyzer.detect_green_setup(
            candles, "NIFTY", "3m", Direction.PE, AssetType.NIFTY
        )
        assert result.setup is not None
        assert result.setup.candle_count == 4

    def test_ce_breakout_confirmation(self):
        candles = [
            make_candle(100, 95, high=105, low=94),
            make_candle(95, 90, high=100, low=89),
            make_candle(90, 85, high=95, low=84),
        ]
        setup_result = self.analyzer.detect_red_setup(
            candles, "NIFTY", "3m", Direction.CE, AssetType.NIFTY
        )
        breakout_candle = make_candle(85, 106, high=107, low=84)
        conf = self.analyzer.check_ce_breakout(breakout_candle, setup_result.setup)
        assert conf.confirmed is True

    def test_ce_no_breakout(self):
        candles = [make_candle(100, 95), make_candle(95, 90), make_candle(90, 85)]
        setup_result = self.analyzer.detect_red_setup(
            candles, "NIFTY", "3m", Direction.CE, AssetType.NIFTY
        )
        no_breakout = make_candle(85, 88)
        conf = self.analyzer.check_ce_breakout(no_breakout, setup_result.setup)
        assert conf.confirmed is False

    def test_pe_breakout_confirmation(self):
        candles = [
            make_candle(100, 105, high=106, low=99),
            make_candle(105, 110, high=111, low=104),
            make_candle(110, 115, high=116, low=109),
        ]
        setup_result = self.analyzer.detect_green_setup(
            candles, "NIFTY", "3m", Direction.PE, AssetType.NIFTY
        )
        breakout_candle = make_candle(115, 98, high=116, low=97)
        conf = self.analyzer.check_pe_breakout(breakout_candle, setup_result.setup)
        assert conf.confirmed is True
