from datetime import datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings

# Trade calculation schedule (IST)
# 09:15–10:30 → 1m setups
# 10:30–15:30 → 3m setups
# Ongoing morning trade → stay on 1m until the pipeline completes
MORNING_ALGO_TF = "1m"
AFTERNOON_ALGO_TF = "3m"
MORNING_END = time(10, 30)
AFTERNOON_END = time(15, 30)


def _parse_time(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def get_algo_timeframe(
    ts: datetime | None = None,
    active_trade_timeframe: str | None = None,
) -> str:
    """
    Trade-calculation candle resolution (IST):
    - 09:15–10:30 → 1m
    - 10:30–15:30 → 3m
    - If a trade pipeline started on 1m, keep 1m until that trade completes.
    """
    if active_trade_timeframe:
        return active_trade_timeframe

    settings = get_settings()
    tz = ZoneInfo(settings.timezone)
    ts = ts or datetime.now(tz)
    if ts.tzinfo is None:
        local = ts.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)
    else:
        local = ts.astimezone(tz)

    open_t = _parse_time(settings.market_open_time)
    t = local.time()

    if open_t <= t < MORNING_END:
        return MORNING_ALGO_TF
    if MORNING_END <= t <= AFTERNOON_END:
        return AFTERNOON_ALGO_TF
    return AFTERNOON_ALGO_TF


async def resolve_trade_calculation_timeframe(
    session: AsyncSession,
    ts: datetime | None = None,
    *,
    in_memory_lock: str | None = None,
) -> str:
    """
    Resolve timeframe for trade setup/signal calculation.
    Uses live engine lock when provided; otherwise checks DB for ongoing 1m trades.
    """
    if in_memory_lock:
        return get_algo_timeframe(ts, active_trade_timeframe=in_memory_lock)

    from app.core.domain.enums import AssetType
    from app.infrastructure.database.repositories.trade_repository import (
        TradeSetupRepository,
        TradeSignalRepository,
    )

    signal_repo = TradeSignalRepository(session)
    setup_repo = TradeSetupRepository(session)

    for signal in await signal_repo.get_active_signals():
        if signal.timeframe == MORNING_ALGO_TF:
            return MORNING_ALGO_TF

    for setup in await setup_repo.get_pending_setups():
        if (
            setup.asset_type == AssetType.NIFTY
            and setup.symbol == "NIFTY"
            and setup.timeframe == MORNING_ALGO_TF
        ):
            return MORNING_ALGO_TF

    for setup in await setup_repo.get_active_setups():
        if (
            setup.asset_type == AssetType.NIFTY
            and setup.symbol == "NIFTY"
            and setup.timeframe == MORNING_ALGO_TF
        ):
            return MORNING_ALGO_TF

    return get_algo_timeframe(ts)


def user_chart_timeframes() -> list[str]:
    """Timeframes available on the chart (Upstox-style)."""
    return ["1m", "3m", "5m", "15m", "30m"]
