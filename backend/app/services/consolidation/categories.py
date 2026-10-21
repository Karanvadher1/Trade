"""Market-cap category helpers (configurable thresholds)."""

from __future__ import annotations

from app.services.consolidation.defaults import (
    DEFAULT_MARKET_CAP_CATEGORIES,
    MarketCapCategory,
)


def categorize_market_cap(
    market_cap: float | None,
    categories: tuple[MarketCapCategory, ...] = DEFAULT_MARKET_CAP_CATEGORIES,
) -> str:
    if market_cap is None or market_cap <= 0:
        return "Unknown"
    for cat in categories:
        lo_ok = cat.min_inr is None or market_cap >= cat.min_inr
        hi_ok = cat.max_inr is None or market_cap < cat.max_inr
        if lo_ok and hi_ok:
            return cat.name
    return "Unknown"


def format_market_cap(market_cap: float | None) -> str | None:
    if market_cap is None or market_cap <= 0:
        return None
    cr = market_cap / 10_000_000
    if cr >= 100_000:
        return f"₹{cr / 100_000:.2f}L Cr"
    if cr >= 1:
        return f"₹{cr:,.0f} Cr"
    return f"₹{market_cap:,.0f}"
