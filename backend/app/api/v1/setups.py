from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import SetupResponse
from app.infrastructure.database.repositories.trade_repository import TradeSetupRepository
from app.infrastructure.database.session import get_db_session

router = APIRouter(prefix="/setups", tags=["setups"])


def _to_response(setup) -> SetupResponse:
    return SetupResponse(
        id=setup.id,
        direction=setup.direction.value,
        asset_type=setup.asset_type.value,
        symbol=setup.symbol,
        timeframe=setup.timeframe,
        setup_high=float(setup.setup_high),
        setup_low=float(setup.setup_low),
        candle_count=setup.candle_count,
        status=setup.status.value,
        detected_at=setup.detected_at,
    )


@router.get("/active", response_model=list[SetupResponse])
async def get_active_setups(
    timeframe: str | None = None,
    session: AsyncSession = Depends(get_db_session),
):
    repo = TradeSetupRepository(session)
    setups = await repo.get_active_setups(timeframe)
    return [_to_response(s) for s in setups]


@router.get("/pending", response_model=list[SetupResponse])
async def get_pending_setups(
    timeframe: str | None = None,
    session: AsyncSession = Depends(get_db_session),
):
    repo = TradeSetupRepository(session)
    setups = await repo.get_pending_setups(timeframe)
    return [_to_response(s) for s in setups]
