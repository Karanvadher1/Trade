from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction
from app.core.interfaces.strategy import ConfirmationResult, SetupResult


def count_consecutive(candles: list[Candle], predicate) -> int:
    count = 0
    for candle in reversed(candles):
        if predicate(candle):
            count += 1
        else:
            break
    return count


class CandleAnalyzer:
    MIN_SETUP_CANDLES = 3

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

        consecutive = count_consecutive(candles, lambda c: c.is_red)
        if consecutive < self.MIN_SETUP_CANDLES:
            return SetupResult(setup=None, reason="No 3+ consecutive red candles")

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

        consecutive = count_consecutive(candles, lambda c: c.is_green)
        if consecutive < self.MIN_SETUP_CANDLES:
            return SetupResult(setup=None, reason="No 3+ consecutive green candles")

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
