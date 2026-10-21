from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction
from app.core.interfaces.strategy import ConfirmationResult, SetupResult


def is_strict_red(candle: Candle) -> bool:
    """NIFTY CE color: any red candle counts, including red dojis.

    Opposite color (green) or flat (open == close) breaks the CE run.
    Tiny body size does not matter — color does.
    """
    return bool(candle.is_red)


def is_strict_green(candle: Candle) -> bool:
    """NIFTY PE color: any green candle counts, including green dojis.

    Opposite color (red) or flat (open == close) breaks the PE run.
    Tiny body size does not matter — color does.
    """
    return bool(candle.is_green)


def count_consecutive(candles: list[Candle], predicate) -> int:
    count = 0
    for candle in reversed(candles):
        if predicate(candle):
            count += 1
        else:
            break
    return count


def count_option_color_run(
    candles: list[Candle],
    predicate,
    *,
    min_color: int = 2,
    min_total: int = 3,
) -> int:
    """Trailing option run: same-color candles + tiny dojis in any position.

    Valid long-premium examples (red): red-doji-red, red-red-doji, doji-red-red.
    Requires at least ``min_color`` true color candles and ``min_total`` length.
    Returns run length, or 0 if invalid.

    Doji slots are OPTION-only — never used for NIFTY underlying setups.
    """
    total = 0
    color_count = 0
    for candle in reversed(candles):
        if predicate(candle):
            total += 1
            color_count += 1
        elif candle.is_tiny_doji:
            total += 1
        else:
            break

    if total >= min_total and color_count >= min_color:
        return total
    return 0


class CandleAnalyzer:
    MIN_SETUP_CANDLES = 3
    # Option doji rule: at least 2 true same-color candles inside the run.
    MIN_OPTION_COLOR_CANDLES = 2

    def detect_red_setup(
        self,
        candles: list[Candle],
        symbol: str,
        timeframe: str,
        direction: Direction,
        asset_type: AssetType,
        instrument_key: str | None = None,
    ) -> SetupResult:
        if len(candles) < self.MIN_SETUP_CANDLES:
            return SetupResult(setup=None, reason="Insufficient candles")

        if asset_type == AssetType.OPTION:
            consecutive = count_option_color_run(
                candles,
                lambda c: c.is_red,
                min_color=self.MIN_OPTION_COLOR_CANDLES,
                min_total=self.MIN_SETUP_CANDLES,
            )
            fail_reason = (
                "No option red run (need 2+ red + tiny dojis allowed in any slot)"
            )
        else:
            # NIFTY CE: 3+ consecutive reds — red dojis count; green/flat break the run.
            consecutive = count_consecutive(candles, is_strict_red)
            fail_reason = "No 3+ consecutive red candles (NIFTY)"

        if consecutive < self.MIN_SETUP_CANDLES:
            return SetupResult(setup=None, reason=fail_reason)

        subset = candles[-consecutive:]
        setup = TradeSetup(
            direction=direction,
            asset_type=asset_type,
            symbol=symbol,
            instrument_key=instrument_key,
            timeframe=timeframe,
            setup_high=max(c.high for c in subset),
            setup_low=min(c.low for c in subset),
            candle_count=consecutive,
        )
        return SetupResult(setup=setup, reason="Red setup detected")

    def detect_green_setup(
        self,
        candles: list[Candle],
        symbol: str,
        timeframe: str,
        direction: Direction,
        asset_type: AssetType,
        instrument_key: str | None = None,
    ) -> SetupResult:
        if len(candles) < self.MIN_SETUP_CANDLES:
            return SetupResult(setup=None, reason="Insufficient candles")

        if asset_type == AssetType.OPTION:
            consecutive = count_option_color_run(
                candles,
                lambda c: c.is_green,
                min_color=self.MIN_OPTION_COLOR_CANDLES,
                min_total=self.MIN_SETUP_CANDLES,
            )
            fail_reason = (
                "No option green run (need 2+ green + tiny dojis allowed in any slot)"
            )
        else:
            # NIFTY PE: 3+ consecutive greens — green dojis count; red/flat break the run.
            consecutive = count_consecutive(candles, is_strict_green)
            fail_reason = "No 3+ consecutive green candles (NIFTY)"

        if consecutive < self.MIN_SETUP_CANDLES:
            return SetupResult(setup=None, reason=fail_reason)

        subset = candles[-consecutive:]
        setup = TradeSetup(
            direction=direction,
            asset_type=asset_type,
            symbol=symbol,
            instrument_key=instrument_key,
            timeframe=timeframe,
            setup_high=max(c.high for c in subset),
            setup_low=min(c.low for c in subset),
            candle_count=consecutive,
        )
        return SetupResult(setup=setup, reason="Green setup detected")

    def check_ce_breakout(self, candle: Candle, setup: TradeSetup) -> ConfirmationResult:
        if candle.close > setup.setup_high:
            magnitude = (candle.close - setup.setup_high) / setup.setup_high * Decimal("100")
            return ConfirmationResult(
                confirmed=True,
                reason=f"CE breakout above {setup.setup_high} by {magnitude:.2f}%",
            )
        return ConfirmationResult(confirmed=False, reason="No CE breakout")

    def check_pe_breakout(self, candle: Candle, setup: TradeSetup) -> ConfirmationResult:
        if candle.close < setup.setup_low:
            magnitude = (setup.setup_low - candle.close) / setup.setup_low * Decimal("100")
            return ConfirmationResult(
                confirmed=True,
                reason=f"PE breakout below {setup.setup_low} by {magnitude:.2f}%",
            )
        return ConfirmationResult(confirmed=False, reason="No PE breakout")
