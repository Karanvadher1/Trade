from app.services.order_status_sync import (
    _position_fill_update,
    _sync_sandbox,
    apply_broker_order_details,
    derive_buy_only_gtt_status,
    derive_list_tab,
    derive_order_state,
    derive_child_orders_status,
    derive_gtt_status,
    derive_limit_order_status,
    derive_sell_only_gtt_status,
    derive_trade_view,
)
from app.services.order_execution import (
    PHASE_AWAITING_SELL,
    PHASE_BUY_PENDING,
    PHASE_COMPLETE,
    PHASE_SELL_PENDING,
)


def test_derive_gtt_status_target_completed():
    result = derive_gtt_status(
        {
            "gtt_order_id": "GTT-1",
            "type": "MULTIPLE",
            "trading_symbol": "NIFTY24CE",
            "rules": [
                {"strategy": "ENTRY", "status": "COMPLETED", "order_id": "111"},
                {"strategy": "TARGET", "status": "COMPLETED", "order_id": "222"},
            ],
        }
    )
    assert result["status"] == "filled"
    assert result["entry_status"] == "COMPLETED"
    assert result["target_status"] == "COMPLETED"


def test_derive_gtt_status_entry_done_target_pending():
    result = derive_gtt_status(
        {
            "rules": [
                {"strategy": "ENTRY", "status": "COMPLETED", "order_id": "111"},
                {"strategy": "TARGET", "status": "SCHEDULED"},
            ],
        }
    )
    assert result["status"] == "active"
    assert "target pending" in result["status_detail"].lower()


def test_derive_gtt_status_uses_child_order_fill():
    result = derive_gtt_status(
        {
            "rules": [
                {
                    "strategy": "ENTRY",
                    "status": "OPEN",
                    "order_id": "111",
                    "child_order": {"status": "complete", "average_price": 188.5},
                },
                {"strategy": "TARGET", "status": "SCHEDULED"},
            ],
        }
    )
    assert result["entry_status"] == "COMPLETED"
    assert result["entry_avg_price"] == 188.5
    assert result["status"] == "active"


def test_derive_child_orders_when_gtt_missing():
    result = derive_child_orders_status(
        {
            "111": {"order_id": "111", "status": "complete", "average_price": 190.0},
            "222": {"order_id": "222", "status": "open"},
        },
        {"entry_order_id": "111", "target_order_id": "222"},
    )
    assert result["status"] == "active"
    assert result["entry_avg_price"] == 190.0


def test_derive_limit_order_buy_open_stays_pending():
    result = derive_limit_order_status(
        {"status": "open", "price": 185.0},
        leg="buy",
    )
    assert result["phase"] == PHASE_BUY_PENDING
    assert result["status"] == "pending"


def test_derive_limit_order_buy_filled():
    result = derive_limit_order_status(
        {"status": "complete", "average_price": 184.5, "price": 185.0},
        leg="buy",
    )
    assert result["phase"] == "awaiting_sell"
    assert result["entry_avg_price"] == 184.5


def test_derive_limit_order_buy_filled_by_quantity():
    result = derive_limit_order_status(
        {
            "status": "open",
            "quantity": 50,
            "filled_quantity": 50,
            "pending_quantity": 0,
            "average_price": 183.25,
            "price": 183.0,
        },
        leg="buy",
    )
    assert result["phase"] == "awaiting_sell"
    assert result["entry_avg_price"] == 183.25


def test_derive_limit_order_sell_pending():
    result = derive_limit_order_status(
        {"status": "open", "price": 195.0},
        leg="sell",
    )
    assert result["phase"] == "sell_pending"
    assert result["target_price"] == 195.0


def test_derive_limit_order_sell_filled():
    result = derive_limit_order_status(
        {"status": "complete", "average_price": 195.0},
        leg="sell",
    )
    assert result["phase"] == "complete"
    assert result["status"] == "filled"


