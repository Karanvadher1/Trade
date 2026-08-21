import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)
router = APIRouter()

_connections: list[WebSocket] = []


async def broadcast_market(payload: dict) -> None:
    disconnected = []
    for ws in _connections:
        try:
            await ws.send_json(payload)
        except Exception:
            disconnected.append(ws)
    for ws in disconnected:
        _connections.remove(ws)


@router.websocket("/ws/market")
async def market_websocket(websocket: WebSocket):
    await websocket.accept()
    _connections.append(websocket)
    logger.info("Market WebSocket client connected (%d total)", len(_connections))
    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            if msg.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        _connections.remove(websocket)
        logger.info("Market WebSocket client disconnected")
