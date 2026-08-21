"""Model artifact paths."""

from __future__ import annotations

from pathlib import Path

MODEL_DIR = Path(__file__).resolve().parents[2] / "ml_artifacts"
MODEL_FILE = MODEL_DIR / "trade_success_model.joblib"
META_FILE = MODEL_DIR / "trade_success_meta.json"


def ensure_model_dir() -> Path:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    return MODEL_DIR
