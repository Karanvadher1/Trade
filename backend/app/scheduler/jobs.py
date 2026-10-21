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
        # Keep NIFTY 1m DB continuous — heal gaps from Upstox during market hours.
        scheduler.add_job(
            sync_nifty_1m_candles,
            "interval",
            minutes=5,
            id="sync_nifty_1m",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # Global S/R: 1st of month 08:00 IST — previous completed month (30m)
        scheduler.add_job(
            calculate_global_sr_monthly,
            "cron",
            day=1,
            hour=8,
            minute=0,
            id="sr_global_monthly",
            replace_existing=True,
        )
        # 15m live S/R — check each minute for a newly closed 15m bar
        scheduler.add_job(
            refresh_sr15m_levels,
            "interval",
            minutes=1,
            id="sr15m_refresh",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # Consolidation scanner (isolated) — equity universe + batched scans
        if settings.consolidation_enabled:
            scheduler.add_job(
                sync_equity_universe,
                "cron",
                hour=settings.consolidation_universe_sync_hour,
                minute=5,
                id="consolidation_universe_sync",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
            scheduler.add_job(
                run_consolidation_scan_batch,
                "interval",
                minutes=settings.consolidation_scan_interval_minutes,
                id="consolidation_scan_batch",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
            scheduler.add_job(
                refresh_consolidation_fundamentals,
                "cron",
                day=1,
                hour=7,
                minute=30,
                id="consolidation_fundamentals_quarterly",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )

    return scheduler


async def sync_equity_universe() -> None:
    """Daily NSE EQ instrument master sync for consolidation scanner."""
    from app.config import get_settings
    from app.container import create_services
    from app.infrastructure.database.session import async_session_factory
    from app.services.consolidation.defaults import ConsolidationConfig
    from app.services.consolidation.scanner_service import ConsolidationScannerService

    settings = get_settings()
    if not settings.consolidation_enabled:
        return
    services = create_services()
    cfg = ConsolidationConfig(
        scan_batch_size=settings.consolidation_scan_batch_size,
        candle_fetch_pause_ms=settings.consolidation_candle_pause_ms,
        fundamentals_refresh_days=settings.consolidation_fundamentals_refresh_days,
    )
    async with async_session_factory() as session:
        scanner = ConsolidationScannerService(
            session, services["market_data"], services["upstox_client"], cfg
        )
        stats = await scanner.sync_universe()
        await session.commit()
    logger.info("Consolidation equity universe sync %s", stats)


async def run_consolidation_scan_batch() -> None:
    """Rotate through EQ universe and refresh consolidation results for default TF."""
    from app.config import get_settings
    from app.container import create_services
    from app.infrastructure.database.session import async_session_factory
    from app.services.consolidation.defaults import ConsolidationConfig
    from app.services.consolidation.scanner_service import ConsolidationScannerService
    from app.services.market_session import is_market_open_now

    settings = get_settings()
    if not settings.consolidation_enabled:
        return
    if not is_market_open_now():
        return

    services = create_services()
    cfg = ConsolidationConfig(
        default_timeframe=settings.consolidation_default_timeframe,
        lookback_candles=settings.consolidation_lookback_candles,
        atr_period=settings.consolidation_atr_period,
        minimum_score=settings.consolidation_minimum_score,
        minimum_support_touches=settings.consolidation_min_support_touches,
        minimum_resistance_touches=settings.consolidation_min_resistance_touches,
        minimum_duration_candles=settings.consolidation_min_duration_candles,
        scan_batch_size=settings.consolidation_scan_batch_size,
        candle_fetch_pause_ms=settings.consolidation_candle_pause_ms,
        fundamentals_refresh_days=settings.consolidation_fundamentals_refresh_days,
    )
    async with async_session_factory() as session:
        scanner = ConsolidationScannerService(
            session, services["market_data"], services["upstox_client"], cfg
        )
        stats = await scanner.scan_batch(timeframe=settings.consolidation_default_timeframe)
        await session.commit()
    logger.info("Consolidation scan batch %s", stats)


async def refresh_consolidation_fundamentals() -> None:
    """Sparse fundamentals refresh (monthly cron; provider data is ~quarterly)."""
    from app.config import get_settings
    from app.container import create_services
    from app.infrastructure.database.session import async_session_factory
    from app.services.consolidation.defaults import ConsolidationConfig
    from app.services.consolidation.scanner_service import ConsolidationScannerService

    settings = get_settings()
    if not settings.consolidation_enabled:
        return
    services = create_services()
    cfg = ConsolidationConfig(
        fundamentals_refresh_days=settings.consolidation_fundamentals_refresh_days,
        scan_batch_size=settings.consolidation_scan_batch_size,
    )
    async with async_session_factory() as session:
        scanner = ConsolidationScannerService(
            session, services["market_data"], services["upstox_client"], cfg
        )
        equities = await scanner.universe.list_active(limit=40)
        count = await scanner.market_cap.refresh_batch(equities, force=False, max_items=40)
        await session.commit()
    logger.info("Consolidation fundamentals refreshed=%d", count)


async def sync_nifty_1m_candles() -> None:
    """Periodic Upsert of NIFTY 1m bars so chart/strategy gaps cannot linger."""
    from app.app_state import get_app_state
    from app.infrastructure.database.repositories.candle_repository import CandleRepository
    from app.infrastructure.database.session import async_session_factory
    from app.services.candle_sync_service import CandleSyncService
    from app.services.market_session import is_market_open_now

    if not is_market_open_now():
        return

    state = get_app_state()
    market_data = None
    if state and state.market_monitor:
        market_data = state.market_monitor._market_data
    if market_data is None:
        from app.container import create_services

        market_data = create_services()["market_data"]

    async with async_session_factory() as session:
        sync = CandleSyncService(CandleRepository(session), market_data)
        # Full dual-session upsert is authoritative; also heals holes.
        count = await sync.sync_dual_session_1m()
        await session.commit()
    logger.info("Scheduled NIFTY 1m sync wrote/updated %d candle row(s)", count)


async def calculate_global_sr_monthly() -> None:
    from app.config import get_settings
    from app.infrastructure.database.session import async_session_factory
    from app.services.sr_level_service import SRLevelService

    settings = get_settings()
    async with async_session_factory() as session:
        service = SRLevelService(session, symbol=settings.nifty_symbol)
        levels = await service.calculate_previous_global_month()
        await session.commit()
    logger.info("Global S/R monthly job wrote %d level(s)", len(levels) if levels else 0)


async def refresh_sr15m_levels() -> None:
    """Incremental 15m S/R update after each newly closed 15m candle."""
    from app.config import get_settings
    from app.infrastructure.database.session import async_session_factory
    from app.services.market_session import is_market_open_now
    from app.services.sr15m.service import SR15mService

    settings = get_settings()
    if not settings.sr15m_enabled:
        return
    if not is_market_open_now():
        return

    async with async_session_factory() as session:
        service = SR15mService(session, symbol=settings.nifty_symbol)
        levels = await service.refresh(force=False)
        await session.commit()
    if levels:
        logger.info(
            "SR15m refresh symbol=%s levels=%d (supports=%d resistances=%d)",
            settings.nifty_symbol,
            len(levels),
            sum(1 for l in levels if l.is_support),
            sum(1 for l in levels if l.is_resistance),
        )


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
