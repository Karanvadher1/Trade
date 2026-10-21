"""Two-table order bridge: app intent (tag) ↔ Upstox broker state.

Table 1 — app_orders: what we sent (intent_price, qty, side, tag).
Table 2 — broker_orders: what Upstox WS/API reports (average_price, status).

UI must prefer broker_orders for filled prices so pending vs position stay consistent.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models import AppOrderModel, BrokerOrderModel

logger = logging.getLogger(__name__)

_FILLED = frozenset({"complete", "completed", "filled", "traded", "executed"})


def new_order_tag(prefix: str = "TA") -> str:
    """Short unique tag for Upstox `tag` field (bridge key)."""
    return f"{prefix}{uuid.uuid4().hex[:10].upper()}"


async def create_app_order(
    session: AsyncSession,
    *,
    execution_id: uuid.UUID | None,
    signal_id: uuid.UUID | None,
    instrument_key: str,
    option_symbol: str | None,
    leg: str,
    side: str,
    order_type: str,
    quantity: int,
    intent_price: float | None = None,
    trigger_price: float | None = None,
    exit_role: str | None = None,
    notes: str | None = None,
    meta: dict | None = None,
    tag: str | None = None,
) -> AppOrderModel:
    row = AppOrderModel(
        id=uuid.uuid4(),
        tag=tag or new_order_tag(),
        execution_id=execution_id,
        signal_id=signal_id,
        instrument_key=instrument_key,
        option_symbol=option_symbol,
        leg=leg.lower(),
        exit_role=exit_role,
        side=side.upper(),
        order_type=order_type.upper(),
        intent_price=intent_price,
        trigger_price=trigger_price,
        quantity=quantity,
        status="created",
        notes=notes,
        meta=meta,
        created_at=datetime.now(timezone.utc),
    )
    session.add(row)
    await session.flush()
    return row


async def mark_app_order_submitted(
    session: AsyncSession,
    app_order: AppOrderModel,
    broker_order_id: str | None,
) -> None:
    app_order.status = "submitted" if broker_order_id else "failed"
    if broker_order_id:
        app_order.broker_order_id = broker_order_id
    await session.flush()


def _f(value: Any) -> float | None:
    if value is None:
        return None
    try:
        n = float(value)
        return n if n > 0 or n == 0 else None
    except (TypeError, ValueError):
        return None


def _i(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _json_safe(value: Any) -> Any:
    """Make values safe for JSONB (Decimal/UUID/datetime → primitives)."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


async def upsert_broker_order(
    session: AsyncSession,
    snapshot: dict[str, Any],
    *,
    app_order: AppOrderModel | None = None,
    tag: str | None = None,
) -> BrokerOrderModel | None:
    """Upsert Table 2 from Upstox order snapshot / WS payload."""
    broker_order_id = str(
        snapshot.get("order_id")
        or snapshot.get("broker_order_id")
        or ""
    ).strip()
    if not broker_order_id:
        return None

    tag_val = tag or snapshot.get("tag") or (app_order.tag if app_order else None)

    result = await session.execute(
        select(BrokerOrderModel).where(BrokerOrderModel.broker_order_id == broker_order_id)
    )
    row = result.scalar_one_or_none()
    now = datetime.now(timezone.utc)

    if row is None:
        # Link via tag if app_order not passed.
        if app_order is None and tag_val:
            app_res = await session.execute(
                select(AppOrderModel).where(AppOrderModel.tag == str(tag_val))
            )
            app_order = app_res.scalar_one_or_none()
        if app_order is None:
            # Link via broker_order_id already stored on app_orders.
            app_res = await session.execute(
                select(AppOrderModel).where(AppOrderModel.broker_order_id == broker_order_id)
            )
            app_order = app_res.scalar_one_or_none()

        row = BrokerOrderModel(
            id=uuid.uuid4(),
            app_order_id=app_order.id if app_order else None,
            broker_order_id=broker_order_id,
            first_seen_at=now,
        )
        session.add(row)

    row.tag = str(tag_val) if tag_val else row.tag
    if app_order is not None:
        row.app_order_id = app_order.id
        app_order.broker_order_id = broker_order_id
        app_order.status = "linked"

    status = snapshot.get("status")
    if status is not None:
        row.status = str(status).lower()

    avg = _f(snapshot.get("average_price"))
    if avg is not None:
        row.average_price = avg
    px = _f(snapshot.get("price"))
    if px is not None:
        row.price = px
    trig = _f(snapshot.get("trigger_price"))
    if trig is not None:
        row.trigger_price = trig

    qty = _i(snapshot.get("quantity"))
    if qty is not None:
        row.quantity = qty
    filled = _i(snapshot.get("filled_quantity"))
    if filled is not None:
        row.filled_quantity = filled
    pending = _i(snapshot.get("pending_quantity"))
    if pending is not None:
        row.pending_quantity = pending

    if snapshot.get("exchange_order_id"):
        row.exchange_order_id = str(snapshot["exchange_order_id"])
    if snapshot.get("trading_symbol") or snapshot.get("tradingsymbol"):
        row.trading_symbol = str(
            snapshot.get("trading_symbol") or snapshot.get("tradingsymbol")
        )
    if snapshot.get("instrument_token") or snapshot.get("instrument_key"):
        row.instrument_key = str(
            snapshot.get("instrument_key") or snapshot.get("instrument_token")
        )
    if snapshot.get("order_type"):
        row.order_type = str(snapshot["order_type"])
    if snapshot.get("transaction_type"):
        row.transaction_type = str(snapshot["transaction_type"]).upper()

    row.raw = _json_safe(dict(snapshot))
    row.updated_at = now
    await session.flush()
    return row


