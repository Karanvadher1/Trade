"""Chart Patterns screener API — pattern registry facade over consolidation + future patterns."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.consolidation import _scanner
from app.dependencies.upstox_token import ensure_upstox_token
from app.infrastructure.database.session import get_db_session
from app.services.chart_patterns.providers.consolidation import ConsolidationPatternProvider
from app.services.chart_patterns.registry import get_pattern_registry
from app.services.consolidation.categories import format_market_cap
from app.services.consolidation.defaults import SUPPORTED_TIMEFRAMES
from app.services.wishlist.service import WishlistService

router = APIRouter(prefix="/chart-patterns", tags=["chart-patterns"])

MarketCapOp = Literal["any", "gt", "lt", "gte", "lte", "between"]

# INR crores → rupees
_CR = 10_000_000.0


def _resolve_mcap_bounds(
    op: MarketCapOp,
    value_cr: float | None,
    min_cr: float | None,
    max_cr: float | None,
) -> tuple[float | None, float | None]:
    """Return (market_cap_min, market_cap_max) in INR for repository filters (>= / <=)."""
    if op == "any":
        return None, None
    if op == "between":
        # Preset labels use "> min & < max" — exclusive bounds
        lo = (min_cr * _CR + 1.0) if min_cr is not None else None
        hi = (max_cr * _CR - 1.0) if max_cr is not None else None
        return lo, hi
    if value_cr is None:
        raise HTTPException(status_code=400, detail="market_cap_value_cr is required for this operator")
    v = value_cr * _CR
    if op == "gt":
        return v + 1.0, None
    if op == "gte":
        return v, None
    if op == "lt":
        return None, v - 1.0
    if op == "lte":
        return None, v
    return None, None


@router.get("/patterns")
async def list_patterns(_: bool = Depends(ensure_upstox_token)) -> dict[str, Any]:
    registry = get_pattern_registry()
    patterns = [
        {
            "key": m.key,
            "name": m.name,
            "description": m.description,
            "supported_timeframes": list(m.supported_timeframes),
            "is_active": m.is_active,
        }
        for m in registry.list_active()
    ]
    return {
        "patterns": patterns,
        "default_pattern": patterns[0]["key"] if patterns else "consolidation",
        "timeframes": list(SUPPORTED_TIMEFRAMES),
        "default_timeframe": "15m",
        "market_cap_operators": [
            {"key": "any", "label": "Any"},
            {"key": "gt", "label": "Greater than"},
            {"key": "lt", "label": "Less than"},
            {"key": "gte", "label": "Greater than or equal"},
            {"key": "lte", "label": "Less than or equal"},
            {"key": "between", "label": "Between"},
        ],
        # Smart presets for the screener UI (values in ₹ Cr)
        "market_cap_presets": [
            {"key": "any", "label": "Any", "op": "any", "value_cr": None},
            # Less than
            {"key": "lt_1", "label": "< ₹1 Cr", "op": "lt", "value_cr": 1},
            {"key": "lt_10", "label": "< ₹10 Cr", "op": "lt", "value_cr": 10},
            {"key": "lt_50", "label": "< ₹50 Cr", "op": "lt", "value_cr": 50},
            {"key": "lt_100", "label": "< ₹100 Cr", "op": "lt", "value_cr": 100},
            {"key": "lt_500", "label": "< ₹500 Cr", "op": "lt", "value_cr": 500},
            {"key": "lt_1000", "label": "< ₹1,000 Cr", "op": "lt", "value_cr": 1000},
            # Greater than
            {"key": "gt_10", "label": "> ₹10 Cr", "op": "gt", "value_cr": 10},
            {"key": "gt_50", "label": "> ₹50 Cr", "op": "gt", "value_cr": 50},
            {"key": "gt_100", "label": "> ₹100 Cr", "op": "gt", "value_cr": 100},
            {"key": "gt_500", "label": "> ₹500 Cr", "op": "gt", "value_cr": 500},
            {"key": "gt_1000", "label": "> ₹1,000 Cr", "op": "gt", "value_cr": 1000},
            {"key": "gt_5000", "label": "> ₹5,000 Cr", "op": "gt", "value_cr": 5000},
            {"key": "gt_20000", "label": "> ₹20,000 Cr", "op": "gt", "value_cr": 20000},
            # Ranges (between)
            {
                "key": "btw_10_100",
                "label": "> ₹10 Cr & < ₹100 Cr",
                "op": "between",
                "min_cr": 10,
                "max_cr": 100,
            },
            {
                "key": "btw_50_500",
                "label": "> ₹50 Cr & < ₹500 Cr",
                "op": "between",
                "min_cr": 50,
                "max_cr": 500,
            },
            {
                "key": "btw_100_500",
                "label": "> ₹100 Cr & < ₹500 Cr",
                "op": "between",
                "min_cr": 100,
                "max_cr": 500,
            },
            {
                "key": "btw_100_1000",
                "label": "> ₹100 Cr & < ₹1,000 Cr",
                "op": "between",
                "min_cr": 100,
                "max_cr": 1000,
            },
            {
                "key": "btw_500_1000",
                "label": "> ₹500 Cr & < ₹1,000 Cr",
                "op": "between",
                "min_cr": 500,
                "max_cr": 1000,
            },
            {
                "key": "btw_1000_5000",
                "label": "> ₹1,000 Cr & < ₹5,000 Cr",
                "op": "between",
                "min_cr": 1000,
                "max_cr": 5000,
            },
            {
                "key": "btw_5000_20000",
                "label": "> ₹5,000 Cr & < ₹20,000 Cr",
                "op": "between",
                "min_cr": 5000,
                "max_cr": 20000,
            },
            {
                "key": "btw_10000_50000",
                "label": "> ₹10,000 Cr & < ₹50,000 Cr",
                "op": "between",
                "min_cr": 10000,
                "max_cr": 50000,
            },
        ],
        "market_cap_unit": "INR Cr",
        "per_page_options": [20, 50, 100],
    }


@router.get("/results")
async def list_pattern_results(
    pattern: str = Query("consolidation"),
    timeframe: str = Query("15m"),
    market_cap_op: MarketCapOp = Query("any"),
    market_cap_value_cr: float | None = Query(None, description="Market cap in ₹ Cr"),
    market_cap_min_cr: float | None = Query(None),
    market_cap_max_cr: float | None = Query(None),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=100),
    sort_by: str = Query("score"),
    sort_dir: str = Query("desc"),
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
) -> dict[str, Any]:
    registry = get_pattern_registry()
    provider = registry.get(pattern)
    if provider is None or not provider.get_meta().is_active:
        raise HTTPException(status_code=404, detail=f"Unknown pattern: {pattern}")

    try:
        mcap_min, mcap_max = _resolve_mcap_bounds(
            market_cap_op, market_cap_value_cr, market_cap_min_cr, market_cap_max_cr
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    scanner = _scanner(session)
    if isinstance(provider, ConsolidationPatternProvider):
        bound = provider.bind(scanner)
    else:
        bound = provider

    payload = await bound.list_results(
        timeframe=timeframe.lower(),
        market_cap_min=mcap_min,
        market_cap_max=mcap_max,
        page=page,
        per_page=per_page,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )
    for row in payload["data"]:
        row["market_cap_display"] = format_market_cap(row.get("market_cap"))

    # Annotate wishlist membership for current user (best-effort)
    try:
        wish = WishlistService(session)
        user = await wish.resolve_user()
        ids = [uuid.UUID(r["equity_id"]) for r in payload["data"] if r.get("equity_id")]
        membership = await wish.membership_map(user, ids)
        for row in payload["data"]:
            wids = membership.get(row["equity_id"], [])
            row["in_wishlist"] = bool(wids)
            row["wishlist_ids"] = wids
    except PermissionError:
        for row in payload["data"]:
            row["in_wishlist"] = False
            row["wishlist_ids"] = []

    payload["pattern"] = pattern
    payload["timeframe"] = timeframe.lower()
    payload["market_cap_op"] = market_cap_op
    return payload


@router.get("/results/{equity_id}")
async def get_pattern_result(
    equity_id: uuid.UUID,
    pattern: str = Query("consolidation"),
    timeframe: str | None = Query(None),
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
) -> dict[str, Any]:
    registry = get_pattern_registry()
    provider = registry.get(pattern)
    if provider is None:
        raise HTTPException(status_code=404, detail=f"Unknown pattern: {pattern}")
    scanner = _scanner(session)
    bound = provider.bind(scanner) if isinstance(provider, ConsolidationPatternProvider) else provider
    detail = await bound.get_result(equity_id, timeframe)
    if not detail:
        equity = await scanner.universe.get_by_id(equity_id)
        if not equity:
            raise HTTPException(status_code=404, detail="Stock not found")
        return {
            "equity_id": str(equity.id),
            "symbol": equity.trading_symbol,
            "company_name": equity.company_name,
            "instrument_key": equity.instrument_key,
            "pattern_key": pattern,
            "freshness": "UNAVAILABLE",
            "score": None,
        }
    detail["market_cap_display"] = format_market_cap(detail.get("market_cap"))
    return detail
