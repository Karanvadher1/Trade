"""Score a feature dict and optionally persist onto trade_feature_snapshots."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Any

from app.infrastructure.database.session import async_session_factory
from app.ml_model.predictor import predict_trade_success
from app.ml_model.spike_context import attach_spike_context

logger = logging.getLogger(__name__)


async def score_features(
    features: dict[str, Any],
    *,
    triggered_at: datetime | None = None,
) -> dict[str, Any]:
    async with async_session_factory() as session:
        enriched = await attach_spike_context(session, features, triggered_at)
    return predict_trade_success(enriched)


async def score_and_persist_snapshot(signal_id: uuid.UUID) -> dict[str, Any] | None:
    """Load snapshot by signal_id, score, write ml_score back."""
    from sqlalchemy import select

    from app.infrastructure.database.models import TradeFeatureSnapshotModel

    try:
        async with async_session_factory() as session:
            result = await session.execute(
                select(TradeFeatureSnapshotModel).where(
                    TradeFeatureSnapshotModel.signal_id == signal_id
                )
            )
            row = result.scalar_one_or_none()
            if not row:
                return None
            feats = dict(row.features or {})
            enriched = await attach_spike_context(session, feats, row.triggered_at)
            prediction = predict_trade_success(enriched)
            # Persist score + spike context into features for later training consistency
            feats.update(
                {
                    k: enriched[k]
                    for k in (
                        "spike_nifty_count_5m",
                        "spike_option_count_5m",
                        "spike_nifty_max_abs_pts_5m",
                        "spike_option_max_abs_pct_5m",
                        "spike_aligned_with_direction",
                    )
                    if k in enriched
                }
            )
            feats["ml_score"] = prediction["score"]
            feats["ml_score_source"] = prediction["source"]
            feats["ml_model_version"] = prediction["version"]
            feats["ml_recommend_buy"] = prediction["recommend_buy"]
            row.features = feats
            row.ml_score = prediction["score"]
            row.ml_model_version = prediction["version"]
            row.updated_at = datetime.utcnow()
            await session.commit()
            return prediction
    except Exception:
        logger.exception("ml_model: score persist failed for %s", signal_id)
        return None


def schedule_score_snapshot(signal_id: uuid.UUID) -> None:
    import asyncio

    try:
        loop = asyncio.get_running_loop()
        task = loop.create_task(score_and_persist_snapshot(signal_id))

        def _done(t: asyncio.Task) -> None:
            try:
                t.result()
            except Exception:
                logger.exception("ml_model: score task failed")

        task.add_done_callback(_done)
    except RuntimeError:
        logger.debug("ml_model: no loop for score schedule")
