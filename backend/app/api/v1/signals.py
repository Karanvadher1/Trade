from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import SignalResponse
from app.api.v1.trade_helpers import signal_to_dict
from app.container import create_services
from app.core.exceptions import SignalNotFoundError
from app.infrastructure.database.repositories.trade_repository import (
    TradeSetupRepository,
    TradeSignalRepository,
)
from app.infrastructure.database.session import get_db_session
from app.services.order_execution import OrderExecutionService

router = APIRouter(prefix="/signals", tags=["signals"])


async def _to_response(signal, setup_repo: TradeSetupRepository | None = None) -> SignalResponse:
    nifty_setup = None
    if setup_repo:
        nifty_setup = await setup_repo.get_by_id(signal.nifty_setup_id)
    data = signal_to_dict(signal, nifty_setup)
    return SignalResponse(**data)


@router.get("", response_model=list[SignalResponse])
async def list_signals(
    active_only: bool = False,
    session: AsyncSession = Depends(get_db_session),
):
    repo = TradeSignalRepository(session)
    setup_repo = TradeSetupRepository(session)
    if active_only:
        signals = await repo.get_active_signals()
    else:
        signals = await repo.get_triggered_signals()
    return [await _to_response(s, setup_repo) for s in signals]


@router.get("/{signal_id}", response_model=SignalResponse)
async def get_signal(signal_id: UUID, session: AsyncSession = Depends(get_db_session)):
    repo = TradeSignalRepository(session)
    setup_repo = TradeSetupRepository(session)
    signal = await repo.get_by_id(signal_id)
    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")
    return await _to_response(signal, setup_repo)


@router.post("/{signal_id}/ignore")
async def ignore_signal(signal_id: UUID, session: AsyncSession = Depends(get_db_session)):
    from app.infrastructure.database.repositories.audit_repository import AuditLogRepository
    from app.infrastructure.upstox.orders import UpstoxOrderService

    services = create_services()
    repo = TradeSignalRepository(session)
    service = OrderExecutionService(
        signal_repo=repo,
        setup_repo=TradeSetupRepository(session),
        order_service=services["order_service"],
        risk_manager=services["risk_manager"],
        audit_repo=AuditLogRepository(session),
        session=session,
    )
    try:
        await service.ignore_signal(signal_id)
    except SignalNotFoundError:
        raise HTTPException(status_code=404, detail="Signal not found")
    return {"status": "ignored", "signal_id": str(signal_id)}
