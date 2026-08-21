"""Thin ML hooks for order lifecycle — fail-soft, no trade side effects."""

from __future__ import annotations

import logging
from datetime import datetime
from app.infrastructure.database.models import TradeExecutionModel, TradeSignalModel

logger = logging.getLogger(__name__)


def hook_buy_filled(
    execution: TradeExecutionModel,
    meta: dict,
    *,
    signal: TradeSignalModel | None = None,
) -> None:
    """Call when buy reaches awaiting_sell with a fill price."""
    try:
        from app.ml_data.collector import record_buy_fill

        entry = meta.get("entry_avg_price") or execution.price or meta.get("entry_price")
        signal_premium = None
        triggered_at = None
        if signal is not None:
            premium = getattr(signal, "option_premium", None)
            entry_px = getattr(signal, "entry_price", None)
            signal_premium = float(premium or entry_px or 0) or None
            triggered_at = getattr(signal, "triggered_at", None)

        filled_at = execution.executed_at or datetime.utcnow()
        record_buy_fill(
            signal_id=execution.signal_id,
            execution_id=execution.id,
            entry_avg_price=float(entry) if entry is not None else None,
            signal_premium=signal_premium,
            quantity=int(execution.quantity or 0),
            lots=meta.get("lots"),
            trade_origin=meta.get("trade_origin"),
            triggered_at=triggered_at,
            filled_at=filled_at,
            sandbox=bool(meta.get("sandbox")),
            paper_trading=bool(meta.get("paper_trading")),
            target_price=float(meta["target_price"]) if meta.get("target_price") else None,
            sl_price=float(meta["exit_sl_price"])
            if meta.get("exit_sl_price")
            else (float(meta["sl_price"]) if meta.get("sl_price") else None),
        )
    except Exception:
        logger.exception("ml_data hook_buy_filled failed for %s", execution.id)


def hook_trade_complete(
    parent: TradeExecutionModel,
    parent_meta: dict,
    *,
    exit_role: str | None,
) -> None:
    """Call when parent trade phase becomes complete (target / sl / other)."""
    try:
        from app.api.v1.trade_helpers import stop_loss_points, target_points
        from app.ml_data.collector import record_exit_outcome

        entry = (
            parent_meta.get("entry_avg_price")
            or parent.price
            or parent_meta.get("entry_price")
        )
        exit_px = parent_meta.get("exit_avg_price") or parent_meta.get("exit_price")
        record_exit_outcome(
            signal_id=parent.signal_id,
            execution_id=parent.id,
            exit_role=exit_role,
            entry_avg_price=float(entry) if entry is not None else None,
            exit_avg_price=float(exit_px) if exit_px is not None else None,
            pnl=float(parent.pnl) if parent.pnl is not None else None,
            quantity=int(parent.quantity or 0),
            target_points=target_points(),
            stop_loss_points=stop_loss_points(),
            filled_at=parent.executed_at,
            exit_at=datetime.utcnow(),
        )
    except Exception:
        logger.exception("ml_data hook_trade_complete failed for %s", parent.id)


def is_buy_fill_ready(meta: dict, execution: TradeExecutionModel) -> bool:
    from app.services.order_execution import PHASE_AWAITING_SELL

    phase = meta.get("phase")
    if phase != PHASE_AWAITING_SELL:
        return False
    entry = meta.get("entry_avg_price") or execution.price
    return entry is not None and float(entry) > 0
