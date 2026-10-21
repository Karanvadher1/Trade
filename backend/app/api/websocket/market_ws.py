import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)
router = APIRouter()

_connections: list[WebSocket] = []


async def broadcast_market(payload: dict) -> None:
    """Fan-out to clients; never let one slow/dead socket block live ticks."""
    if not _connections:
        return
    dead: list[WebSocket] = []
    # Snapshot — clients may connect/disconnect during send.
    clients = list(_connections)
    for ws in clients:
        try:
            await asyncio.wait_for(ws.send_json(payload), timeout=0.5)
        except Exception:
            dead.append(ws)
    if dead:
        for ws in dead:
            try:
                _connections.remove(ws)
            except ValueError:
                pass


@router.websocket("/ws/market")
async def market_websocket(websocket: WebSocket):
    await websocket.accept()
    _connections.append(websocket)
    logger.info("Market WebSocket client connected (%d total)", len(_connections))
    try:
        while True:
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
            except (json.JSONDecodeError, TypeError):
                continue
            if msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        try:
            _connections.remove(websocket)
        except ValueError:
            pass
        logger.info("Market WebSocket client disconnected (%d left)", len(_connections))
