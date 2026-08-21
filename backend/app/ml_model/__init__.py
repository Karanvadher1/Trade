"""ML trade-success prediction — separate from strategy entry rules."""

__all__ = ["predict_trade_success", "model_status"]


def __getattr__(name: str):
    if name in __all__:
        from app.ml_model import predictor

        return getattr(predictor, name)
    raise AttributeError(name)
