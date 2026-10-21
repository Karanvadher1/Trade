import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime

import websockets
from websockets.exceptions import ConnectionClosed

from app.config import get_settings
from app.infrastructure.upstox.client import UpstoxClient
from app.infrastructure.upstox.feed_parse import ParsedFeedTick, parse_feed_entry
from app.infrastructure.upstox.instrument_keys import filter_api_instrument_keys, normalize_instrument_key

logger = logging.getLogger(__name__)

TickCallback = Callable[[ParsedFeedTick, datetime], Awaitable[None]]
ConnectCallback = Callable[[], Awaitable[None]]


class UpstoxWebSocketFeed:
    """Upstox Market Data Feed V3 — ltpc or full mode."""

    RECONNECT_DELAY = 5
    PING_INTERVAL = 20
    IDLE_RECONNECT_SECONDS = 25
    WS_URL = "wss://api.upstox.com/v3/feed/market-data-feed"

    def __init__(
        self,
        client: UpstoxClient,
        on_tick: TickCallback,
        on_connect: ConnectCallback | None = None,
    ) -> None:
        self._settings = get_settings()
        self._client = client
        self._on_tick = on_tick
        self._on_connect = on_connect
        self._running = False
        self._instrument_keys: list[str] = []
        self._subscribed_keys: list[str] = []
        self._ws = None
        self._tick_count = 0
        self._message_count = 0
        self._last_message_at: datetime | None = None
        self._zero_tick_messages = 0
        # Latest-wins mailbox — never spawn unbounded create_task per tick
        # (that saturated the event loop after ~10–15 minutes).
        self._tick_mailbox: dict[str, tuple[ParsedFeedTick, datetime]] = {}
        self._tick_event = asyncio.Event()
        self._drain_task: asyncio.Task | None = None
        self._dropped_ticks = 0

    def set_instruments(self, keys: list[str]) -> None:
        next_keys = filter_api_instrument_keys(keys)
        # Compare as sets so key-order churn does not force Upstox resubscribes
        # (resubscribe pauses the feed and freezes live prices).
        if set(next_keys) == set(self._instrument_keys):
            return
        self._instrument_keys = next_keys

    async def start(self) -> None:
        if not self._client._access_token:
            logger.info("WebSocket feed skipped (no Upstox token)")
            return

        self._running = True
        while self._running:
            try:
                await self._connect_and_listen()
            except ConnectionClosed as e:
                logger.warning("WebSocket connection closed: %s", e)
            except Exception as e:
                logger.error("WebSocket feed error: %s", e)
            if self._running:
                logger.info("Reconnecting WebSocket in %ds...", self.RECONNECT_DELAY)
                await asyncio.sleep(self.RECONNECT_DELAY)

    async def stop(self) -> None:
        self._running = False
        self._tick_event.set()
        if self._drain_task and not self._drain_task.done():
            self._drain_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._drain_task
        if self._ws:
            await self._ws.close()

    def _ws_headers(self) -> list[tuple[str, str]]:
        token = self._client._access_token
        if not token:
            return []
        return [("Authorization", f"Bearer {token}")]

    async def _connect_and_listen(self) -> None:
        mode = self._settings.upstox_ws_mode
        logger.info("Connecting to Upstox WebSocket feed (mode=%s)", mode)

        async with websockets.connect(
            self.WS_URL,
            additional_headers=self._ws_headers(),
            ping_interval=self.PING_INTERVAL,
            ping_timeout=10,
            max_size=10 * 1024 * 1024,
        ) as ws:
            self._ws = ws
            self._subscribed_keys = []
            self._last_message_at = datetime.utcnow()
            self._tick_mailbox.clear()
            await self._subscribe(ws)

            if self._on_connect:
                asyncio.create_task(self._on_connect())

            idle_task = asyncio.create_task(self._idle_watchdog(ws))
            self._drain_task = asyncio.create_task(self._drain_ticks())

            try:
                async for message in ws:
                    if not self._running:
                        break
                    self._last_message_at = datetime.utcnow()
                    if set(self._instrument_keys) != set(self._subscribed_keys):
                        await self._subscribe(ws)
                    await self._handle_message(message)
            finally:
                idle_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await idle_task
                if self._drain_task and not self._drain_task.done():
                    self._drain_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await self._drain_task
                self._drain_task = None

    async def _idle_watchdog(self, ws) -> None:
        """Reconnect when Upstox stops sending ticks (bad subscription / stale socket)."""
        while self._running:
            await asyncio.sleep(self.IDLE_RECONNECT_SECONDS)
            if not self._running:
                return
            last = self._last_message_at
            if last and (datetime.utcnow() - last).total_seconds() >= self.IDLE_RECONNECT_SECONDS:
                logger.warning(
                    "Upstox WS idle for %ds with %d ticks — reconnecting",
                    self.IDLE_RECONNECT_SECONDS,
                    self._tick_count,
                )
                await ws.close()
                return

    async def _subscribe(self, ws) -> None:
        if not self._instrument_keys:
            return

        sub_msg = {
            "guid": str(uuid.uuid4()),
            "method": "sub",
            "data": {
                "mode": self._settings.upstox_ws_mode,
                "instrumentKeys": self._instrument_keys,
            },
        }
        # Upstox V3 requires subscription payloads as BINARY frames (see upstox-python-sdk).
        await ws.send(json.dumps(sub_msg).encode("utf-8"))
        self._subscribed_keys = list(self._instrument_keys)
        logger.info(
            "Subscribed to %d instruments via WebSocket (mode=%s)",
            len(self._instrument_keys),
            self._settings.upstox_ws_mode,
        )

    def _enqueue_tick(self, tick: ParsedFeedTick, ts: datetime) -> None:
        key = normalize_instrument_key(tick.instrument_key)
        if key in self._tick_mailbox:
            self._dropped_ticks += 1
            if self._dropped_ticks in (100, 1000) or self._dropped_ticks % 5000 == 0:
                logger.warning(
                    "Tick coalescer dropped %d intermediate ticks (mailbox backpressure)",
                    self._dropped_ticks,
                )
        self._tick_mailbox[key] = (tick, ts)
        self._tick_event.set()

    def _is_nifty_key(self, key: str) -> bool:
        upper = key.upper()
        return "NIFTY" in upper and ("INDEX" in upper or upper.startswith("NSE_INDEX"))

    async def _drain_ticks(self) -> None:
        """Single worker: process latest tick per instrument (NIFTY first)."""
        while self._running:
            try:
                await self._tick_event.wait()
            except asyncio.CancelledError:
                raise
            self._tick_event.clear()
            batch = self._tick_mailbox
            self._tick_mailbox = {}
            if not batch:
                continue

            items = sorted(
                batch.items(),
                key=lambda kv: (0 if self._is_nifty_key(kv[0]) else 1, kv[0]),
            )
            for _key, (tick, ts) in items:
                if not self._running:
                    return
                try:
                    await self._dispatch_tick(tick, ts)
                except Exception as e:
                    logger.error(
                        "Tick handler failed for %s: %s",
                        tick.instrument_key,
                        e,
                        exc_info=True,
                    )
            if self._tick_mailbox:
                self._tick_event.set()

    async def _handle_message(self, message) -> None:
        self._message_count += 1
        if self._message_count <= 3:
            kind = "binary" if isinstance(message, bytes) else "text"
            logger.info("Upstox WS message #%d (%s)", self._message_count, kind)

        if isinstance(message, bytes):
            ticks, msg_type = self._decode_protobuf(message)
            if not ticks:
                self._zero_tick_messages += 1
                if msg_type != "market_info" and self._zero_tick_messages <= 5:
                    logger.warning(
                        "WS %s produced 0 ticks (%d bytes, total_ticks=%d)",
                        msg_type or "unknown",
                        len(message),
                        self._tick_count,
                    )
            ts = datetime.utcnow()
            for tick in ticks:
                self._enqueue_tick(tick, ts)
            return

        try:
            data = json.loads(message)
        except (json.JSONDecodeError, TypeError):
            return

        msg_type = data.get("type")
        if msg_type == "market_info":
            logger.info("Market status received: %s", data.get("marketInfo", {}))
            return

        if msg_type in ("live_feed", "initial_feed"):
            ts = datetime.utcnow()
            for instrument_key, feed_data in data.get("feeds", {}).items():
                tick = parse_feed_entry(
                    normalize_instrument_key(instrument_key), feed_data
                )
                if tick:
                    self._enqueue_tick(tick, ts)

    async def _dispatch_tick(self, tick: ParsedFeedTick, ts: datetime) -> None:
        self._tick_count += 1
        if self._tick_count <= 5 or self._tick_count % 500 == 0:
            ohlc = tick.minute_ohlc
            logger.info(
                "WS tick #%d %s ltp=%s ohlc=%s/%s/%s/%s",
                self._tick_count,
                tick.instrument_key,
                tick.ltp,
                ohlc.open if ohlc else "—",
                ohlc.high if ohlc else "—",
                ohlc.low if ohlc else "—",
                ohlc.close if ohlc else "—",
            )
        try:
            await self._on_tick(tick, ts)
        except Exception as e:
            logger.error("Tick handler failed for %s: %s", tick.instrument_key, e, exc_info=True)
            # Shared strategy DB session can enter PendingRollback after a failed
            # SQL statement — clear it so later ticks / auto-trade can continue.
            # Skip while strategy lock is held (signal/auto-buy may be mid-flight).
            try:
                from app.app_state import get_app_state

                state = get_app_state()
                monitor = state.market_monitor if state else None
                session = getattr(monitor, "_db_session", None) if monitor else None
                lock = getattr(monitor, "_strategy_db_lock", None) if monitor else None
                if session is not None and (lock is None or not lock.locked()):
                    await session.rollback()
            except Exception:
                logger.debug("Tick-handler session rollback skipped", exc_info=True)

    def _decode_protobuf(self, data: bytes) -> tuple[list[ParsedFeedTick], str | None]:
        ticks: list[ParsedFeedTick] = []
        msg_type: str | None = None
        try:
            from google.protobuf import json_format

            try:
                from upstox_client.feeder.proto import MarketDataFeedV3_pb2 as market_data_feed_v3_pb2
            except ImportError:
                from upstox_client.feeder.proto import market_data_feed_v3_pb2  # type: ignore

            feed_response = market_data_feed_v3_pb2.FeedResponse()
            feed_response.ParseFromString(data)
            feed_dict = json_format.MessageToDict(feed_response)
            msg_type = feed_dict.get("type")

            if msg_type == "market_info":
                return ticks, msg_type

            feeds = feed_dict.get("feeds")
            if not feeds:
                return ticks, msg_type

            for instrument_key, feed_data in feeds.items():
                tick = parse_feed_entry(
                    normalize_instrument_key(instrument_key), feed_data
                )
                if tick:
                    ticks.append(tick)
        except ImportError:
            logger.warning("Protobuf decoder not available — install upstox-python-sdk")
        except Exception as e:
            logger.warning("Protobuf decode error: %s", e)
        return ticks, msg_type