def test_derive_buy_only_gtt_awaiting_sell_when_entry_filled():
    result = derive_buy_only_gtt_status(
        {
            "rules": [
                {
                    "strategy": "ENTRY",
                    "status": "COMPLETED",
                    "order_id": "111",
                    "child_order": {"status": "complete", "average_price": 185.0},
                },
            ],
        }
    )
    assert result["phase"] == "awaiting_sell"
    assert result["status"] == "active"
    assert result["entry_avg_price"] == 185.0


def test_derive_buy_only_gtt_pending_while_entry_scheduled():
    result = derive_buy_only_gtt_status(
        {"rules": [{"strategy": "ENTRY", "status": "SCHEDULED"}]}
    )
    assert result["phase"] == "buy_pending"
    assert result["status"] == "pending"


def test_derive_sell_only_gtt_complete_when_target_hit():
    result = derive_sell_only_gtt_status(
        {
            "rules": [
                {
                    "strategy": "ENTRY",
                    "status": "COMPLETED",
                    "child_order": {"status": "complete", "average_price": 195.0},
                },
            ],
        }
    )
    assert result["phase"] == "complete"
    assert result["status"] == "filled"


def test_derive_sell_only_gtt_pending_at_target():
    result = derive_sell_only_gtt_status(
        {"rules": [{"strategy": "ENTRY", "status": "SCHEDULED"}]}
    )
    assert result["phase"] == "sell_pending"
    assert result["status"] == "active"


class _FakeExecution:
    def __init__(
        self,
        status: str,
        *,
        order_id: str | None = None,
        order_type: str = "LIMIT_BUY",
        price: float | None = None,
        instrument_key: str = "",
    ) -> None:
        self.status = status
        self.order_id = order_id
        self.order_type = order_type
        self.price = price
        self.instrument_key = instrument_key


def test_derive_trade_view_open_buy():
    status, trade_type = derive_trade_view(_FakeExecution("pending"), {}, PHASE_BUY_PENDING)
    assert status == "open"
    assert trade_type == "buy"


def test_derive_trade_view_awaiting_sell_is_completed_buy():
    status, trade_type = derive_trade_view(
        _FakeExecution("active"),
        {
            "broker_order": {"filled_quantity": 50, "quantity": 50},
            "broker_status": "complete",
        },
        PHASE_AWAITING_SELL,
    )
    assert status == "completed"
    assert trade_type == "buy"


def test_derive_trade_view_awaiting_sell_without_fill_stays_open():
    status, trade_type = derive_trade_view(
        _FakeExecution("awaiting_sell"), {}, PHASE_AWAITING_SELL
    )
    assert status == "open"
    assert trade_type == "buy"


def test_derive_trade_view_buy_with_order_id_stays_open_until_fill():
    status, trade_type = derive_trade_view(
        _FakeExecution("active", order_id="OID-1"),
        {},
        PHASE_BUY_PENDING,
    )
    assert status == "open"
    assert trade_type == "buy"


def test_derive_trade_view_awaiting_sell_status_without_fill_stays_open():
    status, trade_type = derive_trade_view(
        _FakeExecution("awaiting_sell"),
        {},
        PHASE_BUY_PENDING,
    )
    assert status == "open"
    assert trade_type == "buy"


def test_derive_trade_view_completed_buy_leg():
    status, trade_type = derive_trade_view(_FakeExecution("filled"), {}, PHASE_COMPLETE)
    assert status == "completed"
    assert trade_type == "buy"


def test_derive_trade_view_completed_sell_leg():
    status, trade_type = derive_trade_view(
        _FakeExecution("filled"), {"leg": "sell"}, PHASE_COMPLETE
    )
    assert status == "completed"
    assert trade_type == "sell"


def test_derive_trade_view_cancelled_buy():
    status, trade_type = derive_trade_view(
        _FakeExecution("cancelled"), {}, PHASE_BUY_PENDING
    )
    assert status == "cancelled"
    assert trade_type == "buy"


def test_derive_trade_view_rejected_buy_maps_failed():
    status, trade_type = derive_trade_view(
        _FakeExecution("rejected"), {}, PHASE_BUY_PENDING
    )
    assert status == "failed"
    assert trade_type == "buy"


