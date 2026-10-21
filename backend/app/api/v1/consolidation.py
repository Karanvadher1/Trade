"""Consolidation Scanner REST API — isolated from NIFTY trading routes."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.container import create_services
from app.dependencies.upstox_token import ensure_upstox_token
from app.infrastructure.database.session import get_db_session
from app.services.consolidation.categories import format_market_cap
from app.services.consolidation.defaults import (
    DEFAULT_MARKET_CAP_CATEGORIES,
    SUPPORTED_TIMEFRAMES,
    ConsolidationConfig,
)
from app.services.consolidation.scanner_service import ConsolidationScannerService

router = APIRouter(prefix="/consolidation", tags=["consolidation-scanner"])


def _config_from_settings() -> ConsolidationConfig:
    s = get_settings()
    return ConsolidationConfig(
        default_timeframe=s.consolidation_default_timeframe,
        lookback_candles=s.consolidation_lookback_candles,
        atr_period=s.consolidation_atr_period,
        minimum_score=s.consolidation_minimum_score,
        minimum_support_touches=s.consolidation_min_support_touches,
        minimum_resistance_touches=s.consolidation_min_resistance_touches,
        minimum_duration_candles=s.consolidation_min_duration_candles,
        scan_batch_size=s.consolidation_scan_batch_size,
        candle_fetch_pause_ms=s.consolidation_candle_pause_ms,
        fundamentals_refresh_days=s.consolidation_fundamentals_refresh_days,
    )


def _scanner(session: AsyncSession) -> ConsolidationScannerService:
    services = create_services()
    return ConsolidationScannerService(
        session,
        services["market_data"],
        services["upstox_client"],
        _config_from_settings(),
    )


class SyncResponse(BaseModel):
    upserted: int = 0
    deactivated: int = 0
    active: int = 0


class ScanResponse(BaseModel):
    scanned: int
    consolidating: int
    errors: int
    timeframe: str


@router.get("/filters")
async def get_filters(_: bool = Depends(ensure_upstox_token)) -> dict[str, Any]:
    cfg = _config_from_settings()
    return {
        "timeframes": list(SUPPORTED_TIMEFRAMES),
        "default_timeframe": cfg.default_timeframe,
        "score_presets": [70, 80, 90],
        "minimum_score": cfg.minimum_score,
        "market_cap_categories": [
            {
                "name": c.name,
                "min_inr": c.min_inr,
                "max_inr": c.max_inr,
            }
            for c in DEFAULT_MARKET_CAP_CATEGORIES
        ],
        "duration_presets_minutes": [30, 60, 120, 240, 375],
        "sort_fields": [
            "score",
            "market_cap",
            "current_price",
            "range_width_percent",
            "duration_minutes",
            "avg_volume",
            "support_distance",
            "resistance_distance",
            "detected_at",
        ],
        "pressure_options": ["neutral", "bullish_pressure", "bearish_pressure"],
        "per_page_options": [20, 50, 100],
    }


@router.get("/stocks")
async def list_stocks(
    timeframe: str | None = Query(None),
    min_score: float | None = Query(None),
    max_score: float | None = Query(None),
    consolidating_only: bool = Query(True),
    market_cap_min: float | None = Query(None),
    market_cap_max: float | None = Query(None),
    market_cap_category: str | None = Query(None),
    min_duration_minutes: int | None = Query(None),
    min_range_width: float | None = Query(None),
    max_range_width: float | None = Query(None),
    min_avg_volume: float | None = Query(None),
    min_traded_value: float | None = Query(None),
    pressure: str | None = Query(None),
    sort_by: str = Query("score"),
    sort_dir: str = Query("desc"),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
) -> dict[str, Any]:
    scanner = _scanner(session)
    payload = await scanner.results.list_results(
        timeframe=timeframe,
        min_score=min_score,
        max_score=max_score,
        consolidating_only=consolidating_only,
        market_cap_min=market_cap_min,
        market_cap_max=market_cap_max,
        market_cap_category=market_cap_category,
        min_duration_minutes=min_duration_minutes,
        min_range_width=min_range_width,
        max_range_width=max_range_width,
        min_avg_volume=min_avg_volume,
        min_traded_value=min_traded_value,
        pressure=pressure,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        per_page=per_page,
    )
    for row in payload["data"]:
        row["market_cap_display"] = format_market_cap(row.get("market_cap"))
    return payload


@router.get("/stocks/{equity_id}")
async def get_stock(
    equity_id: uuid.UUID,
    timeframe: str | None = Query(None),
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
) -> dict[str, Any]:
    scanner = _scanner(session)
    detail = await scanner.results.get_detail(equity_id, timeframe)
    if not detail:
        equity = await scanner.universe.get_by_id(equity_id)
        if not equity:
            raise HTTPException(status_code=404, detail="Stock not found")
        return {
            "equity_id": str(equity.id),
            "symbol": equity.trading_symbol,
            "company_name": equity.company_name,
            "instrument_key": equity.instrument_key,
            "isin": equity.isin,
            "freshness": "UNAVAILABLE",
            "score": None,
        }
    detail["market_cap_display"] = format_market_cap(detail.get("market_cap"))
    return detail


@router.get("/stocks/{equity_id}/chart")
async def get_stock_chart(
    equity_id: uuid.UUID,
    timeframe: str = Query("15m"),
    limit: int = Query(120, ge=20, le=500),
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
) -> dict[str, Any]:
    scanner = _scanner(session)
    return await scanner.get_chart(equity_id, timeframe.lower(), limit=limit)


@router.get("/stocks/{equity_id}/quote")
async def get_stock_quote(
    equity_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
) -> dict[str, Any]:
    scanner = _scanner(session)
    equity = await scanner.universe.get_by_id(equity_id)
    if not equity:
        raise HTTPException(status_code=404, detail="Stock not found")
    quote = await scanner.quote(equity.instrument_key)
    if not quote:
        raise HTTPException(status_code=503, detail="Quote unavailable")
    return quote


@router.get("/stocks/{equity_id}/trade-info")
async def get_stock_trade_info(
    equity_id: uuid.UUID,
    force: bool = Query(False),
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
) -> dict[str, Any]:
    """Fetch NSE GetQuoteApi tradeInfo, persist snapshot, return display fields."""
    scanner = _scanner(session)
    equity = await scanner.universe.get_by_id(equity_id)
    if not equity:
        raise HTTPException(status_code=404, detail="Stock not found")
    try:
        info = await scanner.trade_info.get_or_refresh(equity, force=force)
    except Exception as exc:
        cached = await scanner.trade_info.get_cached(equity_id)
        if cached is not None:
            fallback = scanner.trade_info.model_to_info(cached, equity.trading_symbol)
            payload = fallback.to_api_dict()
            payload["stale"] = True
            payload["error"] = str(exc)
            return payload
        raise HTTPException(status_code=503, detail=f"NSE trade info unavailable: {exc}") from exc
    await session.commit()
    payload = info.to_api_dict()
    payload["stale"] = False
    return payload


@router.post("/sync-universe", response_model=SyncResponse)
async def sync_universe(
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
) -> SyncResponse:
    scanner = _scanner(session)
    stats = await scanner.sync_universe()
    await session.commit()
    return SyncResponse(**stats)


@router.post("/scan", response_model=ScanResponse)
async def run_scan(
    timeframe: str | None = Query(None),
    batch_size: int | None = Query(None, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
) -> ScanResponse:
    settings = get_settings()
    if not settings.consolidation_enabled:
        raise HTTPException(status_code=503, detail="Consolidation scanner disabled")
    scanner = _scanner(session)
    stats = await scanner.scan_batch(timeframe=timeframe, batch_size=batch_size)
    await session.commit()
    return ScanResponse(**stats)


@router.post("/refresh-fundamentals")
async def refresh_fundamentals(
    limit: int = Query(20, ge=1, le=100),
    force: bool = Query(False),
    session: AsyncSession = Depends(get_db_session),
    _: bool = Depends(ensure_upstox_token),
) -> dict[str, int]:
    scanner = _scanner(session)
    equities = await scanner.universe.list_active(limit=limit)
    count = await scanner.market_cap.refresh_batch(equities, force=force, max_items=limit)
    await session.commit()
    return {"refreshed": count}
