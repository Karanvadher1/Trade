import logging

from fastapi import APIRouter, Depends, HTTPException, Query

from uuid import UUID

from app.api.v1.schemas import (
    BreakoutOrderRequest,
    CancelOrderRequest,
    CancelOrderResponse,
    ConvertMarketRequest,
    ConvertMarketResponse,
    ClosePositionRequest,
    ClosePositionResponse,
    ExitAllPositionsRequest,
    ExitAllPositionsResponse,
    ExitOrdersRequest,
    ExitOrdersResponse,
    ExecutionListItem,
    ModifyOrderRequest,
    ModifyOrderResponse,
    OrderExecuteRequest,
    OrderExecuteResponse,
    OrderSyncResponse,
    PositionItem,
    SellOrderRequest,
    SellOrderResponse,
)
from app.app_state import get_app_state
from app.container import create_services
from app.core.exceptions import (
    ConfirmationRequiredError,
    OrderExecutionError,
    RiskLimitError,
    SignalNotFoundError,
    UpstoxAPIError,
)
from app.core.domain.enums import OrderStatus
from app.dependencies.upstox_token import require_upstox_token
from app.infrastructure.database.repositories.audit_repository import AuditLogRepository
from app.infrastructure.database.repositories.trade_repository import (
    TradeSetupRepository,
    TradeSignalRepository,
)
from app.infrastructure.database.session import get_db_session
from app.services.lot_size import LotSizeService
from app.services.order_broadcast import broadcast_order_update
from app.infrastructure.database.models import (
    TradeExecutionModel,
    TradeSetupModel,
    TradeSignalModel,
)
from app.infrastructure.upstox.market_data import normalize_instrument_key
from app.services.order_execution import (
    OrderExecutionService,
    PHASE_AWAITING_SELL,
    PHASE_BUY_PENDING,
    PHASE_COMPLETE,
    PHASE_SELL_PENDING,
    parse_execution_id,
)
from app.services.order_status_sync import (
    attach_ltps_to_items,
    execution_to_list_items,
    sync_open_executions,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/orders", tags=["orders"])


def _order_http_exception(exc: Exception) -> HTTPException:
    if isinstance(exc, ConfirmationRequiredError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, SignalNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, RiskLimitError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, OrderExecutionError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, UpstoxAPIError):
        from app.infrastructure.upstox.errors import (
            STATIC_IP_MESSAGE,
            friendly_upstox_error,
        )

        detail = friendly_upstox_error(exc)
        if exc.is_unauthorized:
            return HTTPException(status_code=401, detail="Upstox session expired — reconnect from Login")
        if exc.is_ip_restricted:
            return HTTPException(status_code=403, detail=STATIC_IP_MESSAGE)
        if exc.status_code == 429:
            from app.infrastructure.upstox.rate_limit import seconds_until_retry

            secs = seconds_until_retry()
            return HTTPException(
                status_code=429,
                detail=(
                    f"Upstox rate limit — pause API calls for {secs}s. "
                    "Pause polling briefly; the app will retry automatically."
                ),
            )
        return HTTPException(status_code=422, detail=f"Upstox error: {detail}")
    # Prefer the underlying message — generic "Order failed: …" hides broker text.
    msg = str(exc).strip() or exc.__class__.__name__
    if len(msg) > 280:
        msg = msg[:277] + "…"
    return HTTPException(status_code=500, detail=msg)


def _make_order_service(session: AsyncSession) -> OrderExecutionService:
    services = create_services()
    lot_size_service = services.get("lot_size_service")
    if lot_size_service is None:
        lot_size_service = LotSizeService(services["market_data"], services["settings"])
    return OrderExecutionService(
        signal_repo=TradeSignalRepository(session),
        setup_repo=TradeSetupRepository(session),
        order_service=services["order_service"],
        risk_manager=services["risk_manager"],
        audit_repo=AuditLogRepository(session),
        session=session,
        lot_size_service=lot_size_service,
    )


async def _refresh_order_live_feed() -> None:
    state = get_app_state()
    if state and state.market_monitor:
        await state.market_monitor.refresh_live_subscriptions()


async def _finalize_order_changes(session: AsyncSession) -> None:
    """Persist mutations, sync broker state, then push websocket updates.

    Commit first so concurrent sync polls cannot overwrite in-memory modify
    changes with a stale identity-map snapshot.
    """
    await session.commit()
    updated = await sync_open_executions(session)
    await session.commit()
    await _refresh_order_live_feed()
    for item in updated:
        await broadcast_order_update(item.model_dump(mode="json"))


async def _list_execution_items(
    session: AsyncSession,
    *,
    attach_ltps: bool = True,
    today_only: bool = True,
) -> list[ExecutionListItem]:
    from app.services.trading_day import ist_day_bounds_utc

    query = (
        select(TradeExecutionModel, TradeSignalModel, TradeSetupModel.confirmed_at)
        .outerjoin(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
        .outerjoin(
            TradeSetupModel,
            TradeSignalModel.nifty_setup_id == TradeSetupModel.id,
        )
        .order_by(TradeExecutionModel.executed_at.desc())
    )
    if today_only:
        start, end = ist_day_bounds_utc()
        query = query.where(
            TradeExecutionModel.executed_at >= start,
            TradeExecutionModel.executed_at <= end,
        )
    query = query.limit(200 if today_only else 50)
    result = await session.execute(query)
    rows = result.all()
    items: list[ExecutionListItem] = []
    for execution, signal, nifty_confirmed_at in rows:
        try:
            items.extend(
                execution_to_list_items(
                    execution, signal, nifty_confirmed_at=nifty_confirmed_at
                )
            )
        except Exception:
            logger.exception("Skipping unreadable execution %s", getattr(execution, "id", "?"))
    if not attach_ltps or not items:
        return items
    services = create_services()
    return await attach_ltps_to_items(items, services["market_data"])


@router.post("/execute", response_model=OrderExecuteResponse)
async def execute_order(
    request: OrderExecuteRequest,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(require_upstox_token),
):
    service = _make_order_service(session)
    try:
        result = await service.execute_order(
            signal_id=request.signal_id,
            lots=request.lots,
            quantity=request.quantity,
            price_type=request.price_type,
            limit_price=request.limit_price,
            confirmed=request.confirmed,
            release_strategy_pipeline=True,
        )
        await _finalize_order_changes(session)
        return OrderExecuteResponse(**result)
    except (ConfirmationRequiredError, SignalNotFoundError, RiskLimitError, OrderExecutionError, UpstoxAPIError) as e:
        await session.rollback()
        try:
            await _finalize_order_changes(session)
        except Exception:
            logger.debug("Post-error order sync skipped", exc_info=True)
        raise _order_http_exception(e) from e
    except Exception as e:
        await session.rollback()
        try:
            await _finalize_order_changes(session)
        except Exception:
            logger.debug("Post-error order sync skipped", exc_info=True)
        logger.exception("execute_order failed")
        raise _order_http_exception(e) from e


@router.post("/execute-breakout", response_model=OrderExecuteResponse)
async def execute_breakout_order(
    request: BreakoutOrderRequest,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(require_upstox_token),
):
    service = _make_order_service(session)
    try:
        result = await service.execute_breakout_order(
            direction=request.direction,
            timeframe=request.timeframe,
            setup_high=request.setup_high,
            setup_low=request.setup_low,
            breakout_price=request.breakout_price,
            setup_id=request.setup_id,
            lots=request.lots,
            quantity=request.quantity,
            price_type=request.price_type,
            limit_price=request.limit_price,
            confirmed=request.confirmed,
            instrument_key=request.instrument_key,
            option_symbol=request.option_symbol,
        )
        await _finalize_order_changes(session)
        return OrderExecuteResponse(**result)
    except (ConfirmationRequiredError, RiskLimitError, OrderExecutionError, UpstoxAPIError) as e:
        await session.rollback()
        try:
            await _finalize_order_changes(session)
        except Exception:
            logger.debug("Post-error order sync skipped", exc_info=True)
        raise _order_http_exception(e) from e
    except Exception as e:
        await session.rollback()
        try:
            await _finalize_order_changes(session)
        except Exception:
            logger.debug("Post-error order sync skipped", exc_info=True)
        logger.exception("execute_breakout_order failed")
        raise _order_http_exception(e) from e


@router.post("/{execution_id}/exit", response_model=ExitOrdersResponse)
async def place_exit_orders(
    execution_id: str,
    request: ExitOrdersRequest,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(require_upstox_token),
):
    """Place target limit sell + stop loss after buy fill."""
    service = _make_order_service(session)
    try:
        result = await service.place_exit_orders(
            execution_id=parse_execution_id(execution_id),
            target_price=request.target_price,
            stop_loss_price=request.stop_loss_price,
            confirmed=request.confirmed,
        )
        await _finalize_order_changes(session)
        return ExitOrdersResponse(**result)
    except (ConfirmationRequiredError, OrderExecutionError, UpstoxAPIError) as e:
        # Failure handlers may have already committed a failed/partial row.
        try:
            await session.rollback()
        except Exception:
            logger.debug("place_exit_orders rollback skipped", exc_info=True)
        raise _order_http_exception(e) from e
    except Exception as e:
        try:
            await session.rollback()
        except Exception:
            logger.debug("place_exit_orders rollback skipped", exc_info=True)
        logger.exception("place_exit_orders failed")
        raise _order_http_exception(e) from e


@router.post("/{execution_id}/sell", response_model=SellOrderResponse)
async def place_sell_order(
    execution_id: str,
    request: SellOrderRequest,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(require_upstox_token),
):
    """Place sell order after buy fill — market or limit, optional partial quantity."""
    service = _make_order_service(session)
    try:
        result = await service.place_sell_order(
            execution_id=parse_execution_id(execution_id),
            target_price=request.target_price,
            quantity=request.quantity,
            price_type=request.price_type,
            confirmed=request.confirmed,
        )
        await _finalize_order_changes(session)
        return SellOrderResponse(**result)
    except (ConfirmationRequiredError, OrderExecutionError, UpstoxAPIError) as e:
        try:
            await session.rollback()
        except Exception:
            logger.debug("place_sell_order rollback skipped", exc_info=True)
        raise _order_http_exception(e) from e
    except Exception as e:
        try:
            await session.rollback()
        except Exception:
            logger.debug("place_sell_order rollback skipped", exc_info=True)
        logger.exception("place_sell_order failed")
        raise _order_http_exception(e) from e


@router.post("/{execution_id}/modify", response_model=ModifyOrderResponse)
async def modify_pending_order(
    execution_id: str,
    request: ModifyOrderRequest,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(require_upstox_token),
):
    """Modify an open buy or sell limit order (price / quantity)."""
    service = _make_order_service(session)
    try:
        result = await service.modify_pending_order(
            execution_id=parse_execution_id(execution_id),
            leg=request.leg,
            price=request.price,
            quantity=request.quantity,
            confirmed=request.confirmed,
        )
        await _finalize_order_changes(session)
        # Always push the modified row — sync may not flag a change when only
        # limit/SL prices moved, and the UI needs the new numbers immediately.
        try:
            from app.services.order_broadcast import broadcast_order_update
            from app.services.order_execution import _resolve_execution_for_leg

            execution, signal = await _resolve_execution_for_leg(
                session,
                parse_execution_id(result["execution_id"]),
                result["leg"],
            )
            for item in execution_to_list_items(execution, signal):
                await broadcast_order_update(item.model_dump(mode="json"))
        except Exception:
            logger.exception("modify broadcast failed")
        return ModifyOrderResponse(**result)
    except (ConfirmationRequiredError, OrderExecutionError, UpstoxAPIError) as e:
        await session.rollback()
        raise _order_http_exception(e) from e
    except Exception as e:
        await session.rollback()
        logger.exception("modify_pending_order failed")
        raise _order_http_exception(e) from e


@router.post("/{execution_id}/convert-market", response_model=ConvertMarketResponse)
async def convert_pending_to_market(
    execution_id: str,
    request: ConvertMarketRequest,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(require_upstox_token),
):
    """Convert a pending limit buy/sell to market via broker modify API."""
    service = _make_order_service(session)
    try:
        result = await service.convert_pending_to_market(
            execution_id=parse_execution_id(execution_id),
            leg=request.leg,
            confirmed=request.confirmed,
        )
        await _finalize_order_changes(session)
        return ConvertMarketResponse(**result)
    except (ConfirmationRequiredError, OrderExecutionError, UpstoxAPIError) as e:
        await session.rollback()
        raise _order_http_exception(e) from e
    except Exception as e:
        await session.rollback()
        logger.exception("convert_pending_to_market failed")
        raise _order_http_exception(e) from e


@router.post("/{execution_id}/cancel", response_model=CancelOrderResponse)
async def cancel_pending_order(
    execution_id: str,
    request: CancelOrderRequest,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(require_upstox_token),
):
    """Cancel an open buy or sell limit order."""
    service = _make_order_service(session)
    try:
        result = await service.cancel_pending_order(
            execution_id=parse_execution_id(execution_id),
            leg=request.leg,
            confirmed=request.confirmed,
        )
        await _finalize_order_changes(session)
        return CancelOrderResponse(**result)
    except (ConfirmationRequiredError, OrderExecutionError, UpstoxAPIError) as e:
        await session.rollback()
        raise _order_http_exception(e) from e
    except Exception as e:
        await session.rollback()
        logger.exception("cancel_pending_order failed")
        raise _order_http_exception(e) from e


@router.post("/sync", response_model=OrderSyncResponse)
async def sync_orders(
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(require_upstox_token),
):
    """Fetch latest order status from Upstox and update open executions."""
    from app.infrastructure.upstox.rate_limit import is_rate_limited, seconds_until_retry, should_sync_broker_state

    if not should_sync_broker_state():
        return OrderSyncResponse(
            synced=0,
            updated=[],
            rate_limited=is_rate_limited(),
            retry_after_seconds=seconds_until_retry(),
        )

    try:
        updated = await sync_open_executions(session)
        await session.commit()
        for item in updated:
            await broadcast_order_update(item.model_dump(mode="json"))
        return OrderSyncResponse(
            synced=len(updated),
            updated=updated,
            rate_limited=is_rate_limited(),
            retry_after_seconds=seconds_until_retry(),
        )
    except Exception as e:
        await session.rollback()
        logger.exception("sync_orders failed")
        raise HTTPException(status_code=500, detail=f"Order sync failed: {e}")


@router.get("", response_model=list[ExecutionListItem])
async def list_executions(
    sync: bool = Query(default=False, description="Refresh open orders from broker before listing"),
    session: AsyncSession = Depends(get_db_session),
):
    if sync:
        try:
            updated = await sync_open_executions(session)
            await session.commit()
            for item in updated:
                await broadcast_order_update(item.model_dump(mode="json"))
        except Exception as e:
            await session.rollback()
            logger.warning("Order sync on list failed (returning DB rows): %s", e)
    return await _list_execution_items(session)


async def _list_position_items(session: AsyncSession) -> list[PositionItem]:
    """Open broker positions merged with our trade executions."""
    from app.infrastructure.upstox.rate_limit import is_rate_limited

    services = create_services()
    order_service = services["order_service"]
    market_data = services["market_data"]

    broker_positions = []
    from app.infrastructure.upstox.rate_limit import should_fetch_broker_positions

    try:
        if should_fetch_broker_positions():
            broker_positions = await order_service.get_short_term_positions()
    except Exception as exc:
        from app.infrastructure.upstox.rate_limit import note_rate_limited_from_error

        note_rate_limited_from_error(exc)
        logger.warning("Broker positions fetch failed: %s", exc)

    items: list[PositionItem] = []
    exec_by_instrument: dict[str, tuple[TradeExecutionModel, TradeSignalModel]] = {}
    result = await session.execute(
        select(TradeExecutionModel, TradeSignalModel)
        .join(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
        .order_by(TradeExecutionModel.executed_at.desc())
        .limit(50)
    )
    for execution, signal in result.all():
        key = normalize_instrument_key(execution.instrument_key)
        meta = execution.metadata_ or {}
        if meta.get("leg") == "sell":
            continue
        if meta.get("phase") == PHASE_COMPLETE:
            continue
        if execution.status in (OrderStatus.FILLED.value, "filled", "complete", "completed"):
            if not meta.get("sell_order_id") and not meta.get("sell_execution_id"):
                continue
        sell_exec_id = meta.get("sell_execution_id")
        if sell_exec_id:
            sell_exec = await session.get(TradeExecutionModel, UUID(sell_exec_id))
            if sell_exec and (sell_exec.status or "").lower() in (
                "filled",
                "complete",
                "completed",
            ):
                continue
        from app.services.order_status_sync import _remaining_sellable_quantity

        sellable = _remaining_sellable_quantity(meta, execution)
        if sellable > 0 and meta.get("phase") == PHASE_AWAITING_SELL:
            exec_by_instrument.setdefault(key, (execution, signal))

    source_rows = broker_positions

    for row in source_rows:
        if isinstance(row, PositionItem):
            base = row
        else:
            from app.services.portfolio_stream_handler import _position_to_item

            base = _position_to_item(row)
        if base.quantity <= 0:
            continue
        key = normalize_instrument_key(base.instrument_key)
        linked = exec_by_instrument.get(key)
        execution_id = None
        option_symbol = None
        direction = None
        current_ltp = None
        if linked:
            execution, signal = linked
            execution_id = str(execution.id)
            option_symbol = signal.option_symbol
            direction = (
                signal.direction.value
                if hasattr(signal.direction, "value")
                else signal.direction
            )
        try:
            from app.services.order_status_sync import fetch_option_ltp

            if not is_rate_limited():
                current_ltp = await fetch_option_ltp(base.instrument_key, market_data, direction=direction)
        except Exception:
            pass
        items.append(
            base.model_copy(
                update={
                    "execution_id": execution_id,
                    "option_symbol": option_symbol,
                    "direction": direction,
                    "current_ltp": current_ltp,
                }
            )
        )

    if not items and exec_by_instrument:
        from app.services.order_status_sync import (
            _remaining_sellable_quantity,
            fetch_option_ltp,
        )

        for key, (execution, signal) in exec_by_instrument.items():
            meta = execution.metadata_ or {}
            sellable = _remaining_sellable_quantity(meta, execution)
            if sellable <= 0:
                continue

            direction = (
                signal.direction.value
                if hasattr(signal.direction, "value")
                else signal.direction
            )
            ltp = None
            if not is_rate_limited():
                ltp = await fetch_option_ltp(execution.instrument_key, market_data, direction=direction)
            items.append(
                PositionItem(
                    instrument_key=key,
                    trading_symbol=signal.option_symbol or key,
                    quantity=sellable,
                    average_price=float(execution.price) if execution.price else None,
                    execution_id=str(execution.id),
                    option_symbol=signal.option_symbol,
                    direction=direction,
                    current_ltp=ltp,
                )
            )
    return items


@router.get("/positions", response_model=list[PositionItem])
async def list_positions(
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(require_upstox_token),
):
    """Open broker positions merged with our trade executions."""
    return await _list_position_items(session)


@router.post("/positions/exit-all", response_model=ExitAllPositionsResponse)
async def exit_all_positions(
    request: ExitAllPositionsRequest,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(require_upstox_token),
):
    """Square off all open broker positions via Upstox exit-positions API."""
    service = _make_order_service(session)
    try:
        result = await service.exit_all_positions(
            confirmed=request.confirmed,
            segment=request.segment,
            tag=request.tag,
        )
        await _finalize_order_changes(session)

        state = get_app_state()
        if state:
            state.positions.clear()

        return ExitAllPositionsResponse(**result)
    except (ConfirmationRequiredError, OrderExecutionError, UpstoxAPIError) as e:
        await session.rollback()
        raise _order_http_exception(e) from e
    except Exception as e:
        await session.rollback()
        logger.exception("exit_all_positions failed")
        raise _order_http_exception(e) from e


@router.post("/{execution_id}/close", response_model=ClosePositionResponse)
async def close_position(
    execution_id: str,
    request: ClosePositionRequest,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(require_upstox_token),
):
    """Close an open long position with a market sell."""
    service = _make_order_service(session)
    try:
        result = await service.close_position(
            execution_id=parse_execution_id(execution_id),
            confirmed=request.confirmed,
        )
        await _finalize_order_changes(session)
        return ClosePositionResponse(**result)
    except (ConfirmationRequiredError, OrderExecutionError, UpstoxAPIError) as e:
        await session.rollback()
        raise _order_http_exception(e) from e
    except Exception as e:
        await session.rollback()
        logger.exception("close_position failed")
        raise _order_http_exception(e) from e
