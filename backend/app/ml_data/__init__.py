"""ML trade-feature collection — isolated from strategy / execution decisions.

Gathers buy-time features and exit labels for a future AI buy gate.
Does not influence whether a trade is taken.
"""

__all__ = [
    "record_signal_features",
    "record_buy_fill",
    "record_exit_outcome",
]


def __getattr__(name: str):
    if name in __all__:
        from app.ml_data import collector

        return getattr(collector, name)
    raise AttributeError(name)
