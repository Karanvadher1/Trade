"""Apply Upstox portfolio stream updates to trade executions and broadcast to UI."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import ExecutionListItem, PositionItem
from app.app_state import get_app_state
from app.infrastructure.database.models import TradeExecutionModel, TradeSignalModel
from app.infrastructure.upstox.market_data import normalize_instrument_key
from app.services.order_broadcast import broadcast_order_update, broadcast_portfolio_update
from app.services.order_execution import LEG_SELL, PHASE_AWAITING_SELL, PHASE_COMPLETE, PHASE_SELL_PENDING
from app.services.order_status_sync import (
    apply_broker_order_details,
    derive_gtt_status,
    derive_sell_only_gtt_status,
    execution_to_list_items,
    sync_execution_status,
)

logger = logging.getLogger(__name__)


def _order_id_from_payload(payload: dict[str, Any]) -> str | None:
    for key in ("order_id", "gtt_order_id"):
        value = payload.get(key)
        if value:
            return str(value)
    return None


def _execution_matches_order(execution: TradeExecutionModel, order_id: str) -> tuple[bool, str]:
    """Return (matched, leg) for buy/sell/gtt order id."""
    meta = execution.metadata_ or {}
    if execution.order_id == order_id:
        leg = "sell" if meta.get("leg") == LEG_SELL else "buy"
        return True, leg
    if meta.get("buy_order_id") == order_id:
        return True, "buy"
    if meta.get("sell_order_id") == order_id:
        return True, "sell"
    if meta.get("buy_gtt_order_id") == order_id:
        return True, "buy"
    if meta.get("sell_gtt_order_id") == order_id:
        return True, "sell"
    if meta.get("gtt_order_id") == order_id:
        return True, "buy"
    return False, "buy"


async def _find_execution_for_order(
    session: AsyncSession,
    order_id: str,
) -> tuple[TradeExecutionModel, TradeSignalModel, str] | None:
    result = await session.execute(
        select(TradeExecutionModel, TradeSignalModel)
        .join(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
        .where(TradeExecutionModel.order_id == order_id)
        .order_by(TradeExecutionModel.executed_at.desc())
        .limit(5)
    )
    rows = result.all()
    for execution, signal in rows:
        matched, leg = _execution_matches_order(execution, order_id)
        if matched:
            return execution, signal, leg

    fallback = await session.execute(
        select(TradeExecutionModel, TradeSignalModel)
        .join(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
        .order_by(TradeExecutionModel.executed_at.desc())
        .limit(50)
    )
    for execution, signal in fallback.all():
        matched, leg = _execution_matches_order(execution, order_id)
        if matched:
            return execution, signal, leg
    return None


def _normalize_order_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Map portfolio stream order fields to broker order snapshot shape."""
    order_id = _order_id_from_payload(payload)
    instrument = payload.get("instrument_key") or payload.get("instrument_token")
    return {
        "order_id": order_id,
        "status": payload.get("status"),
        "average_price": payload.get("average_price"),
        "price": payload.get("price"),
        "quantity": payload.get("quantity"),
        "filled_quantity": payload.get("filled_quantity"),
        "pending_quantity": payload.get("pending_quantity"),
        "order_timestamp": payload.get("order_timestamp"),
        "exchange_order_id": payload.get("exchange_order_id"),
        "order_type": payload.get("order_type"),
        "transaction_type": payload.get("transaction_type"),
        "trading_symbol": payload.get("trading_symbol") or payload.get("tradingsymbol"),
        "instrument_token": instrument,
        "status_message": payload.get("status_message"),
    }


def _position_to_item(payload: dict[str, Any]) -> PositionItem:
    instrument = normalize_instrument_key(
        str(payload.get("instrument_key") or payload.get("instrument_token") or "")
    )
    qty = int(payload.get("quantity") or payload.get("net_quantity") or 0)
    avg = payload.get("average_price") or payload.get("buy_price") or payload.get("day_buy_price")
    pnl = payload.get("pnl") or payload.get("unrealised") or payload.get("unrealized_pnl")
    return PositionItem(
        instrument_key=instrument,
        trading_symbol=str(payload.get("trading_symbol") or payload.get("tradingsymbol") or ""),
        product=str(payload.get("product") or "I"),
        quantity=qty,
        average_price=float(avg) if avg is not None else None,
        pnl=float(pnl) if pnl is not None else None,
        exchange=str(payload.get("exchange") or ""),
    )


