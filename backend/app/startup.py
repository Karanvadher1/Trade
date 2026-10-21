import asyncio
import logging
from datetime import datetime
from decimal import Decimal

from app.api.websocket import alerts_ws
from app.live.monitor_handlers import create_monitor_broadcast_handler
from app.app_state import AppState
from app.config import get_settings
from app.container import create_services, get_filter_registry, get_notification_channels
from app.infrastructure.database.repositories.audit_repository import NotificationRepository
from app.infrastructure.database.repositories.candle_repository import (
    CandleRepository,
    OptionCandleRepository,
)
from app.infrastructure.database.repositories.support_resistance_repository import (
    SupportResistanceRepository,
)
from app.infrastructure.database.repositories.trade_repository import (
    TradeSetupRepository,
    TradeSignalRepository,
)
from app.infrastructure.database.session import async_session_factory
from app.infrastructure.upstox.websocket_feed import UpstoxWebSocketFeed
from app.infrastructure.upstox.portfolio_stream_feed import UpstoxPortfolioStreamFeed
from app.services.portfolio_stream_handler import process_portfolio_message
from app.services.alert_engine import AlertEngine
from app.services.market_monitor import MarketMonitorService
from app.services.option_selector import OptionSelectorService
from app.services.strategy_engine import StrategyEngine
from app.services.strategy_timeframe import get_algo_timeframe
from app.services.trading_mode import is_paper_trading
from app.services.support_resistance import SupportResistanceEngine
from app.services.token_service import TokenService

logger = logging.getLogger(__name__)


async def create_strategy_engine(session) -> StrategyEngine:
    settings = get_settings()
    services = create_services()
    primary = services["primary_underlying"]

    candle_repo = CandleRepository(session)
    option_candle_repo = OptionCandleRepository(session)
    setup_repo = TradeSetupRepository(session)
    signal_repo = TradeSignalRepository(session)
    sr_repo = SupportResistanceRepository(session)
    sr_engine = SupportResistanceEngine(sr_repo, symbol=primary.symbol)
    option_selector: OptionSelectorService = services["option_selector"]

    algo_tf = get_algo_timeframe()
    return StrategyEngine(
        candle_repo=candle_repo,
        option_candle_repo=option_candle_repo,
        setup_repo=setup_repo,
        signal_repo=signal_repo,
        sr_engine=sr_engine,
        option_selector=option_selector,
        timeframe=algo_tf,
        ce_itm_depth=settings.default_ce_itm_depth,
        pe_itm_depth=settings.default_pe_itm_depth,
        underlying=primary,
    )


