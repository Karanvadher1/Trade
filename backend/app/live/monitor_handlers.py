"""Wire MarketMonitorService callbacks — live prices separate from strategy."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.live.events import MONITOR_MARKET_EVENTS, MONITOR_STRATEGY_EVENTS
from app.live.market_broadcast import dispatch_monitor_market_event
from app.live.strategy_handlers import handle_trade_setup, handle_trade_signal
from app.services.alert_engine import AlertEngine


def create_monitor_broadcast_handler(
    session: AsyncSession,
    alert_engine: AlertEngine,
) -> Callable[[str, Any], Awaitable[None]]:
    """Return monitor callback: market ticks never touch order sync or trading WS."""

    async def broadcast_handler(event_type: str, data) -> None:
        if event_type in MONITOR_MARKET_EVENTS:
            await dispatch_monitor_market_event(event_type, data)
            return
        if event_type == "trade_setup":
            await handle_trade_setup(session, data)
            return
        if event_type == "trade_signal":
            await handle_trade_signal(session, data, alert_engine)
            return

    return broadcast_handler