def test_derive_trade_view_rejected_via_broker_status():
    status, trade_type = derive_trade_view(
        _FakeExecution("pending"),
        {"broker_status": "rejected"},
        PHASE_BUY_PENDING,
    )
    assert status == "failed"
    assert trade_type == "buy"


def test_derive_trade_view_cancelled_sell():
    status, trade_type = derive_trade_view(
        _FakeExecution("cancelled"),
        {"sell_order_id": "SELL-1"},
        PHASE_SELL_PENDING,
    )
    assert status == "cancelled"
    assert trade_type == "sell"


def test_apply_broker_order_details_buy_open():
    execution = _FakeExecution("pending")
    execution.price = None
    execution.metadata_ = {}
    execution.instrument_key = "NSE_FO|1"
    apply_broker_order_details(
        execution,
        {
            "order_id": "OID-1",
            "status": "open",
            "price": 245.0,
            "quantity": 1,
            "filled_quantity": 0,
            "pending_quantity": 1,
        },
        leg="buy",
    )
    assert execution.metadata_["broker_status"] == "open"
    assert execution.metadata_["broker_order"]["price"] == 245.0
    assert execution.price == 245.0
    assert execution.metadata_["phase"] == PHASE_BUY_PENDING
    assert execution.status == "pending"


def test_derive_order_state_waiting():
    execution = _FakeExecution("pending")
    assert (
        derive_order_state(
            execution,
            {"broker_status": "open", "broker_order": {"filled_quantity": 0, "quantity": 1}},
            PHASE_BUY_PENDING,
        )
        == "waiting"
    )


def test_derive_order_state_buy_done_from_broker():
    execution = _FakeExecution("active")
    assert (
        derive_order_state(
            execution,
            {"broker_status": "complete", "broker_order": {"filled_quantity": 1, "quantity": 1}},
            PHASE_BUY_PENDING,
        )
        == "buy_done"
    )


def test_derive_list_tab_open_at_broker():
    execution = _FakeExecution("pending")
    tab = derive_list_tab(
        execution,
        {"broker_status": "open", "phase": PHASE_BUY_PENDING},
        PHASE_BUY_PENDING,
        "open",
    )
    assert tab == "pending"


def test_derive_list_tab_with_order_id_goes_completed():
    execution = _FakeExecution("awaiting_sell")
    execution.order_id = "OID-99"
    tab = derive_list_tab(
        execution,
        {"broker_status": "placed", "phase": PHASE_AWAITING_SELL},
        PHASE_AWAITING_SELL,
        "open",
    )
    assert tab == "orders"


def test_derive_list_tab_cancelled_goes_orders():
    execution = _FakeExecution("cancelled")
    tab = derive_list_tab(
        execution,
        {"broker_status": "cancelled"},
        PHASE_BUY_PENDING,
        "cancelled",
    )
    assert tab == "orders"


def test_position_fill_update_when_broker_has_position():
    execution = _FakeExecution("pending")
    execution.instrument_key = "NSE_FO|12345"
    result = _position_fill_update(
        execution,
        {"phase": PHASE_BUY_PENDING},
        {
            "NSE_FO|12345": {
                "quantity": 50,
                "average_price": 142.5,
                "instrument_token": "NSE_FO|12345",
            }
        },
    )
    assert result is not None
    assert result["phase"] == PHASE_AWAITING_SELL
    assert result["entry_avg_price"] == 142.5


@pytest.mark.asyncio
async def test_sync_sandbox_market_buy_fills_immediately():
    execution = _FakeExecution(
        "pending",
        order_id="MOCK-MARKET-1",
        order_type="MARKET_BUY",
        price=185.5,
        instrument_key="NSE_FO|12345",
    )
    meta = {
        "phase": PHASE_BUY_PENDING,
        "buy_order_id": "MOCK-MARKET-1",
        "entry_price": 185.5,
    }
    market_data = AsyncMock()
    market_data.get_quote.return_value = {}

    update = await _sync_sandbox(execution, meta, market_data, direction="CE")
    assert update["phase"] == PHASE_AWAITING_SELL
    assert update["entry_avg_price"] == 185.5
    assert "Market buy filled" in update["status_detail"]
