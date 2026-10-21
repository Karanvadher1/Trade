"""Dual Nifty + ITM option confirmation for trade signals."""

from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.domain.entities.candle import Candle, OptionCandle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction, LevelScope, LevelType, SetupStatus
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.services.option_selector import SelectedOption
from app.services.strategy_engine import StrategyEngine


def make_candle(
    ts: datetime,
    open_: float,
    close: float,
    *,
    symbol: str = "NIFTY",
    high: float | None = None,
    low: float | None = None,
) -> Candle:
    return Candle(
        symbol=symbol,
        timeframe="3m",
        timestamp=ts,
        open=Decimal(str(open_)),
        high=Decimal(str(high if high is not None else max(open_, close) + 1)),
        low=Decimal(str(low if low is not None else min(open_, close) - 1)),
        close=Decimal(str(close)),
        volume=1000,
    )


def _level(price: str, *, support: bool) -> SupportResistanceLevel:
    return SupportResistanceLevel(
        symbol="NIFTY",
        level_type=LevelType.SUPPORT if support else LevelType.RESISTANCE,
        price=Decimal(price),
        touch_count=2,
        volume_score=Decimal("1"),
        scope=LevelScope.GLOBAL,
    )


def _engine() -> StrategyEngine:
    levels = [
        _level("80", support=True),
        _level("200", support=False),
    ]
    sr = MagicMock()
    sr.compute_levels = MagicMock(return_value=levels)
    sr.nearest_support = MagicMock(return_value=Decimal("80"))
    sr.nearest_resistance = MagicMock(return_value=Decimal("200"))
    sr._repository = None
    engine = StrategyEngine(
        candle_repo=AsyncMock(),
        option_candle_repo=AsyncMock(),
        setup_repo=AsyncMock(),
        signal_repo=AsyncMock(),
        sr_engine=sr,
        option_selector=MagicMock(),
        timeframe="3m",
    )
    # CE: near support (~setup_low), opposing resistance far enough above setup_high
    engine._sr_levels = list(levels)
    return engine


def _ce_option() -> SelectedOption:
    return SelectedOption(
        instrument_key="NSE_FO|12345",
        option_symbol="NIFTY25050CE",
        option_type="CE",
        strike_price=Decimal("25050"),
        premium=Decimal("200"),
        lot_size=65,
    )


