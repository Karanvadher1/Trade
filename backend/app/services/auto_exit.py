"""Auto target + stop-loss exits after buy fill."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from app.infrastructure.database.models import TradeExecutionModel

logger = logging.getLogger(__name__)

_BROKER_FILLED = frozenset({"complete", "completed", "filled", "traded", "executed"})
_ENTRY_DONE = frozenset({"COMPLETED", "COMPLETE", "FILLED", "TRADED"})
# Avoid hammering the broker if placement keeps failing.
_AUTO_EXIT_RETRY_SECONDS = 20


def round_option_price(price: float) -> float:
    return round(max(0.05, price) * 20) / 20


def buy_broker_filled(execution: TradeExecutionModel, meta: dict) -> bool:
    """True when the buy leg is fully filled at the broker (not merely placed)."""
    if meta.get("leg") == "sell":
        return False

    phase = str(meta.get("phase") or "").lower()
    if phase in {"complete", "completed", "failed"}:
        return False

    broker_status = (
        meta.get("broker_status")
        or (meta.get("broker_order") or {}).get("status")
        or ""
    ).lower()
    if broker_status in _BROKER_FILLED:
        return True

    broker_order = meta.get("broker_order") or {}
    filled = int(broker_order.get("filled_quantity") or 0)
    qty = int(broker_order.get("quantity") or execution.quantity or 0)
    if qty > 0 and filled >= qty:
        return True

    entry_status = str(meta.get("entry_status") or "").upper()

    # Paper/sandbox fills set phase + entry_status without Upstox broker_status.
    sandbox = bool(
        meta.get("sandbox")
        or meta.get("paper_trading")
        or meta.get("broker_source") == "sandbox"
    )
    if sandbox and (phase == "awaiting_sell" or entry_status in _ENTRY_DONE):
        return True

    # Live buy already in awaiting_sell with a completed entry — treat as filled
    # even if broker_status was not copied onto metadata.
    if phase == "awaiting_sell" and entry_status in _ENTRY_DONE:
        return True
    if phase == "awaiting_sell" and meta.get("entry_avg_price"):
        try:
            if float(meta["entry_avg_price"]) > 0:
                return True
        except (TypeError, ValueError):
            pass

    return False


def auto_exit_enabled() -> bool:
    """Same master switch as auto-buy — full hands-off pipeline."""
    from app.services.auto_trade import auto_execute_enabled

    return auto_execute_enabled()


def _auto_exit_retry_ready(meta: dict) -> bool:
    raw = meta.get("auto_exit_attempted_at")
    if not raw:
        return True
    try:
        attempted = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if attempted.tzinfo is None:
            attempted = attempted.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - attempted).total_seconds()
        return age >= _AUTO_EXIT_RETRY_SECONDS
    except (TypeError, ValueError):
        return True


def should_place_auto_exit(
    execution: TradeExecutionModel,
    meta_before: dict,
    merged_meta: dict,
) -> bool:
    """
    Place Target + SL for any filled buy that still lacks an OCO exit pair.

    Runs on fill transition and on later syncs (so positions that filled before
    auto-exit was enabled still get covered). Manual Target & SL / Modify stay
    available. Gated by auto_execute_trades.
    """
    del meta_before  # kept for call-site compatibility
    if not auto_exit_enabled():
        return False
    if merged_meta.get("leg") == "sell":
        return False

    phase = str(merged_meta.get("phase") or "").lower()
    if phase in {"complete", "completed", "failed"}:
        return False

    status = str(getattr(execution, "status", "") or "").lower()
    if status in {"cancelled", "canceled", "rejected", "failed"}:
        return False

    sold = int(merged_meta.get("sold_quantity") or 0)
    qty = int(getattr(execution, "quantity", 0) or 0)
    if qty > 0 and sold >= qty:
        return False

    if merged_meta.get("auto_exit_placed") or has_oco_pair(merged_meta):
        return False
    if not buy_broker_filled(execution, merged_meta):
        return False

    # User already placed a standalone sell — do not fight it.
    if merged_meta.get("sell_order_id") and not (
        merged_meta.get("target_sell_order_id")
        or merged_meta.get("sl_sell_order_id")
        or merged_meta.get("auto_exit_partial")
    ):
        return False

    if not _auto_exit_retry_ready(merged_meta):
        return False
    return True


def sibling_exit_order_id(parent_meta: dict, exit_role: str | None) -> str | None:
    if exit_role == "target":
        return parent_meta.get("sl_sell_order_id")
    if exit_role == "sl":
        return parent_meta.get("target_sell_order_id")
    return parent_meta.get("sell_order_id")


def sibling_exit_execution_id(parent_meta: dict, exit_role: str | None) -> str | None:
    if exit_role == "target":
        return parent_meta.get("sl_sell_execution_id")
    if exit_role == "sl":
        return parent_meta.get("target_sell_execution_id")
    return parent_meta.get("sell_execution_id")


def has_oco_pair(parent_meta: dict) -> bool:
    """True when both target and SL legs were placed for this buy."""
    has_target = bool(
        parent_meta.get("target_sell_order_id") or parent_meta.get("target_sell_execution_id")
    )
    has_sl = bool(
        parent_meta.get("sl_sell_order_id") or parent_meta.get("sl_sell_execution_id")
    )
    return has_target and has_sl


async def try_place_auto_exit_if_needed(
    session,
    execution: TradeExecutionModel,
    signal=None,
) -> bool:
    """
    Place Target + SL at the broker as soon as the buy is filled.

    Called from:
    - right after buy place (market fills are often instant)
    - portfolio stream order updates
    - periodic sync (fallback)

    Upstox then owns the resting exits; we only cancel the OCO sibling on fill.
    """
    from sqlalchemy.ext.asyncio import AsyncSession

    if session is None or not isinstance(session, AsyncSession):
        return False

    meta_before = dict(execution.metadata_ or {})
    meta = dict(meta_before)
    if not should_place_auto_exit(execution, meta_before, meta):
        return False

    if signal is None:
        from app.infrastructure.database.models import TradeSignalModel

        signal = await session.get(TradeSignalModel, execution.signal_id)
    if signal is None:
        logger.warning(
            "Auto Target+SL skipped — no signal for execution %s", execution.id
        )
        return False

    meta["auto_exit_attempted_at"] = datetime.now(timezone.utc).isoformat()
    execution.metadata_ = meta

    from app.api.v1.orders import _make_order_service

    try:
        service = _make_order_service(session)
        if await service.place_auto_exit_orders(execution, signal):
            logger.info("Auto Target+SL placed for buy execution %s", execution.id)
            return True

        remaining = int(execution.quantity or 0) - int(
            (execution.metadata_ or {}).get("sold_quantity") or 0
        )
        if remaining <= 0:
            meta = dict(execution.metadata_ or {})
            meta["auto_exit_placed"] = True
            meta["phase"] = "complete"
            execution.metadata_ = meta
            logger.info(
                "Auto Target+SL skipped for %s — position already flat",
                execution.id,
            )
            return True

        logger.warning(
            "Auto Target+SL did not complete for %s — will retry",
            execution.id,
        )
        meta = dict(execution.metadata_ or {})
        meta["auto_exit_attempted_at"] = datetime.now(timezone.utc).isoformat()
        if not meta.get("auto_exit_placed") and not has_oco_pair(meta):
            detail = meta.get("exit_last_error") or meta.get("status_detail")
            meta["auto_exit_last_error"] = detail or "Target/SL not placed yet"
            if not meta.get("sell_order_open"):
                meta["status_detail"] = (
                    f"Auto exit pending: {meta['auto_exit_last_error']}"
                )
            execution.metadata_ = meta
        return False
    except Exception as exc:
        logger.error("Auto exit placement failed for %s: %s", execution.id, exc)
        meta = dict(execution.metadata_ or {})
        meta["auto_exit_attempted_at"] = datetime.now(timezone.utc).isoformat()
        meta["auto_exit_last_error"] = str(exc)[:240]
        meta["status_detail"] = f"Auto exit failed: {str(exc)[:160]}"
        execution.metadata_ = meta
        try:
            await session.commit()
        except Exception:
            logger.debug("auto-exit error persist commit failed", exc_info=True)
            try:
                await session.rollback()
            except Exception:
                pass
        return False
