from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import Sr15mMarketLevelsResponse, SupportResistanceResponse
from app.config import get_settings
from app.infrastructure.database.session import get_db_session
from app.services.sr15m.service import SR15mService
from app.services.sr_level_service import SRLevelService

router = APIRouter(prefix="/support-resistance", tags=["support-resistance"])


def _sr15m_response(
    *,
    level_type: str,
    price: float,
    touch_count: int,
    volume_score: float,
    strength: float,
    label: str,
    calculation_version: str | None,
    active_from: datetime | None,
    active_until: datetime | None = None,
) -> SupportResistanceResponse:
    return SupportResistanceResponse(
        level_type=level_type,
        price=price,
        touch_count=touch_count,
        volume_score=volume_score,
        scope="local",
        strength=strength,
        label=label,
        source_data_timeframe="15m",
        calculation_version=calculation_version,
        active_from=active_from,
        active_until=active_until,
    )


@router.get("", response_model=list[SupportResistanceResponse])
async def get_support_resistance(
    symbol: str = "NIFTY",
    as_of: datetime | None = Query(
        None,
        description="ISO timestamp — return levels known at this time (no look-ahead)",
    ),
    scope: str | None = Query("global", description="global only (local S/R removed)"),
    session: AsyncSession = Depends(get_db_session),
):
    """Return persisted global S/R levels (30m monthly). Chart TFs do not recompute."""
    settings = get_settings()
    service = SRLevelService(session, symbol=symbol or settings.nifty_symbol)
    when = as_of
    if when is None:
        when = datetime.now(ZoneInfo(settings.timezone))
    elif when.tzinfo is None:
        when = when.replace(tzinfo=ZoneInfo(settings.timezone))

    levels = await service.get_active_levels(when, scope=scope or "global")
    return [
        SupportResistanceResponse(
            level_type=l.level_type.value,
            price=float(l.price),
            touch_count=l.touch_count,
            volume_score=float(l.volume_score),
            scope=l.scope.value,
            strength=float(l.strength),
            label=l.chart_label,
            source_data_timeframe=l.source_data_timeframe,
            calculation_version=l.calculation_version,
            active_from=l.active_from,
            active_until=l.active_until,
        )
        for l in levels
    ]


@router.get("/15m/levels", response_model=list[SupportResistanceResponse])
async def get_support_resistance_15m_levels(
    force_refresh: bool = Query(False),
    session: AsyncSession = Depends(get_db_session),
):
    """All active 15m S/R levels for chart overlay (any chart timeframe).

    Levels are always computed from 15m candles; nearby/overlapping candidates
    are merged into zones before persist. Chart TF only affects candle display.

    Reads persisted levels by default (scheduler refreshes). Pass
    force_refresh=true to recompute now.
    """
    settings = get_settings()
    if not settings.sr15m_enabled:
        return []

    service = SR15mService(session, symbol=settings.nifty_symbol)
    version = service._version_for_today()

    def _from_computed(levels) -> list[SupportResistanceResponse]:
        out: list[SupportResistanceResponse] = []
        for l in levels:
            if l.status.value in ("broken", "archived"):
                continue
            is_sup = l.is_support
            out.append(
                _sr15m_response(
                    level_type="support" if is_sup else "resistance",
                    price=float(l.price),
                    touch_count=l.touch_count,
                    volume_score=float(l.volume_score),
                    strength=float(l.strength_score),
                    label="15S" if is_sup else "15R",
                    calculation_version=version,
                    active_from=l.first_detected_at,
                )
            )
        return out

    if force_refresh:
        levels = await service.refresh(force=True)
        await session.commit()
        return _from_computed(levels)

    # Fast path for chart: DB only (no heavy aggregate/recompute per poll).
    from app.core.domain.enums import LevelScope
    from app.infrastructure.database.repositories.support_resistance_repository import (
        SupportResistanceRepository,
    )

    repo = SupportResistanceRepository(session)
    rows = await repo.get_levels_for_version(settings.nifty_symbol, version)
    if not rows:
        # First load of the day — compute once, then serve from DB.
        levels = await service.refresh(force=True)
        await session.commit()
        return _from_computed(levels)

    return [
        _sr15m_response(
            level_type=(
                r.level_type.value
                if hasattr(r.level_type, "value")
                else str(r.level_type)
            ),
            price=float(r.price),
            touch_count=r.touch_count,
            volume_score=float(r.volume_score),
            strength=float(r.strength) if r.strength is not None else 0.0,
            label=(
                "15S" if "support" in str(r.level_type).lower() else "15R"
            ),
            calculation_version=r.calculation_version,
            active_from=r.active_from,
            active_until=r.active_until,
        )
        for r in rows
        if (r.scope == LevelScope.LOCAL or str(r.scope) == "local")
    ]


@router.get("/15m", response_model=Sr15mMarketLevelsResponse)
async def get_support_resistance_15m(
    current_price: float | None = Query(
        None,
        description="NIFTY LTP — if omitted, uses last closed 15m close",
    ),
    force_refresh: bool = Query(False, description="Recompute even if 15m bar unchanged"),
    session: AsyncSession = Depends(get_db_session),
):
    """Nearest strong 15m supports/resistances for the current price.

    Parallel to monthly 30m global S/R — does not replace GET /support-resistance.
    """
    settings = get_settings()
    if not settings.sr15m_enabled:
        return Sr15mMarketLevelsResponse(current_price=float(current_price or 0))

    service = SR15mService(session, symbol=settings.nifty_symbol)
    levels = await service.refresh(force=force_refresh)

    price = current_price
    if price is None or price <= 0:
        candles = await service._load_15m_candles()
        price = float(candles[-1].close) if candles else 0.0

    snap = service._calculator.nearest_snapshot(levels, Decimal(str(price)))
    return Sr15mMarketLevelsResponse(**snap)


@router.post("/15m/refresh")
async def refresh_support_resistance_15m(
    session: AsyncSession = Depends(get_db_session),
):
    """Force a 15m S/R recompute + persist (also run by the scheduler)."""
    settings = get_settings()
    if not settings.sr15m_enabled:
        return {"ok": False, "reason": "sr15m_disabled"}
    service = SR15mService(session, symbol=settings.nifty_symbol)
    levels = await service.refresh(force=True)
    await session.commit()
    return {
        "ok": True,
        "supports": sum(1 for l in levels if l.is_support),
        "resistances": sum(1 for l in levels if l.is_resistance),
        "total": len(levels),
    }
