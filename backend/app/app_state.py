import asyncio
import logging
from dataclasses import dataclass, field

from app.api.v1.schemas import PositionItem
from app.services.alert_engine import AlertEngine
from app.services.market_monitor import MarketMonitorService
from app.services.token_service import TokenService

logger = logging.getLogger(__name__)

_app_state: "AppState | None" = None


@dataclass
class AppState:
    token_service: TokenService | None = None
    market_monitor: MarketMonitorService | None = None
    alert_engine: AlertEngine | None = None
    market_session: object | None = None
    strategy_engine_hub: object | None = None
    monitor_task: asyncio.Task | None = None
    ws_feed_task: asyncio.Task | None = None
    portfolio_feed_task: asyncio.Task | None = None
    positions: dict[str, PositionItem] = field(default_factory=dict)
    _shutdown: bool = field(default=False, repr=False)

    def upsert_position(self, item: PositionItem) -> None:
        if item.quantity == 0:
            self.positions.pop(item.instrument_key, None)
        else:
            self.positions[item.instrument_key] = item

    def list_positions(self) -> list[PositionItem]:
        return list(self.positions.values())

    async def stop_market_monitor(self) -> None:
        if self.market_monitor:
            await self.market_monitor.stop()
        if self.market_session is not None:
            await self.market_session.close()
            self.market_session = None
        if self.monitor_task and not self.monitor_task.done():
            self.monitor_task.cancel()
            try:
                await self.monitor_task
            except asyncio.CancelledError:
                pass
            self.monitor_task = None
        if self.ws_feed_task and not self.ws_feed_task.done():
            self.ws_feed_task.cancel()
            try:
                await self.ws_feed_task
            except asyncio.CancelledError:
                pass
            self.ws_feed_task = None
        if self.portfolio_feed_task and not self.portfolio_feed_task.done():
            self.portfolio_feed_task.cancel()
            try:
                await self.portfolio_feed_task
            except asyncio.CancelledError:
                pass
            self.portfolio_feed_task = None
        self.positions.clear()
        self.strategy_engine_hub = None

    async def restart_market_monitor(self) -> None:
        await self.stop_market_monitor()
        from app.startup import start_market_services

        await start_market_services(self, restart=True)


def get_app_state() -> AppState | None:
    return _app_state


def set_app_state(state: AppState) -> None:
    global _app_state
    _app_state = state
