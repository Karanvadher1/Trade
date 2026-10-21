"""ML prediction API — train / status / score (does not place orders)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database.session import get_db_session
from app.ml_model.predictor import invalidate_predictor_cache, model_status
from app.ml_model.scoring import score_and_persist_snapshot, score_features
from app.ml_model.trainer import train_from_database

router = APIRouter(prefix="/ml", tags=["ml"])


@router.get("/status")
async def get_ml_status():
    from app.config import get_settings

    settings = get_settings()
    status = model_status()
    # ML scoring remains available for analysis, but it is not a trade-entry gate.
    status["gate_enabled"] = False
    status["gate_threshold"] = settings.ml_gate_threshold
    status["scoring_enabled"] = settings.ml_scoring_enabled
    return status


@router.post("/train")
async def train_model(session: AsyncSession = Depends(get_db_session)):
    """Train calibrated HGB model from labeled trade_feature_snapshots."""
    try:
        metrics = await train_from_database(session)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Training failed: {exc}") from exc
    invalidate_predictor_cache()
    return {"ok": True, "metrics": metrics}


@router.get("/score/{signal_id}")
async def score_signal(signal_id: UUID):
    prediction = await score_and_persist_snapshot(signal_id)
    if prediction is None:
        raise HTTPException(status_code=404, detail="Snapshot not found for signal")
    return prediction


@router.post("/predict")
async def predict_from_features(payload: dict):
    """Ad-hoc score from a features dict (research / debugging)."""
    features = payload.get("features") or payload
    triggered_at = None
    result = await score_features(features, triggered_at=triggered_at)
    return result
