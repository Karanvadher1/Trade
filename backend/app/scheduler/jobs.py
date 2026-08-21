import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.config import get_settings

logger = logging.getLogger(__name__)


def create_scheduler() -> AsyncIOScheduler:
    settings = get_settings()
    scheduler = AsyncIOScheduler(timezone=settings.timezone)

    if settings.scheduler_enabled:
        scheduler.add_job(refresh_upstox_token, "interval", hours=12, id="refresh_token")
        scheduler.add_job(expire_stale_setups, "interval", minutes=1, id="expire_setups")
        scheduler.add_job(expire_stale_signals, "interval", minutes=1, id="expire_signals")
        scheduler.add_job(daily_risk_reset, "cron", hour=0, minute=0, id="daily_reset")

    return scheduler


async def refresh_upstox_token() -> None:
    from app.app_state import get_app_state
    from app.infrastructure.database.session import async_session_factory

    state = get_app_state()
    if not state or not state.token_service:
        logger.debug("Token refresh skipped — no token service")
        return

    async with async_session_factory() as session:
        state.token_service._session = session
        refreshed = await state.token_service.refresh_token_if_needed()
        if refreshed:
            await state.restart_market_monitor()
        logger.info("Token refresh job completed (refreshed=%s)", refreshed)


async def expire_stale_setups() -> None:
    from datetime import datetime

    from app.app_state import get_app_state
    from app.infrastructure.database.repositories.trade_repository import TradeSetupRepository
    from app.infrastructure.database.session import async_session_factory

    now = datetime.utcnow()
    async with async_session_factory() as session:
        repo = TradeSetupRepository(session)
        expired = await repo.expire_due_setups(now)
        await session.commit()

    state = get_app_state()
    if state and state.market_monitor:
        engine = state.market_monitor._strategy_engine
        for setup in expired:
            engine.clear_expired_setup(setup)

    if expired:
        logger.info("Expired %d stale trade setup(s)", len(expired))


async def expire_stale_signals() -> None:
    from datetime import datetime, timedelta, timezone

    from app.core.domain.enums import SignalStatus
    from app.infrastructure.database.models import TradeSignalModel
    from app.infrastructure.database.session import async_session_factory
    from sqlalchemy import select

    cutoff = datetime.now(timezone.utc) - timedelta(hours=2)
    async with async_session_factory() as session:
        result = await session.execute(
            select(TradeSignalModel).where(
                TradeSignalModel.status == SignalStatus.ACTIVE.value,
                TradeSignalModel.triggered_at < cutoff,
            )
        )
        stale = result.scalars().all()
        for model in stale:
            model.status = SignalStatus.EXPIRED.value
        await session.commit()
    if stale:
        logger.info("Expired %d stale active signal(s)", len(stale))


async def daily_risk_reset() -> None:
    from app.container import create_services
    from app.services.account_day import reset_account_day_snapshot

    services = create_services()
    services["risk_manager"].reset_daily()
    reset_account_day_snapshot()
    logger.info("Daily risk counters reset")
