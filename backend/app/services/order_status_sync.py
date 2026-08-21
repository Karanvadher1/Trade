"""Sync trade execution status from Upstox limit / order APIs."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import ExecutionListItem
from app.container import create_services
from app.core.domain.enums import OrderStatus
from app.infrastructure.database.models import TradeExecutionModel, TradeSignalModel
from app.infrastructure.upstox.market_data import (
    MarketQuote,
    normalize_instrument_key,
    resolve_quote,
)
from app.infrastructure.upstox.orders import UpstoxOrderService
from app.services.order_execution import (
    PHASE_AWAITING_SELL,
    PHASE_BUY_PENDING,
    PHASE_COMPLETE,
    PHASE_SELL_PENDING,
    PHASE_SUBMITTING,
)

logger = logging.getLogger(__name__)

TERMINAL_STATUSES = frozenset(
    {
        OrderStatus.FILLED.value,
        OrderStatus.CANCELLED.value,
        OrderStatus.REJECTED.value,
        "completed",
        "complete",
    }
)

RULE_DONE = frozenset({"COMPLETE", "COMPLETED", "TRIGGERED"})
RULE_FAILED = frozenset({"CANCELLED", "FAILED", "EXPIRED", "INACTIVE"})
RULE_WAITING = frozenset({"SCHEDULED", "PENDING", "OPEN"})

BROKER_DETAIL_KEYS = (
    "status",
    "order_id",
    "average_price",
    "price",
    "quantity",
    "filled_quantity",
    "pending_quantity",
    "order_timestamp",
    "exchange_order_id",
    "order_type",
    "transaction_type",
    "trading_symbol",
    "instrument_token",
)

BROKER_PENDING_STATUSES = frozenset({"open", "pending", "trigger pending", "active"})
BROKER_TERMINAL_STATUSES = frozenset(
    {"complete", "completed", "filled", "cancelled", "canceled", "rejected"}
)


def _rule_for_strategy(rules: list[dict], strategy: str) -> dict | None:
    for rule in rules:
        if rule.get("strategy") == strategy:
            return rule
    return None


def _normalize_rule_status(rule: dict | None) -> str:
    if not rule:
        return "UNKNOWN"
    gtt_status = str(rule.get("status") or "UNKNOWN").upper()
    child = rule.get("child_order") or {}
    child_status = str(child.get("status") or "").lower()
    if child_status in ("complete", "completed", "filled"):
        return "COMPLETED"
    if child_status in ("cancelled", "canceled", "rejected"):
        return "CANCELLED"
    if child_status in ("open", "trigger pending"):
        return "OPEN"
    return gtt_status


def _child_avg_price(rule: dict | None) -> float | None:
    if not rule:
        return None
    child = rule.get("child_order") or {}
    avg = child.get("average_price")
    if avg is not None and float(avg) > 0:
        return float(avg)
    price = child.get("price")
    return float(price) if price is not None else None


def _order_is_filled(order: dict) -> bool:
    """Detect a fully filled order from status and quantity fields."""
    broker_status = str(order.get("status") or "").lower()
    if broker_status in ("complete", "completed", "filled", "traded", "executed"):
        return True
    qty = int(order.get("quantity") or 0)
    filled = int(order.get("filled_quantity") or 0)
    pending = int(order.get("pending_quantity") or 0)
    return qty > 0 and filled >= qty and pending == 0


def _filled_buy_quantity(meta: dict, execution: TradeExecutionModel) -> int:
    broker = meta.get("broker_order") or {}
    filled = int(broker.get("filled_quantity") or 0)
    if filled > 0:
        return filled
    if _order_is_filled(broker):
        return int(broker.get("quantity") or execution.quantity or 0)
    if meta.get("phase") == PHASE_AWAITING_SELL and meta.get("sandbox"):
        return int(execution.quantity or 0)
    return 0


def _buy_fill_confirmed(meta: dict, execution: TradeExecutionModel) -> bool:
    if meta.get("phase") != PHASE_AWAITING_SELL:
        return False
    if str(meta.get("entry_status") or "").upper() in ("COMPLETED", "COMPLETE", "FILLED", "TRADED"):
        return True
    if meta.get("broker_source") in ("sandbox", "position_reconcile", "limit_buy"):
        return True
    broker = meta.get("broker_order") or {}
    if _order_is_filled(broker):
        return True
    status = str(meta.get("broker_status") or broker.get("status") or "").lower()
    if status in ("complete", "completed", "filled"):
        return True
    if meta.get("sandbox"):
        return True
    filled = int(broker.get("filled_quantity") or 0)
    qty = int(broker.get("quantity") or execution.quantity or 0)
    return qty > 0 and filled >= qty


def _remaining_sellable_quantity(meta: dict, execution: TradeExecutionModel) -> int:
    if not _buy_fill_confirmed(meta, execution):
        return 0
    sold = int(meta.get("sold_quantity") or 0)
    filled = _filled_buy_quantity(meta, execution)
    base = filled if filled > 0 else int(execution.quantity or 0)
    return max(0, base - sold)


def derive_limit_order_status(order: dict, *, leg: str) -> dict[str, Any]:
    """Map a regular Upstox limit order snapshot to execution phase/status."""
    broker_status = str(order.get("status") or "").lower()
    mapped = _map_broker_order_status(broker_status)
    if mapped != OrderStatus.FILLED.value and _order_is_filled(order):
        mapped = OrderStatus.FILLED.value
    avg = order.get("average_price")
    limit_price = order.get("price")
    price_f = float(limit_price) if limit_price is not None else None
    avg_f = float(avg) if avg is not None and float(avg) > 0 else None

    if leg == "sell":
        if mapped == OrderStatus.FILLED.value:
            return {
                "status": OrderStatus.FILLED.value,
                "phase": PHASE_COMPLETE,
                "target_status": "COMPLETED",
                "target_avg_price": avg_f or price_f,
                "status_detail": "Sell limit filled — trade complete",
                "broker_source": "limit_sell",
                "last_synced_at": datetime.utcnow().isoformat(),
            }
        if mapped in (OrderStatus.CANCELLED.value, OrderStatus.REJECTED.value):
            return {
                "status": mapped,
                "phase": "failed" if mapped == OrderStatus.REJECTED.value else PHASE_SELL_PENDING,
                "target_status": broker_status.upper(),
                "status_detail": f"Sell order {mapped}",
                "broker_source": "limit_sell",
                "last_synced_at": datetime.utcnow().isoformat(),
            }
        detail = (
            f"Sell limit pending at ₹{price_f:.2f}"
            if price_f is not None
            else "Sell limit pending"
        )
        # Do not write target_price/trigger_price here — broker snapshots can lag
        # behind a successful modify and would revert the UI until hard refresh.
        return {
            "status": "active" if mapped == "active" else OrderStatus.PENDING.value,
            "phase": PHASE_SELL_PENDING,
            "target_status": "OPEN",
            "status_detail": detail,
            "broker_source": "limit_sell",
            "last_synced_at": datetime.utcnow().isoformat(),
        }

    if mapped == OrderStatus.FILLED.value:
        return {
            "status": "active",
            "phase": PHASE_AWAITING_SELL,
            "entry_status": "COMPLETED",
            "entry_avg_price": avg_f or price_f,
            "status_detail": "Buy filled — auto exit pending",
            "broker_source": "limit_buy",
            "last_synced_at": datetime.utcnow().isoformat(),
        }
    if mapped in (OrderStatus.CANCELLED.value, OrderStatus.REJECTED.value):
        phase_key = "failed" if mapped == OrderStatus.REJECTED.value else PHASE_BUY_PENDING
        return {
            "status": mapped,
            "phase": phase_key,
            "entry_status": broker_status.upper(),
            "status_detail": f"Buy order {mapped}",
            "broker_source": "limit_buy",
            "last_synced_at": datetime.utcnow().isoformat(),
        }
    detail = (
        f"Buy limit open @ ₹{price_f:.2f} — waiting for fill"
        if price_f is not None
        else "Buy limit open — waiting for fill"
    )
    # Do not write entry_price here — same lag/revert risk as sell target_price.
    return {
        "status": OrderStatus.PENDING.value,
        "phase": PHASE_BUY_PENDING,
        "entry_status": "OPEN",
        "status_detail": detail,
        "broker_source": "limit_buy",
        "last_synced_at": datetime.utcnow().isoformat(),
    }


def _is_limit_execution(execution: TradeExecutionModel, meta: dict) -> bool:
    order_type = (execution.order_type or "").upper()
    if order_type.startswith("LIMIT"):
        return True
    if meta.get("buy_order_id") and not meta.get("buy_gtt_order_id"):
        return True
    return False


def derive_buy_only_gtt_status(gtt_order: dict) -> dict[str, Any]:
    """Single-leg buy GTT — no sell until user places target."""
    rules = gtt_order.get("rules") or []
    entry = _rule_for_strategy(rules, "ENTRY")
    entry_status = _normalize_rule_status(entry)
    entry_msg = (entry or {}).get("message")
    entry_avg = _child_avg_price(entry)

    if entry_status in RULE_FAILED:
        aggregate = OrderStatus.CANCELLED.value
        phase = PHASE_BUY_PENDING
        detail = entry_msg or f"Buy {entry_status.lower()}"
    elif entry_status in RULE_DONE:
        aggregate = "active"
        phase = PHASE_AWAITING_SELL
        detail = "Buy filled — enter target and place sell"
    elif entry_status in RULE_WAITING or entry_status in {"OPEN"}:
        aggregate = OrderStatus.PENDING.value
        phase = PHASE_BUY_PENDING
        detail = "Buy order pending"
    else:
        aggregate = "active"
        phase = PHASE_BUY_PENDING
        detail = f"Buy: {entry_status}"

    return {
        "status": aggregate,
        "phase": phase,
        "entry_status": entry_status,
        "target_status": None,
        "status_detail": detail,
        "entry_order_id": (entry or {}).get("order_id"),
        "entry_avg_price": entry_avg,
        "broker_source": "gtt_buy",
        "last_synced_at": datetime.utcnow().isoformat(),
    }


def derive_sell_only_gtt_status(gtt_order: dict) -> dict[str, Any]:
    """Single-leg sell GTT at user target."""
    rules = gtt_order.get("rules") or []
    sell_rule = _rule_for_strategy(rules, "ENTRY")
    sell_status = _normalize_rule_status(sell_rule)
    sell_msg = (sell_rule or {}).get("message")
    sell_avg = _child_avg_price(sell_rule)

    if sell_status in RULE_DONE:
        aggregate = OrderStatus.FILLED.value
        phase = PHASE_COMPLETE
        detail = sell_msg or "Sell target hit — trade complete"
    elif sell_status in RULE_FAILED:
        aggregate = OrderStatus.CANCELLED.value
        phase = PHASE_SELL_PENDING
        detail = sell_msg or f"Sell {sell_status.lower()}"
    elif sell_status in RULE_WAITING or sell_status in {"OPEN"}:
        aggregate = "active"
        phase = PHASE_SELL_PENDING
        detail = "Sell order pending at target"
    else:
        aggregate = "active"
        phase = PHASE_SELL_PENDING
        detail = f"Sell: {sell_status}"

    return {
        "status": aggregate,
        "phase": phase,
        "target_status": sell_status,
        "status_detail": detail,
        "target_order_id": (sell_rule or {}).get("order_id"),
        "target_avg_price": sell_avg,
        "broker_source": "gtt_sell",
        "last_synced_at": datetime.utcnow().isoformat(),
    }


def derive_gtt_status(gtt_order: dict) -> dict[str, Any]:
    rules = gtt_order.get("rules") or []
    entry = _rule_for_strategy(rules, "ENTRY")
    target = _rule_for_strategy(rules, "TARGET")
    entry_status = _normalize_rule_status(entry)
    target_status = _normalize_rule_status(target)

    entry_msg = (entry or {}).get("message")
    target_msg = (target or {}).get("message")

    if target_status in RULE_DONE:
        aggregate = OrderStatus.FILLED.value
        status_detail = target_msg or "Target leg completed"
    elif entry_status in RULE_FAILED:
        aggregate = OrderStatus.CANCELLED.value
        status_detail = entry_msg or f"Entry {entry_status.lower()}"
    elif target_status in RULE_FAILED:
        aggregate = OrderStatus.CANCELLED.value
        status_detail = target_msg or f"Target {target_status.lower()}"
    elif entry_status in RULE_DONE and target_status in RULE_WAITING:
        aggregate = "active"
        status_detail = "In position — target pending"
    elif entry_status in RULE_WAITING:
        aggregate = OrderStatus.PENDING.value
        status_detail = "Waiting for entry"
    elif entry_status in {"OPEN"} or target_status in {"OPEN"}:
        aggregate = "active"
        status_detail = "Order open at broker"
    else:
        aggregate = "active"
        status_detail = f"Entry: {entry_status}, Target: {target_status}"

    entry_avg = _child_avg_price(entry)
    target_avg = _child_avg_price(target)

    return {
        "status": aggregate,
        "entry_status": entry_status,
        "target_status": target_status,
        "status_detail": status_detail,
        "entry_order_id": (entry or {}).get("order_id"),
        "target_order_id": (target or {}).get("order_id"),
        "entry_avg_price": entry_avg,
        "target_avg_price": target_avg,
        "trading_symbol": gtt_order.get("trading_symbol"),
        "gtt_type": gtt_order.get("type"),
        "broker_source": "gtt",
        "last_synced_at": datetime.utcnow().isoformat(),
    }


def derive_child_orders_status(child_orders: dict[str, dict], meta: dict) -> dict[str, Any]:
    """Infer status when GTT is no longer listed (completed/expired GTT)."""
    entry_id = meta.get("entry_order_id")
    target_id = meta.get("target_order_id")

    entry_snap = child_orders.get(entry_id) if entry_id else None
    target_snap = child_orders.get(target_id) if target_id else None

    if not entry_snap and not target_snap:
        snapshots = list(child_orders.values())
        entry_snap = snapshots[0] if snapshots else None
        target_snap = snapshots[1] if len(snapshots) > 1 else None

    def _status(snap: dict | None) -> str:
        return str((snap or {}).get("status") or "").lower()

    entry_broker = _status(entry_snap)
    target_broker = _status(target_snap)

    if target_broker in ("complete", "completed", "filled"):
        aggregate = OrderStatus.FILLED.value
        phase = PHASE_COMPLETE
        detail = (target_snap or {}).get("status_message") or "Target order filled"
    elif entry_broker in ("cancelled", "canceled", "rejected"):
        aggregate = OrderStatus.CANCELLED.value
        phase = PHASE_BUY_PENDING
        detail = (entry_snap or {}).get("status_message") or f"Entry {entry_broker}"
    elif entry_broker in ("complete", "completed", "filled"):
        aggregate = "active"
        phase = PHASE_AWAITING_SELL
        detail = "Entry filled — awaiting target"
    elif entry_broker in ("open", "trigger pending"):
        aggregate = "active"
        phase = PHASE_BUY_PENDING
        detail = "Entry order open"
    else:
        aggregate = _map_broker_order_status(entry_broker or target_broker)
        phase = meta.get("phase", PHASE_BUY_PENDING)
        detail = (entry_snap or target_snap or {}).get("status_message") or "Order update from broker"

    return {
        "status": aggregate,
        "phase": phase,
        "entry_status": (entry_snap or {}).get("status") or meta.get("entry_status"),
        "target_status": (target_snap or {}).get("status") or meta.get("target_status"),
        "status_detail": detail,
        "entry_order_id": (entry_snap or {}).get("order_id") or entry_id,
        "target_order_id": (target_snap or {}).get("order_id") or target_id,
        "entry_avg_price": float(entry_snap["average_price"])
        if entry_snap and entry_snap.get("average_price")
        else meta.get("entry_avg_price"),
        "target_avg_price": float(target_snap["average_price"])
        if target_snap and target_snap.get("average_price")
        else meta.get("target_avg_price"),
        "broker_source": "child_orders",
        "last_synced_at": datetime.utcnow().isoformat(),
    }


async def fetch_option_ltp(
    instrument_key: str,
    market_data,
    *,
    direction: str | None = None,
) -> float | None:
    if not instrument_key:
        return None

    from app.infrastructure.upstox.rate_limit import is_rate_limited

    if not is_rate_limited():
        try:
            quotes = await market_data.get_quote([instrument_key])
            quote = resolve_quote(quotes, instrument_key)
            if quote and quote.ltp:
                return float(quote.ltp)
        except Exception as e:
            logger.debug("LTP fetch failed for %s: %s", instrument_key, e)

        try:
            from app.config import get_settings

            settings = get_settings()
            services = create_services()
            nifty_quotes = await market_data.get_quote([settings.nifty_instrument_key])
            nifty_quote = resolve_quote(nifty_quotes, settings.nifty_instrument_key)
            if nifty_quote:
                ce, pe = await services["option_resolver"].resolve_itm_options(nifty_quote.ltp)
                for opt in (ce, pe):
                    if normalize_instrument_key(opt.instrument_key) == normalize_instrument_key(
                        instrument_key
                    ):
                        return float(opt.premium)
                if direction == "CE":
                    return float(ce.premium)
                if direction == "PE":
                    return float(pe.premium)
        except Exception as e:
            logger.debug("ITM LTP fallback failed for %s: %s", instrument_key, e)

    try:
        from app.app_state import get_app_state

        state = get_app_state()
        monitor = state.market_monitor if state else None
        if monitor:
            # Prefer live tick cache for this exact instrument (open orders / prior ITM).
            live = monitor._resolve_live_ltp(instrument_key)
            if live is not None and float(live) > 0:
                return float(live)
            norm_key = normalize_instrument_key(instrument_key)
            for opt in (
                monitor.strategy_engine._current_ce,
                monitor.strategy_engine._current_pe,
            ):
                if opt and normalize_instrument_key(opt.instrument_key) == norm_key:
                    if opt.premium and float(opt.premium) > 0:
                        return float(opt.premium)
    except Exception as e:
        logger.debug("Monitor LTP fallback failed for %s: %s", instrument_key, e)
    return None


async def attach_ltps_to_items(
    items: list[ExecutionListItem],
    market_data,
) -> list[ExecutionListItem]:
    """Batch-fetch option LTP for order list display."""
    if not items:
        return items

    from app.infrastructure.upstox.rate_limit import is_rate_limited

    if is_rate_limited():
        return items

    keys = list({item.instrument_key for item in items if item.instrument_key})
    if not keys:
        return items

    quotes: dict = {}
    try:
        quotes = await market_data.get_quote(keys)
    except Exception as e:
        logger.warning("Batch LTP fetch failed: %s", e)

    direction_ltp: dict[str, float] = {}
    try:
        from app.config import get_settings

        settings = get_settings()
        nifty_quotes = await market_data.get_quote([settings.nifty_instrument_key])
        nifty_quote = resolve_quote(nifty_quotes, settings.nifty_instrument_key)
        if nifty_quote:
            services = create_services()
            ce, pe = await services["option_resolver"].resolve_itm_options(nifty_quote.ltp)
            direction_ltp["CE"] = float(ce.premium)
            direction_ltp["PE"] = float(pe.premium)
            for opt in (ce, pe):
                quotes.setdefault(
                    opt.instrument_key,
                    MarketQuote(
                        instrument_key=opt.instrument_key,
                        ltp=opt.premium,
                        open=opt.premium,
                        high=opt.premium,
                        low=opt.premium,
                        close=opt.premium,
                        volume=0,
                        timestamp=nifty_quote.timestamp,
                    ),
                )
    except Exception as e:
        logger.debug("ITM fallback LTP unavailable: %s", e)

    enriched: list[ExecutionListItem] = []
    for item in items:
        quote = resolve_quote(quotes, item.instrument_key)
        ltp: float | None = None
        if quote and quote.ltp:
            ltp = float(quote.ltp)
        elif item.direction and item.direction in direction_ltp:
            ltp = direction_ltp[item.direction]
        else:
            ltp = item.current_ltp
        enriched.append(item.model_copy(update={"current_ltp": ltp}))
    return enriched


def _is_sandbox_order(order_id: str | None, meta: dict) -> bool:
    if meta.get("sandbox") or meta.get("paper_trading"):
        return True
    if not order_id:
        return False
    oid = str(order_id).upper()
    # Paper mocks: MOCK-*, LIMIT-MOCK-*, SL-MOCK-*, GTT-*-MOCK-*, etc.
    return "MOCK" in oid


def _is_sl_exit(execution: TradeExecutionModel, meta: dict) -> bool:
    if meta.get("exit_role") == "sl":
        return True
    if str(meta.get("price_type") or "").lower() == "sl":
        return True
    raw = (execution.order_type or meta.get("order_type") or meta.get("sell_order_type") or "").upper()
    return "SL" in raw and "SELL" in raw


def _broker_snapshot_fields(details: dict) -> dict:
    return {
        key: details.get(key)
        for key in BROKER_DETAIL_KEYS
        if details.get(key) is not None
    }


def apply_broker_order_details(
    execution: TradeExecutionModel,
    details: dict,
    *,
    leg: str = "buy",
) -> dict:
    """Apply a broker order snapshot to execution row (phase, prices, metadata)."""
    meta = dict(execution.metadata_ or {})
    broker_fields = _broker_snapshot_fields(details)
    broker_status = str(details.get("status") or "").lower()

    if leg == "sell":
        meta["sell_broker_order"] = broker_fields
    else:
        meta["broker_order"] = broker_fields
    meta["broker_status"] = broker_status

    derived = derive_limit_order_status(details, leg=leg)
    for key, value in derived.items():
        if value is not None:
            meta[key] = value
    if derived.get("status"):
        execution.status = derived["status"]

    avg_px = details.get("average_price")
    if leg == "buy":
        if avg_px is not None and float(avg_px) > 0:
            execution.price = float(avg_px)
            meta["entry_avg_price"] = float(avg_px)
        # Do not overwrite working limit from a stale snapshot while still open.
    elif avg_px is not None and float(avg_px) > 0:
        meta["target_avg_price"] = float(avg_px)
        execution.price = float(avg_px)

    meta["status_detail"] = _broker_status_detail(details, leg=leg)
    execution.metadata_ = meta
    return broker_fields


def _broker_sync_update(details: dict, *, leg: str) -> dict[str, Any]:
    """Build sync patch from broker order snapshot (no execution mutation)."""
    derived = derive_limit_order_status(details, leg=leg)
    fields = _broker_snapshot_fields(details)
    if leg == "sell":
        derived["sell_broker_order"] = fields
    else:
        derived["broker_order"] = fields
    derived["broker_status"] = str(details.get("status") or "").lower()
    derived["status_detail"] = _broker_status_detail(details, leg=leg)
    # Only persist fill averages — never overwrite working limit/SL prices from a
    # possibly stale order-book snapshot (that caused modify UI to stick until refresh).
    if details.get("average_price") is not None and float(details["average_price"]) > 0:
        avg = float(details["average_price"])
        if leg == "buy":
            derived["entry_avg_price"] = avg
        else:
            derived["target_avg_price"] = avg
    return derived


def _broker_status_detail(details: dict, *, leg: str) -> str:
    status = str(details.get("status") or "unknown")
    price = details.get("price")
    avg_price = details.get("average_price")
    filled = details.get("filled_quantity")
    qty = details.get("quantity")
    order_id = details.get("order_id") or "—"
    side = "Buy" if leg == "buy" else "Sell"
    if avg_price is not None and float(avg_price) > 0:
        price_bit = f" @ ₹{float(avg_price):.2f}"
    elif price is not None:
        price_bit = f" @ ₹{float(price):.2f}"
    else:
        price_bit = ""
    fill_bit = ""
    if filled is not None and qty is not None:
        fill_bit = f" ({filled}/{qty} filled)"
    return f"{side} {status}{price_bit}{fill_bit} · id {order_id}"


async def fetch_order_details_after_place(
    execution: TradeExecutionModel,
    order_id: str,
    *,
    order_service: UpstoxOrderService,
    leg: str = "buy",
    attempts: int = 8,
    delay_sec: float = 0.35,
) -> dict | None:
    """
    Place-order flow step 2: fetch broker order details by ID and apply to execution.
    Polls briefly because Upstox may not return the order instantly.
    """
    import asyncio

    meta = execution.metadata_ or {}
    if _is_sandbox_order(order_id, meta):
        return None

    last_details: dict | None = None
    for attempt in range(attempts):
        details = await order_service.latest_order_snapshot(order_id)
        if details:
            apply_broker_order_details(execution, details, leg=leg)
            last_details = details
            broker_status = str(details.get("status") or "").lower()
            if broker_status and broker_status not in ("", "unknown"):
                break
        if attempt < attempts - 1:
            await asyncio.sleep(delay_sec)
    return last_details


def derive_order_state(
    execution: TradeExecutionModel,
    meta: dict,
    phase: str,
) -> str:
    """
    Plain fill progress for the user.
    waiting — buy limit not filled at broker yet
    buy_done — buy filled, user should place sell
    sell_waiting — sell limit placed, not filled
    done — full round-trip complete
    cancelled — order cancelled/rejected
    unknown — broker status not fetched yet
    """
    broker_status = (
        meta.get("broker_status")
        or (meta.get("broker_order") or {}).get("status")
        or (meta.get("sell_broker_order") or {}).get("status")
        or ""
    ).lower()

    if phase == PHASE_COMPLETE:
        return "done"
    if (execution.status or "").lower() in (
        OrderStatus.CANCELLED.value,
        OrderStatus.REJECTED.value,
    ):
        return "cancelled"
    if broker_status in ("cancelled", "canceled", "rejected"):
        return "cancelled"
    if phase == PHASE_AWAITING_SELL:
        return "buy_done"
    if phase == PHASE_SELL_PENDING:
        return "sell_waiting"

    if execution.order_id and phase == PHASE_BUY_PENDING:
        return "buy_done"

    broker_order = meta.get("broker_order") or {}
    filled = int(broker_order.get("filled_quantity") or 0)
    qty = int(broker_order.get("quantity") or execution.quantity or 0)
    if broker_status in ("complete", "completed", "filled"):
        return "buy_done"
    if qty > 0 and filled >= qty:
        return "buy_done"
    if broker_status in ("open", "pending", "trigger pending", "active"):
        return "waiting"
    if execution.order_id:
        return "buy_done"
    if phase == PHASE_BUY_PENDING and not broker_status:
        return "unknown"
    if phase == PHASE_BUY_PENDING:
        return "waiting"
    return "unknown"


def derive_list_tab(
    execution: TradeExecutionModel,
    meta: dict,
    phase: str,
    trade_status: str,
) -> str:
    """
    Which UI list should show this row.
    pending — open at broker or trade still needs sell
    orders — closed trade or cancelled/rejected leg
    """
    if trade_status in ("completed", "cancelled", "cancel"):
        return "orders"
    if execution.order_id:
        return "orders"
    if phase in (PHASE_AWAITING_SELL, PHASE_SELL_PENDING):
        return "orders"

    broker_status = (
        meta.get("broker_status")
        or (meta.get("broker_order") or {}).get("status")
        or ""
    ).lower()
    if broker_status in ("cancelled", "canceled", "rejected", "failed"):
        return "orders"
    if (execution.status or "").lower() == OrderStatus.FAILED.value:
        return "orders"
    if phase == PHASE_SUBMITTING:
        return "pending"
    return "pending"


def derive_price_type(execution: TradeExecutionModel, meta: dict) -> str:
    raw = (execution.order_type or meta.get("order_type") or "").upper()
    if "MARKET" in raw:
        return "market"
    if "SL" in raw or meta.get("exit_role") == "sl" or str(meta.get("price_type") or "").lower() == "sl":
        return "sl"
    if str(meta.get("price_type") or "").lower() == "market":
        return "market"
    return "limit"


def derive_order_view(
    execution: TradeExecutionModel,
    meta: dict,
    phase: str,
) -> tuple[str, str, str]:
    """
    Project-facing order fields only (Upstox details stay in metadata).
    status: open | completed | cancelled
    order_type: buy | sell
    price_type: limit | market
    """
    raw = (execution.status or "").lower()
    price_type = derive_price_type(execution, meta)

    if meta.get("leg") == "sell":
        if phase == PHASE_COMPLETE or raw == OrderStatus.FILLED.value:
            return "completed", "sell", price_type
        if raw in (OrderStatus.CANCELLED.value, OrderStatus.REJECTED.value):
            return "cancelled", "sell", price_type
        if raw == OrderStatus.FAILED.value or meta.get("phase") == "failed":
            return "failed", "sell", price_type
        if phase == PHASE_SELL_PENDING:
            return "open", "sell", price_type
        return "open", "sell", price_type

    if meta.get("sell_execution_id"):
        return "completed", "buy", price_type

    if phase == PHASE_COMPLETE or raw == OrderStatus.FILLED.value:
        if meta.get("leg") == "sell":
            return "completed", "sell", price_type
        return "completed", "buy", price_type

    if raw == OrderStatus.FAILED.value or meta.get("phase") == "failed":
        leg = "sell" if meta.get("leg") == "sell" else "buy"
        return "failed", leg, price_type

    broker_status = str(meta.get("broker_status") or "").lower()
    if raw == OrderStatus.REJECTED.value or broker_status == "rejected":
        leg = "sell" if meta.get("sell_order_id") and phase == PHASE_SELL_PENDING else "buy"
        return "failed", leg, price_type

    if raw == OrderStatus.CANCELLED.value:
        leg = "sell" if meta.get("sell_order_id") and phase == PHASE_SELL_PENDING else "buy"
        return "cancelled", leg, price_type

    if phase == PHASE_SUBMITTING or raw == OrderStatus.SUBMITTING.value:
        leg = "sell" if meta.get("leg") == "sell" else "buy"
        return "open", leg, price_type

    if phase == PHASE_AWAITING_SELL and _buy_fill_confirmed(meta, execution):
        return "completed", "buy", price_type

    if phase == PHASE_SELL_PENDING:
        return "open", "sell", price_type

    if phase == PHASE_BUY_PENDING:
        return "open", "buy", price_type

    if raw == "awaiting_sell" and phase == PHASE_AWAITING_SELL:
        if _buy_fill_confirmed(meta, execution):
            return "completed", "buy", price_type
        return "open", "buy", price_type
    if raw == "sell_pending":
        return "open", "sell", price_type

    return "completed", "sell", price_type


def derive_trade_view(
    execution: TradeExecutionModel,
    meta: dict,
    phase: str,
) -> tuple[str, str]:
    """Backward-compatible wrapper."""
    status, order_type, _ = derive_order_view(execution, meta, phase)
    return status, order_type


def execution_to_list_item(execution: TradeExecutionModel, signal: TradeSignalModel) -> ExecutionListItem:
    meta = execution.metadata_ or {}
    leg = meta.get("leg", "buy")
    entry_price = float(signal.entry_price)
    if meta.get("entry_avg_price"):
        entry_price = float(meta["entry_avg_price"])
    elif meta.get("entry_price"):
        entry_price = float(meta["entry_price"])
    elif execution.price and leg != "sell":
        entry_price = float(execution.price)
    phase = meta.get("phase", PHASE_BUY_PENDING)
    status, order_type, price_type = derive_order_view(execution, meta, phase)

    buy_order_id = meta.get("buy_order_id") or (
        execution.order_id if leg != "sell" else None
    )
    list_order_id = execution.order_id if leg == "sell" else buy_order_id
    # Display price: filled average when available; limit/target only while still open.
    if leg == "sell":
        fill_px = meta.get("target_avg_price") or meta.get("exit_avg_price")
        completed = status in ("completed", "filled", "complete")
        if fill_px is not None and float(fill_px) > 0:
            row_price = float(fill_px)
        elif completed and execution.price:
            # Completed fill — never fall back to intended limit/target.
            row_price = float(execution.price)
        elif not completed and meta.get("exit_role") == "sl" and meta.get("trigger_price") is not None:
            row_price = float(meta["trigger_price"])
        elif not completed and meta.get("target_price") is not None:
            row_price = float(meta["target_price"])
        elif execution.price:
            row_price = float(execution.price)
        else:
            row_price = None
    else:
        if meta.get("entry_avg_price") is not None and float(meta["entry_avg_price"]) > 0:
            row_price = float(meta["entry_avg_price"])
        elif execution.price:
            row_price = float(execution.price)
        elif meta.get("entry_price") is not None:
            row_price = float(meta["entry_price"])
        else:
            row_price = None

    remaining_qty = _remaining_sellable_quantity(meta, execution)
    can_place_sell = (
        leg != "sell"
        and order_type == "buy"
        and status == "completed"
        and phase == PHASE_AWAITING_SELL
        and remaining_qty > 0
        and not meta.get("sell_order_open")
    )

    trade_origin = meta.get("trade_origin")
    if leg != "sell" and not trade_origin and meta.get("auto_exit_placed"):
        trade_origin = "system"
    if leg == "sell" and not trade_origin:
        trade_origin = meta.get("parent_trade_origin")

    return ExecutionListItem(
        id=str(execution.id),
        signal_id=str(execution.signal_id),
        order_id=list_order_id,
        buy_order_id=buy_order_id,
        parent_execution_id=meta.get("parent_execution_id"),
        can_place_sell=can_place_sell,
        instrument_key=execution.instrument_key,
        option_symbol=signal.option_symbol,
        direction=signal.direction,
        quantity=remaining_qty if can_place_sell else execution.quantity,
        remaining_quantity=remaining_qty,
        lots=meta.get("lots"),
        lot_size=meta.get("lot_size"),
        price=row_price,
        entry_price=entry_price,
        target_price=float(meta.get("target_price")) if meta.get("target_price") else None,
        trigger_price=(
            float(meta["trigger_price"])
            if meta.get("trigger_price") is not None
            else (
                float(meta["exit_sl_price"])
                if meta.get("exit_role") == "sl" and meta.get("exit_sl_price") is not None
                else None
            )
        ),
        exit_role=meta.get("exit_role"),
        price_type=price_type,
        order_type=order_type,
        status=status,
        executed_at=execution.executed_at,
        pnl=float(execution.pnl) if execution.pnl else None,
        sandbox=bool(meta.get("sandbox")),
        current_ltp=meta.get("current_ltp"),
        trade_origin=trade_origin,
        status_detail=meta.get("status_detail"),
    )


def execution_to_list_items(
    execution: TradeExecutionModel,
    signal: TradeSignalModel,
) -> list[ExecutionListItem]:
    """One row per leg — legacy trades without a sell child get a virtual sell row."""
    meta = execution.metadata_ or {}
    items = [execution_to_list_item(execution, signal)]
    if (
        meta.get("leg") != "sell"
        and meta.get("sell_order_id")
        and not meta.get("sell_execution_id")
        and meta.get("phase") == PHASE_SELL_PENDING
    ):
        sell_item = execution_to_list_item(execution, signal)
        sell_item = sell_item.model_copy(
            update={
                "id": f"{execution.id}:sell",
                "order_id": meta.get("sell_order_id"),
                "buy_order_id": meta.get("buy_order_id") or execution.order_id,
                "parent_execution_id": str(execution.id),
                "can_place_sell": False,
                "order_type": "sell",
                "status": "open",
                "price": float(meta["target_price"])
                if meta.get("target_price")
                else sell_item.price,
                "target_price": float(meta["target_price"])
                if meta.get("target_price")
                else None,
            }
        )
        items[0] = items[0].model_copy(
            update={
                "order_type": "buy",
                "status": "completed",
                "can_place_sell": False,
                "order_id": meta.get("buy_order_id") or execution.order_id,
            }
        )
        items.append(sell_item)
    return items


def _calc_pnl(
    *,
    status: str,
    entry: float,
    target: float,
    quantity: int,
    exit_price: float | None = None,
) -> float | None:
    if status != OrderStatus.FILLED.value:
        return None
    sell = exit_price if exit_price and exit_price > 0 else target
    return (sell - entry) * quantity


def _positions_index(positions: list[dict]) -> dict[str, dict]:
    indexed: dict[str, dict] = {}
    for row in positions:
        token = row.get("instrument_token") or row.get("instrument_key")
        if token:
            indexed[str(token)] = row
    return indexed


def _order_book_index(orders: list[dict]) -> dict[str, dict]:
    return {str(row["order_id"]): row for row in orders if row.get("order_id")}


def _position_fill_update(
    execution: TradeExecutionModel,
    meta: dict,
    positions_by_instrument: dict[str, dict],
) -> dict[str, Any] | None:
    """If broker shows an open long position, treat buy as filled."""
    phase = meta.get("phase", PHASE_BUY_PENDING)
    if phase not in (PHASE_BUY_PENDING, PHASE_SUBMITTING):
        return None
    if (execution.status or "").lower() in TERMINAL_STATUSES:
        return None

    pos = positions_by_instrument.get(execution.instrument_key)
    if not pos:
        return None

    qty = int(pos.get("quantity") or 0)
    if qty <= 0:
        return None

    avg = float(
        pos.get("average_price")
        or pos.get("buy_price")
        or pos.get("day_buy_price")
        or execution.price
        or meta.get("entry_price")
        or 0
    )
    detail = (
        f"Position open at broker (qty {qty}"
        f"{f' @ ₹{avg:.2f}' if avg > 0 else ''}) — place sell"
    )
    return {
        "status": "active",
        "phase": PHASE_AWAITING_SELL,
        "entry_status": "COMPLETED",
        "entry_avg_price": avg if avg > 0 else None,
        "status_detail": detail,
        "broker_source": "position_reconcile",
        "last_synced_at": datetime.utcnow().isoformat(),
    }


async def _mark_sibling_exit_cancelled(
    session: AsyncSession,
    sibling_execution_id: str | None,
    *,
    filled_role: str,
) -> None:
    """Mark the OCO sibling sell execution as cancelled in our DB."""
    if not sibling_execution_id:
        return
    try:
        sibling = await session.get(TradeExecutionModel, UUID(str(sibling_execution_id)))
    except Exception:
        return
    if not sibling:
        return
    sibling_meta = dict(sibling.metadata_ or {})
    if sibling_meta.get("phase") == PHASE_COMPLETE:
        return
    if (sibling.status or "").lower() in (
        OrderStatus.FILLED.value,
        "filled",
        "complete",
        "completed",
    ):
        return
    sibling_meta["phase"] = PHASE_COMPLETE
    sibling_meta["oco_cancelled"] = True
    sibling_meta["broker_status"] = "cancelled"
    sibling_meta["target_status"] = "CANCELLED"
    sibling_meta["status_detail"] = (
        f"Cancelled (OCO) — {'stop loss' if filled_role == 'target' else 'target'} filled"
    )
    sibling.status = OrderStatus.CANCELLED.value
    sibling.metadata_ = sibling_meta


async def _cancel_oco_sibling_after_fill(
    session: AsyncSession,
    parent: TradeExecutionModel,
    parent_meta: dict,
    *,
    exit_role: str,
    order_service: UpstoxOrderService | None = None,
) -> None:
    """
    When target or SL fills, cancel the other leg at the broker and in our DB.
    """
    from app.services.auto_exit import sibling_exit_execution_id, sibling_exit_order_id

    sibling_order_id = sibling_exit_order_id(parent_meta, exit_role)
    sibling_exec_id = sibling_exit_execution_id(parent_meta, exit_role)

    if sibling_order_id:
        svc = order_service
        if svc is None:
            from app.container import create_services

            svc = create_services()["order_service"]
        try:
            await svc.cancel_order(sibling_order_id)
            logger.info(
                "OCO cancelled sibling order %s after %s fill on parent %s",
                sibling_order_id,
                exit_role,
                parent.id,
            )
        except Exception as exc:
            logger.warning(
                "OCO cancel sibling order %s failed: %s", sibling_order_id, exc
            )

    await _mark_sibling_exit_cancelled(
        session, sibling_exec_id, filled_role=exit_role
    )


async def _update_parent_after_sell_sync(
    session: AsyncSession,
    sell_execution: TradeExecutionModel,
    sell_meta: dict,
    update: dict,
    positions_by_instrument: dict[str, dict] | None,
) -> None:
    parent_id = sell_meta.get("parent_execution_id")
    if not parent_id:
        return

    parent = await session.get(TradeExecutionModel, UUID(str(parent_id)))
    if not parent:
        return

    parent_meta = dict(parent.metadata_ or {})
    sell_status = str(update.get("status") or sell_execution.status or "").lower()
    sell_phase = update.get("phase", sell_meta.get("phase"))

    if sell_phase == PHASE_SELL_PENDING and sell_status not in (
        OrderStatus.FILLED.value,
        "filled",
        "complete",
        "completed",
        OrderStatus.CANCELLED.value,
        "cancelled",
        "canceled",
        OrderStatus.REJECTED.value,
        "rejected",
    ):
        parent_meta["sell_order_open"] = True
        parent.metadata_ = parent_meta
        return

    parent_meta.pop("sell_order_id", None)
    parent_meta.pop("sell_execution_id", None)
    parent_meta.pop("target_price", None)
    parent_meta["sell_order_open"] = False

    if sell_status in (
        OrderStatus.CANCELLED.value,
        OrderStatus.REJECTED.value,
        "cancelled",
        "canceled",
        "rejected",
    ):
        # OCO sibling cancel must not reopen a completed trade.
        if (
            sell_meta.get("oco_cancelled")
            or parent_meta.get("phase") == PHASE_COMPLETE
            or (parent.status or "").lower()
            in (OrderStatus.FILLED.value, "filled", "complete", "completed")
        ):
            parent.metadata_ = parent_meta
            return

        # One exit leg cancelled manually — if the other is still open, keep waiting.
        exit_role = sell_meta.get("exit_role")
        other_still_open = False
        if exit_role == "target":
            other_still_open = bool(parent_meta.get("sl_sell_order_id"))
            parent_meta.pop("target_sell_order_id", None)
            parent_meta.pop("target_sell_execution_id", None)
        elif exit_role == "sl":
            other_still_open = bool(parent_meta.get("target_sell_order_id"))
            parent_meta.pop("sl_sell_order_id", None)
            parent_meta.pop("sl_sell_execution_id", None)

        if other_still_open:
            parent_meta["phase"] = PHASE_AWAITING_SELL
            parent_meta["sell_order_open"] = True
            parent_meta["status_detail"] = (
                "One exit cancelled — other exit still open"
            )
            parent.status = "awaiting_sell"
        else:
            parent_meta["phase"] = PHASE_AWAITING_SELL
            parent_meta["status_detail"] = "Sell cancelled — place a new sell order"
            parent.status = "awaiting_sell"
        parent.metadata_ = parent_meta
        return

    if sell_status in (OrderStatus.FILLED.value, "filled", "complete", "completed") or sell_phase == PHASE_COMPLETE:
        exit_role = sell_meta.get("exit_role")
        from app.services.auto_exit import has_oco_pair

        # Target/SL OCO: any filled exit cancels the other and completes the trade.
        if exit_role in ("target", "sl") and (
            parent_meta.get("auto_exit_placed")
            or has_oco_pair(parent_meta)
            or parent_meta.get("target_sell_order_id")
            or parent_meta.get("sl_sell_order_id")
        ):
            from app.container import create_services

            order_service = create_services()["order_service"]
            await _cancel_oco_sibling_after_fill(
                session,
                parent,
                parent_meta,
                exit_role=exit_role,
                order_service=order_service,
            )

            label = "Target" if exit_role == "target" else "Stop loss"
            exit_fill = float(
                update.get("target_avg_price")
                or sell_meta.get("target_avg_price")
                or sell_execution.price
                or 0
            )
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
                    parent.pnl = (exit_fill - entry_px) * int(parent.quantity or 0)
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
                logger.exception("ml_data exit hook failed for parent %s", parent.id)
            return

        sold_qty = int(parent_meta.get("sold_quantity") or 0) + int(sell_execution.quantity or 0)
        parent_meta["sold_quantity"] = sold_qty
        remaining = max(0, int(parent.quantity) - sold_qty)
        if positions_by_instrument:
            pos = positions_by_instrument.get(parent.instrument_key)
            if pos:
                broker_qty = int(pos.get("quantity") or 0)
                if broker_qty > 0:
                    remaining = broker_qty

        exit_fill = float(
            update.get("target_avg_price")
            or sell_meta.get("target_avg_price")
            or sell_execution.price
            or 0
        )
        if remaining > 0:
            parent_meta["phase"] = PHASE_AWAITING_SELL
            parent_meta["status_detail"] = f"Partial sell filled — {remaining} units remaining"
            parent.status = "awaiting_sell"
        else:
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
                if exit_fill > 0
                else "Sell filled — trade complete"
            )
            parent.status = OrderStatus.FILLED.value
        parent.metadata_ = parent_meta
        if parent_meta.get("phase") == PHASE_COMPLETE:
            try:
                from app.ml_data.hooks import hook_trade_complete

                hook_trade_complete(
                    parent,
                    parent_meta,
                    exit_role=sell_meta.get("exit_role"),
                )
            except Exception:
                logger.exception("ml_data exit hook failed for parent %s", parent.id)


async def sync_execution_status(
    execution: TradeExecutionModel,
    *,
    session: AsyncSession | None = None,
    order_service: UpstoxOrderService,
    market_data,
    positions_by_instrument: dict[str, dict] | None = None,
    order_book_by_id: dict[str, dict] | None = None,
    direction: str | None = None,
) -> bool:
    """Refresh one execution from broker. Returns True if row changed."""
    from app.infrastructure.upstox.rate_limit import is_rate_limited

    # Pick up concurrent commits (e.g. modify SL/target) before applying broker patch.
    if session is not None:
        try:
            await session.refresh(execution)
        except Exception:
            pass

    meta = dict(execution.metadata_ or {})
    meta_before = dict(meta)
    order_id = (
        execution.order_id
        or meta.get("buy_order_id")
        or (meta.get("sell_order_id") if meta.get("leg") == "sell" else None)
    )
    update: dict[str, Any] = {}
    pnl: float | None = None

    if execution.status not in TERMINAL_STATUSES and order_id:
        if _is_sandbox_order(order_id, meta):
            update = await _sync_sandbox(
                execution,
                meta,
                market_data,
                direction=direction,
                order_service=order_service,
            )
        else:
            update = await _sync_live(
                execution,
                order_id,
                order_service,
                meta,
                order_book_by_id=order_book_by_id,
            )

        merged_meta = {**meta, **update}
        if (
            positions_by_instrument
            and merged_meta.get("phase", PHASE_BUY_PENDING)
            in (PHASE_BUY_PENDING, PHASE_SUBMITTING)
        ):
            pos_update = _position_fill_update(
                execution, merged_meta, positions_by_instrument
            )
            if pos_update:
                update = {**update, **pos_update}

        if update.get("status") == OrderStatus.FILLED.value:
            entry = float(
                update.get("entry_avg_price")
                or execution.price
                or meta.get("entry_price")
                or 0
            )
            target = float(meta.get("target_price") or entry)
            exit_px = (
                update.get("target_avg_price")
                or meta.get("target_avg_price")
                or meta.get("exit_avg_price")
            )
            pnl = _calc_pnl(
                status=update["status"],
                entry=entry,
                target=target,
                quantity=execution.quantity,
                exit_price=float(exit_px) if exit_px else None,
            )
            if update.get("entry_avg_price") and not execution.price:
                execution.price = float(update["entry_avg_price"])

    ltp = await fetch_option_ltp(execution.instrument_key, market_data, direction=direction)
    if ltp is not None:
        update["current_ltp"] = ltp
        if execution.status not in TERMINAL_STATUSES and update.get("status_detail"):
            if "LTP" not in str(update.get("status_detail", "")):
                update["status_detail"] = f"{update['status_detail']} — LTP ₹{ltp:.2f}"

    if not update:
        return False

    changed = (
        execution.status != update.get("status", execution.status)
        or meta.get("phase") != update.get("phase")
        or meta.get("entry_status") != update.get("entry_status")
        or meta.get("target_status") != update.get("target_status")
        or meta.get("current_ltp") != update.get("current_ltp")
        or meta.get("status_detail") != update.get("status_detail")
        or meta.get("broker_status") != update.get("broker_status")
    )

    if update.get("status"):
        execution.status = update["status"]
    meta.update(update)
    execution.metadata_ = meta
    if meta.get("leg") == "sell":
        sell_fill = update.get("target_avg_price")
        if sell_fill is not None and float(sell_fill) > 0:
            execution.price = float(sell_fill)
    elif update.get("entry_avg_price") is not None:
        execution.price = float(update["entry_avg_price"])
    elif update.get("entry_price") is not None:
        execution.price = float(update["entry_price"])
    if pnl is not None:
        execution.pnl = pnl

    if session and meta.get("leg") == "sell":
        await _update_parent_after_sell_sync(
            session,
            execution,
            meta,
            update,
            positions_by_instrument,
        )

    if session and meta.get("leg") != "sell":
        from app.services.auto_exit import should_place_auto_exit

        try:
            from app.ml_data.hooks import hook_buy_filled, is_buy_fill_ready

            if is_buy_fill_ready(meta, execution) and not meta.get("ml_buy_logged"):
                from app.infrastructure.database.models import TradeSignalModel

                signal_row = await session.get(TradeSignalModel, execution.signal_id)
                hook_buy_filled(execution, meta, signal=signal_row)
                meta["ml_buy_logged"] = True
                execution.metadata_ = meta
        except Exception:
            logger.exception("ml_data buy fill hook failed for %s", execution.id)

        if should_place_auto_exit(execution, meta_before, meta):
            from app.api.v1.orders import _make_order_service
            from app.infrastructure.database.models import TradeSignalModel

            signal = await session.get(TradeSignalModel, execution.signal_id)
            if signal:
                meta["auto_exit_attempted_at"] = datetime.utcnow().isoformat()
                execution.metadata_ = meta
                try:
                    service = _make_order_service(session)
                    if await service.place_auto_exit_orders(execution, signal):
                        changed = True
                        logger.info(
                            "Auto Target+SL placed for buy execution %s",
                            execution.id,
                        )
                    else:
                        # Keep attempted_at so cooldown applies; only mark changed
                        # when metadata was written (always true above).
                        remaining = int(execution.quantity or 0) - int(
                            meta.get("sold_quantity") or 0
                        )
                        if remaining > 0:
                            changed = True
                            logger.warning(
                                "Auto Target+SL did not complete for %s — will retry",
                                execution.id,
                            )
                        else:
                            meta["auto_exit_placed"] = True
                            meta["phase"] = PHASE_COMPLETE
                            execution.metadata_ = meta
                            changed = True
                            logger.info(
                                "Auto Target+SL skipped for %s — position already flat",
                                execution.id,
                            )
                except Exception as exc:
                    changed = True
                    logger.error(
                        "Auto exit placement failed for %s: %s",
                        execution.id,
                        exc,
                    )

    if meta.get("leg") != "sell":
        phase = meta.get("phase", PHASE_BUY_PENDING)
        if phase == PHASE_AWAITING_SELL and not _buy_fill_confirmed(meta, execution):
            meta["phase"] = PHASE_BUY_PENDING
            meta["entry_status"] = "OPEN"
            execution.status = OrderStatus.PENDING.value
            execution.metadata_ = meta
            changed = True

    return changed


async def _sync_sandbox(
    execution: TradeExecutionModel,
    meta: dict,
    market_data,
    *,
    direction: str | None = None,
    order_service: UpstoxOrderService | None = None,
) -> dict[str, Any]:
    phase = meta.get("phase", PHASE_BUY_PENDING)
    if phase == PHASE_SUBMITTING:
        phase = (
            PHASE_SELL_PENDING
            if meta.get("leg") == "sell"
            else PHASE_BUY_PENDING
        )
    target = meta.get("target_price")
    ltp = await fetch_option_ltp(
        execution.instrument_key,
        market_data,
        direction=direction,
    )
    if ltp is None and meta.get("current_ltp") is not None:
        ltp = float(meta["current_ltp"])
    entry = float(
        meta.get("entry_avg_price")
        or execution.price
        or meta.get("entry_price")
        or 0
    )

    if phase == PHASE_BUY_PENDING:
        limit_entry = float(meta.get("entry_price") or execution.price or entry or 0)
        order_placed = bool(execution.order_id or meta.get("buy_order_id"))
        is_market = "MARKET" in (execution.order_type or meta.get("order_type") or "").upper()
        if is_market and order_placed:
            avg = float(
                meta.get("entry_avg_price")
                or execution.price
                or limit_entry
                or (ltp if ltp is not None else 0)
            )
            mock_id = meta.get("buy_order_id") or execution.order_id
            if order_service and mock_id and avg > 0:
                order_service.fill_paper_mock_order(mock_id, avg)
            return {
                "status": "awaiting_sell",
                "phase": PHASE_AWAITING_SELL,
                "entry_status": "COMPLETED",
                "entry_avg_price": avg if avg > 0 else None,
                "status_detail": (
                    f"Market buy filled (sandbox) @ ₹{avg:.2f} — auto target & SL"
                    if avg > 0
                    else "Market buy filled (sandbox) — auto target & SL"
                ),
                "current_ltp": ltp,
                "broker_source": "sandbox",
                "last_synced_at": datetime.utcnow().isoformat(),
            }
        limit_hit = (
            ltp is not None and limit_entry > 0 and ltp <= limit_entry
        )
        if not is_market and order_placed and limit_hit:
            avg = limit_entry if limit_entry > 0 else (ltp or entry)
            mock_id = meta.get("buy_order_id") or execution.order_id
            if order_service and mock_id:
                order_service.fill_paper_mock_order(mock_id, float(avg))
            return {
                "status": "awaiting_sell",
                "phase": PHASE_AWAITING_SELL,
                "entry_status": "COMPLETED",
                "entry_avg_price": avg if avg > 0 else None,
                "status_detail": (
                    f"Buy limit filled (sandbox) @ ₹{avg:.2f} — auto target & SL"
                    if avg > 0
                    else "Buy limit filled (sandbox) — auto target & SL"
                ),
                "current_ltp": ltp,
                "broker_source": "sandbox",
                "last_synced_at": datetime.utcnow().isoformat(),
            }
        detail = (
            f"Buy limit @ ₹{limit_entry:.2f} — LTP ₹{ltp:.2f} (waiting for fill)"
            if ltp is not None and limit_entry > 0
            else (
                f"Buy limit @ ₹{limit_entry:.2f} — waiting for fill"
                if limit_entry > 0
                else "Buy limit — waiting for fill"
            )
        )
        return {
            "status": OrderStatus.PENDING.value,
            "phase": PHASE_BUY_PENDING,
            "entry_status": "OPEN",
            "entry_price": limit_entry,
            "status_detail": detail,
            "current_ltp": ltp,
            "broker_source": "sandbox",
            "last_synced_at": datetime.utcnow().isoformat(),
        }

    if phase == PHASE_AWAITING_SELL:
        detail = (
            f"Buy filled — LTP ₹{ltp:.2f}. Set target and place sell."
            if ltp is not None
            else "Buy filled — set target and place sell"
        )
        return {
            "status": "awaiting_sell",
            "phase": PHASE_AWAITING_SELL,
            "entry_status": "COMPLETED",
            "status_detail": detail,
            "current_ltp": ltp,
            "broker_source": "sandbox",
            "last_synced_at": datetime.utcnow().isoformat(),
        }

    if phase == PHASE_SELL_PENDING:
        is_market_sell = (
            "MARKET" in (execution.order_type or meta.get("order_type") or "").upper()
            or str(meta.get("price_type") or "").lower() == "market"
        ) and not _is_sl_exit(execution, meta)
        sell_placed = bool(execution.order_id or meta.get("sell_order_id"))
        if is_market_sell and sell_placed:
            # Market fills must use LTP (or prior fill avg) — never the old limit/target.
            fill_px = float(
                ltp
                if ltp is not None
                else (meta.get("target_avg_price") or 0)
            )
            if fill_px <= 0:
                return {
                    "status": "sell_pending",
                    "phase": PHASE_SELL_PENDING,
                    "entry_status": "COMPLETED",
                    "target_status": "SCHEDULED",
                    "status_detail": "Market sell pending — waiting for LTP",
                    "current_ltp": ltp,
                    "broker_source": "sandbox",
                    "last_synced_at": datetime.utcnow().isoformat(),
                }
            mock_id = execution.order_id or meta.get("sell_order_id")
            if order_service and mock_id:
                order_service.fill_paper_mock_order(mock_id, fill_px)
            return {
                "status": OrderStatus.FILLED.value,
                "phase": PHASE_COMPLETE,
                "entry_status": "COMPLETED",
                "target_status": "COMPLETED",
                "target_avg_price": fill_px,
                "status_detail": f"Market sell filled (sandbox) @ ₹{fill_px:.2f}",
                "current_ltp": ltp,
                "broker_source": "sandbox",
                "last_synced_at": datetime.utcnow().isoformat(),
            }

        # Stop-loss: fill when premium falls to / through trigger (never use target-hit logic).
        if _is_sl_exit(execution, meta) and ltp is not None:
            trigger = float(
                meta.get("trigger_price")
                or meta.get("exit_sl_price")
                or target
                or execution.price
                or 0
            )
            if trigger > 0 and ltp <= trigger:
                mock_id = execution.order_id or meta.get("sell_order_id")
                if order_service and mock_id:
                    order_service.fill_paper_mock_order(mock_id, float(ltp))
                return {
                    "status": OrderStatus.FILLED.value,
                    "phase": PHASE_COMPLETE,
                    "target_avg_price": float(ltp),
                    "target_status": "COMPLETED",
                    "status_detail": f"SL filled (sandbox) @ ₹{ltp:.2f}",
                    "current_ltp": ltp,
                    "broker_source": "sandbox",
                    "last_synced_at": datetime.utcnow().isoformat(),
                }
            return {
                "status": "sell_pending",
                "phase": PHASE_SELL_PENDING,
                "entry_status": "COMPLETED",
                "target_status": "SCHEDULED",
                "status_detail": (
                    f"SL pending @ ₹{trigger:.2f} — LTP ₹{ltp:.2f}"
                    if trigger > 0
                    else f"SL pending — LTP ₹{ltp:.2f}"
                ),
                "current_ltp": ltp,
                "broker_source": "sandbox",
                "last_synced_at": datetime.utcnow().isoformat(),
            }

        # Target / limit sell: fill when LTP reaches or exceeds limit.
        limit_px = float(target) if target is not None else float(execution.price or 0)
        if ltp is not None and limit_px > 0 and ltp >= limit_px:
            mock_id = execution.order_id or meta.get("sell_order_id")
            fill_px = limit_px
            if order_service and mock_id:
                order_service.fill_paper_mock_order(mock_id, fill_px)
            return {
                "status": OrderStatus.FILLED.value,
                "phase": PHASE_COMPLETE,
                "entry_status": "COMPLETED",
                "target_status": "COMPLETED",
                "target_avg_price": fill_px,
                "status_detail": f"Target hit — LTP ₹{ltp:.2f} @ ₹{fill_px:.2f}",
                "current_ltp": ltp,
                "broker_source": "sandbox",
                "last_synced_at": datetime.utcnow().isoformat(),
            }

        detail = (
            f"Sell pending at ₹{limit_px:.2f} — LTP ₹{ltp:.2f}"
            if ltp is not None and limit_px > 0
            else (
                f"Sell pending at ₹{limit_px:.2f}"
                if limit_px > 0
                else "Sell order pending at target"
            )
        )
        return {
            "status": "sell_pending",
            "phase": PHASE_SELL_PENDING,
            "entry_status": "COMPLETED",
            "target_status": "SCHEDULED",
            "status_detail": detail,
            "current_ltp": ltp,
            "broker_source": "sandbox",
            "last_synced_at": datetime.utcnow().isoformat(),
        }

    detail = (
        f"Sell pending at ₹{target:.2f} — LTP ₹{ltp:.2f}"
        if ltp is not None and target is not None
        else "Sell order pending at target"
    )
    return {
        "status": "sell_pending",
        "phase": PHASE_SELL_PENDING,
        "entry_status": "COMPLETED",
        "target_status": "SCHEDULED",
        "status_detail": detail,
        "current_ltp": ltp,
        "broker_source": "sandbox",
        "last_synced_at": datetime.utcnow().isoformat(),
    }


async def _fetch_order_snapshot(
    order_service: UpstoxOrderService,
    order_id: str,
    *,
    order_book_by_id: dict[str, dict] | None = None,
) -> dict | None:
    if order_book_by_id and order_id in order_book_by_id:
        return order_book_by_id[order_id]
    return await order_service.latest_order_snapshot(
        order_id,
        order_book=order_book_by_id,
    )


async def _sync_live(
    execution: TradeExecutionModel,
    order_id: str,
    order_service: UpstoxOrderService,
    meta: dict,
    *,
    order_book_by_id: dict[str, dict] | None = None,
) -> dict[str, Any]:
    from app.infrastructure.upstox.rate_limit import is_rate_limited

    phase = meta.get("phase", PHASE_BUY_PENDING)
    if phase == PHASE_SUBMITTING:
        phase = (
            PHASE_SELL_PENDING
            if meta.get("leg") == "sell"
            else PHASE_BUY_PENDING
        )

    if is_rate_limited():
        return {
            "status": execution.status,
            "phase": phase,
            "status_detail": meta.get("status_detail"),
            "last_synced_at": datetime.utcnow().isoformat(),
        }

    if _is_limit_execution(execution, meta):
        is_sell_leg = meta.get("leg") == "sell"
        if is_sell_leg or phase in (PHASE_SELL_PENDING, PHASE_COMPLETE):
            sell_id = meta.get("sell_order_id") or (execution.order_id if is_sell_leg else None)
            if sell_id:
                sell_order = await _fetch_order_snapshot(
                    order_service, sell_id, order_book_by_id=order_book_by_id
                )
                if sell_order:
                    return _broker_sync_update(sell_order, leg="sell")
                if is_sell_leg:
                    return {
                        "status": execution.status,
                        "phase": phase,
                        "status_detail": meta.get("status_detail") or "No broker data for sell order",
                        "last_synced_at": datetime.utcnow().isoformat(),
                    }
        if not is_sell_leg:
            buy_id = meta.get("buy_order_id") or order_id
            buy_order = await _fetch_order_snapshot(
                order_service, buy_id, order_book_by_id=order_book_by_id
            )
            if buy_order:
                return _broker_sync_update(buy_order, leg="buy")
        return {
            "status": execution.status,
            "phase": phase,
            "status_detail": meta.get("status_detail") or "No broker data for limit order",
            "last_synced_at": datetime.utcnow().isoformat(),
        }

    sell_gtt_id = meta.get("sell_gtt_order_id")
    buy_gtt_id = meta.get("buy_gtt_order_id") or order_id

    if phase in (PHASE_SELL_PENDING, PHASE_COMPLETE) and sell_gtt_id:
        snapshot = await order_service.fetch_execution_snapshot(
            sell_gtt_id,
            instrument_key=execution.instrument_key,
            entry_order_id=meta.get("target_order_id"),
        )
        if snapshot and snapshot["source"] == "gtt":
            return derive_sell_only_gtt_status(snapshot["gtt"])
        if snapshot and snapshot["source"] == "child_orders":
            child = snapshot["child_orders"]
            first = next(iter(child.values()), {})
            if str(first.get("status", "")).lower() in ("complete", "completed", "filled"):
                return {
                    "status": OrderStatus.FILLED.value,
                    "phase": PHASE_COMPLETE,
                    "target_status": "COMPLETED",
                    "target_avg_price": first.get("average_price"),
                    "status_detail": "Sell filled",
                    "broker_source": "child_orders",
                    "last_synced_at": datetime.utcnow().isoformat(),
                }

    snapshot = await order_service.fetch_execution_snapshot(
        buy_gtt_id,
        instrument_key=execution.instrument_key,
        entry_order_id=meta.get("entry_order_id"),
    )

    if not snapshot:
        return {
            "status": execution.status,
            "phase": phase,
            "status_detail": meta.get("status_detail") or "No broker data (GTT may be completed)",
            "last_synced_at": datetime.utcnow().isoformat(),
        }

    if snapshot["source"] == "gtt":
        gtt = snapshot["gtt"]
        gtt_type = str(gtt.get("type") or "").upper()
        rules = gtt.get("rules") or []
        has_target = any(r.get("strategy") == "TARGET" for r in rules)
        if gtt_type == "SINGLE" or (len(rules) == 1 and not has_target):
            return derive_buy_only_gtt_status(gtt)
        if phase in (PHASE_SELL_PENDING, PHASE_COMPLETE) and sell_gtt_id:
            return derive_sell_only_gtt_status(gtt)
        return derive_gtt_status(gtt)

    return derive_child_orders_status(snapshot["child_orders"], meta)


def _map_broker_order_status(broker_status: str) -> str:
    if broker_status in ("complete", "completed", "filled", "traded", "executed"):
        return OrderStatus.FILLED.value
    if broker_status in ("cancelled", "canceled"):
        return OrderStatus.CANCELLED.value
    if broker_status in ("rejected",):
        return OrderStatus.REJECTED.value
    if broker_status in ("open", "trigger pending"):
        return "active"
    return OrderStatus.PENDING.value


async def sync_open_executions(session: AsyncSession) -> list[ExecutionListItem]:
    """Sync executions from broker; return items that changed."""
    from app.infrastructure.upstox.rate_limit import (
        is_rate_limited,
        note_rate_limited_from_error,
        should_sync_broker_state,
    )

    services = create_services()
    order_service: UpstoxOrderService = services["order_service"]
    market_data = services["market_data"]

    order_book_by_id: dict[str, dict] = {}
    positions_by_instrument: dict[str, dict] = {}

    if not is_rate_limited() and should_sync_broker_state():
        try:
            order_book_by_id = _order_book_index(await order_service.get_order_book())
            positions_by_instrument = _positions_index(
                await order_service.get_short_term_positions()
            )
        except Exception as e:
            note_rate_limited_from_error(e)
            logger.warning("Broker order book / positions prefetch failed: %s", e)

    result = await session.execute(
        select(TradeExecutionModel, TradeSignalModel)
        .join(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
        .where(TradeExecutionModel.status.notin_(list(TERMINAL_STATUSES)))
        .order_by(TradeExecutionModel.executed_at.desc())
        .limit(50)
    )
    rows = result.all()
    changed_items: list[ExecutionListItem] = []

    for execution, signal in rows:
        try:
            direction = (
                signal.direction.value
                if hasattr(signal.direction, "value")
                else signal.direction
            )
            if await sync_execution_status(
                execution,
                session=session,
                order_service=order_service,
                market_data=market_data,
                positions_by_instrument=positions_by_instrument,
                order_book_by_id=order_book_by_id,
                direction=direction,
            ):
                for item in execution_to_list_items(execution, signal):
                    changed_items.append(item)
        except Exception as e:
            logger.warning("Failed syncing execution %s: %s", execution.id, e)

    return changed_items
