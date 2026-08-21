import asyncio
from datetime import datetime

from fastapi import APIRouter, Depends

from app.dependencies.upstox_token import ensure_upstox_token
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import MarketOverviewResponse, MarketQuoteResponse, OptionInfoResponse
from app.config import get_settings
from app.container import create_services
from app.infrastructure.database.session import get_db_session
from app.infrastructure.upstox.market_data import UpstoxMarketDataService
from app.services.option_resolver import OptionResolverService

router = APIRouter(
    prefix="/market",
    tags=["market"],
    dependencies=[Depends(ensure_upstox_token)],
)

_last_market_overview: MarketOverviewResponse | None = None


def _activate_chart(timeframe: str, chart_split) -> None:
    from app.app_state import get_app_state

    state = get_app_state()
    monitor = state.market_monitor if state else None
    if monitor:
        monitor.set_active_chart_timeframe(timeframe)
        if chart_split.market_open and chart_split.live:
            asyncio.create_task(monitor.emit_forming_tick(timeframe))


@router.get("/nifty", response_model=MarketQuoteResponse)
async def get_nifty_quote():
    services = create_services()
    market_data: UpstoxMarketDataService = services["market_data"]
    settings = get_settings()
    from app.infrastructure.upstox.market_data import resolve_quote

    quotes = await market_data.get_quote([settings.nifty_instrument_key])
    quote = resolve_quote(quotes, settings.nifty_instrument_key)
    if not quote:
        from fastapi import HTTPException
        raise HTTPException(status_code=502, detail="NIFTY quote unavailable")
    return MarketQuoteResponse(
        symbol="NIFTY",
        ltp=float(quote.ltp),
        open=float(quote.open),
        high=float(quote.high),
        low=float(quote.low),
        close=float(quote.close),
        volume=quote.volume,
        timestamp=quote.timestamp,
    )


def _monitor_market_snapshot(monitor) -> MarketOverviewResponse | None:
    """Serve live prices from the in-memory monitor (WebSocket / poll cache)."""
    from app.infrastructure.upstox.market_data import normalize_instrument_key

    from app.config import get_settings

    nifty = monitor.latest_nifty
    if nifty <= 0:
        nifty_key = normalize_instrument_key(get_settings().nifty_instrument_key)
        live_nifty = monitor._live_ltps.get(nifty_key)
        if live_nifty is not None and live_nifty > 0:
            nifty = live_nifty
    if nifty <= 0:
        return None

    ce = monitor.strategy_engine._current_ce
    pe = monitor.strategy_engine._current_pe
    if not ce or not pe:
        monitor.ensure_offline_options(nifty)
        ce = monitor.strategy_engine._current_ce
        pe = monitor.strategy_engine._current_pe
    if not ce or not pe:
        return None

    def option_ltp(opt) -> float:
        key = normalize_instrument_key(opt.instrument_key)
        live = monitor._live_ltps.get(key)
        return float(live if live is not None else opt.premium)

    nifty_f = float(nifty)
    ts = datetime.utcnow()
    return MarketOverviewResponse(
        nifty=MarketQuoteResponse(
            symbol="NIFTY",
            ltp=nifty_f,
            open=nifty_f,
            high=nifty_f,
            low=nifty_f,
            close=nifty_f,
            volume=0,
            timestamp=ts,
        ),
        ce_option=OptionInfoResponse(
            instrument_key=ce.instrument_key,
            option_symbol=ce.option_symbol,
            option_type="CE",
            strike_price=float(ce.strike_price),
            premium=option_ltp(ce),
            lot_size=ce.lot_size,
        ),
        pe_option=OptionInfoResponse(
            instrument_key=pe.instrument_key,
            option_symbol=pe.option_symbol,
            option_type="PE",
            strike_price=float(pe.strike_price),
            premium=option_ltp(pe),
            lot_size=pe.lot_size,
        ),
    )


