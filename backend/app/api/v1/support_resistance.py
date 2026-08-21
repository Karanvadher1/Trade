from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import SupportResistanceResponse
from app.core.domain.entities.candle import Candle
from app.infrastructure.database.repositories.candle_repository import CandleRepository
from app.infrastructure.database.repositories.support_resistance_repository import (
    SupportResistanceRepository,
)
from app.infrastructure.database.session import get_db_session
from app.services.candle_service import ChartCandlePoint, CandleService
from app.services.support_resistance import SupportResistanceEngine

router = APIRouter(prefix="/support-resistance", tags=["support-resistance"])

SR_TIMEFRAME = "3m"


def _chart_point_to_candle(point: ChartCandlePoint, symbol: str, timeframe: str) -> Candle:
    ts = datetime.fromisoformat(point.timestamp.replace("Z", "+00:00"))
    if ts.tzinfo is not None:
        ts = ts.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    return Candle(
        symbol=symbol,
        timeframe=timeframe,
        timestamp=ts,
        open=Decimal(str(point.open)),
        high=Decimal(str(point.high)),
        low=Decimal(str(point.low)),
        close=Decimal(str(point.close)),
        volume=point.volume,
    )


@router.get("", response_model=list[SupportResistanceResponse])
async def get_support_resistance(
    symbol: str = "NIFTY",
    session: AsyncSession = Depends(get_db_session),
):
    from app.container import create_services

    candle_repo = CandleRepository(session)
    sr_repo = SupportResistanceRepository(session)
    engine = SupportResistanceEngine(sr_repo)
    candle_service = CandleService(candle_repo, create_services()["market_data"])

    chart = await candle_service.get_dual_chart(symbol, SR_TIMEFRAME)
    candles = [
        _chart_point_to_candle(point, symbol, SR_TIMEFRAME) for point in chart.candles
    ]
    if len(candles) < 5:
        return []

    levels = await engine.compute_and_persist(candles)

    return [
        SupportResistanceResponse(
            level_type=l.level_type.value,
            price=float(l.price),
            touch_count=l.touch_count,
            volume_score=float(l.volume_score),
        )
        for l in levels
    ]
