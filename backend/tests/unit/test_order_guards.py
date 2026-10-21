import pytest
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import Direction, SignalStatus
from app.core.exceptions import OrderExecutionError
from app.services.lot_size import LotSizeService
from app.services.order_execution import OrderExecutionService
from tests.unit.test_lot_size import FakeMarketData


def _active_signal() -> TradeSignal:
    return TradeSignal(
        id=uuid4(),
        direction=Direction.CE,
        timeframe="3m",
        nifty_value=Decimal("25000"),
        option_symbol="NIFTY25JUN24500CE",
        instrument_key="NSE_FO|NIFTY25JUN24500CE",
        option_premium=Decimal("120"),
        entry_price=Decimal("120"),
        nearest_support=Decimal("24900"),
        nearest_resistance=Decimal("25100"),
        signal_strength=Decimal("70"),
        nifty_setup_id=uuid4(),
        option_setup_id=uuid4(),
        status=SignalStatus.ACTIVE,
    )


def _clear_setup_buy_guards(signal_repo: AsyncMock) -> None:
    signal_repo.has_buy_for_nifty_setup.return_value = False
    signal_repo.has_buy_for_setup_pair.return_value = False
    signal_repo.has_buy_for_equivalent_nifty_setup.return_value = False
    signal_repo.has_buy_for_instrument_today.return_value = False
    signal_repo.has_buy_for_signal.return_value = False
    signal_repo.has_buy_for_signal.return_value = False


@pytest.mark.asyncio
async def test_execute_order_blocks_rapid_buy():
    signal = _active_signal()
    signal_repo = AsyncMock()
    signal_repo.get_by_id.return_value = signal
    signal_repo.seconds_since_last_buy.return_value = 5.0
    signal_repo.has_pending_buy_for_signal.return_value = False
    signal_repo.has_pending_buy_for_setup_pair.return_value = False
    _clear_setup_buy_guards(signal_repo)

    service = OrderExecutionService(
        signal_repo=signal_repo,
        setup_repo=AsyncMock(),
        order_service=AsyncMock(),
        risk_manager=MagicMock(),
        audit_repo=AsyncMock(),
        session=AsyncMock(),
        lot_size_service=LotSizeService(FakeMarketData([])),
    )

    with pytest.raises(OrderExecutionError, match="wait"):
        await service.execute_order(signal.id, price_type="market", confirmed=True)


@pytest.mark.asyncio
async def test_execute_order_blocks_duplicate_setup():
    signal = _active_signal()
    signal_repo = AsyncMock()
    signal_repo.get_by_id.return_value = signal
    signal_repo.seconds_since_last_buy.return_value = None
    signal_repo.has_pending_buy_for_signal.return_value = False
    signal_repo.has_pending_buy_for_setup_pair.return_value = False
    _clear_setup_buy_guards(signal_repo)
    signal_repo.has_buy_for_setup_pair.return_value = True

    service = OrderExecutionService(
        signal_repo=signal_repo,
        setup_repo=AsyncMock(),
        order_service=AsyncMock(),
        risk_manager=MagicMock(),
        audit_repo=AsyncMock(),
        session=AsyncMock(),
        lot_size_service=LotSizeService(FakeMarketData([])),
    )

    with pytest.raises(OrderExecutionError, match="trade setup"):
        await service.execute_order(signal.id, price_type="market", confirmed=True)


@pytest.mark.asyncio
async def test_execute_order_blocks_completed_nifty_setup_reentry():
    """Completed round-trip must still block another buy on the same setup."""
    signal = _active_signal()
    signal_repo = AsyncMock()
    signal_repo.get_by_id.return_value = signal
    signal_repo.seconds_since_last_buy.return_value = None
    signal_repo.has_pending_buy_for_signal.return_value = False
    signal_repo.has_pending_buy_for_setup_pair.return_value = False
    _clear_setup_buy_guards(signal_repo)
    signal_repo.has_buy_for_nifty_setup.return_value = True

    service = OrderExecutionService(
        signal_repo=signal_repo,
        setup_repo=AsyncMock(),
        order_service=AsyncMock(),
        risk_manager=MagicMock(),
        audit_repo=AsyncMock(),
        session=AsyncMock(),
        lot_size_service=LotSizeService(FakeMarketData([])),
    )

    with pytest.raises(OrderExecutionError, match="trade setup"):
        await service.execute_order(signal.id, price_type="market", confirmed=True)


