from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import ChartOverlayResponse, ChartSetupOverlay, ChartSignalOverlay
from app.api.v1.trade_helpers import breakout_price, setup_to_dict, signal_to_dict, target_points
from app.container import create_services
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import AssetType, SetupStatus
from app.infrastructure.database.repositories.candle_repository import CandleRepository
from app.infrastructure.database.repositories.trade_repository import (
    TradeSetupRepository,
    TradeSignalRepository,
)
from app.infrastructure.database.session import get_db_session
from app.services.candle_service import CandleService
from app.services.setup_scanner import (
    breakout_timestamp,
    latest_candle_grounded_setups,
    scan_session_confirmed_setups,
    setup_line_time_range,
)
from app.app_state import get_app_state
from app.services.setup_origin import strategy_nifty_setup
from app.services.strategy_timeframe import resolve_trade_calculation_timeframe

router = APIRouter(prefix="/trades", tags=["trades"])


def _latest_signal_per_direction(signals: list[TradeSignal]) -> list[TradeSignal]:
    latest: dict[str, TradeSignal] = {}
    for signal in signals:
        key = signal.direction.value
        existing = latest.get(key)
        if existing is None or signal.triggered_at > existing.triggered_at:
            latest[key] = signal
    return list(latest.values())


def _nifty_with_matching_option(nifty_setups: list, option_setups: list) -> list:
    """Final chart setups require same direction + timeframe on Nifty and ITM option."""
    option_by_dir = {
        s.direction.value: s
        for s in option_setups
        if s.status == SetupStatus.CONFIRMED and s.asset_type == AssetType.OPTION
    }
    matched = []
    for nifty in nifty_setups:
        option = option_by_dir.get(nifty.direction.value)
        if not option:
            continue
        if option.timeframe != nifty.timeframe:
            continue
        matched.append(nifty)
    return matched


@router.get("/chart-overlay", response_model=ChartOverlayResponse)
async def get_chart_overlay(
    session: AsyncSession = Depends(get_db_session),
):
    state = get_app_state()
    in_memory_lock = None
    if state and state.market_monitor:
        in_memory_lock = state.market_monitor.strategy_engine.get_active_trade_timeframe()
    tf = await resolve_trade_calculation_timeframe(
        session, in_memory_lock=in_memory_lock
    )
    setup_repo = TradeSetupRepository(session)
    signal_repo = TradeSignalRepository(session)

    candle_service = CandleService(CandleRepository(session), create_services()["market_data"])
    chart_data = await candle_service.get_dual_chart("NIFTY", tf)
    session_candles = await candle_service.get_candles("NIFTY", tf)

    confirmed_setups = await setup_repo.get_active_setups(tf)
    nifty_from_db = [
        s
        for s in confirmed_setups
        if strategy_nifty_setup(s) and s.status == SetupStatus.CONFIRMED
    ]
    option_from_db = [
        s
        for s in confirmed_setups
        if s.asset_type == AssetType.OPTION and s.status == SetupStatus.CONFIRMED
    ]

    scanned = scan_session_confirmed_setups(session_candles, tf)
    # Prefer setups whose high/low still match session candles (scanned wins over stale DB).
    nifty_setups = latest_candle_grounded_setups([*nifty_from_db, *scanned], session_candles)
    # Trade-ready overlay: Nifty breakout alone is not enough — ITM must match.
    nifty_setups = _nifty_with_matching_option(nifty_setups, option_from_db)

    signals = await signal_repo.get_active_signals()
    signals = [s for s in signals if s.timeframe == tf]
    signals = _latest_signal_per_direction(signals)

    setup_by_id = {s.id: s for s in nifty_setups}
    overlay_setups: list[ChartSetupOverlay] = []
    for s in nifty_setups:
        start_t, end_t = setup_line_time_range(s, session_candles, chart_data.candles)
        if start_t is None or end_t is None:
            continue
        bo_at = breakout_timestamp(s, session_candles) or s.confirmed_at
        overlay_setups.append(
            ChartSetupOverlay(
                id=s.id,
                direction=s.direction.value,
                asset_type=s.asset_type.value,
                symbol=s.symbol,
                timeframe=s.timeframe,
                setup_high=float(s.setup_high),
                setup_low=float(s.setup_low),
                breakout_price=breakout_price(s),
                setup_start_time=start_t,
                setup_end_time=end_t,
                status=s.status.value,
                detected_at=s.detected_at,
                confirmed_at=s.confirmed_at,
                breakout_at=bo_at,
            )
        )

    overlay_signals: list[ChartSignalOverlay] = []
    for signal in signals:
        nifty_setup = setup_by_id.get(signal.nifty_setup_id)
        if not nifty_setup:
            nifty_setup = await setup_repo.get_by_id(signal.nifty_setup_id)
        if not nifty_setup or nifty_setup.status != SetupStatus.CONFIRMED:
            continue
        option_setup = await setup_repo.get_by_id(signal.option_setup_id)
        if not option_setup or option_setup.status != SetupStatus.CONFIRMED:
            continue
        if option_setup.timeframe != nifty_setup.timeframe:
            continue
        data = signal_to_dict(signal, nifty_setup)
        overlay_signals.append(ChartSignalOverlay(**data))

    return ChartOverlayResponse(
        timeframe=tf,
        target_points=target_points(),
        setups=overlay_setups,
        signals=overlay_signals,
    )
