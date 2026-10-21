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

    def test_option_red_setup_allows_trailing_tiny_doji(self):
        # 2 red + tiny GREEN doji — NIFTY CE rejects (opposite color).
        # Option CE still allows any tiny doji as a filler slot.
        candles = [
            make_candle(100, 95, high=102, low=94),
            make_candle(95, 90, high=96, low=89),
            make_candle(90, 90.5, high=100, low=80),  # green tiny doji
        ]
        nifty = self.analyzer.detect_red_setup(
            candles, "NIFTY", "3m", Direction.CE, AssetType.NIFTY
        )
        assert nifty.setup is None

        option = self.analyzer.detect_red_setup(
            candles, "NIFTY 24200 CE", "3m", Direction.CE, AssetType.OPTION
        )
        assert option.setup is not None
        assert option.setup.candle_count == 3
        assert option.setup.setup_high == max(c.high for c in candles)
        assert option.setup.setup_low == min(c.low for c in candles)

    def test_nifty_ce_accepts_tiny_red_doji_as_third_candle(self):
        """NIFTY CE: red doji still counts as red — body size irrelevant."""
        candles = [
            make_candle(100, 95, high=102, low=94),
            make_candle(95, 90, high=96, low=89),
            # Still red (close < open) with tiny body — counts for NIFTY CE.
            make_candle(90, 89.5, high=100, low=80),
        ]
        nifty = self.analyzer.detect_red_setup(
            candles, "NIFTY", "3m", Direction.CE, AssetType.NIFTY
        )
        assert nifty.setup is not None
        assert nifty.setup.candle_count == 3

        option = self.analyzer.detect_red_setup(
            candles, "NIFTY 24200 CE", "3m", Direction.CE, AssetType.OPTION
        )
        assert option.setup is not None
        assert option.setup.candle_count == 3

    def test_nifty_ce_rejects_green_or_flat_in_red_run(self):
        """Opposite color (green) or flat breaks CE — even if tiny doji."""
        red_a = make_candle(100, 95, high=102, low=94)
        red_b = make_candle(95, 90, high=96, low=89)
        green_doji = make_candle(90, 90.5, high=100, low=80)
        flat = make_candle(90, 90, high=100, low=80)

        for bad in (green_doji, flat):
            nifty = self.analyzer.detect_red_setup(
                [red_a, red_b, bad], "NIFTY", "3m", Direction.CE, AssetType.NIFTY
            )
            assert nifty.setup is None

    def test_nifty_pe_rejects_two_greens_only(self):
        candles = [
            make_candle(100, 105, high=106, low=99),
            make_candle(105, 110, high=111, low=104),
        ]
        nifty = self.analyzer.detect_green_setup(
            candles, "NIFTY", "3m", Direction.PE, AssetType.NIFTY
        )
        assert nifty.setup is None

    def test_nifty_pe_accepts_tiny_green_doji(self):
        candles = [
            make_candle(100, 105, high=106, low=99),
            make_candle(105, 110, high=111, low=104),
            make_candle(110, 110.4, high=120, low=100),  # green tiny doji
        ]
        nifty = self.analyzer.detect_green_setup(
            candles, "NIFTY", "3m", Direction.PE, AssetType.NIFTY
        )
        assert nifty.setup is not None
        assert nifty.setup.candle_count == 3

    def test_option_pe_doji_in_any_slot(self):
        # PE premiums use the long-premium (red) pattern, same as CE options.
        doji = make_candle(110, 109.5, high=120, low=100)  # ~2.5% body (red)
        red_a = make_candle(110, 105, high=111, low=104)
        red_b = make_candle(105, 100, high=106, low=99)

        for candles in (
            [red_a, doji, red_b],
            [red_a, red_b, doji],
            [doji, red_a, red_b],
        ):
            option = self.analyzer.detect_red_setup(
                candles, "NIFTY 24300 PE", "3m", Direction.PE, AssetType.OPTION
            )
            assert option.setup is not None, candles
            assert option.setup.candle_count == 3

        # NIFTY PE: green doji OK; red doji (opposite) breaks the green run.
        green_a = make_candle(100, 105, high=106, low=99)
        green_b = make_candle(105, 110, high=111, low=104)
        red_doji = make_candle(110, 109.5, high=120, low=100)
        for candles in (
            [green_a, red_doji, green_b],
            [green_a, green_b, red_doji],
            [red_doji, green_a, green_b],
        ):
            nifty = self.analyzer.detect_green_setup(
                candles, "NIFTY", "3m", Direction.PE, AssetType.NIFTY
            )
            assert nifty.setup is None

        # Same-color green doji in the PE run is fine.
        green_doji = make_candle(110, 110.4, high=120, low=100)
        for candles in (
            [green_a, green_doji, green_b],
            [green_a, green_b, green_doji],
            [green_doji, green_a, green_b],
        ):
            nifty = self.analyzer.detect_green_setup(
                candles, "NIFTY", "3m", Direction.PE, AssetType.NIFTY
            )
            assert nifty.setup is not None, candles
            assert nifty.setup.candle_count == 3
    def test_option_rejects_large_body_as_doji(self):
        # Opposite-color candle with body_ratio > 10% does not count.
        candles = [
            make_candle(100, 95, high=102, low=94),
            make_candle(95, 90, high=96, low=89),
            make_candle(90, 95, high=96, low=89),  # green body 5 / range 7 ≈ 71%
        ]
        option = self.analyzer.detect_red_setup(
            candles, "NIFTY 24200 CE", "3m", Direction.CE, AssetType.OPTION
        )
        assert option.setup is None

    def test_option_rejects_single_color_plus_two_dojis(self):
        # Need at least 2 true color candles (flat dojis don't count as red).
        candles = [
            make_candle(100, 100, high=110, low=90),  # flat doji
            make_candle(100, 100, high=110, low=90),  # flat doji
            make_candle(105, 100, high=106, low=99),  # one red
        ]
        option = self.analyzer.detect_red_setup(
            candles, "NIFTY 24300 PE", "3m", Direction.PE, AssetType.OPTION
        )
        assert option.setup is None
