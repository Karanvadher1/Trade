"""Trade identity: later breakouts are new trades after Target/SL."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from app.core.domain.enums import AssetType, Direction
from app.infrastructure.database.repositories.trade_repository import TradeSignalRepository
from app.services.setup_scanner import _stable_scanned_setup_id
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import SetupStatus


def test_setup_ids_differ_by_confirmation_time():
    base = TradeSetup(
        direction=Direction.CE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="1m",
        setup_high=Decimal("23685"),
        setup_low=Decimal("23670"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        confirmed_at=datetime(2026, 9, 8, 4, 30, 0),
        detected_at=datetime(2026, 9, 8, 4, 27, 0),
    )
    later = TradeSetup(
        direction=Direction.CE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="1m",
        setup_high=Decimal("23685"),
        setup_low=Decimal("23670"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        confirmed_at=datetime(2026, 9, 8, 5, 30, 0),
        detected_at=datetime(2026, 9, 8, 5, 27, 0),
    )
    assert _stable_scanned_setup_id(base) != _stable_scanned_setup_id(later)


def test_setup_id_stable_across_wall_clock_detected_at():
    """Overlay refresh must not mint a new id for the same breakout."""
    a = TradeSetup(
        direction=Direction.PE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="3m",
        setup_high=Decimal("23692.45"),
        setup_low=Decimal("23668.15"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        confirmed_at=datetime(2026, 9, 8, 4, 27, 0),
        detected_at=datetime(2026, 9, 8, 5, 11, 49, 696770),
    )
    b = TradeSetup(
        direction=Direction.PE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="3m",
        setup_high=Decimal("23692.45"),
        setup_low=Decimal("23668.15"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        confirmed_at=datetime(2026, 9, 8, 4, 27, 0),
        detected_at=datetime(2026, 9, 8, 5, 13, 2, 823271),
    )
    assert _stable_scanned_setup_id(a) == _stable_scanned_setup_id(b)


@pytest.mark.asyncio
async def test_equivalent_without_confirmed_at_does_not_block():
    repo = TradeSignalRepository(session=AsyncMock())
    assert (
        await repo.has_buy_for_equivalent_nifty_setup(
            Direction.CE,
            "1m",
            Decimal("23685"),
            Decimal("23670"),
        )
        is False
    )


@pytest.mark.asyncio
async def test_equivalent_matches_same_breakout_minute_only():
    session = AsyncMock()
    conf = datetime(2026, 9, 8, 4, 30, 0)
    # First execute() for the select — return one nearby confirmation.
    result = MagicMock()
    result.all.return_value = [(conf + timedelta(seconds=30),)]
    session.execute = AsyncMock(return_value=result)
    repo = TradeSignalRepository(session=session)

    assert (
        await repo.has_buy_for_equivalent_nifty_setup(
            Direction.CE,
            "1m",
            Decimal("23685"),
            Decimal("23670"),
            confirmed_at=conf,
        )
        is True
    )

    result.all.return_value = [(conf + timedelta(minutes=30),)]
    assert (
        await repo.has_buy_for_equivalent_nifty_setup(
            Direction.CE,
            "1m",
            Decimal("23685"),
            Decimal("23670"),
            confirmed_at=conf,
        )
        is False
    )


@pytest.mark.asyncio
async def test_equivalent_blocks_across_timeframe_and_level_drift():
    """1m vs 3m rescan / slight OHLC drift must not rebuy the same breakout minute."""
    session = AsyncMock()
    conf = datetime(2026, 9, 9, 4, 54, 0)  # 10:24 IST
    result = MagicMock()
    result.all.return_value = [(conf,)]
    session.execute = AsyncMock(return_value=result)
    repo = TradeSignalRepository(session=session)

    assert (
        await repo.has_buy_for_equivalent_nifty_setup(
            Direction.CE,
            "3m",
            Decimal("23533.45"),  # drifted vs original 23532.05
            Decimal("23488.40"),
            confirmed_at=conf,
        )
        is True
    )
