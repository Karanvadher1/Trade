import logging
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.container import create_services
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import AssetType, Direction, OrderStatus, SetupStatus, SignalStatus
from app.core.exceptions import ConfirmationRequiredError, OrderExecutionError, SignalNotFoundError, UpstoxAPIError
from app.core.interfaces.repositories import IAuditLogRepository, ITradeSetupRepository, ITradeSignalRepository
from app.infrastructure.database.models import TradeExecutionModel, TradeSignalModel
from app.infrastructure.upstox.market_data import resolve_quote
from app.infrastructure.upstox.orders import UpstoxOrderService, _extract_order_id_from_payload
from app.services.lot_size import LotSizeService
from app.services.order_broadcast import broadcast_order_executed
from app.infrastructure.upstox.errors import friendly_upstox_error
from app.services.risk_manager import RiskManagerService
from app.services.trading_mode import is_paper_trading

logger = logging.getLogger(__name__)

PHASE_SUBMITTING = "submitting"
PHASE_BUY_PENDING = "buy_pending"
PHASE_AWAITING_SELL = "awaiting_sell"
PHASE_SELL_PENDING = "sell_pending"
PHASE_COMPLETE = "complete"
LEG_SELL = "sell"

_TERMINAL_ORDER_STATUSES = frozenset(
    {
        OrderStatus.CANCELLED.value,
        OrderStatus.REJECTED.value,
        OrderStatus.FILLED.value,
        "cancelled",
        "canceled",
        "filled",
        "complete",
        "completed",
        "rejected",
    }
)


def parse_execution_id(raw: str | UUID) -> UUID:
    """Accept execution UUID or legacy virtual sell id ``{uuid}:sell``."""
    text = str(raw).strip()
    if text.endswith(":sell"):
        text = text.rsplit(":", 1)[0]
    return UUID(text)


