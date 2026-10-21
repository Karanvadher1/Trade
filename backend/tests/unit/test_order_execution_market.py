import pytest
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import Direction, SignalStatus
from app.services.lot_size import LotSizeService
from app.services.order_execution import OrderExecutionService, _friendly_upstox_error
from app.core.exceptions import UpstoxAPIError
from tests.unit.test_lot_size import FakeMarketData


@pytest.fixture
def active_signal():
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


@pytest.mark.asyncio
async def test_execute_order_market_buy_uses_lots(active_signal):
    signal_repo = AsyncMock()
    signal_repo.get_by_id.return_value = active_signal
    signal_repo.count_today_buy_executions.return_value = 0
    signal_repo.sum_today_pnl.return_value = 0.0
    signal_repo.seconds_since_last_buy.return_value = None
    signal_repo.has_pending_buy_for_signal.return_value = False
    signal_repo.has_pending_buy_for_setup_pair.return_value = False
    signal_repo.has_buy_for_setup_pair.return_value = False
    signal_repo.has_buy_for_nifty_setup.return_value = False
    signal_repo.has_buy_for_equivalent_nifty_setup.return_value = False
    signal_repo.has_buy_for_instrument_today.return_value = False

    order_service = AsyncMock()
    order_service.place_market_order.return_value = {
        "order_id": "MOCK-123",
        "status": "filled",
        "price": Decimal("121.5"),
        "sandbox": True,
    }

    lot_size_service = LotSizeService(FakeMarketData([]))

    risk_manager = MagicMock()
    risk_manager._today_pnl = 0

    session = AsyncMock()
    session.add = MagicMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    setup_repo = AsyncMock()
    setup_repo.get_by_id.return_value = None

    service = OrderExecutionService(
        signal_repo=signal_repo,
        setup_repo=setup_repo,
        order_service=order_service,
        risk_manager=risk_manager,
        audit_repo=AsyncMock(),
        session=session,
        lot_size_service=lot_size_service,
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
            active_signal.id,
            lots=1,
            price_type="market",
            confirmed=True,
        )

    order_service.place_market_order.assert_awaited_once_with(
        instrument_key=active_signal.instrument_key,
        quantity=65,
        transaction_type="BUY",
        reference_price=120.0,
    )
    order_service.place_limit_order.assert_not_called()
    assert result["price_type"] == "market"
    assert result["order_type"] == "buy"


def test_friendly_upstox_error_margin():
    exc = UpstoxAPIError("Insufficient margin for order", status_code=400)
    assert "margin" in _friendly_upstox_error(exc).lower()


def test_friendly_upstox_error_unauthorized():
    exc = UpstoxAPIError("Unauthorized", status_code=401)
    assert "reconnect" in _friendly_upstox_error(exc).lower()
