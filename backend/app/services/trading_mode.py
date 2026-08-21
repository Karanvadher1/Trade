"""Runtime paper vs live trading mode (dashboard toggle)."""

from app.config import get_settings


def is_paper_trading() -> bool:
    """True = simulated orders; False = real Upstox orders."""
    from app.services.app_settings import get_effective_settings

    paper = get_effective_settings().paper_trading
    if paper is not None:
        return bool(paper)
    return bool(get_settings().upstox_sandbox)
