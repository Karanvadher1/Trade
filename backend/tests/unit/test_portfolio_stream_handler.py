"""Tests for portfolio stream order matching."""

from app.services.portfolio_stream_handler import (
    _execution_matches_order,
    _normalize_order_payload,
)


class FakeExecution:
    def __init__(self, order_id: str | None, metadata: dict | None = None):
        self.order_id = order_id
        self.metadata_ = metadata or {}


def test_execution_matches_buy_order_id():
    execution = FakeExecution(
        "BUY-123",
        {"buy_order_id": "BUY-123", "leg": "buy"},
    )
    matched, leg = _execution_matches_order(execution, "BUY-123")
    assert matched is True
    assert leg == "buy"


def test_execution_matches_sell_order_id():
    execution = FakeExecution(
        "SELL-456",
        {"leg": "sell", "sell_order_id": "SELL-456", "parent_execution_id": "abc"},
    )
    matched, leg = _execution_matches_order(execution, "SELL-456")
    assert matched is True
    assert leg == "sell"


def test_execution_matches_sell_via_metadata():
    execution = FakeExecution(
        "exec-main",
        {"sell_order_id": "SELL-789"},
    )
    matched, leg = _execution_matches_order(execution, "SELL-789")
    assert matched is True
    assert leg == "sell"


def test_execution_no_match():
    execution = FakeExecution("OTHER", {"buy_order_id": "BUY-1"})
    matched, _ = _execution_matches_order(execution, "UNKNOWN")
    assert matched is False


def test_normalize_order_payload_maps_fields():
    payload = {
        "update_type": "order",
        "order_id": "240221025997024",
        "status": "complete",
        "average_price": 185.5,
        "price": 185.0,
        "quantity": 75,
        "filled_quantity": 75,
        "pending_quantity": 0,
        "instrument_key": "NSE_FO|12345",
        "trading_symbol": "NIFTY24JUN25000CE",
        "transaction_type": "BUY",
        "order_type": "MARKET",
    }
    snapshot = _normalize_order_payload(payload)
    assert snapshot["order_id"] == "240221025997024"
    assert snapshot["status"] == "complete"
    assert snapshot["average_price"] == 185.5
    assert snapshot["filled_quantity"] == 75
    assert snapshot["instrument_token"] == "NSE_FO|12345"
