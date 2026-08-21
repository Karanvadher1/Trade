import logging
from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.market import get_market_overview, resolve_market_overview
from app.api.v1.orders import _list_execution_items, _list_position_items
from app.api.v1.schemas import (
    AccountDayResponse,
    DashboardSummaryResponse,
    DashboardTodayStats,
    ExecutionListItem,
)
from app.services.account_day import resolve_account_day
from app.api.v1.trades import get_chart_overlay
from app.container import create_services
from app.dependencies.upstox_token import ensure_upstox_token
from app.infrastructure.upstox.rate_limit import is_rate_limited, seconds_until_retry
from app.infrastructure.database.session import get_db_session

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _today_stats(executions: list[ExecutionListItem]) -> DashboardTodayStats:
    from app.services.trading_day import is_today_ist

    today_rows = [e for e in executions if is_today_ist(e.executed_at)]
    completed = sum(1 for e in today_rows if e.status == "completed")
    cancelled = sum(1 for e in today_rows if e.status == "cancelled")
    pnl_values = [e.pnl for e in today_rows if e.pnl is not None]
    pnl = sum(pnl_values) if pnl_values else None
    return DashboardTodayStats(completed=completed, cancelled=cancelled, pnl=pnl)


@router.get("/summary", response_model=DashboardSummaryResponse)
async def get_dashboard_summary(
    session: AsyncSession = Depends(get_db_session),
):
    """Dashboard aggregate read — order sync is owned by /orders/sync + trading poll, not here."""
    services = create_services()
    risk_manager = services["risk_manager"]
    market_open = risk_manager.is_market_open()

    authenticated = await ensure_upstox_token(session)

    overlay = await get_chart_overlay(session)
    timeframe = overlay.timeframe or "3m"
    target_points = overlay.target_points

    executions = await _list_execution_items(session, attach_ltps=False)

    from app.app_state import get_app_state

    state = get_app_state()
    monitor = state.market_monitor if state else None

    market = await resolve_market_overview()
    if market is None and not is_rate_limited():
        try:
            market = await get_market_overview()
        except Exception as exc:
            logger.warning("Dashboard summary market fetch failed: %s", exc)
    elif market is None and is_rate_limited():
        logger.debug(
            "Dashboard summary has no market cache — Upstox rate limited (%ds)",
            seconds_until_retry(),
        )

    if monitor and monitor.latest_nifty > 0:
        from app.infrastructure.upstox.rate_limit import should_refresh_dashboard_market

        needs_options = (
            market is None
            or market.ce_option.premium <= 0
            or market.pe_option.premium <= 0
        )
        if needs_options and should_refresh_dashboard_market():
            if not monitor.strategy_engine._current_ce or not monitor.strategy_engine._current_pe:
                monitor.ensure_offline_options(monitor.latest_nifty)
            try:
                await monitor._refresh_option_quotes()
            except Exception as exc:
                logger.debug("Dashboard option quote refresh skipped: %s", exc)
            refreshed = await resolve_market_overview()
            if refreshed:
                market = refreshed

    positions = []
    if authenticated:
        try:
            positions = await _list_position_items(session)
        except Exception as exc:
            logger.warning("Dashboard summary positions fetch failed: %s", exc)

    trade_pnl = _today_stats(executions).pnl
    account_day = await resolve_account_day(
        services["order_service"],
        trade_pnl_fallback=trade_pnl,
    )

    return DashboardSummaryResponse(
        timeframe=timeframe,
        target_points=target_points,
        market_open=market_open,
        authenticated=authenticated,
        market=market,
        overlay=overlay,
        executions=executions,
        positions=positions,
        today_stats=_today_stats(executions),
        account_day=AccountDayResponse(**account_day.as_dict()),
    )
