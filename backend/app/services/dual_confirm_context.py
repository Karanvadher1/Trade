"""Shared NIFTY + ITM option setup loading for checklist and auto-trade."""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.domain.entities.candle import Candle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, SetupStatus
from app.infrastructure.database.repositories.candle_repository import (
    CandleRepository,
    OptionCandleRepository,
)
from app.infrastructure.database.repositories.trade_repository import TradeSetupRepository
from app.services.candle_service import TIMEFRAME_MINUTES, aggregate_candles, filter_session_candles
from app.services.setup_origin import strategy_nifty_setup
from app.services.setup_scanner import (
    _dedupe_setups_by_levels,
    all_candle_grounded_setups,
    option_rows_to_candles,
    reconcile_pending_setups,
    scan_option_setups_from_candles,
    scan_session_confirmed_setups,
)
from app.services.strategy_timeframe import resolve_trade_calculation_timeframe

# Short TTL cache — dashboard overlay + dual-scan share the same work.
_LOAD_CACHE_TTL_SEC = 2.0
_load_cache: dict[str, Any] = {"key": None, "at": 0.0, "value": None}


async def _resolve_itm_legs():
    from app.app_state import get_app_state

    state = get_app_state()
    monitor = state.market_monitor if state else None
    if not monitor:
        return None, None

    ce = monitor.strategy_engine._current_ce
    pe = monitor.strategy_engine._current_pe
    if ce and pe:
        return ce, pe

    nifty = monitor.latest_nifty
    if nifty and nifty > 0:
        monitor.ensure_offline_options(float(nifty))
        ce = monitor.strategy_engine._current_ce
        pe = monitor.strategy_engine._current_pe
        if ce and pe:
            return ce, pe
    return None, None


async def load_nifty_session_candles(
    session: AsyncSession,
    timeframe: str,
    market_session,
) -> list[Candle]:
    """NIFTY session candles for setup scan — same series as the chart.

    Always build higher TFs from closed 1m bars (aggregate), never from a
    separate native TF table, so overlay / scanner match what the user sees.
    """
    repo = CandleRepository(session)
    minutes = TIMEFRAME_MINUTES.get(timeframe, 1)
    if minutes <= 1:
        rows = await repo.get_candles("NIFTY", "1m", limit=500)
        return filter_session_candles(rows, market_session)

    need_1m = max(500, minutes * 220)
    rows = await repo.get_candles("NIFTY", "1m", limit=need_1m)
    session_1m = filter_session_candles(rows, market_session)
    if not session_1m:
        return []
    agg = aggregate_candles(session_1m, minutes, timeframe, market_session)
    # Drop forming bucket — setups only use closed bars.
    if len(agg) > 1:
        return agg[:-1]
    return agg


async def load_option_session_candles(
    session: AsyncSession,
    timeframe: str,
    market_session,
) -> dict[str, list[Candle]]:
    """ITM option session candles for dual-confirm.

    Prefer 1m→TF aggregation (same idea as NIFTY) so option breakouts are not
    delayed behind a separate native-TF series. Fall back to native TF rows.
    """
    ce, pe = await _resolve_itm_legs()
    if not ce and not pe:
        return {}

    repo = OptionCandleRepository(session)
    minutes = TIMEFRAME_MINUTES.get(timeframe, 1)
    by_key: dict[str, list[Candle]] = {}
    for selected in (ce, pe):
        if not selected:
            continue
        candles: list[Candle] = []
        if minutes > 1:
            need_1m = max(500, minutes * 220)
            rows_1m = await repo.get_candles(
                selected.instrument_key, "1m", limit=need_1m
            )
            session_1m = filter_session_candles(
                option_rows_to_candles(rows_1m), market_session
            )
            if session_1m:
                agg = aggregate_candles(
                    session_1m, minutes, timeframe, market_session
                )
                candles = agg[:-1] if len(agg) > 1 else agg
        if not candles:
            rows = await repo.get_candles(
                selected.instrument_key, timeframe, limit=500
            )
            candles = filter_session_candles(
                option_rows_to_candles(rows), market_session
            )
        if candles:
            by_key[selected.instrument_key] = candles
    return by_key