@pytest.mark.asyncio
async def test_execute_order_blocks_pending_setup():
    signal = _active_signal()
    signal_repo = AsyncMock()
    signal_repo.get_by_id.return_value = signal
    signal_repo.seconds_since_last_buy.return_value = None
    signal_repo.has_pending_buy_for_signal.return_value = False
    signal_repo.has_pending_buy_for_setup_pair.return_value = True
    _clear_setup_buy_guards(signal_repo)

    service = OrderExecutionService(
        signal_repo=signal_repo,
        setup_repo=AsyncMock(),
        order_service=AsyncMock(),
        risk_manager=MagicMock(),
        audit_repo=AsyncMock(),
        session=AsyncMock(),
        lot_size_service=LotSizeService(FakeMarketData([])),
    )

    with pytest.raises(OrderExecutionError, match="pending"):
        await service.execute_order(signal.id, price_type="market", confirmed=True)


@pytest.mark.asyncio
async def test_execute_order_blocks_pending_signal():
    signal = _active_signal()
    signal_repo = AsyncMock()
    signal_repo.get_by_id.return_value = signal
    signal_repo.seconds_since_last_buy.return_value = None
    signal_repo.has_pending_buy_for_signal.return_value = True
    signal_repo.has_pending_buy_for_setup_pair.return_value = False
    _clear_setup_buy_guards(signal_repo)

    service = OrderExecutionService(
        signal_repo=signal_repo,
        setup_repo=AsyncMock(),
        order_service=AsyncMock(),
        risk_manager=MagicMock(),
        audit_repo=AsyncMock(),
        session=AsyncMock(),
        lot_size_service=LotSizeService(FakeMarketData([])),
    )

    with pytest.raises(OrderExecutionError, match="pending"):
        await service.execute_order(signal.id, price_type="market", confirmed=True)


@pytest.mark.asyncio
async def test_execute_order_allows_different_setup():
    signal = _active_signal()
    signal_repo = AsyncMock()
    signal_repo.get_by_id.return_value = signal
    signal_repo.seconds_since_last_buy.return_value = 120.0
    signal_repo.has_pending_buy_for_signal.return_value = False
    signal_repo.has_pending_buy_for_setup_pair.return_value = False
    _clear_setup_buy_guards(signal_repo)
    signal_repo.count_today_buy_executions.return_value = 0
    signal_repo.sum_today_pnl.return_value = 0.0

    order_service = AsyncMock()
    order_service.place_market_order.return_value = {
        "order_id": "MOCK-456",
        "status": "filled",
        "price": Decimal("121"),
        "sandbox": True,
    }

    setup_repo = AsyncMock()
    setup_repo.get_by_id.return_value = None

    service = OrderExecutionService(
        signal_repo=signal_repo,
        setup_repo=setup_repo,
        order_service=order_service,
        risk_manager=MagicMock(),
        audit_repo=AsyncMock(),
        session=AsyncMock(),
        lot_size_service=LotSizeService(FakeMarketData([])),
    )

    with patch(
        "app.services.order_status_sync.fetch_order_details_after_place",
        new_callable=AsyncMock,
    ), patch(
        "app.services.order_execution.broadcast_order_executed",
        new_callable=AsyncMock,
    ), patch(
        "app.services.order_bridge.create_app_order",
        new_callable=AsyncMock,
        return_value=MagicMock(tag="TATEST"),
    ), patch(
        "app.services.order_bridge.upsert_broker_order",
        new_callable=AsyncMock,
    ), patch.object(
        service,
        "_resolve_instrument_ltp",
        new=AsyncMock(return_value=120.0),
    ), patch.object(
        service,
        "_retire_traded_setups",
        new_callable=AsyncMock,
    ):
        result = await service.execute_order(
            signal.id,
            lots=1,
            price_type="market",
            confirmed=True,
        )

    assert result["order_type"] == "buy"
    order_service.place_market_order.assert_awaited_once()