class TestDualConfirmation:
    @pytest.mark.asyncio
    async def test_nifty_confirm_alone_does_not_signal(self):
        engine = _engine()
        engine._current_ce = _ce_option()
        engine._option_candle_repo.get_candles = AsyncMock(return_value=[])
        engine._setup_repo.save = AsyncMock(side_effect=lambda s: s)
        engine._setup_repo.update = AsyncMock(side_effect=lambda s: s)
        engine._candle_repo.save_candle = AsyncMock()

        # Recent session times so dual-confirm recency checks (60m) still pass.
        base = datetime.utcnow().replace(microsecond=0) - timedelta(minutes=12)
        candles = [
            make_candle(base, 100, 95),
            make_candle(base + timedelta(minutes=3), 95, 90),
            make_candle(base + timedelta(minutes=6), 90, 85),
            make_candle(base + timedelta(minutes=9), 85, 110, high=111),
        ]

        for i, candle in enumerate(candles):
            engine._candle_repo.get_candles = AsyncMock(return_value=candles[: i + 1])
            signals, events = await engine.on_nifty_candle_close(candle)

        assert any(e.event_type == "setup_confirmed" for e in events)
        assert signals == []
        assert engine._state.nifty_ce_confirmed is True
        assert engine._state.option_ce_setup is None

    @pytest.mark.asyncio
    async def test_signal_requires_matching_option_breakout(self):
        engine = _engine()
        engine._current_ce = _ce_option()
        engine._setup_repo.save = AsyncMock(side_effect=lambda s: s)
        engine._setup_repo.update = AsyncMock(side_effect=lambda s: s)
        engine._signal_repo.has_open_position = AsyncMock(return_value=False)
        engine._signal_repo.has_buy_for_nifty_setup = AsyncMock(return_value=False)
        engine._signal_repo.has_buy_for_setup_pair = AsyncMock(return_value=False)
        engine._signal_repo.has_buy_for_equivalent_nifty_setup = AsyncMock(
            return_value=False
        )
        engine._signal_repo.has_buy_for_instrument_today = AsyncMock(return_value=False)
        engine._signal_repo.save = AsyncMock(side_effect=lambda s: s)
        engine._candle_repo.save_candle = AsyncMock()
        engine._option_candle_repo.save_candle = AsyncMock()
        engine._option_candle_repo.get_candles = AsyncMock(return_value=[])

        base = datetime.utcnow().replace(microsecond=0) - timedelta(minutes=12)
        nifty = [
            make_candle(base, 100, 95),
            make_candle(base + timedelta(minutes=3), 95, 90),
            make_candle(base + timedelta(minutes=6), 90, 85),
            make_candle(base + timedelta(minutes=9), 85, 110, high=111),
        ]

        for i, candle in enumerate(nifty):
            engine._candle_repo.get_candles = AsyncMock(return_value=nifty[: i + 1])
            signals, _ = await engine.on_nifty_candle_close(candle)
        assert signals == []
        assert engine._state.nifty_ce_confirmed is True

        option_candles = [
            make_candle(base, 180, 170, symbol="NIFTY25050CE"),
            make_candle(base + timedelta(minutes=3), 170, 160, symbol="NIFTY25050CE"),
            make_candle(base + timedelta(minutes=6), 160, 150, symbol="NIFTY25050CE"),
            make_candle(
                base + timedelta(minutes=9),
                150,
                200,
                symbol="NIFTY25050CE",
                high=201,
            ),
        ]

        final_signals = []
        for i, candle in enumerate(option_candles):
            stored = [
                OptionCandle(
                    instrument_key="NSE_FO|12345",
                    option_symbol="NIFTY25050CE",
                    option_type="CE",
                    strike_price=Decimal("25050"),
                    timeframe="3m",
                    timestamp=c.timestamp,
                    open=c.open,
                    high=c.high,
                    low=c.low,
                    close=c.close,
                    volume=c.volume,
                )
                for c in option_candles[: i + 1]
            ]
            engine._option_candle_repo.get_candles = AsyncMock(return_value=stored)
            final_signals, _ = await engine.on_option_candle_close(candle, "CE")

        assert len(final_signals) == 1
        assert final_signals[0].direction == Direction.CE
        assert final_signals[0].timeframe == "3m"
        assert final_signals[0].nifty_setup_id is not None
        assert final_signals[0].option_setup_id is not None

    @pytest.mark.asyncio
    async def test_timeframe_mismatch_blocks_signal(self):
        engine = _engine()
        engine._current_ce = _ce_option()
        nifty_setup = TradeSetup(
            id=uuid4(),
            direction=Direction.CE,
            asset_type=AssetType.NIFTY,
            symbol="NIFTY",
            timeframe="3m",
            setup_high=Decimal("105"),
            setup_low=Decimal("84"),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
            confirmed_at=datetime.utcnow(),
        )
        option_setup = TradeSetup(
            id=uuid4(),
            direction=Direction.CE,
            asset_type=AssetType.OPTION,
            symbol="NIFTY25050CE",
            instrument_key="NSE_FO|12345",
            timeframe="1m",
            setup_high=Decimal("180"),
            setup_low=Decimal("150"),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
            confirmed_at=datetime.utcnow(),
        )
        engine._state.nifty_ce_setup = nifty_setup
        engine._state.nifty_ce_confirmed = True
        engine._state.option_ce_setup = option_setup

        signal = await engine._generate_signal(Direction.CE)
        assert signal is None