def filter_options_to_itm(
    setups: list[TradeSetup],
    instrument_keys: set[str],
) -> list[TradeSetup]:
    if not instrument_keys:
        return []
    from app.infrastructure.upstox.instrument_keys import normalize_instrument_key

    norm_keys = {normalize_instrument_key(k) for k in instrument_keys}
    kept: list[TradeSetup] = []
    for setup in setups:
        if not setup.instrument_key:
            continue
        if normalize_instrument_key(setup.instrument_key) in norm_keys:
            kept.append(setup)
    return kept


def merge_option_setups(db_setups: list[TradeSetup], scanned: list[TradeSetup]) -> list[TradeSetup]:
    return _dedupe_setups_by_levels([*db_setups, *scanned])


async def load_dual_confirm_setups(
    session: AsyncSession,
    *,
    in_memory_lock: str | None = None,
) -> tuple[str, list[TradeSetup], list[TradeSetup], dict[str, list[Candle]], list[Candle]]:
    """Return (tf, nifty_setups, option_setups, option_candles_by_key, session_candles).

    Uses DB candles only — never CandleService.get_dual_chart (that path was ~50ms+).
    """
    from app.services.market_session import get_dual_chart_sessions

    tf = await resolve_trade_calculation_timeframe(session, in_memory_lock=in_memory_lock)
    cache_key = f"{tf}|{in_memory_lock or ''}"
    now = time.perf_counter()
    if (
        _load_cache["key"] == cache_key
        and _load_cache["value"] is not None
        and (now - float(_load_cache["at"])) < _LOAD_CACHE_TTL_SEC
    ):
        return _load_cache["value"]

    dual = get_dual_chart_sessions()
    setup_repo = TradeSetupRepository(session)

    session_candles = await load_nifty_session_candles(session, tf, dual.current)
    option_candles_by_key = await load_option_session_candles(session, tf, dual.current)
    await reconcile_pending_setups(
        setup_repo,
        session_candles,
        tf,
        option_candles_by_key=option_candles_by_key,
    )

    confirmed_setups = await setup_repo.get_active_setups(tf)
    pending_setups = await setup_repo.get_pending_setups(tf)
    nifty_from_db = [
        s
        for s in confirmed_setups
        if strategy_nifty_setup(s) and s.status == SetupStatus.CONFIRMED
    ]
    option_from_db = filter_options_to_itm(
        [
            s
            for s in [*confirmed_setups, *pending_setups]
            if s.asset_type == AssetType.OPTION
            and s.status in (SetupStatus.CONFIRMED, SetupStatus.PENDING)
        ],
        set(option_candles_by_key),
    )
    from app.services.setup_scanner import option_direction_from_symbol

    cleaned_db: list[TradeSetup] = []
    for s in option_from_db:
        sym_dir = option_direction_from_symbol(s.symbol)
        if sym_dir is not None and sym_dir != s.direction:
            continue
        cleaned_db.append(s)
    option_from_db = cleaned_db

    scanned_options: list[TradeSetup] = []
    for instrument_key, ocandles in option_candles_by_key.items():
        if not ocandles:
            continue
        scanned_options.extend(
            scan_option_setups_from_candles(
                ocandles,
                tf,
                symbol=ocandles[0].symbol,
                instrument_key=instrument_key,
            )
        )

    scanned_nifty = scan_session_confirmed_setups(session_candles, tf)
    nifty_setups = all_candle_grounded_setups([*nifty_from_db, *scanned_nifty], session_candles)
    option_setups = merge_option_setups(option_from_db, scanned_options)
    result = (tf, nifty_setups, option_setups, option_candles_by_key, session_candles)
    _load_cache["key"] = cache_key
    _load_cache["at"] = time.perf_counter()
    _load_cache["value"] = result
    return result
