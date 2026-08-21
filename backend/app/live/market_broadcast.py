"""Fan-out live price/chart events to /ws/market only."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

_MONITOR_TO_WS: dict[str, str] = {
    "market_update": "nifty_tick",
    "candle_close": "candle_close",
    "chart_candle": "chart_candle",
    "chart_tick": "chart_tick",
    "option_tick": "option_tick",
    "chart_refresh": "chart_refresh",
    "auth_lost": "auth_lost",
}


async def broadcast_market_ws(event: str, data: Any) -> None:
    try:
        from app.api.websocket import market_ws

        await market_ws.broadcast_market({"event": event, "data": data})
    except Exception as exc:
        logger.warning("market WS broadcast failed (%s): %s", event, exc)


async def dispatch_monitor_market_event(event_type: str, data: Any) -> None:
    """Map internal monitor events to client /ws/market payloads."""
    ws_event = _MONITOR_TO_WS.get(event_type)
    if not ws_event:
        logger.debug("Unknown monitor market event: %s", event_type)
        return
    await broadcast_market_ws(ws_event, data)