def _with_live_nifty(overview: MarketOverviewResponse, nifty_ltp: float) -> MarketOverviewResponse:
    nifty = overview.nifty.model_copy(
        update={
            "ltp": nifty_ltp,
            "high": max(overview.nifty.high, nifty_ltp),
            "low": min(overview.nifty.low, nifty_ltp) if overview.nifty.low > 0 else nifty_ltp,
        }
    )
    return overview.model_copy(update={"nifty": nifty})


async def _fetch_market_overview_from_upstox() -> MarketOverviewResponse:
    services = create_services()
    market_data: UpstoxMarketDataService = services["market_data"]
    option_resolver: OptionResolverService = services["option_resolver"]
    settings = get_settings()

    from app.infrastructure.upstox.market_data import resolve_quote

    quotes = await market_data.get_quote([settings.nifty_instrument_key])
    nifty_quote = resolve_quote(quotes, settings.nifty_instrument_key)
    if not nifty_quote:
        from fastapi import HTTPException

        raise HTTPException(status_code=502, detail="NIFTY quote unavailable")

    ce, pe = await option_resolver.resolve_itm_options(
        nifty_quote.ltp,
        ce_depth=settings.default_ce_itm_depth,
        pe_depth=settings.default_pe_itm_depth,
    )

    global _last_market_overview

    overview = MarketOverviewResponse(
        nifty=MarketQuoteResponse(
            symbol="NIFTY",
            ltp=float(nifty_quote.ltp),
            open=float(nifty_quote.open),
            high=float(nifty_quote.high),
            low=float(nifty_quote.low),
            close=float(nifty_quote.close),
            volume=nifty_quote.volume,
            timestamp=nifty_quote.timestamp,
        ),
        ce_option=OptionInfoResponse(
            instrument_key=ce.instrument_key,
            option_symbol=ce.option_symbol,
            option_type="CE",
            strike_price=float(ce.strike_price),
            premium=float(ce.premium),
            lot_size=ce.lot_size,
        ),
        pe_option=OptionInfoResponse(
            instrument_key=pe.instrument_key,
            option_symbol=pe.option_symbol,
            option_type="PE",
            strike_price=float(pe.strike_price),
            premium=float(pe.premium),
            lot_size=pe.lot_size,
        ),
    )
    _last_market_overview = overview
    return overview


@router.get("/options", response_model=MarketOverviewResponse)
async def get_market_overview():
    from app.core.exceptions import UpstoxAPIError
    from fastapi import HTTPException

    overview = await resolve_market_overview()
    if overview:
        return overview
    raise HTTPException(
        status_code=503,
        detail="Market data temporarily unavailable — try again shortly",
    )


async def resolve_market_overview() -> MarketOverviewResponse | None:
    """Monitor cache first, then Upstox REST. Never raises."""
    from app.app_state import get_app_state
    from app.core.exceptions import UpstoxAPIError
    from app.infrastructure.upstox.rate_limit import is_rate_limited

    global _last_market_overview

    state = get_app_state()
    monitor = state.market_monitor if state else None

    if monitor:
        if monitor.latest_nifty > 0:
            ce = monitor.strategy_engine._current_ce
            if ce and monitor._synthetic_instrument_key(ce.instrument_key):
                await monitor._bootstrap_itm_options(monitor.latest_nifty)
        cached = _monitor_market_snapshot(monitor)
        if cached:
            _last_market_overview = cached
            return cached
        if monitor.latest_nifty > 0 and _last_market_overview:
            return _with_live_nifty(_last_market_overview, float(monitor.latest_nifty))

    if is_rate_limited():
        if monitor and monitor.latest_nifty > 0:
            cached = _monitor_market_snapshot(monitor)
            if cached:
                _last_market_overview = cached
                return cached
        return _last_market_overview

    try:
        return await _fetch_market_overview_from_upstox()
    except UpstoxAPIError:
        if monitor:
            cached = _monitor_market_snapshot(monitor)
            if cached:
                _last_market_overview = cached
                return cached
        return _last_market_overview


