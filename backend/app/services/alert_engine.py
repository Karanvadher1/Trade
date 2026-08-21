import logging
from collections.abc import Callable, Awaitable
from datetime import datetime
from uuid import UUID

from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.events import SignalTriggeredEvent
from app.core.interfaces.filters import FilterContext
from app.core.interfaces.notifications import AlertPayload, INotificationChannel
from app.core.interfaces.repositories import INotificationRepository
from app.services.filter_registry import FilterRegistry
from app.services.risk_manager import RiskManagerService

logger = logging.getLogger(__name__)

BroadcastCallback = Callable[[dict], Awaitable[None]]


class AlertEngine:
    def __init__(
        self,
        risk_manager: RiskManagerService,
        filter_registry: FilterRegistry,
        notification_repo: INotificationRepository,
        notification_channels: list[INotificationChannel] | None = None,
        filters_enabled: dict[str, bool] | None = None,
        telegram_chat_id: str | None = None,
        enabled_channels: list[str] | None = None,
    ) -> None:
        self._risk_manager = risk_manager
        self._filter_registry = filter_registry
        self._notification_repo = notification_repo
        self._channels = notification_channels or []
        self._filters_enabled = filters_enabled or {}
        self._telegram_chat_id = telegram_chat_id
        self._enabled_channels = enabled_channels or ["browser", "desktop"]
        self._broadcast_callbacks: list[BroadcastCallback] = []

    def on_broadcast(self, callback: BroadcastCallback) -> None:
        self._broadcast_callbacks.append(callback)

    async def process_signal(
        self,
        signal: TradeSignal,
        nifty_candles: list,
        option_candles: list,
        *,
        nifty_setup=None,
        option_setup=None,
        today_executions: int | None = None,
        today_pnl: float | None = None,
    ) -> bool:
        can_emit, reason = self._risk_manager.can_emit_signal(
            today_executions=today_executions,
            today_pnl=today_pnl,
        )
        if not can_emit:
            logger.warning("Signal blocked by risk manager: %s", reason)
            return False

        from app.core.domain.entities.trade_setup import TradeSetup
        from decimal import Decimal

        if nifty_setup is None:
            nifty_setup = TradeSetup(
                direction=signal.direction,
                asset_type="NIFTY",
                symbol="NIFTY",
                timeframe=signal.timeframe,
                setup_high=Decimal("0"),
                setup_low=Decimal("0"),
                candle_count=3,
            )
        if option_setup is None:
            option_setup = TradeSetup(
                direction=signal.direction,
                asset_type="OPTION",
                symbol=signal.option_symbol,
                timeframe=signal.timeframe,
                setup_high=Decimal("0"),
                setup_low=Decimal("0"),
                candle_count=3,
            )

        filter_context = FilterContext(
            direction=signal.direction,
            nifty_candles=nifty_candles,
            option_candles=option_candles,
            nifty_setup=nifty_setup,
            option_setup=option_setup,
            nifty_value=signal.nifty_value,
            nearest_support=signal.nearest_support,
            nearest_resistance=signal.nearest_resistance,
            filters_enabled=self._filters_enabled,
        )

        chain_result = await self._filter_registry.run_chain(filter_context)
        if not chain_result.passed:
            logger.info("Signal filtered out by plugin chain")
            return False

        adjusted_strength = float(signal.signal_strength) + chain_result.total_score_adjustment
        adjusted_strength = max(0, min(100, adjusted_strength))

        payload = AlertPayload(
            signal_id=signal.id,
            direction=signal.direction.value,
            timeframe=signal.timeframe,
            nifty_value=float(signal.nifty_value),
            option_symbol=signal.option_symbol,
            option_premium=float(signal.option_premium),
            entry_price=float(signal.entry_price),
            nearest_support=float(signal.nearest_support),
            nearest_resistance=float(signal.nearest_resistance),
            signal_strength=adjusted_strength,
            triggered_at=signal.triggered_at.isoformat(),
        )

        event = SignalTriggeredEvent(
            signal_id=signal.id,
            direction=signal.direction.value,
            option_symbol=signal.option_symbol,
            signal_strength=adjusted_strength,
            triggered_at=signal.triggered_at,
        )

        ws_payload = {
            "event": "signal_triggered",
            "data": {
                **payload.__dict__,
                "signal_id": str(payload.signal_id),
                "actions": ["BUY_NOW", "IGNORE", "VIEW_CHART"],
            },
        }

        for callback in self._broadcast_callbacks:
            await callback(ws_payload)

        await self._send_notifications(payload)
        self._risk_manager.record_signal()
        logger.info("Alert emitted for signal %s (%s)", signal.id, signal.direction.value)
        return True

    async def process_breakout(self, setup) -> None:
        """Browser/desktop alert when NIFTY breakout confirms (before full trade signal)."""
        from app.api.v1.trade_helpers import breakout_price

        direction = setup.direction.value
        level = breakout_price(setup)
        ws_payload = {
            "event": "breakout_confirmed",
            "data": {
                "direction": direction,
                "timeframe": setup.timeframe,
                "breakout_price": level,
                "setup_high": float(setup.setup_high),
                "setup_low": float(setup.setup_low),
                "confirmed_at": (
                    setup.confirmed_at.isoformat() if setup.confirmed_at else None
                ),
            },
        }
        for callback in self._broadcast_callbacks:
            await callback(ws_payload)
        logger.info(
            "%s NIFTY breakout confirmed at %s (%s) — waiting for matching ITM option",
            direction,
            level,
            setup.timeframe,
        )

    async def _send_notifications(self, payload: AlertPayload) -> None:
        title = f"🚨 {payload.direction} Signal — NIFTY {payload.timeframe}"
        body = (
            f"NIFTY: {payload.nifty_value:.2f}\n"
            f"Option: {payload.option_symbol}\n"
            f"Premium: ₹{payload.option_premium:.2f}\n"
            f"Strength: {payload.signal_strength:.1f}/100\n"
            f"Support: {payload.nearest_support:.2f} | Resistance: {payload.nearest_resistance:.2f}"
        )

        for channel in self._channels:
            if channel.channel_name not in self._enabled_channels:
                continue
            recipient = self._telegram_chat_id if channel.channel_name == "telegram" else None
            try:
                success = await channel.send(payload, recipient)
                status = "sent" if success else "failed"
                await self._notification_repo.save(
                    user_id=None,
                    signal_id=payload.signal_id,
                    channel=channel.channel_name,
                    title=title,
                    body=body,
                    status=status,
                )
            except Exception as e:
                logger.error("Notification failed via %s: %s", channel.channel_name, e)
                await self._notification_repo.save(
                    user_id=None,
                    signal_id=payload.signal_id,
                    channel=channel.channel_name,
                    title=title,
                    body=body,
                    status="failed",
                    metadata={"error": str(e)},
                )