async def start_market_services(state: AppState, restart: bool = False) -> None:
    settings = get_settings()
    services = create_services()

    if restart and state.market_session is not None:
        await state.market_session.close()
        state.market_session = None

    session = async_session_factory()
    state.market_session = session
    strategy_engine = await create_strategy_engine(session)
    await strategy_engine.hydrate_from_db()

    from app.services.candle_service import CandleService
    from app.services.setup_scanner import reconcile_pending_setups

    algo_tf = get_algo_timeframe()
    candle_service = CandleService(CandleRepository(session), services["market_data"])
    primary = services["primary_underlying"]
    session_candles = await candle_service.get_candles(primary.symbol, algo_tf)
    setup_repo = TradeSetupRepository(session)
    boot_confirmed = await reconcile_pending_setups(setup_repo, session_candles, algo_tf)
    await session.commit()
    for setup in boot_confirmed:
        if setup.direction.value == "CE":
            strategy_engine._state.nifty_ce_setup = setup
            strategy_engine._state.nifty_ce_confirmed = True
        else:
            strategy_engine._state.nifty_pe_setup = setup
            strategy_engine._state.nifty_pe_confirmed = True

    from app.services.strategy_engine_hub import StrategyEngineHub

    engine_hub = StrategyEngineHub(services["underlying_registry"])
    engine_hub.register(primary, strategy_engine)
    state.strategy_engine_hub = engine_hub

    alert_engine = AlertEngine(
        risk_manager=services["risk_manager"],
        filter_registry=get_filter_registry(),
        notification_repo=NotificationRepository(session),
        notification_channels=get_notification_channels(),
    )
    alert_engine.on_broadcast(alerts_ws.broadcast_alert)
    state.alert_engine = alert_engine

    algo_tf = get_algo_timeframe()
    monitor = MarketMonitorService(
        market_data=services["market_data"],
        strategy_engine=strategy_engine,
        alert_engine=alert_engine,
        option_resolver=services["option_resolver"],
        timeframe=algo_tf,
        db_session=session,
    )

    monitor.on_update(create_monitor_broadcast_handler(session, alert_engine))
    state.market_monitor = monitor

    use_ws = settings.use_websocket_feed and bool(services["upstox_client"]._access_token)

    if use_ws:
        ws_feed = UpstoxWebSocketFeed(
            services["upstox_client"],
            monitor.on_ws_tick,
            on_connect=monitor.on_ws_connect,
        )
        keys = [settings.nifty_instrument_key]
        try:
            from app.infrastructure.upstox.market_data import resolve_quote

            quotes = await services["market_data"].get_quote([settings.nifty_instrument_key])
            nifty_quote = resolve_quote(quotes, settings.nifty_instrument_key)
            if nifty_quote:
                monitor._latest_nifty = nifty_quote.ltp
                await monitor._refresh_itm_options(nifty_quote.ltp)
                keys = monitor._instrument_keys()
        except Exception as exc:
            logger.debug("Startup ITM resolve skipped: %s", exc)
            if monitor._latest_nifty > 0:
                monitor._bootstrap_itm_options_offline(monitor._latest_nifty)
                keys = monitor._instrument_keys()
        ws_feed.set_instruments(keys)
        monitor._ws_feed = ws_feed
        state.ws_feed_task = asyncio.create_task(ws_feed.start())
        logger.info("WebSocket V3 feed started (tick-by-tick live data)")

    use_portfolio = (
        settings.use_portfolio_stream
        and bool(services["upstox_client"]._access_token)
        and not is_paper_trading()
    )
    if use_portfolio:
        portfolio_feed = UpstoxPortfolioStreamFeed(
            services["upstox_client"],
            process_portfolio_message,
        )
        state.portfolio_feed_task = asyncio.create_task(portfolio_feed.start())
        logger.info("Portfolio stream feed started (orders, positions, holdings)")

    state.monitor_task = asyncio.create_task(monitor.start())
    logger.info(
        "Market monitor started (mode=%s)",
        "websocket" if use_ws else "rest-fallback",
    )

    # Dashboard option chain often loads before contracts are ready — warm when spot appears.
    async def _deferred_chain_warm() -> None:
        for _ in range(20):
            if monitor._latest_nifty > 0:
                await monitor.warm_option_chain()
                return
            await asyncio.sleep(1.0)
        logger.warning("Deferred option-chain warm skipped — NIFTY spot never arrived")

    monitor._chain_warm_task = asyncio.create_task(_deferred_chain_warm())

    if restart:
        logger.info("Market services restarted after authentication")


async def initialize_app(state: AppState) -> None:
    settings = get_settings()
    services = create_services()

    async with async_session_factory() as session:
        try:
            from app.api.v1.settings import load_persisted_settings

            await load_persisted_settings(session)
        except Exception as exc:
            logger.warning("Startup settings load skipped: %s", exc)

        token_service = TokenService(services["upstox_auth"], services["upstox_client"], session)
        authenticated = await token_service.initialize(session)
        state.token_service = token_service

        if authenticated:
            logger.info("Upstox authenticated — starting market services")
            await start_market_services(state)
        elif is_paper_trading():
            logger.info(
                "Paper trading mode without Upstox token — mock quotes until you authenticate"
            )
            await start_market_services(state)
        else:
            logger.warning(
                "Not authenticated. Add UPSTOX_ACCESS_TOKEN to .env or visit /api/v1/auth/upstox"
            )