@router.post("/chart/active")
async def set_active_chart_timeframe(timeframe: str = "1m"):
    """Tell the server which timeframe the user is viewing (live ticks target this TF)."""
    from app.app_state import get_app_state

    state = get_app_state()
    monitor = state.market_monitor if state else None
    if monitor:
        monitor.set_active_chart_timeframe(timeframe)
    return {"timeframe": timeframe, "active": True}


@router.get("/chart")
async def get_chart(
    symbol: str = "NIFTY",
    timeframe: str = "1m",
    session: AsyncSession = Depends(get_db_session),
):
    """Chart from DB 1m candles; sync from Upstox first if empty."""
    from dataclasses import asdict

    from app.infrastructure.database.repositories.candle_repository import CandleRepository
    from app.services.candle_service import CandleService
    from app.services.candle_sync_service import CandleSyncService

    services = create_services()
    repo = CandleRepository(session)
    candle_service = CandleService(repo, services["market_data"])
    chart = await candle_service.get_chart_split(symbol, timeframe)

    if not chart.historical and not chart.live:
        sync = CandleSyncService(repo, services["market_data"])
        await sync.ensure_synced()
        await session.commit()
        chart = await candle_service.get_chart_split(symbol, timeframe)

    _activate_chart(timeframe, chart)

    return {
        "timeframe": chart.timeframe,
        "market_open": chart.market_open,
        "source": chart.source,
        "paper_trading": chart.paper_trading,
        "sessions": chart.sessions,
        "boundary_index": chart.boundary_index,
        "historical_last_time": chart.historical_last_time,
        "historical": {
            "candles": [asdict(c) for c in chart.historical],
        },
        "live": {
            "candle": asdict(chart.live) if chart.live else None,
        },
    }


@router.get("/candles")
async def get_candles(
    symbol: str = "NIFTY",
    timeframe: str = "1m",
    session: AsyncSession = Depends(get_db_session),
):
    """Step 2 — historical completed candles from DB (plot first)."""
    from dataclasses import asdict

    from app.infrastructure.database.repositories.candle_repository import CandleRepository
    from app.services.candle_service import CandleService
    from app.services.candle_sync_service import CandleSyncService

    services = create_services()
    repo = CandleRepository(session)
    candle_service = CandleService(repo, services["market_data"])
    chart = await candle_service.get_chart_split(symbol, timeframe)

    if not chart.historical:
        sync = CandleSyncService(repo, services["market_data"])
        await sync.ensure_synced()
        await session.commit()
        chart = await candle_service.get_chart_split(symbol, timeframe)

    return {
        "timeframe": chart.timeframe,
        "market_open": chart.market_open,
        "source": chart.source,
        "paper_trading": chart.paper_trading,
        "sessions": chart.sessions,
        "boundary_index": chart.boundary_index,
        "historical_last_time": chart.historical_last_time,
        "candles": [asdict(c) for c in chart.historical],
    }


@router.get("/candles/live")
async def get_live_candle(
    symbol: str = "NIFTY",
    timeframe: str = "1m",
    session: AsyncSession = Depends(get_db_session),
):
    """Step 2 — live forming candle from DB (is_closed=false row)."""
    from dataclasses import asdict

    from app.infrastructure.database.repositories.candle_repository import CandleRepository
    from app.services.candle_service import CandleService
    from app.services.candle_sync_service import CandleSyncService

    services = create_services()
    repo = CandleRepository(session)
    candle_service = CandleService(repo, services["market_data"])
    sync = CandleSyncService(repo, services["market_data"])
    await sync.ensure_synced()
    await session.commit()
    chart = await candle_service.get_chart_split(symbol, timeframe)
    _activate_chart(timeframe, chart)

    live = asdict(chart.live) if chart.live else None
    if live:
        live["chart_time"] = live.get("time")
        live["is_live"] = True

    return {
        "timeframe": chart.timeframe,
        "market_open": chart.market_open,
        "source": chart.source,
        "historical_last_time": chart.historical_last_time,
        "candle": live,
    }
