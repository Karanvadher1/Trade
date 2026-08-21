"""Tests for close-position preparation (stale sell refs)."""

from uuid import uuid4

from app.core.domain.enums import OrderStatus
from app.services.order_execution import (
    PHASE_AWAITING_SELL,
    _TERMINAL_ORDER_STATUSES,
)


class FakeSellExecution:
    def __init__(self, status: str, order_id: str = "SELL-1"):
        self.id = uuid4()
        self.order_id = order_id
        self.status = status
        self.metadata_ = {"sell_order_id": order_id}


def test_terminal_order_statuses_include_cancelled():
    assert "cancelled" in _TERMINAL_ORDER_STATUSES
    assert OrderStatus.CANCELLED.value in _TERMINAL_ORDER_STATUSES


def test_prepare_clears_stale_cancelled_sell_refs_logic():
    """Document expected behaviour: cancelled sell child should not block close."""
    sell = FakeSellExecution("cancelled")
    assert (sell.status or "").lower() in _TERMINAL_ORDER_STATUSES

    meta = {
        "phase": "awaiting_sell",
        "sell_order_id": sell.order_id,
        "sell_execution_id": str(sell.id),
        "target_price": 255.0,
    }
    if (sell.status or "").lower() in _TERMINAL_ORDER_STATUSES:
        meta.pop("sell_order_id", None)
        meta.pop("sell_execution_id", None)
        meta.pop("target_price", None)
        meta["phase"] = PHASE_AWAITING_SELL

    assert "sell_order_id" not in meta
    assert "sell_execution_id" not in meta
    assert meta["phase"] == PHASE_AWAITING_SELL
