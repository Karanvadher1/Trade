"""Persist ML feature snapshots — never raises into the trade path."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.models import TradeFeatureSnapshotModel
from app.infrastructure.database.session import async_session_factory

logger = logging.getLogger(__name__)


def _label_from_exit_role(exit_role: str | None) -> str:
    if exit_role == "target":
        return "success"
    if exit_role == "sl":
        return "fail"
    return "other"


async def _get_or_create(
    session: AsyncSession,
    signal_id: uuid.UUID,
    *,
    direction: str | None = None,
    timeframe: str | None = None,
    triggered_at: datetime | None = None,
) -> TradeFeatureSnapshotModel:
    result = await session.execute(
        select(TradeFeatureSnapshotModel).where(
            TradeFeatureSnapshotModel.signal_id == signal_id
        )
    )
    row = result.scalar_one_or_none()
    if row:
        return row
    row = TradeFeatureSnapshotModel(
        signal_id=signal_id,
        direction=direction or "CE",
        timeframe=timeframe or "3m",
        triggered_at=triggered_at or datetime.utcnow(),
        features={},
    )
    session.add(row)
    await session.flush()
    return row


async def upsert_signal_features(
    session: AsyncSession,
    *,
    signal_id: uuid.UUID,
    direction: str,
    timeframe: str,
    triggered_at: datetime,
    features: dict[str, Any],
) -> None:
    row = await _get_or_create(
        session,
        signal_id,
        direction=direction,
        timeframe=timeframe,
        triggered_at=triggered_at,
    )
    row.direction = direction
    row.timeframe = timeframe
    row.triggered_at = triggered_at
    row.features = features
    row.updated_at = datetime.utcnow()


async def patch_buy_fill(
    session: AsyncSession,
    *,
    signal_id: uuid.UUID,
    execution_id: uuid.UUID,
    execution: dict[str, Any],
) -> None:
    row = await _get_or_create(session, signal_id)
    row.execution_id = execution_id
    merged = dict(row.execution or {})
    merged.update(execution)
    row.execution = merged
    row.updated_at = datetime.utcnow()


async def patch_exit_outcome(
    session: AsyncSession,
    *,
    signal_id: uuid.UUID,
    execution_id: uuid.UUID | None,
    exit_role: str | None,
    outcome: dict[str, Any],
) -> None:
    row = await _get_or_create(session, signal_id)
    if execution_id:
        row.execution_id = execution_id
    merged = dict(row.outcome or {})
    merged.update(outcome)
    row.outcome = merged
    row.label = _label_from_exit_role(exit_role)
    row.updated_at = datetime.utcnow()


async def commit_signal_features(
    *,
    signal_id: uuid.UUID,
    direction: str,
    timeframe: str,
    triggered_at: datetime,
    features: dict[str, Any],
) -> None:
    """Own session — safe to call from fire-and-forget tasks."""
    try:
        async with async_session_factory() as session:
            await upsert_signal_features(
                session,
                signal_id=signal_id,
                direction=direction,
                timeframe=timeframe,
                triggered_at=triggered_at,
                features=features,
            )
            await session.commit()
    except Exception:
        logger.exception("ml_data: failed to save signal features for %s", signal_id)


async def commit_buy_fill(
    *,
    signal_id: uuid.UUID,
    execution_id: uuid.UUID,
    execution: dict[str, Any],
) -> None:
    try:
        async with async_session_factory() as session:
            await patch_buy_fill(
                session,
                signal_id=signal_id,
                execution_id=execution_id,
                execution=execution,
            )
            await session.commit()
    except Exception:
        logger.exception("ml_data: failed to save buy fill for %s", signal_id)


async def commit_exit_outcome(
    *,
    signal_id: uuid.UUID,
    execution_id: uuid.UUID | None,
    exit_role: str | None,
    outcome: dict[str, Any],
) -> None:
    try:
        async with async_session_factory() as session:
            await patch_exit_outcome(
                session,
                signal_id=signal_id,
                execution_id=execution_id,
                exit_role=exit_role,
                outcome=outcome,
            )
            await session.commit()
    except Exception:
        logger.exception("ml_data: failed to save exit outcome for %s", signal_id)