async def get_broker_for_execution_leg(
    session: AsyncSession,
    execution_id: uuid.UUID,
    *,
    leg: str = "buy",
    exit_role: str | None = None,
) -> tuple[AppOrderModel | None, BrokerOrderModel | None]:
    q = (
        select(AppOrderModel)
        .where(
            AppOrderModel.execution_id == execution_id,
            AppOrderModel.leg == leg.lower(),
        )
        .order_by(AppOrderModel.created_at.desc())
    )
    if exit_role:
        q = q.where(AppOrderModel.exit_role == exit_role)
    elif leg.lower() == "sell":
        # Prefer standalone / latest sell without forcing role.
        pass

    result = await session.execute(q.limit(5))
    apps = list(result.scalars().all())
    if not apps:
        return None, None

    app = apps[0]
    if exit_role is None and leg.lower() == "buy":
        # Prefer buy without exit_role.
        for a in apps:
            if not a.exit_role:
                app = a
                break

    broker = None
    if app.broker_order_id:
        bres = await session.execute(
            select(BrokerOrderModel).where(
                BrokerOrderModel.broker_order_id == app.broker_order_id
            )
        )
        broker = bres.scalar_one_or_none()
    if broker is None:
        bres = await session.execute(
            select(BrokerOrderModel)
            .where(BrokerOrderModel.app_order_id == app.id)
            .order_by(BrokerOrderModel.updated_at.desc())
            .limit(1)
        )
        broker = bres.scalar_one_or_none()
    return app, broker


def broker_is_filled(broker: BrokerOrderModel | None) -> bool:
    if not broker:
        return False
    status = str(broker.status or "").lower()
    if status in _FILLED:
        return True
    qty = int(broker.quantity or 0)
    filled = int(broker.filled_quantity or 0)
    return qty > 0 and filled >= qty


def display_prices_from_bridge(
    app: AppOrderModel | None,
    broker: BrokerOrderModel | None,
) -> dict[str, Any]:
    """
    Accurate display fields:
    - intent_price: what we placed (Table 1)
    - broker_avg_price: fill from Upstox (Table 2) — use for positions
    - working_price: broker limit/trigger while open
    - price_source: broker | intent | none
    """
    intent = float(app.intent_price) if app and app.intent_price is not None else None
    trigger_intent = (
        float(app.trigger_price) if app and app.trigger_price is not None else None
    )
    avg = float(broker.average_price) if broker and broker.average_price is not None else None
    working = float(broker.price) if broker and broker.price is not None else None
    broker_trigger = (
        float(broker.trigger_price) if broker and broker.trigger_price is not None else None
    )

    if avg is not None and avg > 0 and broker_is_filled(broker):
        return {
            "intent_price": intent,
            "broker_avg_price": avg,
            "working_price": working,
            "trigger_price": broker_trigger or trigger_intent,
            "broker_status": broker.status if broker else None,
            "app_order_tag": app.tag if app else None,
            "price_source": "broker",
            "display_fill": avg,
            "display_pending": working if working and working > 0 else intent,
        }

    return {
        "intent_price": intent,
        "broker_avg_price": avg if avg and avg > 0 else None,
        "working_price": working,
        "trigger_price": broker_trigger or trigger_intent,
        "broker_status": broker.status if broker else None,
        "app_order_tag": app.tag if app else None,
        "price_source": "intent" if intent is not None else "none",
        "display_fill": avg if avg and avg > 0 else None,
        "display_pending": (
            working
            if working and working > 0
            else (trigger_intent if trigger_intent else intent)
        ),
    }


async def sync_execution_meta_from_broker(
    session: AsyncSession,
    execution,
    *,
    leg: str = "buy",
) -> dict[str, Any] | None:
    """Copy broker fill into execution.metadata_ so legacy paths stay consistent."""
    meta = dict(execution.metadata_ or {})
    exit_role = meta.get("exit_role") if leg == "sell" else None
    app, broker = await get_broker_for_execution_leg(
        session, execution.id, leg=leg, exit_role=exit_role
    )
    if not broker:
        return None

    prices = display_prices_from_bridge(app, broker)
    if leg == "buy" and prices.get("broker_avg_price"):
        meta["entry_avg_price"] = prices["broker_avg_price"]
        meta["broker_status"] = prices.get("broker_status") or meta.get("broker_status")
        if app:
            meta["app_order_tag"] = app.tag
            meta["entry_price"] = (
                float(app.intent_price)
                if app.intent_price is not None
                else meta.get("entry_price")
            )
        execution.price = float(prices["broker_avg_price"])
        execution.metadata_ = meta
    elif leg == "sell" and prices.get("broker_avg_price"):
        meta["target_avg_price"] = prices["broker_avg_price"]
        meta["broker_status"] = prices.get("broker_status") or meta.get("broker_status")
        if app:
            meta["app_order_tag"] = app.tag
        execution.price = float(prices["broker_avg_price"])
        execution.metadata_ = meta
    return prices
