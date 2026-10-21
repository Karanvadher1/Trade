from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas import (
    BuyChecklistItem,
    ChartOverlayResponse,
    ChartSetupOverlay,
    ChartSignalOverlay,
)
from app.api.v1.trade_helpers import breakout_price, signal_to_dict, target_points
from app.container import create_services
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import AssetType, SetupStatus
from app.infrastructure.database.repositories.candle_repository import CandleRepository
from app.infrastructure.database.repositories.support_resistance_repository import (
    SupportResistanceRepository,
)
from app.infrastructure.database.repositories.trade_repository import (
    TradeSetupRepository,
    TradeSignalRepository,
)
from app.infrastructure.database.session import get_db_session
from app.services.auto_buy_checklist import build_auto_buy_checklist
from app.services.candle_service import CandleService
from app.services.dual_confirm_context import load_dual_confirm_setups
from app.services.setup_scanner import (
    breakout_timestamp,
    setup_line_time_range,
)
from app.app_state import get_app_state
from app.app_state import get_app_state

router = APIRouter(prefix="/trades", tags=["trades"])


def _latest_signal_per_direction(signals: list[TradeSignal]) -> list[TradeSignal]:
    latest: dict[str, TradeSignal] = {}
    for signal in signals:
        key = signal.direction.value
        existing = latest.get(key)
        if existing is None or signal.triggered_at > existing.triggered_at:
            latest[key] = signal
    return list(latest.values())


# Option pairing uses auto_buy_checklist.matching_option_setup (directional timing).


def _setup_event_at(setup) -> datetime | None:
    return setup.confirmed_at or setup.detected_at


def _as_comparable(dt: datetime | None) -> datetime | None:
    """Normalize aware/naive datetimes so ordering comparisons never raise."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.replace(tzinfo=None)
    return dt


def _nifty_with_matching_option(nifty_setups: list, option_setups: list) -> list:
    """NIFTY setups that also have a confirmed ITM option (for trade-ready signals)."""
    from app.services.auto_buy_checklist import matching_option_setup

    matched = []
    for nifty in nifty_setups:
        option = matching_option_setup(nifty, option_setups)
        if option is None:
            continue
        matched.append(nifty)
    return matched


def _to_checklist_items(raw: list[dict]) -> list[BuyChecklistItem]:
    return [BuyChecklistItem(**item) for item in raw]


@router.get("/chart-overlay", response_model=ChartOverlayResponse)
async def get_chart_overlay(
    session: AsyncSession = Depends(get_db_session),
):
    state = get_app_state()
    in_memory_lock = None
    if state and state.market_monitor:
        in_memory_lock = state.market_monitor.strategy_engine.get_active_trade_timeframe()
    setup_repo = TradeSetupRepository(session)
    signal_repo = TradeSignalRepository(session)
    sr_repo = SupportResistanceRepository(session)

    candle_service = CandleService(CandleRepository(session), create_services()["market_data"])
    tf, nifty_setups, option_setups, _option_candles, session_candles = (
        await load_dual_confirm_setups(session, in_memory_lock=in_memory_lock)
    )
    chart_data = await candle_service.get_dual_chart("NIFTY", tf)
    _ = _nifty_with_matching_option(nifty_setups, option_setups)

    signals = await signal_repo.get_active_signals()
    signals = [s for s in signals if s.timeframe == tf]
    signals = _latest_signal_per_direction(signals)
    signal_by_dir = {s.direction.value: s for s in signals}

    sr_levels = await sr_repo.get_levels("NIFTY")
    has_open = await signal_repo.has_open_position()

    nifty_ltp = 0.0
    state = get_app_state()
    if state and state.market_monitor and state.market_monitor.latest_nifty:
        nifty_ltp = float(state.market_monitor.latest_nifty)

    setup_by_id = {s.id: s for s in nifty_setups}
    overlay_setups: list[ChartSetupOverlay] = []
    for s in nifty_setups:
        start_t, end_t = setup_line_time_range(s, session_candles, chart_data.candles)
        if start_t is None or end_t is None:
            continue
        bo_at = breakout_timestamp(s, session_candles) or s.confirmed_at
        checklist = build_auto_buy_checklist(
            nifty_setup=s,
            option_setups=option_setups,
            signal=signal_by_dir.get(s.direction.value),
            sr_levels=sr_levels,
            has_open_position=has_open,
            nifty_ltp=nifty_ltp,
        )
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
                buy_checklist=_to_checklist_items(checklist),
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
        checklist = build_auto_buy_checklist(
            nifty_setup=nifty_setup,
            option_setups=option_setups + [option_setup],
            signal=signal,
            sr_levels=sr_levels,
            has_open_position=has_open,
            nifty_ltp=nifty_ltp or float(signal.nifty_value or 0),
        )
        overlay_signals.append(
            ChartSignalOverlay(**data, buy_checklist=_to_checklist_items(checklist))
        )

    return ChartOverlayResponse(
        timeframe=tf,
        target_points=target_points(),
        setups=overlay_setups,
        signals=overlay_signals,
    )
