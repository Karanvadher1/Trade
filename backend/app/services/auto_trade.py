"""Automatic strategy trade execution (no manual confirmation)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import Direction, SetupStatus, SignalStatus
from app.core.exceptions import OrderExecutionError, RiskLimitError, SignalNotFoundError

logger = logging.getLogger(__name__)

# Initial buy + at most one retry within auto_buy_retry_window_minutes.
_MAX_BUY_ATTEMPTS = 2
_buy_attempts: dict[UUID, int] = {}
_in_flight: set[UUID] = set()
_retry_lock = asyncio.Lock()


def auto_execute_enabled() -> bool:
    from app.services.app_settings import get_effective_settings

    settings = get_settings()
    runtime = get_effective_settings().auto_execute_trades
    if runtime is not None:
        return bool(runtime)
    return bool(settings.default_auto_execute_trades)


def nifty_near_setup_break(
    direction: Direction | str,
    nifty_ltp: Decimal,
    setup_high: Decimal,
    setup_low: Decimal,
    *,
    max_distance_points: Decimal | float | None = None,
) -> bool:
    """True when NIFTY is still on the breakout side and near the setup break level.

    CE: above setup_high and within max_distance of it.
    PE: below setup_low and within max_distance of it.
    """
    settings = get_settings()
    max_d = Decimal(
        str(
            max_distance_points
            if max_distance_points is not None
            else settings.auto_buy_near_break_points
        )
    )
    dir_val = direction.value if isinstance(direction, Direction) else str(direction)
    if dir_val.upper() == "CE":
        if nifty_ltp <= setup_high:
            return False
        return (nifty_ltp - setup_high) <= max_d
    if nifty_ltp >= setup_low:
        return False
    return (setup_low - nifty_ltp) <= max_d


def _as_naive_utc(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        return ts
    return ts.astimezone(timezone.utc).replace(tzinfo=None)


def _auto_buy_window() -> timedelta:
    settings = get_settings()
    return timedelta(minutes=max(1, int(settings.auto_buy_retry_window_minutes)))


def _timeframe_minutes(timeframe: str | None) -> int:
    from app.services.candle_service import TIMEFRAME_MINUTES

    return int(TIMEFRAME_MINUTES.get(timeframe or "3m", 3))


def confirmation_candle_close_at(setup) -> datetime | None:
    """Wall time when a setup's confirmation candle closed.

    ``confirmed_at`` is the period **open** of the breakout candle. Dual confirm
    completes only when that candle closes (open + timeframe).
    """
    conf = getattr(setup, "confirmed_at", None) if setup else None
    if conf is None:
        return None
    tf = getattr(setup, "timeframe", None)
    return _as_naive_utc(conf) + timedelta(minutes=_timeframe_minutes(tf))


def is_within_auto_buy_window(
    ts: datetime | None,
    *,
    now: datetime | None = None,
    window: timedelta | None = None,
) -> bool:
    """True when ``ts`` is within the auto-buy freshness window (default 3 minutes)."""
    if ts is None:
        return False
    now_n = _as_naive_utc(now or datetime.utcnow())
    age = now_n - _as_naive_utc(ts)
    if age < timedelta(0):
        return True  # clock skew / same-candle future stamp
    return age <= (window or _auto_buy_window())


def dual_ready_confirmed_at(nifty_setup, option_setup) -> datetime | None:
    """When dual-confirm completed: later of NIFTY and option confirmation candle closes.

    ``confirmed_at`` is candle open; completion is candle close. Option often
    breaks after NIFTY — the buy buffer follows the completing leg's close, not
    NIFTY alone.
    """
    nifty_close = confirmation_candle_close_at(nifty_setup) if nifty_setup else None
    opt_close = confirmation_candle_close_at(option_setup) if option_setup else None
    if nifty_close is None or opt_close is None:
        return None
    return max(nifty_close, opt_close)


def system_buy_skip_reason(
    *,
    nifty_setup,
    option_setup,
    nifty_ltp: Decimal,
    now: datetime | None = None,
) -> str | None:
    """Return why a system buy must not fire, or None if eligible.

    Rules (all required):
    1. Matching option breakout confirmed (dual-confirm complete on candle close)
    2. Within ``auto_buy_retry_window_minutes`` (default 3) after the completing
       confirmation candle closes — system buy buffer starts at dual-ready close
    3. NIFTY still on the breakout side and near the break level
    """
    settings = get_settings()
    window = _auto_buy_window()
    window_min = max(1, int(settings.auto_buy_retry_window_minutes))
    now_n = _as_naive_utc(now or datetime.utcnow())
    near = Decimal(str(settings.auto_buy_near_break_points))

    if getattr(nifty_setup, "confirmed_at", None) is None:
        return "NIFTY breakout missing confirmed_at"

    if option_setup is None:
        return "matching option breakout not confirmed"

    opt_conf = getattr(option_setup, "confirmed_at", None)
    if opt_conf is None:
        return "option breakout missing confirmed_at"

    dual_at = dual_ready_confirmed_at(nifty_setup, option_setup)
    if not is_within_auto_buy_window(dual_at, now=now_n, window=window):
        age_s = (now_n - _as_naive_utc(dual_at)).total_seconds() if dual_at else -1
        return (
            f"dual-confirm window closed ({age_s:.0f}s > {window_min}m) "
            f"— system buy is ready for {window_min}m after dual confirm closes"
        )

    if nifty_ltp <= 0:
        return "NIFTY LTP unavailable"

    if not nifty_near_setup_break(
        nifty_setup.direction,
        nifty_ltp,
        nifty_setup.setup_high,
        nifty_setup.setup_low,
        max_distance_points=near,
    ):
        return (
            f"NIFTY {nifty_ltp} not near {nifty_setup.direction} break "
            f"(high={nifty_setup.setup_high} low={nifty_setup.setup_low}, "
            f"max={near} pts)"
        )

    return None


def system_buy_window_remaining_seconds(
    nifty_setup,
    option_setup,
    *,
    now: datetime | None = None,
) -> int | None:
    """Seconds left in the post–dual-confirm system-buy buffer, or None if unknown."""
    dual_at = dual_ready_confirmed_at(nifty_setup, option_setup)
    if dual_at is None:
        return None
    window = _auto_buy_window()
    now_n = _as_naive_utc(now or datetime.utcnow())
    elapsed = now_n - _as_naive_utc(dual_at)
    if elapsed < timedelta(0):
        return int(window.total_seconds())
    left = window - elapsed
    if left.total_seconds() <= 0:
        return 0
    return int(left.total_seconds())


async def _place_system_buy(signal_id: UUID) -> bool:
    """Place a system market buy. Returns True on success."""
    if signal_id in _in_flight:
        return False
    if _buy_attempts.get(signal_id, 0) >= _MAX_BUY_ATTEMPTS:
        logger.info(
            "Auto buy skipped for signal %s — already used initial + one retry",
            signal_id,
        )
        return False
    _in_flight.add(signal_id)
    _buy_attempts[signal_id] = _buy_attempts.get(signal_id, 0) + 1
    attempt = _buy_attempts[signal_id]
    try:
        from app.api.v1.orders import _finalize_order_changes, _make_order_service
        from app.infrastructure.database.session import async_session_factory
        from app.services.app_settings import get_effective_settings

        settings = get_settings()
        lots = get_effective_settings().default_lots or settings.default_lots

        async with async_session_factory() as order_session:
            service = _make_order_service(order_session)
            await service.execute_order(
                signal_id,
                lots=lots,
                price_type="market",
                confirmed=True,
                release_strategy_pipeline=True,
                trade_origin="system",
            )
            await _finalize_order_changes(order_session)
        logger.info(
            "Auto buy placed for strategy signal %s (attempt %s/%s; exits follow on fill)",
            signal_id,
            attempt,
            _MAX_BUY_ATTEMPTS,
        )
        return True
    except (OrderExecutionError, RiskLimitError, SignalNotFoundError) as exc:
        logger.warning(
            "Auto buy skipped for signal %s (attempt %s/%s): %s",
            signal_id,
            attempt,
            _MAX_BUY_ATTEMPTS,
            exc,
        )
        return False
    except Exception as exc:
        logger.exception(
            "Auto buy failed for signal %s (attempt %s/%s): %s",
            signal_id,
            attempt,
            _MAX_BUY_ATTEMPTS,
            exc,
        )
        return False
    finally:
        _in_flight.discard(signal_id)


async def try_auto_execute_signal(signal: TradeSignal, session: AsyncSession) -> None:
    """Place market buy when strategy emits a trade signal (if auto-trade is on).

    System buy requires dual-confirm + NIFTY near the break, and must fire within
    ``auto_buy_retry_window_minutes`` (default 3) after the completing confirmation
    candle closes.

    On miss, ``retry_pending_auto_buys`` may retry once inside that same window
    while NIFTY stays near the break.

    Uses a dedicated DB session (not the shared strategy session). Concurrent tick
    handlers can rollback the shared session; that must not wipe a buy after the
    submitting checkpoint is committed.
    """
    del session  # dedicated order session — do not use shared strategy session
    if not auto_execute_enabled():
        logger.debug("Auto buy skipped — auto_execute_trades is off")
        return

    from app.services.market_session import is_trading_window_open

    settings = get_settings()
    if not is_trading_window_open():
        logger.info(
            "Auto buy skipped — outside trading window (%s–%s IST); "
            "retry allowed within %s min of breakout confirm",
            settings.trade_start_time,
            settings.trade_end_time,
            settings.auto_buy_retry_window_minutes,
        )
        return

    from app.infrastructure.database.repositories.trade_repository import (
        TradeSetupRepository,
    )
    from app.infrastructure.database.session import async_session_factory

    async with async_session_factory() as gate_session:
        setup_repo = TradeSetupRepository(gate_session)
        nifty_setup = await setup_repo.get_by_id(signal.nifty_setup_id)
        option_setup = (
            await setup_repo.get_by_id(signal.option_setup_id)
            if signal.option_setup_id
            else None
        )
        nifty_ltp = Decimal(str(signal.nifty_value or 0))
        if nifty_ltp <= 0:
            from app.app_state import get_app_state

            state = get_app_state()
            if state and state.market_monitor and state.market_monitor.latest_nifty:
                nifty_ltp = Decimal(str(state.market_monitor.latest_nifty))

        if nifty_setup is None:
            logger.info(
                "Auto buy skipped for signal %s — NIFTY setup %s missing",
                signal.id,
                signal.nifty_setup_id,
            )
            return

        skip = system_buy_skip_reason(
            nifty_setup=nifty_setup,
            option_setup=option_setup,
            nifty_ltp=nifty_ltp,
        )
        if skip:
            logger.info("Auto buy skipped for signal %s — %s", signal.id, skip)
            return

    await _place_system_buy(signal.id)


async def retry_pending_auto_buys(nifty_ltp: Decimal) -> None:
    """At most one auto-buy retry per signal, only within the 3-minute breakout window.

    Called from the live NIFTY tick path (throttled). After the single retry is
    used (or the post-breakout window elapses), ACTIVE signals that never filled
    are EXPIRED.
    """
    if nifty_ltp <= 0:
        return
    if not auto_execute_enabled():
        return

    from app.services.market_session import is_trading_window_open

    if not is_trading_window_open():
        return

    if _retry_lock.locked():
        return

    async with _retry_lock:
        settings = get_settings()
        window = _auto_buy_window()
        now = datetime.utcnow()

        from app.infrastructure.database.repositories.trade_repository import (
            TradeSetupRepository,
            TradeSignalRepository,
        )
        from app.infrastructure.database.session import async_session_factory

        async with async_session_factory() as session:
            signal_repo = TradeSignalRepository(session)
            setup_repo = TradeSetupRepository(session)
            actives = await signal_repo.get_active_signals()
            if not actives:
                return

            for signal in actives:
                attempts = _buy_attempts.get(signal.id, 0)

                async def _expire(reason: str) -> None:
                    signal.status = SignalStatus.EXPIRED
                    await signal_repo.update(signal)
                    await session.commit()
                    logger.info("Signal %s expired — %s", signal.id, reason)

                # Already bought once (even if user sold) — never rebuy this signal.
                if await signal_repo.has_buy_for_signal(signal.id):
                    await _expire("buy already placed — no rebuy after fill/sell")
                    continue

                if signal.instrument_key and await signal_repo.has_buy_for_instrument_today(
                    signal.instrument_key
                ):
                    await _expire("open buy still live on this option")
                    continue

                # Initial + one retry already used — do not try again.
                if attempts >= _MAX_BUY_ATTEMPTS:
                    await _expire("initial buy + one retry already used without fill")
                    continue

                if signal.id in _in_flight:
                    continue

                if await signal_repo.has_pending_buy_for_signal(signal.id):
                    continue

                # Another live position is open — do not stack entries.
                if await signal_repo.has_open_position():
                    logger.debug(
                        "Auto buy retry skipped for %s — open position exists",
                        signal.id,
                    )
                    continue

                setup = await setup_repo.get_by_id(signal.nifty_setup_id)
                if setup is None:
                    continue
                option_setup = (
                    await setup_repo.get_by_id(signal.option_setup_id)
                    if signal.option_setup_id
                    else None
                )

                # Window = 3 min after dual-ready candle close (later of NIFTY + option).
                skip = system_buy_skip_reason(
                    nifty_setup=setup,
                    option_setup=option_setup,
                    nifty_ltp=nifty_ltp,
                    now=now,
                )
                if skip:
                    if "window closed" in skip or "stale" in skip:
                        await _expire(skip)
                    else:
                        logger.info(
                            "Auto buy retry skipped for %s — %s",
                            signal.id,
                            skip,
                        )
                    continue

                # Also expire if signal itself is older than the window (belt+suspenders).
                triggered = _as_naive_utc(signal.triggered_at)
                if now - triggered > window:
                    await _expire(
                        f"auto-buy window ({settings.auto_buy_retry_window_minutes} min) "
                        "elapsed without fill"
                    )
                    continue

                if await signal_repo.has_buy_for_equivalent_nifty_setup(
                    signal.direction,
                    signal.timeframe,
                    setup.setup_high,
                    setup.setup_low,
                    confirmed_at=setup.confirmed_at,
                ):
                    await _expire("same breakout event already traded — no rebuy")
                    continue

                dual_at = dual_ready_confirmed_at(setup, option_setup)
                # attempts == 0: initial never ran → first place
                # attempts == 1: the single allowed miss-retry
                label = "retry" if attempts >= 1 else "deferred initial"
                logger.info(
                    "Auto buy %s for signal %s (dual_ready_age=%.0fs, attempt will be %s/%s, nifty=%s)",
                    label,
                    signal.id,
                    (now - _as_naive_utc(dual_at)).total_seconds() if dual_at else -1,
                    attempts + 1,
                    _MAX_BUY_ATTEMPTS,
                    nifty_ltp,
                )
                await session.commit()
                ok = await _place_system_buy(signal.id)
                # After the one retry slot is consumed and still not filled, stop.
                if not ok and _buy_attempts.get(signal.id, 0) >= _MAX_BUY_ATTEMPTS:
                    async with async_session_factory() as expire_session:
                        expire_repo = TradeSignalRepository(expire_session)
                        live = await expire_repo.get_by_id(signal.id)
                        if live and live.status == SignalStatus.ACTIVE:
                            live.status = SignalStatus.EXPIRED
                            await expire_repo.update(live)
                            await expire_session.commit()
                            logger.info(
                                "Signal %s expired — single retry failed",
                                signal.id,
                            )


async def _persist_setup(setup_repo, setup) -> None:
    """Save scanned setup, but never revive an invalidated setup that was already traded."""
    existing = await setup_repo.get_by_id(setup.id)
    if existing:
        if existing.status == SetupStatus.INVALIDATED:
            return
        await setup_repo.update(setup)
    else:
        await setup_repo.save(setup)


async def scan_and_auto_execute_dual_confirms(nifty_ltp: Decimal) -> None:
    """Create a signal and auto-buy when both NIFTY + ITM option breakouts are confirmed.

    Covers cases where the live strategy pipeline missed the option leg but the
    candle scan (same as the dashboard checklist) shows dual confirmation ready.
    """
    if nifty_ltp <= 0 or not auto_execute_enabled():
        return

    from app.services.market_session import is_trading_window_open

    if not is_trading_window_open():
        return

    from app.core.domain.entities.trade_signal import TradeSignal
    from app.core.domain.enums import Direction, SetupStatus, SignalStatus
    from app.infrastructure.database.repositories.trade_repository import (
        TradeSetupRepository,
        TradeSignalRepository,
    )
    from app.infrastructure.database.session import async_session_factory
    from app.services.dual_confirm_context import _resolve_itm_legs, load_dual_confirm_setups
    from app.app_state import get_app_state

    state = get_app_state()
    monitor = state.market_monitor if state else None
    in_memory_lock = None
    if monitor:
        in_memory_lock = monitor.strategy_engine.get_active_trade_timeframe()

    async with async_session_factory() as session:
        signal_repo = TradeSignalRepository(session)
        setup_repo = TradeSetupRepository(session)

        if await signal_repo.has_open_position():
            logger.info(
                "Dual auto-buy skipped — open position still live (no stacking)"
            )
            return

        tf, nifty_setups, option_setups, _, _session_candles = await load_dual_confirm_setups(
            session, in_memory_lock=in_memory_lock
        )
        ce, pe = await _resolve_itm_legs()
        leg_by_dir = {
            Direction.CE: ce,
            Direction.PE: pe,
        }

        actives = await signal_repo.get_active_signals()
        active_nifty_ids = {s.nifty_setup_id for s in actives}

        from app.services.auto_buy_checklist import (
            build_auto_buy_checklist,
            is_proper_nifty_setup,
            latest_dual_ready_setup,
            matching_option_setup,
        )

        # Only the newest dual-complete setup (NIFTY + option). Incomplete PE
        # must never steal the order from a ready CE (or vice versa).
        nifty_setup = latest_dual_ready_setup(nifty_setups, option_setups)
        if nifty_setup is None:
            confirmed_nifty = sum(
                1 for s in nifty_setups if s.status == SetupStatus.CONFIRMED
            )
            confirmed_opt = sum(
                1 for s in option_setups if s.status == SetupStatus.CONFIRMED
            )
            logger.info(
                "Dual auto-buy skipped — no paired dual-ready "
                "(nifty_confirmed=%s option_confirmed=%s tf=%s)",
                confirmed_nifty,
                confirmed_opt,
                tf,
            )
            return
        if not is_proper_nifty_setup(nifty_setup):
            logger.info(
                "Dual auto-buy skipped — improper NIFTY %s setup (high=%s low=%s)",
                nifty_setup.direction.value,
                nifty_setup.setup_high,
                nifty_setup.setup_low,
            )
            return

        checklist = build_auto_buy_checklist(
            nifty_setup=nifty_setup,
            option_setups=option_setups,
            signal=None,
            sr_levels=[],
            has_open_position=False,
            nifty_ltp=nifty_ltp,
        )
        if not all(
            row["done"]
            for row in checklist
            if row["id"] in ("nifty_breakout", "option_breakout")
        ):
            return

        option_setup = matching_option_setup(nifty_setup, option_setups)
        if option_setup is None:
            return
        if option_setup.direction != nifty_setup.direction:
            return

        skip = system_buy_skip_reason(
            nifty_setup=nifty_setup,
            option_setup=option_setup,
            nifty_ltp=nifty_ltp,
        )
        if skip:
            logger.info(
                "Dual auto-buy skipped — %s (nifty_setup=%s confirmed=%s option=%s)",
                skip,
                nifty_setup.id,
                nifty_setup.confirmed_at,
                option_setup.symbol,
            )
            return

        if nifty_setup.id in active_nifty_ids:
            return
        if await signal_repo.has_buy_for_nifty_setup(nifty_setup.id):
            return
        if await signal_repo.has_buy_for_setup_pair(
            nifty_setup.id, option_setup.id
        ):
            return
        if await signal_repo.has_buy_for_equivalent_nifty_setup(
            nifty_setup.direction,
            nifty_setup.timeframe,
            nifty_setup.setup_high,
            nifty_setup.setup_low,
            confirmed_at=nifty_setup.confirmed_at,
        ):
            logger.info(
                "Dual auto-buy skipped — same NIFTY %s breakout event already traded "
                "(high=%s low=%s tf=%s confirmed=%s)",
                nifty_setup.direction.value,
                nifty_setup.setup_high,
                nifty_setup.setup_low,
                nifty_setup.timeframe,
                nifty_setup.confirmed_at,
            )
            return
        if await signal_repo.has_pending_buy_for_setup_pair(
            nifty_setup.id, option_setup.id
        ):
            return

        selected = leg_by_dir.get(nifty_setup.direction)
        if not selected:
            logger.info(
                "Dual auto-buy skipped — no ITM %s leg resolved",
                nifty_setup.direction.value,
            )
            return

        from app.infrastructure.upstox.instrument_keys import normalize_instrument_key
        from app.services.setup_scanner import option_direction_from_symbol

        # CE trade → CE option only; PE trade → PE option only.
        sym_dir = option_direction_from_symbol(option_setup.symbol)
        if sym_dir is not None and sym_dir != nifty_setup.direction:
            logger.info(
                "Dual auto-buy skipped — option %s type mismatches NIFTY %s",
                option_setup.symbol,
                nifty_setup.direction.value,
            )
            return
        sel_dir = option_direction_from_symbol(selected.option_symbol)
        if sel_dir is not None and sel_dir != nifty_setup.direction:
            logger.info(
                "Dual auto-buy skipped — ITM leg %s mismatches NIFTY %s",
                selected.option_symbol,
                nifty_setup.direction.value,
            )
            return

        # Buy the direction's option: prefer confirmed breakout contract when it
        # is the same CE/PE as the trade; otherwise current ITM for that side.
        if (
            option_setup.instrument_key
            and (
                sym_dir is None
                or sym_dir == nifty_setup.direction
            )
        ):
            instrument_key = option_setup.instrument_key
            option_symbol = option_setup.symbol or selected.option_symbol
        else:
            instrument_key = selected.instrument_key
            option_symbol = selected.option_symbol

        if instrument_key and await signal_repo.has_buy_for_instrument_today(
            instrument_key
        ):
            logger.info(
                "Dual auto-buy skipped — open buy still live on %s",
                option_symbol,
            )
            return

        premium = Decimal("0")
        key = instrument_key
        if monitor:
            live = monitor._resolve_live_ltp(key)
            if live is not None and live > 0:
                premium = live
        if premium <= 0 and selected.premium > 0:
            if normalize_instrument_key(selected.instrument_key) == normalize_instrument_key(
                instrument_key or ""
            ):
                premium = selected.premium

        await _persist_setup(setup_repo, nifty_setup)
        await _persist_setup(setup_repo, option_setup)

        signal = TradeSignal(
            direction=nifty_setup.direction,
            timeframe=tf,
            nifty_value=nifty_ltp,
            option_symbol=option_symbol,
            instrument_key=instrument_key,
            option_premium=premium,
            entry_price=premium if premium > 0 else Decimal("0"),
            nearest_support=nifty_setup.setup_low,
            nearest_resistance=nifty_setup.setup_high,
            signal_strength=Decimal("50"),
            nifty_setup_id=nifty_setup.id,
            option_setup_id=option_setup.id,
            status=SignalStatus.ACTIVE,
        )
        await signal_repo.save(signal)
        await session.commit()

        logger.info(
            "Dual confirm auto-buy — latest ready %s NIFTY %s → %s on %s (setup id=%s confirmed=%s)",
            signal.id,
            nifty_setup.direction.value,
            option_symbol,
            tf,
            nifty_setup.id,
            nifty_setup.confirmed_at,
        )
        await try_auto_execute_signal(signal, session)
        if monitor:
            monitor.strategy_engine.release_setup_pipeline(nifty_setup.direction)
        return
