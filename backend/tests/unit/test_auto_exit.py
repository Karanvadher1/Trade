from app.api.v1.trade_helpers import stop_loss_points, target_points, target_price_for_entry
from app.services.auto_exit import (
    buy_broker_filled,
    round_option_price,
    should_place_auto_exit,
)


class _FakeExecution:
    def __init__(self, quantity: int = 65, order_type: str = "LIMIT_BUY"):
        self.quantity = quantity
        self.order_type = order_type
        self.price = None


def test_round_option_price_tick():
    assert round_option_price(100.03) == 100.05
    assert round_option_price(0.01) == 0.05


def test_target_and_sl_defaults():
    assert target_points() == 15.0
    assert stop_loss_points() == 15.0
    assert target_price_for_entry(100) == 115.0


def test_buy_broker_filled_from_broker_status():
    ex = _FakeExecution()
    assert buy_broker_filled(ex, {"broker_status": "complete"})
    assert buy_broker_filled(
        ex,
        {"broker_order": {"status": "filled", "filled_quantity": 65, "quantity": 65}},
    )


def test_buy_broker_filled_market_requires_broker_fill():
    ex = _FakeExecution(order_type="MARKET_BUY")
    assert not buy_broker_filled(
        ex,
        {"entry_status": "COMPLETED", "entry_avg_price": 120.5},
    )
    assert buy_broker_filled(
        ex,
        {
            "broker_status": "complete",
            "entry_avg_price": 120.5,
            "broker_order": {"filled_quantity": 65, "quantity": 65},
        },
    )


def test_buy_broker_filled_sandbox_awaiting_sell():
    ex = _FakeExecution(order_type="MARKET_BUY")
    assert buy_broker_filled(
        ex,
        {
            "sandbox": True,
            "phase": "awaiting_sell",
            "entry_status": "COMPLETED",
            "entry_avg_price": 120.5,
            "broker_source": "sandbox",
        },
    )


def test_buy_broker_filled_live_awaiting_sell():
    ex = _FakeExecution(order_type="MARKET_BUY")
    assert buy_broker_filled(
        ex,
        {
            "phase": "awaiting_sell",
            "entry_status": "COMPLETED",
            "entry_avg_price": 120.5,
        },
    )


def test_should_place_auto_exit_for_open_position_without_exits(monkeypatch):
    """Already-filled buys (no fill transition) still get Target+SL."""
    monkeypatch.setattr(
        "app.services.auto_exit.auto_exit_enabled", lambda: True
    )
    ex = _FakeExecution()
    before = {
        "phase": "awaiting_sell",
        "entry_status": "COMPLETED",
        "broker_status": "complete",
        "entry_avg_price": 100.0,
    }
    after = dict(before)
    assert should_place_auto_exit(ex, before, after)


def test_should_not_place_auto_exit_when_disabled(monkeypatch):
    monkeypatch.setattr(
        "app.services.auto_exit.auto_exit_enabled", lambda: False
    )
    ex = _FakeExecution()
    before = {"phase": "buy_pending", "broker_status": "open"}
    after = {
        "phase": "awaiting_sell",
        "broker_status": "complete",
        "entry_avg_price": 100.0,
    }
    assert not should_place_auto_exit(ex, before, after)


def test_should_not_place_auto_exit_when_already_placed(monkeypatch):
    monkeypatch.setattr(
        "app.services.auto_exit.auto_exit_enabled", lambda: True
    )
    ex = _FakeExecution()
    before = {"auto_exit_placed": True, "broker_status": "complete"}
    after = {"auto_exit_placed": True, "broker_status": "complete", "entry_avg_price": 100}
    assert not should_place_auto_exit(ex, before, after)


def test_should_not_place_when_exits_already_open(monkeypatch):
    monkeypatch.setattr(
        "app.services.auto_exit.auto_exit_enabled", lambda: True
    )
    ex = _FakeExecution()
    before = {"phase": "buy_pending"}
    after = {
        "phase": "awaiting_sell",
        "broker_status": "complete",
        "target_sell_order_id": "T1",
        "sl_sell_order_id": "S1",
        "target_sell_execution_id": "E1",
        "sl_sell_execution_id": "E2",
    }
    assert not should_place_auto_exit(ex, before, after)


def test_should_not_place_auto_exit_when_trade_complete(monkeypatch):
    monkeypatch.setattr(
        "app.services.auto_exit.auto_exit_enabled", lambda: True
    )
    ex = _FakeExecution()
    after = {
        "phase": "complete",
        "broker_status": "complete",
        "entry_avg_price": 100.0,
        "sold_quantity": 65,
        "auto_exit_placed": False,
    }
    assert not should_place_auto_exit(ex, after, after)


def test_should_not_place_auto_exit_when_fully_sold(monkeypatch):
    monkeypatch.setattr(
        "app.services.auto_exit.auto_exit_enabled", lambda: True
    )
    ex = _FakeExecution(quantity=65)
    after = {
        "phase": "awaiting_sell",
        "broker_status": "complete",
        "entry_avg_price": 100.0,
        "sold_quantity": 65,
    }
    assert not should_place_auto_exit(ex, after, after)


def test_buy_broker_filled_false_when_phase_complete():
    ex = _FakeExecution()
    assert not buy_broker_filled(
        ex,
        {"phase": "complete", "broker_status": "complete", "entry_avg_price": 100},
    )


def test_should_respect_retry_cooldown(monkeypatch):
    monkeypatch.setattr(
        "app.services.auto_exit.auto_exit_enabled", lambda: True
    )
    ex = _FakeExecution()
    after = {
        "phase": "awaiting_sell",
        "entry_status": "COMPLETED",
        "broker_status": "complete",
        "entry_avg_price": 100.0,
        "auto_exit_attempted_at": "2099-01-01T00:00:00+00:00",
    }
    assert not should_place_auto_exit(ex, after, after)
