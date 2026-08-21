"""Inference: calibrated P(success) in [0, 1]."""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.ml_model.features import FEATURE_COLUMNS, vectorize_features
from app.ml_model.heuristic import heuristic_success_probability
from app.ml_model.paths import META_FILE, MODEL_FILE

logger = logging.getLogger(__name__)


class TradeSuccessPredictor:
    def __init__(self) -> None:
        self._bundle: dict[str, Any] | None = None
        self._mtime: float | None = None

    def reload_if_needed(self) -> None:
        if not MODEL_FILE.exists():
            self._bundle = None
            self._mtime = None
            return
        mtime = MODEL_FILE.stat().st_mtime
        if self._bundle is not None and self._mtime == mtime:
            return
        try:
            import joblib

            self._bundle = joblib.load(MODEL_FILE)
            self._mtime = mtime
            logger.info(
                "Loaded trade success model %s",
                self._bundle.get("version"),
            )
        except Exception:
            logger.exception("Failed to load ML model from %s", MODEL_FILE)
            self._bundle = None
            self._mtime = None

    @property
    def has_trained_model(self) -> bool:
        self.reload_if_needed()
        return self._bundle is not None and "model" in self._bundle

    @property
    def version(self) -> str:
        self.reload_if_needed()
        if self._bundle:
            return str(self._bundle.get("version") or "unknown")
        return "heuristic_v1"

    def predict_proba(self, features: dict[str, Any]) -> dict[str, Any]:
        """
        Returns:
          score: float 0–1 P(target hit)
          source: trained | heuristic
          version: model id
          recommend_buy: bool using configured / meta threshold
        """
        from app.config import get_settings

        self.reload_if_needed()
        settings = get_settings()
        threshold = float(settings.ml_gate_threshold)

        if self._bundle and "model" in self._bundle:
            model = self._bundle["model"]
            cols = self._bundle.get("feature_columns") or FEATURE_COLUMNS
            if cols != FEATURE_COLUMNS:
                logger.warning("Feature schema mismatch — using heuristic")
                score = heuristic_success_probability(features)
                source = "heuristic"
                version = "heuristic_v1"
            else:
                import numpy as np

                x = vectorize_features(features).reshape(1, -1)
                score = float(model.predict_proba(x)[0, 1])
                source = "trained"
                version = str(self._bundle.get("version") or "trained")
                # Prefer threshold learned at train time if present
                if META_FILE.exists():
                    try:
                        meta = json.loads(META_FILE.read_text())
                        if meta.get("suggested_threshold") is not None:
                            threshold = float(meta["suggested_threshold"])
                    except Exception:
                        pass
        else:
            score = heuristic_success_probability(features)
            source = "heuristic"
            version = "heuristic_v1"

        score = float(min(1.0, max(0.0, score)))
        return {
            "score": score,
            "source": source,
            "version": version,
            "threshold": threshold,
            "recommend_buy": score >= threshold,
        }


@lru_cache
def get_predictor() -> TradeSuccessPredictor:
    return TradeSuccessPredictor()


def predict_trade_success(features: dict[str, Any]) -> dict[str, Any]:
    return get_predictor().predict_proba(features)


def model_status() -> dict[str, Any]:
    pred = get_predictor()
    meta: dict[str, Any] = {}
    if META_FILE.exists():
        try:
            meta = json.loads(META_FILE.read_text())
        except Exception:
            meta = {}
    return {
        "has_trained_model": pred.has_trained_model,
        "version": pred.version,
        "model_file": str(MODEL_FILE),
        "model_exists": MODEL_FILE.exists(),
        "meta": meta,
    }


def invalidate_predictor_cache() -> None:
    get_predictor.cache_clear()
