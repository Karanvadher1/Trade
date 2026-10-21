"""Fan-out order/portfolio events to /ws/alerts only (not /ws/market)."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


async def broadcast_trading_ws(event: str, data: dict[str, Any]) -> None:
    try:
        from app.api.websocket import alerts_ws

        await alerts_ws.broadcast_alert({"event": event, "data": data})
    except Exception as exc:
        logger.warning("trading WS broadcast failed (%s): %s", event, exc)


async def broadcast_order_executed(data: dict[str, Any]) -> None:
    await broadcast_trading_ws("order_executed", data)


async def broadcast_order_update(data: dict[str, Any]) -> None:
    # Sync/LTP polls must not re-fire order_executed (that drives the buy toast).
    await broadcast_trading_ws("order_update", data)


async def broadcast_portfolio_update(data: dict[str, Any]) -> None:
    await broadcast_trading_ws("portfolio_update", data)
