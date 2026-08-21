"""Upstox Portfolio Stream Feed — real-time order, position, holding updates."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import websockets
from websockets.exceptions import ConnectionClosed

from app.config import get_settings
from app.infrastructure.upstox.client import UpstoxClient

logger = logging.getLogger(__name__)

PortfolioCallback = Callable[[dict[str, Any]], Awaitable[None]]

UPDATE_TYPES = "order,gtt_order,position,holding"


class UpstoxPortfolioStreamFeed:
    """Connect to Upstox portfolio WebSocket and dispatch JSON updates."""

    RECONNECT_DELAY = 5
    PING_INTERVAL = 20
    AUTHORIZE_PATH = "/feed/portfolio-stream-feed/authorize"

    def __init__(
        self,
        client: UpstoxClient,
        on_update: PortfolioCallback,
    ) -> None:
        self._settings = get_settings()
        self._client = client
        self._on_update = on_update
        self._running = False
        self._ws = None
        self._message_count = 0

    async def start(self) -> None:
        if not self._client._access_token:
            logger.info("Portfolio stream skipped (no Upstox token)")
            return
        from app.services.trading_mode import is_paper_trading

        if is_paper_trading():
            logger.info("Portfolio stream skipped (sandbox mode — no live portfolio WS)")
            return

        self._running = True
        while self._running:
            try:
                await self._connect_and_listen()
            except ConnectionClosed as exc:
                logger.warning("Portfolio stream connection closed: %s", exc)
            except Exception as exc:
                logger.error("Portfolio stream error: %s", exc)
            if self._running:
                logger.info("Reconnecting portfolio stream in %ds...", self.RECONNECT_DELAY)
                await asyncio.sleep(self.RECONNECT_DELAY)

    async def stop(self) -> None:
        self._running = False
        if self._ws:
            await self._ws.close()

    async def _resolve_ws_url(self) -> str:
        full_url = f"{self._settings.upstox_base_url}{self.AUTHORIZE_PATH}?update_types={UPDATE_TYPES}"
        return await self._client.get_redirect_url(full_url)

    async def _connect_and_listen(self) -> None:
        ws_url = await self._resolve_ws_url()
        logger.info("Connecting to Upstox portfolio stream")

        async with websockets.connect(
            ws_url,
            ping_interval=self.PING_INTERVAL,
            ping_timeout=10,
            max_size=2 * 1024 * 1024,
        ) as ws:
            self._ws = ws
            self._message_count = 0
            async for message in ws:
                if not self._running:
                    break
                await self._handle_message(message)

    async def _handle_message(self, message: str | bytes) -> None:
        if isinstance(message, bytes):
            message = message.decode("utf-8", errors="replace")

        self._message_count += 1
        if self._message_count <= 3:
            logger.info("Portfolio stream message #%d", self._message_count)

        try:
            payload = json.loads(message)
        except (json.JSONDecodeError, TypeError):
            return

        if not isinstance(payload, dict):
            return

        update_type = payload.get("update_type")
        if not update_type:
            return

        try:
            await self._on_update(payload)
        except Exception as exc:
            logger.error(
                "Portfolio update handler failed (%s): %s",
                update_type,
                exc,
                exc_info=True,
            )