async def handle_portfolio_update(
    session: AsyncSession,
    payload: dict[str, Any],
    *,
    order_service,
    market_data,
) -> list[ExecutionListItem]:
    """Route a portfolio stream message to DB updates; return changed list items."""
    update_type = str(payload.get("update_type") or "").lower()
    changed: list[ExecutionListItem] = []

    if update_type == "position":
        item = _position_to_item(payload)
        state = get_app_state()
        if state:
            state.upsert_position(item)
        await broadcast_portfolio_update(
            {"update_type": "position", "position": item.model_dump(mode="json")}
        )
        instrument = item.instrument_key
        if item.quantity > 0 and instrument:
            result = await session.execute(
                select(TradeExecutionModel, TradeSignalModel)
                .join(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
                .where(TradeExecutionModel.instrument_key == instrument)
                .order_by(TradeExecutionModel.executed_at.desc())
                .limit(3)
            )
            for execution, signal in result.all():
                meta = dict(execution.metadata_ or {})
                if meta.get("phase") not in (PHASE_AWAITING_SELL, PHASE_SELL_PENDING, PHASE_COMPLETE):
                    if await sync_execution_status(
                        execution,
                        session=session,
                        order_service=order_service,
                        market_data=market_data,
                        positions_by_instrument={instrument: payload},
                        direction=(
                            signal.direction.value
                            if hasattr(signal.direction, "value")
                            else signal.direction
                        ),
                    ):
                        changed.extend(execution_to_list_items(execution, signal))
        return changed

    if update_type in ("order", "gtt_order"):
        order_id = _order_id_from_payload(payload)
        if not order_id:
            return changed

        match = await _find_execution_for_order(session, order_id)
        if not match:
            logger.debug("Portfolio order %s — no matching execution", order_id)
            return changed

        execution, signal, leg = match
        if update_type == "order":
            snapshot = _normalize_order_payload(payload)
            apply_broker_order_details(execution, snapshot, leg=leg)
            meta = dict(execution.metadata_ or {})
            meta["ws_synced_at"] = payload.get("order_timestamp")
            meta["portfolio_stream"] = True
            execution.metadata_ = meta

            # Table 2 — persist Upstox WS truth and bridge via tag / order_id.
            try:
                from app.services.order_bridge import (
                    sync_execution_meta_from_broker,
                    upsert_broker_order,
                )

                await upsert_broker_order(
                    session,
                    {**snapshot, "tag": payload.get("tag") or meta.get("app_order_tag")},
                    tag=payload.get("tag") or meta.get("app_order_tag"),
                )
                await sync_execution_meta_from_broker(session, execution, leg=leg)
            except Exception:
                logger.exception("Broker order bridge upsert failed for %s", order_id)

            # Buy fill → place Target+SL at broker immediately (no sync-poll wait).
            if leg == "buy":
                from app.services.auto_exit import try_place_auto_exit_if_needed

                await try_place_auto_exit_if_needed(session, execution, signal)

            # Sell fill (target or SL) → cancel OCO sibling + update parent.
            elif leg == "sell":
                broker_status = str(snapshot.get("status") or "").lower()
                filled = int(snapshot.get("filled_quantity") or 0)
                qty = int(snapshot.get("quantity") or execution.quantity or 0)
                sell_done = broker_status in {
                    "complete",
                    "completed",
                    "filled",
                    "traded",
                } or (qty > 0 and filled >= qty)
                if sell_done:
                    from app.services.order_status_sync import _update_parent_after_sell_sync

                    sell_meta = dict(execution.metadata_ or {})
                    await _update_parent_after_sell_sync(
                        session,
                        execution,
                        sell_meta,
                        {
                            "status": "filled",
                            "phase": PHASE_COMPLETE,
                            "target_avg_price": snapshot.get("average_price"),
                        },
                        None,
                    )
        else:
            meta = dict(execution.metadata_ or {})
            if payload.get("rules"):
                patch = (
                    derive_sell_only_gtt_status(payload)
                    if leg == "sell"
                    else derive_gtt_status(payload)
                )
            else:
                status = str(payload.get("status") or "").upper()
                patch = {
                    "status_detail": payload.get("status_message") or f"GTT update: {status}",
                    "broker_source": "portfolio_gtt",
                }
                if leg == "sell":
                    patch["target_status"] = status
                    if status in {"COMPLETE", "COMPLETED", "TRIGGERED"}:
                        patch["phase"] = PHASE_COMPLETE
                        patch["status"] = "filled"
                else:
                    patch["entry_status"] = status
            meta.update(patch)
            meta["portfolio_stream"] = True
            execution.metadata_ = meta
            if meta.get("status"):
                execution.status = meta["status"]

        changed.extend(execution_to_list_items(execution, signal))
        return changed

    if update_type == "holding":
        await broadcast_portfolio_update(
            {
                "update_type": "holding",
                "instrument_key": payload.get("instrument_key"),
                "quantity": payload.get("quantity"),
            }
        )
        return changed

    return changed


async def process_portfolio_message(payload: dict[str, Any]) -> None:
    """Entry point from WebSocket feed — own DB session, commit, broadcast."""
    from app.container import create_services
    from app.infrastructure.database.session import async_session_factory

    services = create_services()
    order_service = services["order_service"]
    market_data = services["market_data"]

    async with async_session_factory() as session:
        try:
            changed = await handle_portfolio_update(
                session,
                payload,
                order_service=order_service,
                market_data=market_data,
            )
            if changed:
                await session.commit()
                for item in changed:
                    await broadcast_order_update(item.model_dump(mode="json"))
            else:
                await session.rollback()
        except Exception:
            await session.rollback()
            raise
