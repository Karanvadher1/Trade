"""Public collector API — fire-and-forget, never blocks or fails trades."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any

from app.core.domain.entities.candle import Candle, OptionCandle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.ml_data.feature_builder import build_signal_features
from app.ml_data.repository import (
    commit_buy_fill,
    commit_exit_outcome,
    commit_signal_features,
)
from app.services.option_selector import SelectedOption
from app.services.support_resistance import SupportResistanceEngine

logger = logging.getLogger(__name__)


def _schedule(coro) -> None:
    """Run coroutine in background; swallow scheduling errors."""
    try:
        loop = asyncio.get_running_loop()
        task = loop.create_task(coro)

        def _done(t: asyncio.Task) -> None:
            try:
                t.result()
            except Exception:
                logger.exception("ml_data: background task failed")

        task.add_done_callback(_done)
    except RuntimeError:
        logger.warning("ml_data: no running loop — snapshot skipped")


async def _persist_signal_snapshot(
    *,
    signal: TradeSignal,
    nifty_setup: TradeSetup,
    option_setup: TradeSetup,
    option: SelectedOption,
    nifty_candles: list[Candle],
    option_candles: list[OptionCandle],
    sr_levels: list[SupportResistanceLevel],
    sr_engine: SupportResistanceEngine,
    itm_depth: int,
    target_pts: float,
    stop_pts: float,
    paper_trading: bool,
    auto_execute: bool,
) -> None:
    candles_opt = list(option_candles)
    if not candles_opt and option.instrument_key:
        try:
            from app.infrastructure.database.repositories.candle_repository import (
                OptionCandleRepository,
            )
            from app.infrastructure.database.session import async_session_factory

            async with async_session_factory() as session:
                repo = OptionCandleRepository(session)
                candles_opt = await repo.get_candles(
                    option.instrument_key, signal.timeframe
                )
        except Exception:
            logger.exception("ml_data: option candle fetch skipped")

    features = build_signal_features(
        signal=signal,
        nifty_setup=nifty_setup,
        option_setup=option_setup,
        option=option,
        nifty_candles=nifty_candles,
        option_candles=candles_opt,
        sr_levels=sr_levels,
        sr_engine=sr_engine,
        itm_depth=itm_depth,
        target_pts=target_pts,
        stop_pts=stop_pts,
        paper_trading=paper_trading,
        auto_execute=auto_execute,
    )
    await commit_signal_features(
        signal_id=signal.id,
        direction=signal.direction.value,
        timeframe=signal.timeframe,
        triggered_at=signal.triggered_at or datetime.utcnow(),
        features=features,
    )
    try:
        from app.config import get_settings
        from app.ml_model.scoring import schedule_score_snapshot

        if get_settings().ml_scoring_enabled:
            schedule_score_snapshot(signal.id)
    except Exception:
        logger.exception("ml_model: score schedule failed for %s", signal.id)


def record_signal_features(
    *,
    signal: TradeSignal,
    nifty_setup: TradeSetup,
    option_setup: TradeSetup,
    option: SelectedOption,
    nifty_candles: list[Candle],
    option_candles: list[OptionCandle] | None,
    sr_levels: list[SupportResistanceLevel],
    sr_engine: SupportResistanceEngine,
    itm_depth: int,
    target_pts: float,
    stop_pts: float,
    paper_trading: bool,
    auto_execute: bool,
) -> None:
    """Capture full feature freeze at signal time (does not affect buy decision)."""
    try:
        _schedule(
            _persist_signal_snapshot(
                signal=signal,
                nifty_setup=nifty_setup,
                option_setup=option_setup,
                option=option,
                nifty_candles=list(nifty_candles),
                option_candles=list(option_candles or []),
                sr_levels=list(sr_levels),
                sr_engine=sr_engine,
                itm_depth=itm_depth,
                target_pts=target_pts,
                stop_pts=stop_pts,
                paper_trading=paper_trading,
                auto_execute=auto_execute,
            )
        )
    except Exception:
        logger.exception(
            "ml_data: signal feature schedule failed for %s",
            getattr(signal, "id", "?"),
        )


def record_buy_fill(
    *,
    signal_id: uuid.UUID | str,
    execution_id: uuid.UUID | str,
    entry_avg_price: float | None,
    signal_premium: float | None,
    quantity: int | None,
    lots: int | None = None,
    trade_origin: str | None = None,
    triggered_at: datetime | None = None,
    filled_at: datetime | None = None,
    sandbox: bool | None = None,
    paper_trading: bool | None = None,
    target_price: float | None = None,
    sl_price: float | None = None,
) -> None:
    """Attach fill / slippage / latency after buy — idempotent merge."""
    try:
        sid = uuid.UUID(str(signal_id))
        eid = uuid.UUID(str(execution_id))
        slippage = None
        if entry_avg_price is not None and signal_premium is not None:
            slippage = float(entry_avg_price) - float(signal_premium)
        latency_ms = None
        if triggered_at and filled_at:
            a, b = triggered_at, filled_at
            if a.tzinfo is None and b.tzinfo is not None:
                a = a.replace(tzinfo=b.tzinfo)
            elif a.tzinfo is not None and b.tzinfo is None:
                b = b.replace(tzinfo=a.tzinfo)
            latency_ms = max(0.0, (b - a).total_seconds() * 1000.0)

        payload: dict[str, Any] = {
            "execution_id": str(eid),
            "entry_avg_price": entry_avg_price,
            "signal_premium": signal_premium,
            "slippage_entry": slippage,
            "quantity": quantity,
            "lots": lots,
            "trade_origin": trade_origin,
            "filled_at": filled_at.isoformat() if filled_at else None,
            "latency_signal_to_fill_ms": latency_ms,
            "sandbox": sandbox,
            "paper_trading": paper_trading,
            "target_price": target_price,
            "sl_price": sl_price,
        }
        _schedule(commit_buy_fill(signal_id=sid, execution_id=eid, execution=payload))
    except Exception:
        logger.exception("ml_data: buy fill record failed for signal %s", signal_id)


def record_exit_outcome(
    *,
    signal_id: uuid.UUID | str,
    execution_id: uuid.UUID | str | None,
    exit_role: str | None,
    entry_avg_price: float | None,
    exit_avg_price: float | None,
    pnl: float | None,
    quantity: int | None,
    target_points: float | None = None,
    stop_loss_points: float | None = None,
    filled_at: datetime | None = None,
    exit_at: datetime | None = None,
) -> None:
    """Label success (target) / fail (sl) when trade completes."""
    try:
        sid = uuid.UUID(str(signal_id))
        eid = uuid.UUID(str(execution_id)) if execution_id else None
        hold_minutes = None
        if filled_at and exit_at:
            a, b = filled_at, exit_at
            if a.tzinfo is None and b.tzinfo is not None:
                a = a.replace(tzinfo=b.tzinfo)
            elif a.tzinfo is not None and b.tzinfo is None:
                b = b.replace(tzinfo=a.tzinfo)
            hold_minutes = max(0.0, (b - a).total_seconds() / 60.0)

        risk = stop_loss_points or target_points
        pnl_r = None
        if pnl is not None and risk and risk > 0 and quantity:
            risk_cash = float(risk) * int(quantity)
            if risk_cash > 0:
                pnl_r = float(pnl) / risk_cash

        outcome: dict[str, Any] = {
            "exit_role": exit_role,
            "exit_at": exit_at.isoformat() if exit_at else datetime.utcnow().isoformat(),
            "entry_avg_price": entry_avg_price,
            "exit_avg_price": exit_avg_price,
            "pnl": pnl,
            "pnl_r": pnl_r,
            "hold_minutes": hold_minutes,
            "target_hit": exit_role == "target",
            "sl_hit": exit_role == "sl",
            "quantity": quantity,
            "mfe": None,
            "mae": None,
        }
        _schedule(
            commit_exit_outcome(
                signal_id=sid,
                execution_id=eid,
                exit_role=exit_role,
                outcome=outcome,
            )
        )
    except Exception:
        logger.exception("ml_data: exit outcome record failed for signal %s", signal_id)
