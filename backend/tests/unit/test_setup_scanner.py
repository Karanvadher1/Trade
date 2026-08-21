from datetime import datetime, timedelta
from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction, SetupStatus
from app.services.setup_scanner import (
    latest_candle_grounded_setups,
    latest_setup_per_direction,
    setup_candle_subset,
)


def make_candle(
    ts: datetime,
    open_: float,
    close: float,
    *,
    high: float | None = None,
    low: float | None = None,
) -> Candle:
    return Candle(
        symbol="NIFTY",
        timeframe="3m",
        timestamp=ts,
        open=Decimal(str(open_)),
        high=Decimal(str(high if high is not None else max(open_, close) + 1)),
        low=Decimal(str(low if low is not None else min(open_, close) - 1)),
        close=Decimal(str(close)),
        volume=1000,
    )


def make_pe_setup(high: float, low: float, candle_count: int = 4) -> TradeSetup:
    return TradeSetup(
        direction=Direction.PE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="3m",
        setup_high=Decimal(str(high)),
        setup_low=Decimal(str(low)),
        candle_count=candle_count,
        status=SetupStatus.CONFIRMED,
    )


class TestSetupCandleSubset:
    def test_includes_all_consecutive_greens_before_breakout(self):
        """4 greens → pause → breakout should include all 4 setup candles."""
        base = datetime(2026, 6, 9, 8, 0, 0)
        candles = [
            make_candle(base, 100, 105),  # green 1
            make_candle(base + timedelta(minutes=3), 105, 110),  # green 2
            make_candle(base + timedelta(minutes=6), 110, 115),  # green 3
            make_candle(base + timedelta(minutes=9), 115, 120),  # green 4
            make_candle(base + timedelta(minutes=12), 120, 115),  # red (no breakout)
            make_candle(base + timedelta(minutes=15), 115, 118),  # green (not setup)
            make_candle(base + timedelta(minutes=18), 118, 80, low=79),  # red breakout
        ]
        setup = make_pe_setup(
            high=max(float(c.high) for c in candles[:4]),
            low=min(float(c.low) for c in candles[:4]),
            candle_count=4,
        )

        subset = setup_candle_subset(candles, setup)

        assert len(subset) == 4
        assert subset[0].timestamp == candles[0].timestamp
        assert subset[-1].timestamp == candles[3].timestamp

    def test_three_reds_only_when_fourth_is_different_color(self):
        base = datetime(2026, 6, 9, 8, 0, 0)
        candles = [
            make_candle(base, 110, 105, high=109, low=104),
            make_candle(base + timedelta(minutes=3), 105, 100, high=106, low=99),
            make_candle(base + timedelta(minutes=6), 100, 95, high=101, low=94),
            make_candle(base + timedelta(minutes=9), 95, 100),  # green breaks run
            make_candle(base + timedelta(minutes=12), 100, 110, high=111),
        ]
        setup = TradeSetup(
            direction=Direction.CE,
            asset_type=AssetType.NIFTY,
            symbol="NIFTY",
            timeframe="3m",
            setup_high=Decimal("109"),
            setup_low=Decimal("94"),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
        )

        subset = setup_candle_subset(candles, setup)

        assert len(subset) == 3
        assert subset[0].timestamp == candles[0].timestamp

    def test_stale_high_low_returns_empty_not_wrong_run(self):
        """Orphaned DB high/low must not attach to an unrelated color run."""
        base = datetime(2026, 6, 9, 8, 0, 0)
        candles = [
            make_candle(base, 110, 105, high=109, low=104),
            make_candle(base + timedelta(minutes=3), 105, 100, high=106, low=99),
            make_candle(base + timedelta(minutes=6), 100, 95, high=101, low=94),
            make_candle(base + timedelta(minutes=9), 95, 112, high=113),  # CE breakout vs real run
        ]
        stale = TradeSetup(
            direction=Direction.CE,
            asset_type=AssetType.NIFTY,
            symbol="NIFTY",
            timeframe="3m",
            setup_high=Decimal("24241.85"),
            setup_low=Decimal("24234.3"),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
        )

        assert setup_candle_subset(candles, stale) == []


class TestLatestSetupPerDirection:
    def test_keeps_only_latest_per_direction(self):
        older = datetime(2026, 6, 9, 10, 0, 0)
        newer = datetime(2026, 6, 9, 13, 0, 0)
        ce_old = TradeSetup(
            direction=Direction.CE,
            asset_type=AssetType.NIFTY,
            symbol="NIFTY",
            timeframe="3m",
            setup_high=Decimal("100"),
            setup_low=Decimal("90"),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
            confirmed_at=older,
        )
        ce_new = TradeSetup(
            direction=Direction.CE,
            asset_type=AssetType.NIFTY,
            symbol="NIFTY",
            timeframe="3m",
            setup_high=Decimal("110"),
            setup_low=Decimal("95"),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
            confirmed_at=newer,
        )
        pe = make_pe_setup(120, 100)

        result = latest_setup_per_direction([ce_old, ce_new, pe])

        assert len(result) == 2
        ce = next(s for s in result if s.direction == Direction.CE)
        assert ce.setup_high == Decimal("110")


class TestLatestCandleGroundedSetups:
    def test_prefers_scanned_over_stale_db(self):
        base = datetime(2026, 6, 9, 8, 0, 0)
        candles = [
            make_candle(base, 110, 105, high=109, low=104),
            make_candle(base + timedelta(minutes=3), 105, 100, high=106, low=99),
            make_candle(base + timedelta(minutes=6), 100, 95, high=101, low=94),
            make_candle(base + timedelta(minutes=9), 95, 112, high=113),
        ]
        stale_db = TradeSetup(
            direction=Direction.CE,
            asset_type=AssetType.NIFTY,
            symbol="NIFTY",
            timeframe="3m",
            setup_high=Decimal("24241.85"),
            setup_low=Decimal("24234.3"),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
            confirmed_at=base + timedelta(minutes=20),
        )
        scanned = TradeSetup(
            direction=Direction.CE,
            asset_type=AssetType.NIFTY,
            symbol="NIFTY",
            timeframe="3m",
            setup_high=Decimal("109"),
            setup_low=Decimal("94"),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
            confirmed_at=base + timedelta(minutes=9),
        )

        result = latest_candle_grounded_setups([stale_db, scanned], candles)

        assert len(result) == 1
        assert result[0].setup_high == Decimal("109")
        assert result[0].setup_low == Decimal("94")