async def _load_execution_row(
    session: AsyncSession,
    execution_id: UUID,
) -> tuple[TradeExecutionModel, TradeSignalModel]:
    result = await session.execute(
        select(TradeExecutionModel, TradeSignalModel)
        .join(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
        .where(TradeExecutionModel.id == execution_id)
    )
    row = result.first()
    if not row:
        raise OrderExecutionError(f"Execution {execution_id} not found")
    return row


async def _resolve_execution_for_leg(
    session: AsyncSession,
    execution_id: UUID,
    leg: str,
) -> tuple[TradeExecutionModel, TradeSignalModel]:
    """Resolve buy parent or sell child row for modify/cancel."""
    leg_norm = leg.lower().strip()
    try:
        execution, signal = await _load_execution_row(session, execution_id)
    except OrderExecutionError:
        if ":sell" in str(execution_id):
            raise
        raise

    meta = execution.metadata_ or {}
    if meta.get("leg") == LEG_SELL:
        return execution, signal

    if leg_norm == "sell":
        child_id = meta.get("sell_execution_id")
        if child_id:
            return await _load_execution_row(session, UUID(child_id))
        if meta.get("sell_order_id") and meta.get("phase") == PHASE_SELL_PENDING:
            return execution, signal
        raise OrderExecutionError("No sell order record for this trade")

    return execution, signal


def _mark_buy_placed_success(
    execution: TradeExecutionModel,
    order_response: dict,
    *,
    price_type: str = "limit",
) -> None:
    """Record broker order id after placement — mark filled immediately when broker already filled."""
    order_id = order_response.get("order_id") or execution.order_id
    if not order_id:
        return

    entry = order_response.get("entry_price") or order_response.get("price")
    entry_f = float(entry) if entry is not None else float(execution.price or 0)
    is_market = price_type == "market" or "MARKET" in (execution.order_type or "").upper()
    broker_status = str(
        order_response.get("broker_status") or order_response.get("status") or ""
    ).lower()
    already_filled = broker_status in {
        "complete",
        "completed",
        "filled",
        "traded",
        "executed",
    }

    meta = dict(execution.metadata_ or {})
    if already_filled and (is_market or order_response.get("sandbox")):
        # Paper MARKET (and any instant fill) — do not leave the row "waiting".
        meta.update(
            {
                "phase": PHASE_AWAITING_SELL,
                "buy_order_id": order_id,
                "entry_status": "COMPLETED",
                "entry_avg_price": entry_f if entry_f > 0 else meta.get("entry_avg_price"),
                "entry_price": entry_f if entry_f > 0 else meta.get("entry_price"),
                "broker_status": "complete",
                "status_detail": (
                    f"Market buy filled @ ₹{entry_f:.2f}"
                    if entry_f > 0
                    else "Market buy filled"
                ),
                "buy_placed_at": datetime.utcnow().isoformat(),
                "price_type": price_type,
            }
        )
        execution.status = "active"
    else:
        label = "Market buy submitted" if is_market else "Buy limit submitted"
        meta.update(
            {
                "phase": PHASE_BUY_PENDING,
                "buy_order_id": order_id,
                "entry_status": "OPEN",
                "entry_price": entry_f if entry_f > 0 else meta.get("entry_price"),
                "broker_status": "placed",
                "status_detail": f"{label} · id {order_id} — waiting for broker fill",
                "buy_placed_at": datetime.utcnow().isoformat(),
                "price_type": price_type,
            }
        )
        execution.status = OrderStatus.PENDING.value

    if order_response.get("sandbox"):
        meta["sandbox"] = True
    if order_response.get("paper_trading"):
        meta["paper_trading"] = True
    if order_response.get("placement_warning"):
        meta["placement_warning"] = order_response["placement_warning"]
    if order_response.get("tag"):
        meta["app_order_tag"] = order_response["tag"]

    execution.order_id = order_id
    execution.metadata_ = meta
    if entry_f > 0:
        execution.price = entry_f


def _buy_metadata(order_response: dict) -> dict:
    order_id = order_response.get("order_id")
    entry = order_response.get("entry_price") or order_response.get("price")
    meta: dict = {
        "phase": PHASE_BUY_PENDING,
        "target_price": None,
        "entry_status": "OPEN",
        "target_status": None,
        "status_detail": (
            f"Buy order placed · id {order_id}"
            if order_id
            else "Buy placement failed — no order id"
        ),
        "buy_order_id": order_id,
        "entry_price": float(entry) if entry is not None else None,
        "broker_status": "placed" if order_id else None,
    }
    for key, value in order_response.items():
        if key in meta:
            continue
        if isinstance(value, Decimal):
            meta[key] = float(value)
        elif isinstance(value, dict):
            meta[key] = {
                k: float(v) if isinstance(v, Decimal) else v for k, v in value.items()
            }
        elif key not in ("raw_response",):
            meta[key] = value
    return meta


def _sell_metadata(order_response: dict, target: float | None) -> dict:
    order_type = order_response.get("order_type", "LIMIT_SELL")
    is_market = "MARKET" in str(order_type).upper()
    if is_market or target is None:
        detail = "Market sell pending"
    else:
        detail = f"Sell limit pending at ₹{target:.2f} — modify until filled"
    meta = {
        "phase": PHASE_SELL_PENDING,
        "sell_order_id": order_response.get("order_id"),
        "target_status": "OPEN",
        "status_detail": detail,
        "sell_order_type": order_type,
    }
    if target is not None:
        meta["target_price"] = target
    return meta


class OrderExecutionService:
    def __init__(
        self,
        signal_repo: ITradeSignalRepository,
        setup_repo: ITradeSetupRepository,
        order_service: UpstoxOrderService,
        risk_manager: RiskManagerService,
        audit_repo: IAuditLogRepository,
        session: AsyncSession,
        lot_size_service: LotSizeService | None = None,
    ) -> None:
        self._signal_repo = signal_repo
        self._setup_repo = setup_repo
        self._order_service = order_service
        self._risk_manager = risk_manager
        self._audit_repo = audit_repo
        self._session = session
        if lot_size_service is None:
            services = create_services()
            lot_size_service = LotSizeService(services["market_data"])
        self._lot_size_service = lot_size_service

    async def _resolve_instrument_ltp(
        self,
        instrument_key: str,
        fallback: float,
        *,
        allow_rest: bool = True,
    ) -> float:
        """Best-effort LTP at order time — monitor cache first (fast), optional REST."""
        from app.app_state import get_app_state

        state = get_app_state()
        if state and state.market_monitor:
            live = state.market_monitor._resolve_live_ltp(instrument_key)
            if live is not None and live > 0:
                return float(live)

        if allow_rest:
            try:
                services = create_services()
                quotes = await services["market_data"].get_quote([instrument_key])
                quote = resolve_quote(quotes, instrument_key)
                if quote and quote.ltp and quote.ltp > 0:
                    return float(quote.ltp)
            except Exception as exc:
                logger.debug("LTP lookup for order failed: %s", exc)
            return fallback if fallback > 0 else 0.0

        # Cache miss with allow_rest=False: do NOT return signal/entry fallback as if it
        # were live LTP (paper buys were filling stale and SL hit immediately).
        return 0.0

    async def _resolve_nifty_spot(self, fallback: float) -> Decimal:
        """NIFTY LTP for breakout buys — never hard-depend on a flaky REST quote."""
        settings = get_settings()
        nifty_key = settings.nifty_instrument_key

        from app.app_state import get_app_state

        state = get_app_state()
        monitor = state.market_monitor if state else None
        if monitor is not None:
            latest = monitor.latest_nifty
            if latest and latest > 0:
                return Decimal(str(latest))
            live = monitor._resolve_live_ltp(nifty_key)
            if live is not None and live > 0:
                return Decimal(str(live))

        rest_ltp = await self._resolve_instrument_ltp(
            nifty_key, fallback=0.0, allow_rest=True
        )
        if rest_ltp > 0:
            return Decimal(str(rest_ltp))

        if fallback and fallback > 0:
            return Decimal(str(fallback))

        sandbox = float(settings.sandbox_nifty_ltp or 0)
        if sandbox > 0:
            logger.warning(
                "NIFTY spot falling back to sandbox_nifty_ltp=%.2f", sandbox
            )
            return Decimal(str(sandbox))
        return Decimal("0")

    async def _record_failed_manual_buy(
        self,
        *,
        error: str,
        instrument_key: str | None,
        option_symbol: str | None,
        direction: str,
        quantity: int | None,
        user_id: UUID | None = None,
    ) -> None:
        """Persist a failed buy attempt so it appears under Failed orders."""
        key = (instrument_key or "").strip() or f"MANUAL|{direction}"
        qty = int(quantity) if quantity and quantity > 0 else 0
        if qty <= 0:
            qty = int(get_settings().default_nifty_lot_size or 65)
        try:
            try:
                await self._session.rollback()
            except Exception:
                logger.debug("rollback before failed-buy record skipped", exc_info=True)

            execution = TradeExecutionModel(
                id=uuid4(),
                signal_id=None,
                user_id=user_id,
                order_id=None,
                instrument_key=key,
                quantity=qty,
                order_type="MARKET_BUY",
                price=None,
                status=OrderStatus.FAILED.value,
                executed_at=datetime.utcnow(),
                metadata_={
                    "phase": "failed",
                    "leg": "buy",
                    "broker_status": "failed",
                    "status_detail": error,
                    "placement_error": error,
                    "trade_origin": "manual",
                    "option_symbol": option_symbol,
                    "direction": direction,
                    "price_type": "market",
                },
            )
            self._session.add(execution)
            await self._audit_repo.log(
                action="ORDER_BUY_FAILED",
                entity_type="trade_execution",
                entity_id=str(execution.id),
                details={
                    "error": error,
                    "instrument_key": key,
                    "option_symbol": option_symbol,
                    "direction": direction,
                    "quantity": qty,
                },
                user_id=user_id,
            )
            await self._session.commit()
        except Exception:
            logger.exception("Failed to persist manual buy failure record")

    async def _resolve_order_quantity(
        self,
        instrument_key: str,
        *,
        lots: int | None,
        quantity: int | None,
    ) -> tuple[int, int, int]:
        """Return (units, lot_size, lots_used)."""
        lot_size = await self._lot_size_service.resolve(instrument_key)
        settings = get_settings()

        if quantity is not None:
            try:
                self._lot_size_service.validate_units(quantity, lot_size)
            except ValueError as exc:
                raise OrderExecutionError(str(exc)) from exc
            lots_used = quantity // lot_size
            return quantity, lot_size, lots_used

        lots_used = lots if lots is not None else settings.default_lots
        units = self._lot_size_service.units_from_lots(lots_used, lot_size)
        return units, lot_size, lots_used

    async def _broadcast_execution(self, execution: TradeExecutionModel, signal: TradeSignalModel) -> None:
        from app.services.order_status_sync import derive_order_view

        meta = execution.metadata_ or {}
        phase = meta.get("phase", PHASE_BUY_PENDING)
        status, order_type, price_type = derive_order_view(execution, meta, phase)
        direction = (
            signal.direction.value
            if hasattr(signal.direction, "value")
            else signal.direction
        )
        await broadcast_order_executed(
            {
                "execution_id": str(execution.id),
                "signal_id": str(signal.id),
                "order_id": execution.order_id,
                "status": status,
                "order_type": order_type,
                "price_type": price_type,
                "option_symbol": signal.option_symbol,
                "direction": direction,
                "timeframe": getattr(signal, "timeframe", None),
                "quantity": execution.quantity,
                "lots": meta.get("lots"),
                "lot_size": meta.get("lot_size"),
                "price": float(execution.price) if execution.price is not None else None,
                "entry_price": float(execution.price) if execution.price is not None else None,
                "status_detail": meta.get("status_detail"),
                "trade_origin": meta.get("trade_origin") or "manual",
                "phase": phase,
            }
        )

    async def _refresh_sandbox_fill(
        self,
        execution: TradeExecutionModel,
        signal: TradeSignalModel,
        sandbox: bool | None,
    ) -> None:
        """Apply sandbox limit-fill rules immediately after place."""
        settings = get_settings()
        meta = execution.metadata_ or {}
        if not (is_paper_trading() or sandbox or meta.get("sandbox")):
            return
        if not execution.order_id:
            return
        from app.services.order_status_sync import sync_execution_status

        services = create_services()
        direction = (
            signal.direction.value
            if hasattr(signal.direction, "value")
            else signal.direction
        )
        await sync_execution_status(
            execution,
            session=self._session,
            order_service=self._order_service,
            market_data=services["market_data"],
            direction=direction,
        )

    def _trade_response_fields(
        self,
        execution: TradeExecutionModel,
        signal: TradeSignalModel,
    ) -> dict:
        from app.services.order_status_sync import derive_order_view

        meta = execution.metadata_ or {}
        phase = meta.get("phase", PHASE_BUY_PENDING)
        status, order_type, price_type = derive_order_view(execution, meta, phase)
        settings = get_settings()
        return {
            "execution_id": str(execution.id),
            "order_id": execution.order_id,
            "status": status,
            "order_type": order_type,
            "price_type": price_type,
            "instrument_key": execution.instrument_key,
            "quantity": execution.quantity,
            "lots": meta.get("lots"),
            "lot_size": meta.get("lot_size"),
            "price": float(execution.price) if execution.price else None,
            "signal_id": str(signal.id),
            "option_symbol": signal.option_symbol,
            "direction": signal.direction.value
            if hasattr(signal.direction, "value")
            else signal.direction,
            "sandbox": is_paper_trading() or bool(meta.get("sandbox")),
        }

    async def _remaining_sell_quantity(self, execution: TradeExecutionModel, meta: dict) -> int:
        from app.services.order_status_sync import _remaining_sellable_quantity

        remaining = _remaining_sellable_quantity(meta, execution)
        if remaining > 0:
            return remaining
        sold = int(meta.get("sold_quantity") or 0)
        return max(0, int(execution.quantity) - sold)

    async def _assert_no_open_sell(self, meta: dict) -> None:
        if not meta.get("sell_order_open") and not meta.get("auto_exit_placed"):
            return
        for key in ("sell_execution_id", "target_sell_execution_id", "sl_sell_execution_id"):
            sell_exec_id = meta.get(key)
            if not sell_exec_id:
                continue
            sell_exec = await self._session.get(TradeExecutionModel, UUID(sell_exec_id))
            if not sell_exec:
                continue
            sell_status = (sell_exec.status or "").lower()
            if sell_status not in _TERMINAL_ORDER_STATUSES:
                raise OrderExecutionError(
                    "Open sell order exists — wait for fill or cancel before placing another"
                )

    async def _update_parent_after_sell_fill(
        self,
        parent: TradeExecutionModel,
        sell_execution: TradeExecutionModel,
        *,
        fully_closed: bool | None = None,
    ) -> None:
        parent_meta = dict(parent.metadata_ or {})
        sold_qty = int(parent_meta.get("sold_quantity") or 0) + int(sell_execution.quantity or 0)
        parent_meta["sold_quantity"] = sold_qty
        remaining = max(0, int(parent.quantity) - sold_qty)

        parent_meta.pop("sell_order_id", None)
        parent_meta.pop("sell_execution_id", None)
        parent_meta.pop("target_price", None)
        parent_meta["sell_order_open"] = False

        if fully_closed is False or remaining > 0:
            parent_meta["phase"] = PHASE_AWAITING_SELL
            parent_meta["status_detail"] = (
                f"Partial sell filled — {remaining} units remaining"
                if remaining > 0
                else "Sell filled — position may still be open at broker"
            )
            parent.status = "awaiting_sell"
        else:
            sell_meta = sell_execution.metadata_ or {}
            exit_fill = float(
                sell_meta.get("target_avg_price")
                or sell_meta.get("exit_avg_price")
                or sell_execution.price
                or 0
            )
            parent_meta["phase"] = PHASE_COMPLETE
            if exit_fill > 0:
                parent_meta["exit_price"] = exit_fill
                parent_meta["exit_avg_price"] = exit_fill
                entry_px = float(
                    parent_meta.get("entry_avg_price")
                    or parent.price
                    or parent_meta.get("entry_price")
                    or 0
                )
                if entry_px > 0:
                    parent.pnl = (exit_fill - entry_px) * int(parent.quantity or 0)
                parent_meta["status_detail"] = (
                    f"Sell filled @ ₹{exit_fill:.2f} — trade complete"
                )
            else:
                parent_meta["status_detail"] = "Sell filled — trade complete"
            parent.status = OrderStatus.FILLED.value

        parent.metadata_ = parent_meta
        if parent_meta.get("phase") == PHASE_COMPLETE:
            try:
                from app.ml_data.hooks import hook_trade_complete

                sell_meta = sell_execution.metadata_ or {}
                hook_trade_complete(
                    parent,
                    parent_meta,
                    exit_role=sell_meta.get("exit_role"),
                )
            except Exception:
                logger.exception("ml_data exit hook failed for parent %s", parent.id)

    async def _validate_order_cooldown(self) -> None:
        settings = get_settings()
        elapsed = await self._signal_repo.seconds_since_last_buy()
        if elapsed is None:
            return
        cooldown = settings.default_order_cooldown_seconds
        if elapsed < cooldown:
            wait = max(1, int(cooldown - elapsed))
            raise OrderExecutionError(
                f"Please wait {wait}s before placing another buy order"
            )

    async def _validate_no_pending_buy(self, signal: TradeSignal) -> None:
        if await self._signal_repo.has_pending_buy_for_signal(signal.id):
            raise OrderExecutionError("A buy order is already pending for this signal")
        if await self._signal_repo.has_pending_buy_for_setup_pair(
            signal.nifty_setup_id,
            signal.option_setup_id,
        ):
            raise OrderExecutionError(
                "A buy order is already pending for this trade setup"
            )

    async def _validate_setup_not_traded(self, signal: TradeSignal) -> None:
        if await self._signal_repo.has_buy_for_nifty_setup(signal.nifty_setup_id):
            raise OrderExecutionError("Buy already placed for this trade setup")
        if await self._signal_repo.has_buy_for_setup_pair(
            signal.nifty_setup_id,
            signal.option_setup_id,
        ):
            raise OrderExecutionError("Buy already placed for this trade setup")
        nifty_setup = await self._setup_repo.get_by_id(signal.nifty_setup_id)
        if nifty_setup is not None and await self._signal_repo.has_buy_for_equivalent_nifty_setup(
            nifty_setup.direction,
            nifty_setup.timeframe,
            nifty_setup.setup_high,
            nifty_setup.setup_low,
            confirmed_at=nifty_setup.confirmed_at,
        ):
            raise OrderExecutionError(
                "Buy already placed for this breakout setup"
            )
        if signal.instrument_key and await self._signal_repo.has_buy_for_instrument_today(
            signal.instrument_key
        ):
            raise OrderExecutionError(
                "Open buy already exists for this option — wait for Target/SL to finish"
            )

    async def _retire_traded_setups(self, signal: TradeSignal) -> None:
        """Mark NIFTY + option setups invalidated after a buy — one trade per setup."""
        for setup_id in (signal.nifty_setup_id, signal.option_setup_id):
            if not setup_id:
                continue
            setup = await self._setup_repo.get_by_id(setup_id)
            if setup is None:
                continue
            if setup.status not in (SetupStatus.PENDING, SetupStatus.CONFIRMED):
                continue
            setup.invalidate()
            await self._setup_repo.update(setup)
            logger.info(
                "Setup %s invalidated after buy on signal %s",
                setup_id,
                signal.id,
            )

    async def _persist_execution_checkpoint(self, execution: TradeExecutionModel) -> None:
        """Commit execution row before calling Upstox so placement is always traceable."""
        await self._session.commit()
        await self._session.refresh(execution)

    async def _mark_broker_placement_failed(
        self,
        execution: TradeExecutionModel,
        error: str,
        *,
        leg: str,
        user_id: UUID | None = None,
        parent_execution_id: UUID | None = None,
        signal_id: UUID | None = None,
    ) -> None:
        # Prior flush may have aborted the transaction — clear before writing failure.
        try:
            await self._session.rollback()
        except Exception:
            logger.debug("rollback before mark-failed skipped", exc_info=True)
        await self._session.refresh(execution)
        meta = dict(execution.metadata_ or {})
        meta.update(
            {
                "phase": "failed",
                "broker_status": "failed",
                "status_detail": f"Broker rejected {leg}: {error}",
                "placement_error": error,
            }
        )
        execution.status = OrderStatus.FAILED.value
        execution.metadata_ = meta
        action = "ORDER_BUY_FAILED" if leg == "buy" else "ORDER_SELL_FAILED"
        details: dict = {
            "error": error,
            "instrument_key": execution.instrument_key,
            "quantity": execution.quantity,
            "order_type": execution.order_type,
        }
        if signal_id:
            details["signal_id"] = str(signal_id)
        if parent_execution_id:
            details["parent_execution_id"] = str(parent_execution_id)
        await self._audit_repo.log(
            action=action,
            entity_type="trade_execution",
            entity_id=str(execution.id),
            details=details,
            user_id=user_id,
        )
        await self._session.commit()
        result = await self._session.execute(
            select(TradeSignalModel).where(TradeSignalModel.id == execution.signal_id)
        )
        signal = result.scalar_one_or_none()
        if signal:
            await self._broadcast_execution(execution, signal)
            from app.services.order_broadcast import broadcast_order_update
            from app.services.order_status_sync import execution_to_list_items

            for item in execution_to_list_items(execution, signal):
                await broadcast_order_update(item.model_dump(mode="json"))

    async def _place_broker_buy(
        self,
        *,
        signal: TradeSignal,
        units: int,
        price_type_norm: str,
        limit_price: float | None,
        reference_price: float,
        execution: TradeExecutionModel | None = None,
        order_tag: str | None = None,
    ) -> tuple[dict, str, float]:
        from app.services.order_bridge import create_app_order, mark_app_order_submitted, new_order_tag

        tag = order_tag or new_order_tag()
        intent_px = (
            float(limit_price)
            if price_type_norm == "limit" and limit_price is not None and limit_price > 0
            else (reference_price if reference_price > 0 else float(signal.entry_price or 0))
        )
        app_order = None
        if execution is not None:
            app_order = await create_app_order(
                self._session,
                execution_id=execution.id,
                signal_id=signal.id if hasattr(signal, "id") else None,
                instrument_key=signal.instrument_key,
                option_symbol=getattr(signal, "option_symbol", None),
                leg="buy",
                side="BUY",
                order_type="MARKET" if price_type_norm == "market" else "LIMIT",
                quantity=units,
                intent_price=intent_px if intent_px > 0 else None,
                notes="buy_place",
                tag=tag,
            )

        if price_type_norm == "market":
            order_response = await self._order_service.place_market_order(
                instrument_key=signal.instrument_key,
                quantity=units,
                transaction_type="BUY",
                reference_price=reference_price,
                tag=tag,
            )
            order_type_db = "MARKET_BUY"
            exec_price = float(
                order_response.get("entry_price")
                or order_response.get("price")
                or reference_price
            )
        else:
            resolved_limit = (
                float(limit_price)
                if limit_price is not None and limit_price > 0
                else (reference_price if reference_price > 0 else float(signal.entry_price))
            )
            order_response = await self._order_service.place_limit_order(
                instrument_key=signal.instrument_key,
                quantity=units,
                price=resolved_limit,
                transaction_type="BUY",
                tag=tag,
            )
            order_type_db = "LIMIT_BUY"
            exec_price = (
                float(order_response["price"])
                if order_response.get("price") is not None
                else resolved_limit
            )

        order_response["tag"] = tag
        if app_order is not None:
            await mark_app_order_submitted(
                self._session, app_order, order_response.get("order_id")
            )
            # Seed Table 2 immediately from place response (paper fills included).
            from app.services.order_bridge import upsert_broker_order

            seed = {
                "order_id": order_response.get("order_id"),
                "status": order_response.get("status") or order_response.get("broker_status"),
                "average_price": order_response.get("entry_price")
                or order_response.get("average_price")
                or order_response.get("price"),
                "price": order_response.get("price") or intent_px,
                "quantity": units,
                "filled_quantity": units
                if str(order_response.get("status") or "").lower()
                in ("filled", "complete", "completed")
                or str(order_response.get("broker_status") or "").lower()
                in ("complete", "filled")
                else 0,
                "pending_quantity": 0
                if str(order_response.get("broker_status") or "").lower()
                in ("complete", "filled")
                else units,
                "instrument_key": signal.instrument_key,
                "order_type": order_type_db,
                "transaction_type": "BUY",
                "tag": tag,
            }
            await upsert_broker_order(self._session, seed, app_order=app_order, tag=tag)

        return order_response, order_type_db, exec_price

    async def _place_broker_sell(
        self,
        *,
        execution: TradeExecutionModel,
        units: int,
        price_type_norm: str,
        target_price: float | None,
        entry: float,
    ) -> tuple[dict, str, float]:
        if price_type_norm == "market":
            exit_reference = await self._resolve_instrument_ltp(
                execution.instrument_key,
                entry,
            )
            sell_response = await self._order_service.place_market_order(
                instrument_key=execution.instrument_key,
                quantity=units,
                transaction_type="SELL",
                reference_price=exit_reference,
            )
            order_type_db = "MARKET_SELL"
            sell_price = float(sell_response.get("price") or exit_reference or 0)
            return sell_response, order_type_db, sell_price

        sell_response = await self._order_service.place_limit_order(
            instrument_key=execution.instrument_key,
            quantity=units,
            price=float(target_price),
            transaction_type="SELL",
        )
        order_type_db = "LIMIT_SELL"
        sell_price = float(target_price)
        return sell_response, order_type_db, sell_price

    async def execute_order(
        self,
        signal_id: UUID,
        *,
        lots: int | None = None,
        quantity: int | None = None,
        price_type: str = "market",
        limit_price: float | None = None,
        confirmed: bool,
        user_id: UUID | None = None,
        release_strategy_pipeline: bool = False,
        trade_origin: str = "manual",
    ) -> dict:
        if not confirmed:
            raise ConfirmationRequiredError(
                "Order execution requires explicit user confirmation (confirmed=true)"
            )

        signal = await self._signal_repo.get_by_id(signal_id)
        if not signal:
            raise SignalNotFoundError(f"Signal {signal_id} not found")

        if signal.status != SignalStatus.ACTIVE:
            raise OrderExecutionError(f"Signal status is {signal.status.value}, cannot execute")

        await self._validate_order_cooldown()
        await self._validate_no_pending_buy(signal)
        await self._validate_setup_not_traded(signal)

        today_executions = await self._signal_repo.count_today_buy_executions()
        today_pnl = await self._signal_repo.sum_today_pnl()
        self._risk_manager.validate_order(today_executions, today_pnl)

        units, lot_size, lots_used = await self._resolve_order_quantity(
            signal.instrument_key,
            lots=lots,
            quantity=quantity,
        )

        price_type_norm = (price_type or "market").lower()
        # Prefer live tick cache — do not block placement on a REST quote round-trip.
        reference_price = await self._resolve_instrument_ltp(
            signal.instrument_key,
            float(signal.entry_price),
            allow_rest=False,
        )
        if reference_price <= 0:
            reference_price = await self._resolve_instrument_ltp(
                signal.instrument_key,
                float(signal.entry_price),
                allow_rest=True,
            )

        # Options move fast: a buy limit already at/above LTP is marketable — send MARKET.
        if (
            price_type_norm == "limit"
            and limit_price is not None
            and float(limit_price) > 0
            and reference_price > 0
            and float(limit_price) + 1e-9 >= reference_price
        ):
            logger.info(
                "Buy limit ₹%.2f >= LTP ₹%.2f — upgrading to MARKET for instant fill",
                float(limit_price),
                reference_price,
            )
            price_type_norm = "market"

        order_type_db = "MARKET_BUY" if price_type_norm == "market" else "LIMIT_BUY"
        draft_price = (
            reference_price
            if reference_price > 0
            else float(signal.entry_price or 0)
        )

        execution = TradeExecutionModel(
            id=uuid4(),
            signal_id=signal.id,
            user_id=user_id,
            order_id=None,
            instrument_key=signal.instrument_key,
            quantity=units,
            order_type=order_type_db,
            price=draft_price if draft_price > 0 else None,
            status=OrderStatus.SUBMITTING.value,
            executed_at=datetime.utcnow(),
            metadata_={
                "phase": PHASE_SUBMITTING,
                "broker_status": "submitting",
                "status_detail": "Submitting buy order to Upstox…",
                "trade_origin": trade_origin,
                "lots": lots_used,
                "lot_size": lot_size,
                "price_type": price_type_norm,
            },
        )
        self._session.add(execution)
        await self._audit_repo.log(
            action="ORDER_BUY_SUBMITTING",
            entity_type="trade_execution",
            entity_id=str(execution.id),
            details={
                "signal_id": str(signal_id),
                "quantity": units,
                "lots": lots_used,
                "lot_size": lot_size,
                "price_type": price_type_norm,
                "instrument_key": signal.instrument_key,
            },
            user_id=user_id,
        )
        await self._persist_execution_checkpoint(execution)

        try:
            try:
                order_response, order_type_db, exec_price = await self._place_broker_buy(
                    signal=signal,
                    units=units,
                    price_type_norm=price_type_norm,
                    limit_price=limit_price,
                    reference_price=reference_price,
                    execution=execution,
                )
            except UpstoxAPIError as exc:
                recovered_id = _extract_order_id_from_payload(str(exc))
                if recovered_id:
                    order_response = {
                        "order_id": recovered_id,
                        "status": "pending",
                        "placement_warning": str(exc),
                    }
                    order_type_db = (
                        "MARKET_BUY" if price_type_norm == "market" else "LIMIT_BUY"
                    )
                    exec_price = draft_price
                else:
                    await self._mark_broker_placement_failed(
                        execution,
                        _friendly_upstox_error(exc),
                        leg="buy",
                        user_id=user_id,
                        signal_id=signal.id,
                    )
                    raise OrderExecutionError(_friendly_upstox_error(exc)) from exc

            execution.order_type = order_type_db
            if exec_price > 0:
                execution.price = exec_price
            _mark_buy_placed_success(execution, order_response, price_type=price_type_norm)

            signal.status = SignalStatus.EXECUTED
            signal.user_action = "BUY_NOW"
            signal.user_action_at = datetime.utcnow()
            if exec_price > 0:
                signal.entry_price = Decimal(str(exec_price))
            await self._signal_repo.update(signal)
            await self._retire_traded_setups(signal)
        except OrderExecutionError:
            raise
        except Exception as exc:
            # Checkpoint already committed as "submitting" — never leave it stuck.
            await self._mark_broker_placement_failed(
                execution,
                str(exc)[:240] or "buy placement failed",
                leg="buy",
                user_id=user_id,
                signal_id=signal.id,
            )
            raise OrderExecutionError(f"Buy placement failed: {exc}") from exc

        await self._audit_repo.log(
            action="ORDER_BUY_PLACED",
            entity_type="trade_execution",
            entity_id=str(execution.id),
            details={
                "signal_id": str(signal_id),
                "order_id": execution.order_id,
                "quantity": units,
                "lots": lots_used,
                "lot_size": lot_size,
                "price_type": price_type_norm,
                "instrument_key": signal.instrument_key,
            },
            user_id=user_id,
        )

        self._risk_manager.record_trade()
        logger.info(
            "Buy %s order placed for signal %s: %s (%d units, %d lots)",
            price_type_norm,
            signal_id,
            execution.order_id,
            units,
            lots_used,
        )

        await self._broadcast_execution(execution, signal)

        from app.services.order_status_sync import fetch_order_details_after_place

        if execution.order_id:
            is_sandbox = bool(
                order_response.get("sandbox") or order_response.get("paper_trading")
            )
            if not is_sandbox:
                # Market fills are usually instant — short poll, then place exits.
                attempts = 4 if price_type_norm == "market" else 6
                delay = 0.12 if price_type_norm == "market" else 0.2
                await fetch_order_details_after_place(
                    execution,
                    execution.order_id,
                    order_service=self._order_service,
                    leg="buy",
                    attempts=attempts,
                    delay_sec=delay,
                )
                try:
                    from app.services.order_bridge import (
                        sync_execution_meta_from_broker,
                        upsert_broker_order,
                    )

                    details = {
                        "order_id": execution.order_id,
                        "status": (execution.metadata_ or {}).get("broker_status"),
                        "average_price": (execution.metadata_ or {}).get("entry_avg_price"),
                        "price": (execution.metadata_ or {}).get("entry_price"),
                        "tag": order_response.get("tag"),
                    }
                    await upsert_broker_order(
                        self._session,
                        details,
                        tag=order_response.get("tag"),
                    )
                    await sync_execution_meta_from_broker(
                        self._session, execution, leg="buy"
                    )
                except Exception:
                    logger.exception("Post-place broker bridge sync failed")
            await self._refresh_sandbox_fill(
                execution,
                signal,
                order_response.get("sandbox"),
            )
            # Live market buys often fill instantly — place Target+SL now so
            # Upstox owns the exits (do not wait for the next sync poll).
            from app.services.auto_exit import try_place_auto_exit_if_needed

            await try_place_auto_exit_if_needed(self._session, execution, signal)

        if release_strategy_pipeline:
            from app.services.setup_origin import notify_strategy_setup_consumed

            notify_strategy_setup_consumed(
                signal.nifty_setup_id,
                signal.direction.value
                if hasattr(signal.direction, "value")
                else str(signal.direction),
                force=False,
            )

        return {
            **self._trade_response_fields(execution, signal),
            "target_price": None,
        }

    async def place_sell_order(
        self,
        execution_id: UUID,
        target_price: float | None,
        confirmed: bool,
        *,
        quantity: int | None = None,
        price_type: str = "market",
        user_id: UUID | None = None,
    ) -> dict:
        if not confirmed:
            raise ConfirmationRequiredError(
                "Sell order requires explicit user confirmation (confirmed=true)"
            )

        price_type_norm = (price_type or "market").lower()
        if price_type_norm == "limit" and (target_price is None or target_price <= 0):
            raise OrderExecutionError("Limit sell requires a price greater than zero")

        execution, signal = await _load_execution_row(self._session, execution_id)
        meta = dict(execution.metadata_ or {})
        if meta.get("leg") == LEG_SELL:
            raise OrderExecutionError("Use the buy execution to place a sell order")
        await self._assert_no_open_sell(meta)

        phase = meta.get("phase", PHASE_BUY_PENDING)

        if phase != PHASE_AWAITING_SELL:
            raise OrderExecutionError(
                f"Cannot place sell — buy not filled yet (phase is '{phase}')"
            )

        remaining = await self._remaining_sell_quantity(execution, meta)
        if remaining <= 0:
            raise OrderExecutionError("No remaining quantity to sell")

        lot_size = int(meta.get("lot_size") or 0)
        if lot_size <= 0:
            lot_size = await self._lot_size_service.resolve(execution.instrument_key)
        units = quantity or remaining
        try:
            self._lot_size_service.validate_units(units, lot_size)
        except ValueError as exc:
            raise OrderExecutionError(str(exc)) from exc
        if units > remaining:
            raise OrderExecutionError(
                f"Cannot sell {units} units — only {remaining} remaining"
            )

        entry = float(
            meta.get("entry_avg_price")
            or execution.price
            or meta.get("entry_price")
            or signal.entry_price
        )

        buy_order_id = meta.get("buy_order_id") or execution.order_id
        order_type_db = "MARKET_SELL" if price_type_norm == "market" else "LIMIT_SELL"
        draft_sell_price = (
            float(target_price)
            if price_type_norm == "limit" and target_price is not None
            else entry
        )

        sell_execution = TradeExecutionModel(
            id=uuid4(),
            signal_id=execution.signal_id,
            user_id=execution.user_id,
            order_id=None,
            instrument_key=execution.instrument_key,
            quantity=units,
            order_type=order_type_db,
            price=draft_sell_price if draft_sell_price > 0 else None,
            status=OrderStatus.SUBMITTING.value,
            executed_at=datetime.utcnow(),
            metadata_={
                "leg": LEG_SELL,
                "phase": PHASE_SUBMITTING,
                "broker_status": "submitting",
                "status_detail": "Submitting sell order to Upstox…",
                "parent_execution_id": str(execution.id),
                "buy_order_id": buy_order_id,
                "price_type": price_type_norm,
            },
        )
        self._session.add(sell_execution)
        await self._audit_repo.log(
            action="ORDER_SELL_SUBMITTING",
            entity_type="trade_execution",
            entity_id=str(sell_execution.id),
            details={
                "parent_execution_id": str(execution.id),
                "buy_order_id": buy_order_id,
                "target_price": target_price,
                "quantity": units,
                "price_type": price_type_norm,
            },
            user_id=user_id,
        )
        await self._persist_execution_checkpoint(sell_execution)

        try:
            try:
                sell_response, order_type_db, sell_price = await self._place_broker_sell(
                    execution=execution,
                    units=units,
                    price_type_norm=price_type_norm,
                    target_price=target_price,
                    entry=entry,
                )
            except UpstoxAPIError as exc:
                recovered_id = _extract_order_id_from_payload(str(exc))
                if recovered_id:
                    sell_response = {
                        "order_id": recovered_id,
                        "status": "pending",
                        "placement_warning": str(exc),
                    }
                    sell_price = draft_sell_price
                    order_type_db = (
                        "MARKET_SELL" if price_type_norm == "market" else "LIMIT_SELL"
                    )
                else:
                    await self._mark_broker_placement_failed(
                        sell_execution,
                        _friendly_upstox_error(exc),
                        leg="sell",
                        user_id=user_id,
                        parent_execution_id=execution.id,
                    )
                    raise OrderExecutionError(_friendly_upstox_error(exc)) from exc
        except OrderExecutionError:
            raise
        except Exception as exc:
            await self._mark_broker_placement_failed(
                sell_execution,
                str(exc)[:240] or "sell placement failed",
                leg="sell",
                user_id=user_id,
                parent_execution_id=execution.id,
            )
            raise OrderExecutionError(f"Sell placement failed: {exc}") from exc

        sell_order_id = sell_response.get("order_id")
        if not sell_order_id:
            await self._mark_broker_placement_failed(
                sell_execution,
                "Broker accepted sell but returned no order id",
                leg="sell",
                user_id=user_id,
                parent_execution_id=execution.id,
            )
            raise OrderExecutionError("Sell placement failed — no order id from broker")

        sell_meta = {
            "leg": LEG_SELL,
            "parent_execution_id": str(execution.id),
            "buy_order_id": buy_order_id,
            "price_type": price_type_norm,
            **_sell_metadata(sell_response, sell_price if price_type_norm == "limit" else None),
        }
        if sell_response.get("sandbox"):
            sell_meta["sandbox"] = True
        if sell_response.get("placement_warning"):
            sell_meta["placement_warning"] = sell_response["placement_warning"]

        sell_execution.order_id = sell_order_id
        sell_execution.order_type = order_type_db
        sell_execution.price = sell_price if sell_price > 0 else None
        sell_execution.status = sell_response.get("status", "active")
        sell_execution.metadata_ = sell_meta

        meta["sell_order_id"] = sell_order_id
        meta["sell_execution_id"] = str(sell_execution.id)
        meta["sell_order_open"] = True
        if price_type_norm == "limit" and target_price is not None:
            meta["target_price"] = float(target_price)
        meta["phase"] = PHASE_AWAITING_SELL
        meta["status_detail"] = (
            f"{'Market' if price_type_norm == 'market' else 'Limit'} sell placed · id {sell_order_id}"
            if sell_order_id
            else "Sell placement failed — no order id"
        )
        execution.metadata_ = meta
        execution.status = "awaiting_sell"

        await self._audit_repo.log(
            action="ORDER_SELL_PLACED",
            entity_type="trade_execution",
            entity_id=str(sell_execution.id),
            details={
                "parent_execution_id": str(execution.id),
                "sell_order_id": sell_order_id,
                "buy_order_id": buy_order_id,
                "target_price": target_price,
                "quantity": units,
                "price_type": price_type_norm,
            },
            user_id=user_id,
        )

        logger.info(
            "Sell order placed for buy %s → sell %s (%s %s units): %s",
            execution_id,
            sell_execution.id,
            price_type_norm,
            units,
            sell_order_id,
        )

        from app.services.order_status_sync import fetch_order_details_after_place

        if sell_order_id:
            await fetch_order_details_after_place(
                sell_execution,
                sell_order_id,
                order_service=self._order_service,
                leg="sell",
            )
            await self._refresh_sandbox_fill(
                sell_execution,
                signal,
                sell_response.get("sandbox"),
            )

        sell_meta_after = dict(sell_execution.metadata_ or {})
        sell_status = (sell_execution.status or "").lower()
        if sell_status in ("filled", "complete", "completed") or sell_meta_after.get(
            "phase"
        ) == PHASE_COMPLETE:
            await self._update_parent_after_sell_fill(
                execution,
                sell_execution,
                fully_closed=units >= remaining,
            )

        from app.services.order_status_sync import derive_order_view

        sell_phase = sell_meta_after.get("phase", PHASE_SELL_PENDING)
        sell_status_view, sell_order_type, sell_price_type = derive_order_view(
            sell_execution, sell_meta_after, sell_phase
        )
        settings = get_settings()

        return {
            "execution_id": str(execution.id),
            "sell_execution_id": str(sell_execution.id),
            "order_id": sell_order_id,
            "buy_order_id": buy_order_id,
            "status": sell_status_view,
            "order_type": sell_order_type,
            "price_type": sell_price_type,
            "target_price": float(target_price) if target_price is not None else None,
            "entry_price": entry,
            "quantity": units,
            "option_symbol": signal.option_symbol,
            "direction": signal.direction.value
            if hasattr(signal.direction, "value")
            else signal.direction,
            "sandbox": is_paper_trading() or bool(sell_meta.get("sandbox")),
        }

    async def _create_exit_child_execution(
        self,
        *,
        parent: TradeExecutionModel,
        signal: TradeSignalModel,
        order_response: dict,
        exit_role: str,
        price: float,
        order_type_db: str,
        price_type: str,
    ) -> TradeExecutionModel:
        parent_meta = parent.metadata_ or {}
        buy_order_id = parent_meta.get("buy_order_id") or parent.order_id
        sell_meta = {
            "leg": LEG_SELL,
            "exit_role": exit_role,
            "parent_execution_id": str(parent.id),
            "buy_order_id": buy_order_id,
            "price_type": price_type,
            **_sell_metadata(
                order_response,
                price if price_type in ("limit", "sl") else None,
            ),
        }
        if parent_meta.get("trade_origin"):
            sell_meta["parent_trade_origin"] = parent_meta["trade_origin"]
        if order_response.get("sandbox"):
            sell_meta["sandbox"] = True
        if order_response.get("trigger_price") is not None:
            sell_meta["trigger_price"] = float(order_response["trigger_price"])
        elif price_type == "sl" and price > 0:
            sell_meta["trigger_price"] = float(price)
        if price_type == "sl" and price > 0:
            sell_meta["target_price"] = float(price)
            sell_meta["status_detail"] = f"Stop loss pending @ ₹{price:.2f}"
            # Paper: first LTP observation only arms SL; fill on a later adverse tick.
            sell_meta["sl_armed"] = False
            sell_meta["sl_placed_at"] = datetime.utcnow().isoformat()
        # Always mark paper exits so sync uses sandbox fill rules.
        if is_paper_trading() or order_response.get("sandbox"):
            sell_meta["sandbox"] = True
            sell_meta["paper_trading"] = True

        sell_execution = TradeExecutionModel(
            id=uuid4(),
            signal_id=parent.signal_id,
            user_id=parent.user_id,
            order_id=order_response.get("order_id"),
            instrument_key=parent.instrument_key,
            quantity=parent.quantity,
            order_type=order_type_db,
            price=price if price > 0 else None,
            status=order_response.get("status", "active"),
            executed_at=datetime.utcnow(),
            metadata_=sell_meta,
        )
        self._session.add(sell_execution)
        return sell_execution

    async def place_exit_orders(
        self,
        execution_id: UUID,
        target_price: float,
        stop_loss_price: float,
        confirmed: bool,
        *,
        user_id: UUID | None = None,
    ) -> dict:
        if not confirmed:
            raise ConfirmationRequiredError(
                "Exit orders require explicit user confirmation (confirmed=true)"
            )
        if target_price <= 0 or stop_loss_price <= 0:
            raise OrderExecutionError("Target and stop loss prices must be greater than zero")

        execution, signal = await _load_execution_row(self._session, execution_id)
        meta = dict(execution.metadata_ or {})
        if meta.get("leg") == LEG_SELL:
            raise OrderExecutionError("Use the buy execution to place exit orders")
        from app.services.auto_exit import has_oco_pair

        if meta.get("auto_exit_placed") or has_oco_pair(meta):
            raise OrderExecutionError(
                "Target and stop-loss already placed — use Modify to change prices"
            )
        await self._assert_no_open_sell(meta)

        phase = meta.get("phase", PHASE_BUY_PENDING)
        if phase != PHASE_AWAITING_SELL:
            raise OrderExecutionError(
                f"Cannot place exits — buy not filled yet (phase is '{phase}')"
            )

        entry = float(
            meta.get("entry_avg_price")
            or execution.price
            or meta.get("entry_price")
            or signal.entry_price
            or 0
        )
        if entry <= 0:
            raise OrderExecutionError("Entry price not available — sync orders and retry")

        from app.services.auto_exit import round_option_price

        target_px = round_option_price(float(target_price))
        sl_trigger = round_option_price(float(stop_loss_price))
        if target_px <= entry:
            raise OrderExecutionError(
                f"Target ₹{target_px:.2f} must be above entry ₹{entry:.2f}"
            )
        if sl_trigger >= entry:
            raise OrderExecutionError(
                f"Stop loss ₹{sl_trigger:.2f} must be below entry ₹{entry:.2f}"
            )

        placed = await self._place_exit_orders_internal(
            execution,
            signal,
            target_px=target_px,
            sl_trigger=sl_trigger,
            manual=True,
        )
        parent_meta = dict(execution.metadata_ or {})
        if not placed:
            # Keep exit_last_error / status_detail on the buy row for the UI.
            try:
                await self._session.commit()
            except Exception:
                logger.debug("exit failure meta commit skipped", exc_info=True)
            err = parent_meta.get("exit_last_error") or parent_meta.get("status_detail")
            raise OrderExecutionError(
                err
                if err
                else "Failed to place target and stop loss orders"
            )

        await self._audit_repo.log(
            action="EXIT_ORDERS_PLACED",
            entity_type="trade_execution",
            entity_id=str(execution.id),
            details={
                "target_price": target_px,
                "stop_loss_price": sl_trigger,
                "entry_price": entry,
                "partial": bool(parent_meta.get("auto_exit_partial")),
            },
            user_id=user_id,
        )

        return {
            **self._trade_response_fields(execution, signal),
            "target_price": target_px,
            "stop_loss_price": sl_trigger,
            "entry_price": entry,
            "target_order_id": parent_meta.get("target_sell_order_id"),
            "stop_loss_order_id": parent_meta.get("sl_sell_order_id"),
            "quantity": execution.quantity,
        }

    async def _place_exit_orders_internal(
        self,
        execution: TradeExecutionModel,
        signal: TradeSignalModel,
        *,
        target_px: float,
        sl_trigger: float,
        manual: bool = False,
    ) -> bool:
        from app.services.auto_exit import buy_broker_filled

        meta = dict(execution.metadata_ or {})
        if meta.get("leg") == LEG_SELL:
            return False
        if meta.get("auto_exit_placed"):
            meta["exit_last_error"] = (
                "Target and stop-loss already placed — use Modify to change prices"
            )
            execution.metadata_ = meta
            return False
        if not manual and not buy_broker_filled(execution, meta):
            return False

        remaining = await self._remaining_sell_quantity(execution, meta)
        if remaining <= 0:
            meta["exit_last_error"] = "Nothing left to sell — position already closed"
            execution.metadata_ = meta
            return False

        buy_order_id = meta.get("buy_order_id") or execution.order_id

        target_resp: dict | None = None
        sl_resp: dict | None = None
        target_error: str | None = None
        sl_error: str | None = None

        if not meta.get("target_sell_order_id"):
            try:
                from app.services.order_bridge import (
                    create_app_order,
                    mark_app_order_submitted,
                    new_order_tag,
                    upsert_broker_order,
                )

                target_tag = new_order_tag("TT")
                target_app = await create_app_order(
                    self._session,
                    execution_id=execution.id,
                    signal_id=execution.signal_id,
                    instrument_key=execution.instrument_key,
                    option_symbol=getattr(signal, "option_symbol", None),
                    leg="sell",
                    side="SELL",
                    order_type="LIMIT",
                    quantity=remaining,
                    intent_price=target_px,
                    exit_role="target",
                    notes="exit_target",
                    tag=target_tag,
                )
                target_resp = await self._order_service.place_limit_order(
                    instrument_key=execution.instrument_key,
                    quantity=remaining,
                    price=target_px,
                    transaction_type="SELL",
                    tag=target_tag,
                )
                await mark_app_order_submitted(
                    self._session, target_app, target_resp.get("order_id")
                )
                await upsert_broker_order(
                    self._session,
                    {
                        "order_id": target_resp.get("order_id"),
                        "status": target_resp.get("status"),
                        "price": target_px,
                        "quantity": remaining,
                        "filled_quantity": 0,
                        "pending_quantity": remaining,
                        "order_type": "LIMIT",
                        "transaction_type": "SELL",
                        "tag": target_tag,
                        "instrument_key": execution.instrument_key,
                    },
                    app_order=target_app,
                    tag=target_tag,
                )
            except (UpstoxAPIError, OrderExecutionError) as exc:
                target_error = (
                    _friendly_upstox_error(exc)
                    if isinstance(exc, UpstoxAPIError)
                    else str(exc)
                )
                logger.error("Target sell failed for %s: %s", execution.id, target_error)
            except Exception as exc:
                target_error = str(exc)[:240]
                logger.exception("Target sell failed for %s", execution.id)
        if not meta.get("sl_sell_order_id"):
            try:
                from app.services.order_bridge import (
                    create_app_order,
                    mark_app_order_submitted,
                    new_order_tag,
                    upsert_broker_order,
                )

                sl_tag = new_order_tag("TS")
                sl_app = await create_app_order(
                    self._session,
                    execution_id=execution.id,
                    signal_id=execution.signal_id,
                    instrument_key=execution.instrument_key,
                    option_symbol=getattr(signal, "option_symbol", None),
                    leg="sell",
                    side="SELL",
                    order_type="SL",
                    quantity=remaining,
                    intent_price=sl_trigger,
                    trigger_price=sl_trigger,
                    exit_role="sl",
                    notes="exit_sl",
                    tag=sl_tag,
                )
                sl_resp = await self._order_service.place_sl_order(
                    instrument_key=execution.instrument_key,
                    quantity=remaining,
                    trigger_price=sl_trigger,
                    limit_price=sl_trigger,
                    tag=sl_tag,
                )
                await mark_app_order_submitted(
                    self._session, sl_app, sl_resp.get("order_id")
                )
                await upsert_broker_order(
                    self._session,
                    {
                        "order_id": sl_resp.get("order_id"),
                        "status": sl_resp.get("status"),
                        "price": sl_trigger,
                        "trigger_price": sl_trigger,
                        "quantity": remaining,
                        "filled_quantity": 0,
                        "pending_quantity": remaining,
                        "order_type": "SL",
                        "transaction_type": "SELL",
                        "tag": sl_tag,
                        "instrument_key": execution.instrument_key,
                    },
                    app_order=sl_app,
                    tag=sl_tag,
                )
            except (UpstoxAPIError, OrderExecutionError) as exc:
                sl_error = (
                    _friendly_upstox_error(exc)
                    if isinstance(exc, UpstoxAPIError)
                    else str(exc)
                )
                logger.error("SL sell failed for %s: %s", execution.id, sl_error)
            except Exception as exc:
                sl_error = str(exc)[:240]
                logger.exception("SL sell failed for %s", execution.id)

        has_target = bool(meta.get("target_sell_order_id") or (target_resp and target_resp.get("order_id")))
        has_sl = bool(meta.get("sl_sell_order_id") or (sl_resp and sl_resp.get("order_id")))
        if not has_target and not has_sl:
            errors = [e for e in (target_error, sl_error) if e]
            meta["exit_last_error"] = "; ".join(errors) if errors else "Target and SL placement failed"
            meta["exit_target_error"] = target_error
            meta["exit_sl_error"] = sl_error
            meta["status_detail"] = meta["exit_last_error"]
            execution.metadata_ = meta
            return False

        target_exec = None
        sl_exec = None

        if target_resp and target_resp.get("order_id"):
            target_exec = await self._create_exit_child_execution(
                parent=execution,
                signal=signal,
                order_response=target_resp,
                exit_role="target",
                price=target_px,
                order_type_db="LIMIT_SELL",
                price_type="limit",
            )
        if sl_resp and sl_resp.get("order_id"):
            sl_exec = await self._create_exit_child_execution(
                parent=execution,
                signal=signal,
                order_response=sl_resp,
                exit_role="sl",
                price=sl_trigger,
                order_type_db="SL_SELL",
                price_type="sl",
            )

        if target_resp and target_resp.get("order_id"):
            meta["target_sell_order_id"] = target_resp.get("order_id")
            meta["sell_order_id"] = target_resp.get("order_id")
        if target_exec:
            meta["target_sell_execution_id"] = str(target_exec.id)
            meta["sell_execution_id"] = str(target_exec.id)
        if sl_resp and sl_resp.get("order_id"):
            meta["sl_sell_order_id"] = sl_resp.get("order_id")
        if sl_exec:
            meta["sl_sell_execution_id"] = str(sl_exec.id)

        both_legs = bool(meta.get("target_sell_order_id")) and bool(meta.get("sl_sell_order_id"))
        meta["auto_exit_placed"] = both_legs
        meta["auto_exit_partial"] = not both_legs and (has_target or has_sl)
        meta["exit_target_price"] = target_px
        meta["exit_sl_price"] = sl_trigger
        meta["target_price"] = target_px
        meta["sell_order_open"] = has_target or has_sl
        if target_error:
            meta["exit_target_error"] = target_error
        else:
            meta.pop("exit_target_error", None)
        if sl_error:
            meta["exit_sl_error"] = sl_error
        else:
            meta.pop("exit_sl_error", None)
        if both_legs:
            meta.pop("exit_last_error", None)
        elif target_error or sl_error:
            meta["exit_last_error"] = "; ".join(
                e for e in (target_error, sl_error) if e
            )

        meta["phase"] = PHASE_AWAITING_SELL
        label = "Exit" if manual else "Auto exit"
        if both_legs:
            meta["status_detail"] = (
                f"{label}: target ₹{target_px:.2f}, SL ₹{sl_trigger:.2f}"
            )
        elif has_target and not has_sl:
            meta["status_detail"] = (
                f"Target ₹{target_px:.2f} placed"
                + (f" (SL failed: {sl_error})" if sl_error else " (SL pending)")
            )
        elif has_sl and not has_target:
            meta["status_detail"] = (
                f"SL ₹{sl_trigger:.2f} placed"
                + (f" (target failed: {target_error})" if target_error else " (target pending)")
            )
        else:
            meta["status_detail"] = f"{label} partial — retry pending"
        execution.metadata_ = meta
        execution.status = "awaiting_sell"

        if not meta.get("ml_buy_logged"):
            try:
                from app.ml_data.hooks import hook_buy_filled

                hook_buy_filled(execution, meta, signal=signal)
                meta["ml_buy_logged"] = True
                execution.metadata_ = meta
            except Exception:
                logger.exception("ml_data buy fill hook failed for %s", execution.id)

        await self._audit_repo.log(
            action="MANUAL_EXIT_PLACED" if manual else "AUTO_EXIT_PLACED",
            entity_type="trade_execution",
            entity_id=str(execution.id),
            details={
                "buy_order_id": buy_order_id,
                "target_price": target_px,
                "sl_price": sl_trigger,
                "target_order_id": meta.get("target_sell_order_id"),
                "sl_order_id": meta.get("sl_sell_order_id"),
                "quantity": remaining,
                "manual": manual,
                "partial": not both_legs,
                "target_error": target_error,
                "sl_error": sl_error,
            },
        )

        from app.services.order_status_sync import fetch_order_details_after_place

        for child, resp, leg in (
            (target_exec, target_resp, "sell"),
            (sl_exec, sl_resp, "sell"),
        ):
            if child and resp and resp.get("order_id"):
                await fetch_order_details_after_place(
                    child,
                    resp["order_id"],
                    order_service=self._order_service,
                    leg=leg,
                )

        await self._broadcast_execution(execution, signal)
        logger.info(
            "%s exit placed for %s — target ₹%.2f / SL ₹%.2f (complete=%s)",
            "Manual" if manual else "Auto",
            execution.id,
            target_px,
            sl_trigger,
            both_legs,
        )
        # Persist any successful leg — do not require both for "success".
        return True

    async def place_auto_exit_orders(
        self,
        execution: TradeExecutionModel,
        signal: TradeSignalModel,
    ) -> bool:
        """
        After buy fill: place target limit sell (entry + target_points) and
        SL sell (entry - stop_loss_points). One fill cancels the other (OCO).
        """
        from app.api.v1.trade_helpers import stop_loss_points, target_points
        from app.services.auto_exit import buy_broker_filled, round_option_price

        meta = dict(execution.metadata_ or {})
        if meta.get("auto_exit_placed") or meta.get("leg") == LEG_SELL:
            return False
        if not buy_broker_filled(execution, meta):
            return False

        entry = float(
            meta.get("entry_avg_price")
            or execution.price
            or meta.get("entry_price")
            or signal.entry_price
            or 0
        )
        if entry <= 0:
            logger.warning("Auto exit skipped — no entry price on %s", execution.id)
            return False

        target_px = round_option_price(entry + target_points())
        sl_trigger = round_option_price(max(0.05, entry - stop_loss_points()))
        return await self._place_exit_orders_internal(
            execution,
            signal,
            target_px=target_px,
            sl_trigger=sl_trigger,
            manual=False,
        )

    async def modify_pending_order(
        self,
        execution_id: UUID,
        leg: str,
        price: float,
        quantity: int | None = None,
        confirmed: bool = True,
        user_id: UUID | None = None,
    ) -> dict:
        if not confirmed:
            raise ConfirmationRequiredError(
                "Order modification requires explicit confirmation (confirmed=true)"
            )

        if price <= 0:
            raise OrderExecutionError("Price must be greater than zero")

        leg_norm = leg.lower().strip()
        if leg_norm not in ("buy", "sell"):
            raise OrderExecutionError("leg must be 'buy' or 'sell'")

        execution_id = parse_execution_id(execution_id)
        execution, signal = await _resolve_execution_for_leg(
            self._session, execution_id, leg_norm
        )

        meta = dict(execution.metadata_ or {})
        phase = meta.get("phase", PHASE_BUY_PENDING)
        qty = quantity or execution.quantity

        if leg_norm == "buy":
            if phase not in (PHASE_BUY_PENDING, PHASE_AWAITING_SELL):
                raise OrderExecutionError(
                    f"Cannot modify buy — phase is '{phase}'"
                )
            if phase == PHASE_AWAITING_SELL and meta.get("sell_order_id"):
                raise OrderExecutionError(
                    "Cannot modify buy after a sell order has been placed"
                )
            order_id = meta.get("buy_order_id") or execution.order_id
            if not order_id:
                raise OrderExecutionError("No buy order id on execution")
            mod = await self._order_service.modify_limit_order(order_id, qty, price)
            meta["buy_order_id"] = mod.get("order_id", order_id)
            meta["entry_price"] = price
            meta["status_detail"] = f"Buy limit updated to ₹{price:.2f}"
            execution.price = price
            execution.quantity = qty
        else:
            if phase != PHASE_SELL_PENDING:
                raise OrderExecutionError(
                    f"Cannot modify sell — phase is '{phase}', expected '{PHASE_SELL_PENDING}'"
                )
            order_id = execution.order_id or meta.get("sell_order_id")
            if not order_id:
                raise OrderExecutionError("No sell order id on execution")

            is_sl = (
                meta.get("exit_role") == "sl"
                or "SL" in (execution.order_type or "").upper()
                or str(meta.get("price_type") or "").lower() == "sl"
            )
            if is_sl:
                from app.services.auto_exit import round_option_price

                trigger = round_option_price(float(price))
                mod = await self._order_service.modify_sl_order(
                    order_id,
                    qty,
                    trigger_price=trigger,
                    limit_price=trigger,
                )
                meta["sell_order_id"] = mod.get("order_id", order_id)
                meta["trigger_price"] = trigger
                meta["target_price"] = trigger
                meta["price_type"] = "sl"
                meta["status_detail"] = f"Stop loss updated to ₹{trigger:.2f}"
                execution.quantity = qty
                execution.price = trigger
                execution.order_type = "SL_SELL"
                if mod.get("order_id"):
                    execution.order_id = mod["order_id"]

                parent_id = meta.get("parent_execution_id")
                if parent_id:
                    parent = await self._session.get(
                        TradeExecutionModel, UUID(str(parent_id))
                    )
                    if parent:
                        parent_meta = dict(parent.metadata_ or {})
                        parent_meta["exit_sl_price"] = trigger
                        if parent_meta.get("sl_sell_order_id"):
                            parent_meta["sl_sell_order_id"] = meta["sell_order_id"]
                        tgt = parent_meta.get("exit_target_price") or parent_meta.get(
                            "target_price"
                        )
                        if tgt is not None:
                            parent_meta["status_detail"] = (
                                f"Exit: target ₹{float(tgt):.2f}, SL ₹{trigger:.2f}"
                            )
                        else:
                            parent_meta["status_detail"] = (
                                f"SL updated to ₹{trigger:.2f}"
                            )
                        parent.metadata_ = parent_meta
            else:
                mod = await self._order_service.modify_limit_order(order_id, qty, price)
                meta["sell_order_id"] = mod.get("order_id", order_id)
                meta["target_price"] = price
                meta.pop("trigger_price", None)
                meta["status_detail"] = f"Target sell updated to ₹{price:.2f}"
                execution.quantity = qty
                execution.price = price
                if mod.get("order_id"):
                    execution.order_id = mod["order_id"]

                parent_id = meta.get("parent_execution_id")
                if parent_id:
                    parent = await self._session.get(
                        TradeExecutionModel, UUID(str(parent_id))
                    )
                    if parent:
                        parent_meta = dict(parent.metadata_ or {})
                        parent_meta["exit_target_price"] = price
                        parent_meta["target_price"] = price
                        if parent_meta.get("target_sell_order_id"):
                            parent_meta["target_sell_order_id"] = meta["sell_order_id"]
                        if parent_meta.get("sell_order_id") == order_id:
                            parent_meta["sell_order_id"] = meta["sell_order_id"]
                        sl = parent_meta.get("exit_sl_price")
                        if sl is not None:
                            parent_meta["status_detail"] = (
                                f"Exit: target ₹{price:.2f}, SL ₹{float(sl):.2f}"
                            )
                        else:
                            parent_meta["status_detail"] = (
                                f"Target updated to ₹{price:.2f}"
                            )
                        parent.metadata_ = parent_meta

        from sqlalchemy.orm.attributes import flag_modified

        execution.metadata_ = meta
        flag_modified(execution, "metadata_")
        parent_id = meta.get("parent_execution_id")
        if parent_id:
            parent = await self._session.get(
                TradeExecutionModel, UUID(str(parent_id))
            )
            if parent is not None:
                flag_modified(parent, "metadata_")

        await self._audit_repo.log(
            action="ORDER_MODIFIED",
            entity_type="trade_execution",
            entity_id=str(execution.id),
            details={
                "leg": leg_norm,
                "price": price,
                "quantity": qty,
                "exit_role": meta.get("exit_role"),
            },
            user_id=user_id,
        )

        from app.services.order_status_sync import derive_order_view

        status, order_type, price_type = derive_order_view(execution, meta, phase)
        out_price = float(execution.price) if execution.price is not None else float(price)
        return {
            "execution_id": str(execution.id),
            "leg": leg_norm,
            "order_id": meta.get("buy_order_id") if leg_norm == "buy" else meta.get("sell_order_id"),
            "price": out_price,
            "quantity": qty,
            "status": status,
            "order_type": order_type,
            "price_type": price_type,
            "trigger_price": (
                float(meta["trigger_price"])
                if meta.get("trigger_price") is not None
                else None
            ),
            "target_price": (
                float(meta["target_price"])
                if meta.get("target_price") is not None
                else None
            ),
            "exit_role": meta.get("exit_role"),
            "option_symbol": signal.option_symbol,
            "direction": signal.direction,
            "sandbox": is_paper_trading(),
        }

    async def convert_pending_to_market(
        self,
        execution_id: UUID,
        leg: str,
        confirmed: bool = True,
        user_id: UUID | None = None,
    ) -> dict:
        if not confirmed:
            raise ConfirmationRequiredError(
                "Order conversion requires explicit confirmation (confirmed=true)"
            )

        leg_norm = leg.lower().strip()
        if leg_norm not in ("buy", "sell"):
            raise OrderExecutionError("leg must be 'buy' or 'sell'")

        execution_id = parse_execution_id(execution_id)
        execution, signal = await _resolve_execution_for_leg(
            self._session, execution_id, leg_norm
        )

        meta = dict(execution.metadata_ or {})
        phase = meta.get("phase", PHASE_BUY_PENDING)
        qty = execution.quantity

        if leg_norm == "buy":
            if phase not in (PHASE_SUBMITTING, PHASE_BUY_PENDING):
                raise OrderExecutionError(
                    f"Cannot convert buy — phase is '{phase}', expected '{PHASE_BUY_PENDING}'"
                )
            order_id = meta.get("buy_order_id") or execution.order_id
            if not order_id:
                raise OrderExecutionError("No buy order id on execution")
            # Do not pass old limit as fill — sync captures actual market average.
            mod = await self._order_service.modify_order_to_market(order_id, qty)
            meta["buy_order_id"] = mod.get("order_id", order_id)
            meta["phase"] = PHASE_BUY_PENDING
            meta["price_type"] = "market"
            meta["status_detail"] = "Buy converted to market — waiting for fill"
            execution.order_type = "MARKET_BUY"
        else:
            if phase not in (PHASE_SUBMITTING, PHASE_SELL_PENDING):
                raise OrderExecutionError(
                    f"Cannot convert sell — phase is '{phase}', expected '{PHASE_SELL_PENDING}'"
                )
            order_id = execution.order_id or meta.get("sell_order_id")
            if not order_id:
                raise OrderExecutionError("No sell order id on execution")
            # Never fill paper at the old target/limit price — wait for LTP/broker avg.
            mod = await self._order_service.modify_order_to_market(order_id, qty)
            meta["sell_order_id"] = mod.get("order_id", order_id)
            meta["phase"] = PHASE_SELL_PENDING
            meta["price_type"] = "market"
            meta.pop("target_avg_price", None)
            meta["status_detail"] = "Sell converted to market — waiting for fill"
            execution.order_type = "MARKET_SELL"

        execution.metadata_ = meta

        from app.services.order_status_sync import fetch_order_details_after_place

        new_order_id = mod.get("order_id")
        if new_order_id:
            await fetch_order_details_after_place(
                execution,
                new_order_id,
                order_service=self._order_service,
                leg=leg_norm,
            )
        await self._refresh_sandbox_fill(
            execution,
            signal,
            mod.get("sandbox") or is_paper_trading(),
        )

        # After market convert fill: cancel OCO sibling (target ↔ SL).
        if leg_norm == "sell":
            sell_meta_after = dict(execution.metadata_ or {})
            sell_filled = (
                (execution.status or "").lower()
                in ("filled", "complete", "completed")
                or sell_meta_after.get("phase") == PHASE_COMPLETE
            )
            exit_role = sell_meta_after.get("exit_role")
            if sell_filled and exit_role in ("target", "sl"):
                parent_id = sell_meta_after.get("parent_execution_id")
                if parent_id:
                    parent = await self._session.get(
                        TradeExecutionModel, UUID(str(parent_id))
                    )
                    if parent:
                        from app.services.order_status_sync import (
                            _cancel_oco_sibling_after_fill,
                        )

                        parent_meta = dict(parent.metadata_ or {})
                        await _cancel_oco_sibling_after_fill(
                            self._session,
                            parent,
                            parent_meta,
                            exit_role=exit_role,
                            order_service=self._order_service,
                        )
                        exit_fill = float(
                            sell_meta_after.get("target_avg_price")
                            or execution.price
                            or 0
                        )
                        label = "Target" if exit_role == "target" else "Stop loss"
                        parent_meta.pop("target_sell_order_id", None)
                        parent_meta.pop("target_sell_execution_id", None)
                        parent_meta.pop("sl_sell_order_id", None)
                        parent_meta.pop("sl_sell_execution_id", None)
                        parent_meta.pop("sell_order_id", None)
                        parent_meta.pop("sell_execution_id", None)
                        parent_meta["sell_order_open"] = False
                        parent_meta["auto_exit_placed"] = True
                        parent_meta["phase"] = PHASE_COMPLETE
                        if exit_fill > 0:
                            parent_meta["exit_price"] = exit_fill
                            parent_meta["exit_avg_price"] = exit_fill
                            entry_px = float(
                                parent_meta.get("entry_avg_price")
                                or parent.price
                                or parent_meta.get("entry_price")
                                or 0
                            )
                            if entry_px > 0:
                                parent.pnl = (exit_fill - entry_px) * int(
                                    parent.quantity or 0
                                )
                        parent_meta["status_detail"] = (
                            f"{label} filled @ ₹{exit_fill:.2f} — sibling cancelled, trade complete"
                            if exit_fill > 0
                            else f"{label} filled — sibling cancelled, trade complete"
                        )
                        parent.status = OrderStatus.FILLED.value
                        parent.metadata_ = parent_meta
                        try:
                            from app.ml_data.hooks import hook_trade_complete

                            hook_trade_complete(parent, parent_meta, exit_role=exit_role)
                        except Exception:
                            logger.exception(
                                "ml_data exit hook failed for parent %s", parent.id
                            )

        await self._audit_repo.log(
            action="ORDER_CONVERTED_MARKET",
            entity_type="trade_execution",
            entity_id=str(execution.id),
            details={"leg": leg_norm, "order_id": new_order_id, "quantity": qty},
            user_id=user_id,
        )

        from app.services.order_status_sync import derive_order_view

        phase = meta.get("phase", PHASE_BUY_PENDING)
        status, order_type, price_type = derive_order_view(execution, meta, phase)
        return {
            "execution_id": str(execution.id),
            "leg": leg_norm,
            "order_id": new_order_id,
            "status": status,
            "order_type": order_type,
            "price_type": price_type,
            "quantity": qty,
            "option_symbol": signal.option_symbol,
            "direction": signal.direction,
            "sandbox": is_paper_trading(),
        }

    async def cancel_pending_order(
        self,
        execution_id: UUID,
        leg: str | None = None,
        confirmed: bool = True,
        user_id: UUID | None = None,
    ) -> dict:
        if not confirmed:
            raise ConfirmationRequiredError(
                "Order cancellation requires explicit confirmation (confirmed=true)"
            )

        execution_id = parse_execution_id(execution_id)
        leg_norm = (leg or "").lower().strip()

        execution, signal = await _load_execution_row(self._session, execution_id)
        meta_probe = execution.metadata_ or {}
        if not leg_norm:
            if meta_probe.get("leg") == LEG_SELL or meta_probe.get("phase") == PHASE_SELL_PENDING:
                leg_norm = "sell"
            elif meta_probe.get("phase") in (PHASE_SUBMITTING, PHASE_BUY_PENDING):
                leg_norm = "buy"
            elif meta_probe.get("sell_execution_id"):
                leg_norm = "sell"
                execution, signal = await _resolve_execution_for_leg(
                    self._session, execution_id, "sell"
                )
            else:
                raise OrderExecutionError(
                    f"Cannot cancel — phase is '{meta_probe.get('phase')}' (no open limit order)"
                )
        elif leg_norm == "sell":
            execution, signal = await _resolve_execution_for_leg(
                self._session, execution_id, "sell"
            )
        elif leg_norm == "buy" and meta_probe.get("leg") == LEG_SELL:
            raise OrderExecutionError("Cannot cancel buy on a sell order record")

        if leg_norm not in ("buy", "sell"):
            raise OrderExecutionError("leg must be 'buy' or 'sell'")

        meta = dict(execution.metadata_ or {})
        phase = meta.get("phase", PHASE_BUY_PENDING)

        if leg_norm == "buy":
            if phase not in (PHASE_SUBMITTING, PHASE_BUY_PENDING, PHASE_AWAITING_SELL):
                raise OrderExecutionError(
                    f"Cannot cancel buy — phase is '{phase}'"
                )
            if phase == PHASE_AWAITING_SELL and meta.get("sell_order_id"):
                raise OrderExecutionError(
                    "Cannot cancel buy after a sell order has been placed — cancel the sell first"
                )
            order_id = meta.get("buy_order_id") or execution.order_id
            if phase != PHASE_SUBMITTING and not order_id:
                raise OrderExecutionError("No buy order id on execution")
            if order_id:
                await self._order_service.cancel_order(order_id)
            execution.status = OrderStatus.CANCELLED.value
            meta["entry_status"] = "CANCELLED"
            meta["broker_status"] = "cancelled"
            if phase == PHASE_SUBMITTING:
                meta["phase"] = PHASE_BUY_PENDING
                meta["status_detail"] = (
                    "Buy submission cancelled"
                    if not order_id
                    else f"Buy cancelled · id {order_id}"
                )
            else:
                meta["status_detail"] = "Buy limit cancelled"
            execution.metadata_ = meta
            new_phase = meta.get("phase", phase)
            new_status = OrderStatus.CANCELLED.value
        else:
            if phase not in (PHASE_SUBMITTING, PHASE_SELL_PENDING):
                raise OrderExecutionError(
                    f"Cannot cancel sell — phase is '{phase}', expected '{PHASE_SELL_PENDING}'"
                )
            order_id = execution.order_id or meta.get("sell_order_id")
            if phase == PHASE_SELL_PENDING and not order_id:
                raise OrderExecutionError("No sell order id on execution")
            if order_id:
                await self._order_service.cancel_order(order_id)
            execution.status = OrderStatus.CANCELLED.value
            meta["target_status"] = "CANCELLED"
            meta["broker_status"] = "cancelled"
            if phase == PHASE_SUBMITTING:
                meta["phase"] = PHASE_SELL_PENDING
                meta["status_detail"] = (
                    "Sell submission cancelled"
                    if not order_id
                    else f"Sell cancelled · id {order_id}"
                )
            else:
                meta["status_detail"] = "Sell limit cancelled"
            execution.metadata_ = meta
            new_phase = meta.get("phase", phase)
            new_status = OrderStatus.CANCELLED.value

            parent_id = meta.get("parent_execution_id")
            if parent_id:
                parent = await self._session.get(TradeExecutionModel, UUID(parent_id))
                if parent:
                    parent_meta = dict(parent.metadata_ or {})
                    parent_meta.pop("sell_order_id", None)
                    parent_meta.pop("sell_execution_id", None)
                    parent_meta.pop("target_price", None)
                    parent_meta["sell_order_open"] = False
                    parent_meta["phase"] = PHASE_AWAITING_SELL
                    parent_meta["status_detail"] = (
                        "Sell cancelled — set new target and place sell"
                    )
                    parent.metadata_ = parent_meta
                    parent.status = "awaiting_sell"

        await self._audit_repo.log(
            action="ORDER_CANCELLED",
            entity_type="trade_execution",
            entity_id=str(execution.id),
            details={"leg": leg_norm, "order_id": order_id},
            user_id=user_id,
        )

        logger.info("Cancelled %s order for execution %s: %s", leg_norm, execution_id, order_id)

        from app.services.order_status_sync import derive_order_view

        settings = get_settings()
        status, order_type, price_type = derive_order_view(execution, meta, new_phase)
        return {
            "execution_id": str(execution.id),
            "leg": leg_norm,
            "order_id": order_id,
            "status": status,
            "order_type": order_type,
            "price_type": price_type,
            "option_symbol": signal.option_symbol,
            "direction": signal.direction,
            "sandbox": is_paper_trading(),
        }

    async def _cancel_exit_child_execution(
        self,
        child_id: str | None,
        *,
        reason: str = "cancelled for market close",
    ) -> None:
        if not child_id:
            return
        try:
            child = await self._session.get(TradeExecutionModel, UUID(str(child_id)))
        except (ValueError, TypeError):
            return
        if not child:
            return
        status = (child.status or "").lower()
        if status in _TERMINAL_ORDER_STATUSES:
            return
        child_meta = dict(child.metadata_ or {})
        order_id = child.order_id or child_meta.get("sell_order_id")
        if order_id:
            try:
                await self._order_service.cancel_order(order_id)
            except Exception as exc:
                logger.warning("Cancel exit child %s failed: %s", order_id, exc)
        child.status = OrderStatus.CANCELLED.value
        child_meta["target_status"] = "CANCELLED"
        child_meta["status_detail"] = reason
        child_meta["phase"] = PHASE_COMPLETE
        child.metadata_ = child_meta

    async def _prepare_close_position(
        self,
        execution: TradeExecutionModel,
        meta: dict,
    ) -> dict:
        """
        Cancel any open Target / SL / sell legs so a market close can proceed.
        """
        meta = dict(meta)

        for child_key in (
            "sell_execution_id",
            "target_sell_execution_id",
            "sl_sell_execution_id",
        ):
            await self._cancel_exit_child_execution(meta.get(child_key))

        for order_key in (
            "sell_order_id",
            "target_sell_order_id",
            "sl_sell_order_id",
        ):
            order_id = meta.get(order_key)
            if not order_id:
                continue
            try:
                snapshot = await self._order_service.latest_order_snapshot(str(order_id))
                broker_status = str((snapshot or {}).get("status") or "").lower()
                open_statuses = {"open", "pending", "trigger pending", "active", "placed"}
                if broker_status in open_statuses or not snapshot:
                    await self._order_service.cancel_order(str(order_id))
            except Exception as exc:
                logger.warning("Cancel exit order %s failed: %s", order_id, exc)

        for key in (
            "sell_order_id",
            "sell_execution_id",
            "target_sell_order_id",
            "target_sell_execution_id",
            "sl_sell_order_id",
            "sl_sell_execution_id",
            "target_price",
            "exit_target_price",
            "exit_sl_price",
        ):
            meta.pop(key, None)
        meta["sell_order_open"] = False
        meta["auto_exit_placed"] = False
        meta["auto_exit_partial"] = False
        meta["phase"] = PHASE_AWAITING_SELL
        meta["status_detail"] = "Preparing market close — exit orders cancelled"

        execution.metadata_ = meta
        if (execution.status or "").lower() in ("sell_pending", "awaiting_sell"):
            execution.status = "awaiting_sell"
        return meta

    async def _list_closeable_buy_executions(self) -> list[TradeExecutionModel]:
        """Buy legs that still hold an open long (filled or mid exit)."""
        from sqlalchemy import or_, select

        meta = TradeExecutionModel.metadata_
        result = await self._session.execute(
            select(TradeExecutionModel)
            .where(
                or_(meta["leg"].astext.is_(None), meta["leg"].astext != "sell"),
                meta["phase"].astext.in_(
                    [PHASE_AWAITING_SELL, PHASE_SELL_PENDING, PHASE_BUY_PENDING]
                ),
                TradeExecutionModel.status.notin_(
                    ["cancelled", "rejected", "failed", "filled", "complete", "completed"]
                ),
            )
            .order_by(TradeExecutionModel.executed_at.desc())
        )
        rows = list(result.scalars().all())
        closeable: list[TradeExecutionModel] = []
        for execution in rows:
            m = dict(execution.metadata_ or {})
            phase = m.get("phase", PHASE_BUY_PENDING)
            if phase in (PHASE_AWAITING_SELL, PHASE_SELL_PENDING):
                closeable.append(execution)
                continue
            if phase == PHASE_BUY_PENDING:
                from app.services.auto_exit import buy_broker_filled

                if buy_broker_filled(execution, m):
                    closeable.append(execution)
        return closeable

    async def _exit_all_tracked_positions(
        self,
        *,
        user_id: UUID | None = None,
    ) -> dict:
        """Paper / fallback: market-close each tracked open buy."""
        order_ids: list[str] = []
        errors = 0
        for execution in await self._list_closeable_buy_executions():
            try:
                result = await self.close_position(
                    execution.id,
                    confirmed=True,
                    user_id=user_id,
                )
                oid = result.get("order_id")
                if oid:
                    order_ids.append(str(oid))
            except Exception as exc:
                errors += 1
                logger.warning(
                    "Exit-all skipped execution %s: %s",
                    execution.id,
                    exc,
                )

        await self._audit_repo.log(
            action="EXIT_ALL_POSITIONS",
            entity_type="portfolio",
            entity_id="all",
            details={
                "status": "success" if errors == 0 else "partial",
                "order_ids": order_ids,
                "errors": errors,
                "sandbox": True,
            },
            user_id=user_id,
        )
        return {
            "status": "success" if errors == 0 else "partial",
            "order_ids": order_ids,
            "total": len(order_ids) + errors,
            "success": len(order_ids),
            "error": errors,
            "sandbox": True,
        }

    async def exit_all_positions(
        self,
        *,
        confirmed: bool = True,
        segment: str | None = None,
        tag: str | None = None,
        user_id: UUID | None = None,
    ) -> dict:
        """Exit all open positions (paper: close each tracked buy; live: Upstox square-off)."""
        if not confirmed:
            raise ConfirmationRequiredError(
                "Exit all positions requires explicit confirmation (confirmed=true)"
            )

        if is_paper_trading():
            return await self._exit_all_tracked_positions(user_id=user_id)

        try:
            response = await self._order_service.exit_all_positions(
                segment=segment,
                tag=tag,
            )
        except UpstoxAPIError as exc:
            raise OrderExecutionError(_friendly_upstox_error(exc)) from exc

        data = response.get("data") or {}
        summary = response.get("summary") or {}
        order_ids = list(data.get("order_ids") or [])
        status = str(response.get("status") or "success")

        if status == "error":
            errors = response.get("errors") or []
            first = errors[0] if errors else {}
            message = first.get("message") or "Upstox could not exit positions"
            raise OrderExecutionError(message)

        await self._audit_repo.log(
            action="EXIT_ALL_POSITIONS",
            entity_type="portfolio",
            entity_id="all",
            details={
                "status": status,
                "order_ids": order_ids,
                "segment": segment,
                "tag": tag,
                "summary": summary,
            },
            user_id=user_id,
        )

        logger.info(
            "Exit all positions: status=%s orders=%d segment=%s tag=%s",
            status,
            len(order_ids),
            segment,
            tag,
        )

        return {
            "status": status,
            "order_ids": order_ids,
            "total": int(summary.get("total") or len(order_ids)),
            "success": int(summary.get("success") or len(order_ids)),
            "error": int(summary.get("error") or 0),
            "sandbox": bool(response.get("sandbox")),
        }

    async def close_position(
        self,
        execution_id: UUID,
        confirmed: bool = True,
        user_id: UUID | None = None,
    ) -> dict:
        """Exit an open long position with a market sell."""
        if not confirmed:
            raise ConfirmationRequiredError(
                "Close position requires explicit confirmation (confirmed=true)"
            )

        execution, signal = await _load_execution_row(self._session, execution_id)
        meta = dict(execution.metadata_ or {})
        if meta.get("leg") == LEG_SELL:
            raise OrderExecutionError("Use the buy execution to close a position")

        meta = await self._prepare_close_position(execution, meta)

        phase = meta.get("phase", PHASE_BUY_PENDING)
        if phase == PHASE_COMPLETE:
            raise OrderExecutionError("Position already closed")
        if phase not in (PHASE_AWAITING_SELL, PHASE_BUY_PENDING, PHASE_SELL_PENDING):
            raise OrderExecutionError(
                f"Cannot close position — trade phase is '{phase}'"
            )

        try:
            exit_reference = await self._resolve_instrument_ltp(
                execution.instrument_key,
                float(execution.price or meta.get("entry_avg_price") or 0),
            )
            close_qty = await self._remaining_sell_quantity(execution, meta)
            if close_qty <= 0:
                close_qty = int(execution.quantity or 0)
            if close_qty <= 0:
                raise OrderExecutionError("No quantity left to sell")
            sell_response = await self._order_service.place_market_order(
                instrument_key=execution.instrument_key,
                quantity=close_qty,
                transaction_type="SELL",
                reference_price=exit_reference,
            )
        except UpstoxAPIError as exc:
            raise OrderExecutionError(_friendly_upstox_error(exc)) from exc
        sell_order_id = sell_response.get("order_id")

        sell_meta = {
            "leg": LEG_SELL,
            "parent_execution_id": str(execution.id),
            "buy_order_id": meta.get("buy_order_id") or execution.order_id,
            "phase": PHASE_SELL_PENDING,
            "sell_order_id": sell_order_id,
            "target_status": "OPEN",
            "status_detail": (
                f"Market sell to close · id {sell_order_id}"
                if sell_order_id
                else "Close order failed — no order id"
            ),
            "close_position": True,
        }
        if sell_response.get("sandbox") or is_paper_trading():
            sell_meta["sandbox"] = True
            sell_meta["paper_trading"] = True

        sell_execution = TradeExecutionModel(
            id=uuid4(),
            signal_id=execution.signal_id,
            user_id=execution.user_id,
            order_id=sell_order_id,
            instrument_key=execution.instrument_key,
            quantity=close_qty,
            order_type="MARKET_SELL",
            price=float(sell_response.get("price") or 0),
            status=sell_response.get("status", "pending"),
            executed_at=datetime.utcnow(),
            metadata_=sell_meta,
        )
        self._session.add(sell_execution)

        meta["sell_order_id"] = sell_order_id
        meta["sell_execution_id"] = str(sell_execution.id)
        meta["phase"] = PHASE_SELL_PENDING
        meta["status_detail"] = sell_meta["status_detail"]
        execution.metadata_ = meta
        execution.status = "sell_pending"

        await self._audit_repo.log(
            action="POSITION_CLOSED",
            entity_type="trade_execution",
            entity_id=str(sell_execution.id),
            details={
                "parent_execution_id": str(execution.id),
                "sell_order_id": sell_order_id,
                "quantity": execution.quantity,
            },
            user_id=user_id,
        )

        from app.services.order_status_sync import fetch_order_details_after_place

        if sell_order_id:
            await fetch_order_details_after_place(
                sell_execution,
                sell_order_id,
                order_service=self._order_service,
                leg="sell",
            )
            await self._refresh_sandbox_fill(
                sell_execution,
                signal,
                sell_response.get("sandbox"),
            )

        sell_meta_after = dict(sell_execution.metadata_ or {})
        sell_status = (sell_execution.status or "").lower()
        if sell_status in ("filled", "complete", "completed") or sell_meta_after.get(
            "phase"
        ) == PHASE_COMPLETE:
            sell_meta_after["phase"] = PHASE_COMPLETE
            sell_execution.metadata_ = sell_meta_after
            sell_execution.status = OrderStatus.FILLED.value
            parent_meta = dict(execution.metadata_ or {})
            parent_meta["phase"] = PHASE_COMPLETE
            parent_meta["status_detail"] = "Position closed at market"
            execution.metadata_ = parent_meta
            execution.status = OrderStatus.FILLED.value

        from app.services.order_status_sync import derive_order_view

        sell_meta_after = sell_execution.metadata_ or {}
        sell_phase = sell_meta_after.get("phase", PHASE_SELL_PENDING)
        status, order_type, price_type = derive_order_view(
            sell_execution, sell_meta_after, sell_phase
        )
        settings = get_settings()

        return {
            "execution_id": str(execution.id),
            "order_id": sell_order_id,
            "status": status,
            "order_type": order_type,
            "price_type": price_type,
            "option_symbol": signal.option_symbol,
            "direction": signal.direction.value
            if hasattr(signal.direction, "value")
            else signal.direction,
            "sandbox": is_paper_trading() or bool(sell_meta.get("sandbox")),
        }

    async def execute_breakout_order(
        self,
        *,
        direction: str,
        timeframe: str,
        setup_high: float,
        setup_low: float,
        breakout_price: float,
        setup_id: UUID | None,
        lots: int | None = None,
        quantity: int | None = None,
        price_type: str = "market",
        limit_price: float | None = None,
        confirmed: bool,
        user_id: UUID | None = None,
        instrument_key: str | None = None,
        option_symbol: str | None = None,
    ) -> dict:
        if not confirmed:
            raise ConfirmationRequiredError(
                "Order execution requires explicit user confirmation (confirmed=true)"
            )

        dir_enum = Direction(direction)
        services = create_services()
        option_resolver = services["option_resolver"]

        nifty_ltp = await self._resolve_nifty_spot(breakout_price)
        if nifty_ltp <= 0:
            err = "NIFTY quote unavailable"
            await self._record_failed_manual_buy(
                error=err,
                instrument_key=instrument_key,
                option_symbol=option_symbol,
                direction=direction,
                quantity=quantity,
                user_id=user_id,
            )
            raise OrderExecutionError(err)

        ce, pe = await option_resolver.resolve_itm_options(nifty_ltp)
        option = ce if dir_enum == Direction.CE else pe

        if instrument_key and option_symbol:
            from app.infrastructure.upstox.instrument_keys import normalize_instrument_key

            norm_requested = normalize_instrument_key(instrument_key)
            norm_resolved = normalize_instrument_key(option.instrument_key)
            if norm_requested != norm_resolved:
                logger.info(
                    "Breakout order: user selected %s (%s) but ITM resolved %s (%s) — using user selection",
                    option_symbol, instrument_key,
                    option.option_symbol, option.instrument_key,
                )
                try:
                    premium = await self._resolve_instrument_ltp(
                        instrument_key, fallback=0.0, allow_rest=True
                    )
                except Exception:
                    premium = 0
                if premium <= 0:
                    from app.app_state import get_app_state

                    state = get_app_state()
                    monitor = state.market_monitor if state else None
                    if monitor:
                        for cached_opt in (monitor.strategy_engine._current_ce, monitor.strategy_engine._current_pe):
                            if cached_opt and normalize_instrument_key(cached_opt.instrument_key) == norm_requested:
                                premium = float(cached_opt.premium) if cached_opt.premium else 0
                                break
                if premium <= 0:
                    premium = float(option.premium) if option.premium > 0 else 0
                from dataclasses import replace
                option = replace(
                    option,
                    instrument_key=instrument_key,
                    option_symbol=option_symbol,
                    premium=Decimal(str(premium)) if premium > 0 else option.premium,
                )

        entry = option.premium if option.premium > 0 else Decimal("0")

        await self._validate_order_cooldown()

        nifty_setup = await self._ensure_nifty_setup(
            setup_id=setup_id,
            direction=dir_enum,
            timeframe=timeframe,
            setup_high=setup_high,
            setup_low=setup_low,
            breakout_price=breakout_price,
        )
        if setup_id and (
            nifty_setup.asset_type != AssetType.NIFTY
            or nifty_setup.status != SetupStatus.CONFIRMED
        ):
            raise OrderExecutionError(
                "NIFTY breakout must be confirmed before buying"
            )

        if await self._signal_repo.has_pending_buy_for_nifty_setup(nifty_setup.id):
            err = "A buy order is already pending for this trade setup"
            await self._record_failed_manual_buy(
                error=err,
                instrument_key=option.instrument_key,
                option_symbol=option.option_symbol,
                direction=direction,
                quantity=quantity,
                user_id=user_id,
            )
            raise OrderExecutionError(err)
        if await self._signal_repo.has_buy_for_nifty_setup(nifty_setup.id):
            err = "Buy already placed for this trade setup"
            await self._record_failed_manual_buy(
                error=err,
                instrument_key=option.instrument_key,
                option_symbol=option.option_symbol,
                direction=direction,
                quantity=quantity,
                user_id=user_id,
            )
            raise OrderExecutionError(err)
        if await self._signal_repo.has_buy_for_equivalent_nifty_setup(
            nifty_setup.direction,
            nifty_setup.timeframe,
            nifty_setup.setup_high,
            nifty_setup.setup_low,
            confirmed_at=nifty_setup.confirmed_at,
        ):
            err = "Buy already placed for this breakout setup"
            await self._record_failed_manual_buy(
                error=err,
                instrument_key=option.instrument_key,
                option_symbol=option.option_symbol,
                direction=direction,
                quantity=quantity,
                user_id=user_id,
            )
            raise OrderExecutionError(err)
        if option.instrument_key and await self._signal_repo.has_buy_for_instrument_today(
            option.instrument_key
        ):
            err = "Open buy already exists for this option — wait for Target/SL to finish"
            await self._record_failed_manual_buy(
                error=err,
                instrument_key=option.instrument_key,
                option_symbol=option.option_symbol,
                direction=direction,
                quantity=quantity,
                user_id=user_id,
            )
            raise OrderExecutionError(err)

        option_setup: TradeSetup | None = None
        if setup_id:
            option_setup = await self._find_confirmed_option_setup(
                direction=dir_enum,
                timeframe=timeframe,
                instrument_key=instrument_key or option.instrument_key,
                option_symbol=option.option_symbol,
                nifty_setup=nifty_setup,
            )
            if option_setup is None:
                raise OrderExecutionError(
                    "Related ITM option breakout must be confirmed before buying"
                )
        else:
            option_setup = TradeSetup(
                direction=dir_enum,
                asset_type=AssetType.OPTION,
                symbol=option.option_symbol,
                instrument_key=option.instrument_key,
                timeframe=timeframe,
                setup_high=entry,
                setup_low=entry,
                candle_count=3,
                status=SetupStatus.CONFIRMED,
                confirmed_at=datetime.utcnow(),
            )
            await self._setup_repo.save(option_setup)

        signal = TradeSignal(
            direction=dir_enum,
            timeframe=timeframe,
            nifty_value=nifty_ltp,
            option_symbol=option.option_symbol,
            instrument_key=option.instrument_key,
            option_premium=entry,
            entry_price=entry,
            nearest_support=Decimal(str(setup_low)),
            nearest_resistance=Decimal(str(setup_high)),
            signal_strength=Decimal("50"),
            nifty_setup_id=nifty_setup.id,
            option_setup_id=option_setup.id,
            status=SignalStatus.ACTIVE,
        )
        await self._signal_repo.save(signal)

        result = await self.execute_order(
            signal_id=signal.id,
            lots=lots,
            quantity=quantity,
            price_type=price_type,
            limit_price=limit_price,
            confirmed=True,
            user_id=user_id,
            release_strategy_pipeline=False,
            trade_origin="manual",
        )
        from app.services.setup_origin import notify_strategy_setup_consumed

        notify_strategy_setup_consumed(
            nifty_setup.id,
            dir_enum.value,
            force=True,
        )
        return result

    async def _find_confirmed_option_setup(
        self,
        *,
        direction: Direction,
        timeframe: str,
        instrument_key: str,
        option_symbol: str,
        nifty_setup: TradeSetup | None = None,
    ) -> TradeSetup | None:
        """Resolve a confirmed ITM option setup from DB or today's candle scan."""
        from app.infrastructure.upstox.instrument_keys import normalize_instrument_key
        from app.infrastructure.database.repositories.candle_repository import (
            OptionCandleRepository,
        )
        from app.services.auto_buy_checklist import matching_option_setup
        from app.services.candle_service import filter_session_candles
        from app.services.market_session import get_dual_chart_sessions
        from app.services.setup_scanner import (
            option_rows_to_candles,
            scan_option_setups_from_candles,
        )

        requested_key = normalize_instrument_key(instrument_key)
        for candidate in await self._setup_repo.get_active_setups(timeframe):
            if (
                candidate.asset_type == AssetType.OPTION
                and candidate.direction == direction
                and candidate.status == SetupStatus.CONFIRMED
                and candidate.instrument_key
                and normalize_instrument_key(candidate.instrument_key) == requested_key
            ):
                return candidate

        dual = get_dual_chart_sessions()
        rows = await OptionCandleRepository(self._session).get_candles(
            instrument_key, timeframe, limit=500
        )
        candles = filter_session_candles(
            option_rows_to_candles(rows), dual.current
        )
        scanned = scan_option_setups_from_candles(
            candles,
            timeframe,
            symbol=option_symbol,
            instrument_key=instrument_key,
        )
        if not scanned:
            return None

        matched = (
            matching_option_setup(nifty_setup, scanned)
            if nifty_setup is not None
            else None
        )
        if matched is None:
            dir_matches = [s for s in scanned if s.direction == direction]
            if not dir_matches:
                return None
            matched = max(
                dir_matches,
                key=lambda s: s.confirmed_at or s.detected_at,
            )

        await self._setup_repo.save(matched)
        return matched

    async def _ensure_nifty_setup(
        self,
        *,
        setup_id: UUID | None,
        direction: Direction,
        timeframe: str,
        setup_high: float,
        setup_low: float,
        breakout_price: float,
    ) -> TradeSetup:
        if setup_id:
            existing = await self._setup_repo.get_by_id(setup_id)
            if existing:
                return existing

        new_id = setup_id or uuid4()
        existing = await self._setup_repo.get_by_id(new_id)
        if existing:
            return existing

        setup = TradeSetup(
            id=new_id,
            direction=direction,
            asset_type=AssetType.NIFTY,
            symbol="NIFTY",
            timeframe=timeframe,
            setup_high=Decimal(str(setup_high)),
            setup_low=Decimal(str(setup_low)),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
            confirmed_at=datetime.utcnow(),
        )
        try:
            await self._setup_repo.save(setup)
        except IntegrityError:
            found = await self._setup_repo.get_by_id(new_id)
            if found:
                return found
            raise
        return setup

    async def ignore_signal(self, signal_id: UUID) -> None:
        signal = await self._signal_repo.get_by_id(signal_id)
        if not signal:
            raise SignalNotFoundError(f"Signal {signal_id} not found")

        signal.status = SignalStatus.IGNORED
        signal.user_action = "IGNORE"
        signal.user_action_at = datetime.utcnow()
        await self._signal_repo.update(signal)

        await self._audit_repo.log(
            action="SIGNAL_IGNORED",
            entity_type="trade_signal",
            entity_id=str(signal_id),
            details={},
        )


def _friendly_upstox_error(exc: UpstoxAPIError) -> str:
    return friendly_upstox_error(exc)
