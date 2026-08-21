"""Train calibrated HistGradientBoosting success model from DB snapshots."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

import numpy as np

from app.ml_model.features import FEATURE_COLUMNS, vectorize_many
from app.ml_model.paths import META_FILE, MODEL_FILE, ensure_model_dir

logger = logging.getLogger(__name__)

MIN_SAMPLES = 20
MIN_PER_CLASS = 5


def _build_pipeline():
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.ensemble import HistGradientBoostingClassifier

    base = HistGradientBoostingClassifier(
        max_depth=4,
        learning_rate=0.06,
        max_iter=200,
        min_samples_leaf=8,
        l2_regularization=0.1,
        early_stopping=True,
        validation_fraction=0.15,
        n_iter_no_change=20,
        random_state=42,
    )
    # Isotonic calibration → better 0–1 probabilities for threshold gating
    return CalibratedClassifierCV(base, method="isotonic", cv=3)


def train_from_rows(
    feature_dicts: list[dict[str, Any]],
    labels: list[int],
) -> dict[str, Any]:
    """
    labels: 1 = success (target), 0 = fail (SL).
    Returns metrics + writes model artifact.
    """
    from sklearn.metrics import (
        accuracy_score,
        brier_score_loss,
        f1_score,
        roc_auc_score,
    )
    from sklearn.model_selection import StratifiedKFold, cross_val_predict

    if len(feature_dicts) < MIN_SAMPLES:
        raise ValueError(
            f"Need at least {MIN_SAMPLES} labeled trades; got {len(feature_dicts)}"
        )

    y = np.asarray(labels, dtype=np.int64)
    n_pos = int((y == 1).sum())
    n_neg = int((y == 0).sum())
    if n_pos < MIN_PER_CLASS or n_neg < MIN_PER_CLASS:
        raise ValueError(
            f"Need ≥{MIN_PER_CLASS} success and fail samples "
            f"(success={n_pos}, fail={n_neg})"
        )

    X = vectorize_many(feature_dicts)
    ensure_model_dir()

    # OOF predictions for honest metrics
    cv = StratifiedKFold(n_splits=min(5, n_pos, n_neg), shuffle=True, random_state=42)
    pipe_cv = _build_pipeline()
    try:
        oof_proba = cross_val_predict(pipe_cv, X, y, cv=cv, method="predict_proba")[:, 1]
    except Exception as exc:
        logger.warning("CV predict failed (%s) — fitting without OOF metrics", exc)
        oof_proba = None

    model = _build_pipeline()
    model.fit(X, y)

    import joblib

    version = datetime.utcnow().strftime("hgb_%Y%m%d_%H%M%S")
    joblib.dump(
        {
            "model": model,
            "feature_columns": FEATURE_COLUMNS,
            "version": version,
            "trained_at": datetime.utcnow().isoformat(),
        },
        MODEL_FILE,
    )

    metrics: dict[str, Any] = {
        "version": version,
        "n_samples": int(len(y)),
        "n_success": n_pos,
        "n_fail": n_neg,
        "feature_count": len(FEATURE_COLUMNS),
        "model_path": str(MODEL_FILE),
    }
    if oof_proba is not None:
        pred = (oof_proba >= 0.5).astype(int)
        metrics["oof_accuracy"] = float(accuracy_score(y, pred))
        metrics["oof_f1"] = float(f1_score(y, pred, zero_division=0))
        metrics["oof_brier"] = float(brier_score_loss(y, oof_proba))
        try:
            metrics["oof_roc_auc"] = float(roc_auc_score(y, oof_proba))
        except ValueError:
            metrics["oof_roc_auc"] = None
        # Suggested gate: maximize (precision of buys) with decent recall
        metrics["suggested_threshold"] = _suggest_threshold(y, oof_proba)

    # Feature importance from underlying HGB if available
    try:
        hgb = model.calibrated_classifiers_[0].estimator
        imps = getattr(hgb, "feature_importances_", None)
        if imps is not None:
            order = np.argsort(imps)[::-1][:15]
            metrics["top_features"] = [
                {"name": FEATURE_COLUMNS[i], "importance": float(imps[i])}
                for i in order
                if imps[i] > 0
            ]
    except Exception:
        metrics["top_features"] = []

    META_FILE.write_text(json.dumps(metrics, indent=2))
    logger.info("ML model trained %s — %s", version, metrics)
    return metrics


def _suggest_threshold(y: np.ndarray, proba: np.ndarray) -> float:
    """Pick threshold maximizing F-beta (beta=0.5 → prefer precision for gate)."""
    best_t, best_score = 0.7, -1.0
    for t in np.linspace(0.45, 0.85, 17):
        pred = (proba >= t).astype(int)
        if pred.sum() == 0:
            continue
        tp = ((pred == 1) & (y == 1)).sum()
        fp = ((pred == 1) & (y == 0)).sum()
        fn = ((pred == 0) & (y == 1)).sum()
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        beta = 0.5
        if precision + recall == 0:
            continue
        f = (1 + beta**2) * precision * recall / (beta**2 * precision + recall)
        if f > best_score:
            best_score = f
            best_t = float(t)
    return round(best_t, 2)


async def load_training_rows_from_db(session) -> tuple[list[dict], list[int]]:
    """Load labeled snapshots (+ spike context) for training."""
    from sqlalchemy import select

    from app.infrastructure.database.models import TradeFeatureSnapshotModel
    from app.ml_model.spike_context import attach_spike_context

    result = await session.execute(
        select(TradeFeatureSnapshotModel).where(
            TradeFeatureSnapshotModel.label.in_(("success", "fail"))
        )
    )
    rows = result.scalars().all()
    feature_dicts: list[dict] = []
    labels: list[int] = []
    for row in rows:
        feats = dict(row.features or {})
        feats = await attach_spike_context(session, feats, row.triggered_at)
        feature_dicts.append(feats)
        labels.append(1 if row.label == "success" else 0)
    return feature_dicts, labels


async def train_from_database(session) -> dict[str, Any]:
    feature_dicts, labels = await load_training_rows_from_db(session)
    return train_from_rows(feature_dicts, labels)
