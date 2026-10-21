from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.order_status_sync import (
    _calc_pnl,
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


@pytest.mark.asyncio
async def test_sync_sandbox_awaiting_sell_keeps_exit_status_when_placed():
    execution = _FakeExecution(
        "awaiting_sell",
        order_id="MOCK-BUY-1",
        order_type="MARKET_BUY",
        price=87.8,
        instrument_key="NSE_FO|12345",
    )
    meta = {
        "phase": PHASE_AWAITING_SELL,
        "buy_order_id": "MOCK-BUY-1",
        "auto_exit_placed": True,
        "target_sell_order_id": "LIMIT-MOCK-1",
        "sl_sell_order_id": "SL-MOCK-1",
        "exit_target_price": 90.0,
        "exit_sl_price": 77.8,
        "sandbox": True,
    }
    market_data = AsyncMock()
    market_data.get_quote.return_value = {}

    update = await _sync_sandbox(execution, meta, market_data, direction="CE")
    assert update["phase"] == PHASE_AWAITING_SELL
    assert update["sell_order_open"] is True
    assert "Exits open" in update["status_detail"]
    assert "Set target" not in update["status_detail"]


@pytest.mark.asyncio
async def test_sync_sandbox_sl_does_not_fill_without_ltp(monkeypatch):
    """Paper SL must wait for real option LTP — never invent a fill."""
    execution = _FakeExecution(
        "sell_pending",
        order_id="SL-MOCK-WAIT",
        order_type="SL_SELL",
        price=155.8,
        instrument_key="NSE_FO|46991",
    )
    meta = {
        "phase": PHASE_SELL_PENDING,
        "leg": "sell",
        "exit_role": "sl",
        "price_type": "sl",
        "trigger_price": 155.8,
        "sandbox": True,
        # Poisoned leftover from a wrong-instrument lookup — must be ignored for SL.
        "current_ltp": 100.0,
    }
    market_data = AsyncMock()
    market_data.get_quote.return_value = {}

    async def _no_ltp(*_a, **_k):
        return None

    monkeypatch.setattr(
        "app.services.order_status_sync.fetch_option_ltp", _no_ltp
    )

    update = await _sync_sandbox(execution, meta, market_data, direction="CE")
    assert update["status"] == "sell_pending"
    assert "waiting for option LTP" in update["status_detail"]


@pytest.mark.asyncio
async def test_sync_sandbox_sl_fills_only_when_ltp_at_or_below_trigger(monkeypatch):
    execution = _FakeExecution(
        "sell_pending",
        order_id="SL-MOCK-HIT",
        order_type="SL_SELL",
        price=155.8,
        instrument_key="NSE_FO|46991",
    )
    meta = {
        "phase": PHASE_SELL_PENDING,
        "leg": "sell",
        "exit_role": "sl",
        "price_type": "sl",
        "trigger_price": 155.8,
        "sandbox": True,
    }
    market_data = AsyncMock()
    order_service = MagicMock()
    order_service.fill_paper_mock_order = MagicMock()

    async def _ltp_above(*_a, **_k):
        return 165.0

    monkeypatch.setattr(
        "app.services.order_status_sync.fetch_option_ltp", _ltp_above
    )
    pending = await _sync_sandbox(
        execution, meta, market_data, direction="CE", order_service=order_service
    )
    assert pending["status"] == "sell_pending"
    assert pending.get("sl_armed") is True
    assert "SL armed" in pending["status_detail"]
    order_service.fill_paper_mock_order.assert_not_called()
    meta = {**meta, **pending}

    async def _ltp_hit(*_a, **_k):
        return 154.5

    monkeypatch.setattr(
        "app.services.order_status_sync.fetch_option_ltp", _ltp_hit
    )
    filled = await _sync_sandbox(
        execution, meta, market_data, direction="CE", order_service=order_service
    )
    assert filled["status"] == "filled"
    assert filled["target_avg_price"] == 154.5
    order_service.fill_paper_mock_order.assert_called_once_with("SL-MOCK-HIT", 154.5)


@pytest.mark.asyncio
async def test_sync_sandbox_sl_does_not_fill_on_first_ltp_tick(monkeypatch):
    """Even if LTP is already ≤ trigger, first observation only arms SL."""
    execution = _FakeExecution(
        "sell_pending",
        order_id="SL-MOCK-ARM",
        order_type="SL_SELL",
        price=130.35,
        instrument_key="NSE_FO|1",
    )
    meta = {
        "phase": PHASE_SELL_PENDING,
        "leg": "sell",
        "exit_role": "sl",
        "price_type": "sl",
        "trigger_price": 130.35,
        "entry_avg_price": 140.35,
        "sandbox": True,
        "sl_armed": False,
    }
    market_data = AsyncMock()
    order_service = MagicMock()
    order_service.fill_paper_mock_order = MagicMock()

    async def _ltp_already_below(*_a, **_k):
        return 129.0

    monkeypatch.setattr(
        "app.services.order_status_sync.fetch_option_ltp", _ltp_already_below
    )
    armed = await _sync_sandbox(
        execution, meta, market_data, direction="CE", order_service=order_service
    )
    assert armed["status"] == "sell_pending"
    assert armed.get("sl_armed") is True
    order_service.fill_paper_mock_order.assert_not_called()

    filled = await _sync_sandbox(
        execution,
        {**meta, **armed},
        market_data,
        direction="CE",
        order_service=order_service,
    )
    assert filled["status"] == "filled"
    assert filled["target_avg_price"] == 129.0
    order_service.fill_paper_mock_order.assert_called_once_with("SL-MOCK-ARM", 129.0)


@pytest.mark.asyncio
async def test_sync_sandbox_sl_ignores_stale_wrong_current_ltp(monkeypatch):
    """Regression: LTP ₹100 from another strike must not fire SL at ₹155.8."""
    execution = _FakeExecution(
        "sell_pending",
        order_id="SL-MOCK-POISON",
        order_type="SL_SELL",
        price=155.8,
        instrument_key="NSE_FO|46991",
    )
    meta = {
        "phase": PHASE_SELL_PENDING,
        "leg": "sell",
        "exit_role": "sl",
        "price_type": "sl",
        "trigger_price": 155.8,
        "entry_avg_price": 165.8,
        "sandbox": True,
        "current_ltp": 100.0,
        "sl_armed": True,
    }
    market_data = AsyncMock()

    async def _real_ltp(*_a, **_k):
        return 164.0

    monkeypatch.setattr(
        "app.services.order_status_sync.fetch_option_ltp", _real_ltp
    )
    update = await _sync_sandbox(execution, meta, market_data, direction="CE")
    assert update["status"] == "sell_pending"
    assert update["current_ltp"] == 164.0


def test_calc_pnl_loss_on_stop_loss_fill():
    """Buy 123.05 / sell 113.05 / qty 65 must be a loss — never target-based profit."""
    pnl = _calc_pnl(
        status="filled",
        entry=123.05,
        quantity=65,
        exit_price=113.05,
    )
    assert pnl == pytest.approx((113.05 - 123.05) * 65)


def test_calc_pnl_without_exit_is_none():
    """Planned target must not invent realized PnL before an exit fill."""
    assert (
        _calc_pnl(
            status="filled",
            entry=123.05,
            quantity=65,
            exit_price=None,
        )
        is None
    )


def test_calc_pnl_profit_on_target_fill():
    pnl = _calc_pnl(
        status="filled",
        entry=123.05,
        quantity=65,
        exit_price=138.05,
    )
    assert pnl == pytest.approx((138.05 - 123.05) * 65)
