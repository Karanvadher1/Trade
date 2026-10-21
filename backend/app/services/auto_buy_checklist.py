"""User-facing auto-buy readiness checklist for available trades."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import AssetType, Direction, SetupStatus
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.services.setup_scanner import option_direction_from_symbol

# Option breakout must belong to *this* NIFTY event — not a stale earlier PE/CE.
# Option may confirm while NIFTY is still pending (after setup detected); it must
# not confirm more than AFTER minutes after the NIFTY breakout.
_OPTION_MATCH_MAX_MINUTES_AFTER = 30
# Slack before NIFTY *setup detection* (not breakout) for clock / bucket skew.
_OPTION_MATCH_MAX_MINUTES_BEFORE_DETECT = 3
# Real NIFTY setups span multiple candles; reject LTP-stamped placeholders.
_MIN_NIFTY_SETUP_RANGE = Decimal("5")
_MIN_OPTION_SETUP_RANGE = Decimal("0.5")


def _as_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _event_at(setup: TradeSetup) -> datetime | None:
    return setup.confirmed_at or setup.detected_at


def is_proper_nifty_setup(setup: TradeSetup) -> bool:
    """Reject synthetic / incomplete placeholders (high==low LTP stamps)."""
    if setup.status != SetupStatus.CONFIRMED:
        return False
    if setup.confirmed_at is None:
        return False
    if int(setup.candle_count or 0) < 3:
        return False
    span = abs(Decimal(str(setup.setup_high)) - Decimal(str(setup.setup_low)))
    return span >= _MIN_NIFTY_SETUP_RANGE


def is_proper_option_setup(setup: TradeSetup) -> bool:
    if setup.status != SetupStatus.CONFIRMED:
        return False
    if setup.confirmed_at is None:
        return False
    span = abs(Decimal(str(setup.setup_high)) - Decimal(str(setup.setup_low)))
    return span >= _MIN_OPTION_SETUP_RANGE


def _option_matches_nifty_direction(option: TradeSetup, nifty: TradeSetup) -> bool:
    """Reject cross-paired legs (e.g. CE premium setup labeled/used for NIFTY PE)."""
    if option.direction != nifty.direction:
        return False
    sym_dir = option_direction_from_symbol(option.symbol)
    if sym_dir is not None and sym_dir != nifty.direction:
        return False
    return True


def _option_timing_ok(nifty: TradeSetup, option: TradeSetup) -> bool:
    """Option breakout belongs to this NIFTY event.

    Allow option to confirm anytime from shortly before NIFTY *setup detection*
    through ``_OPTION_MATCH_MAX_MINUTES_AFTER`` after NIFTY *breakout*. That way
    an ITM option that breaks while NIFTY is still pending still pairs — the
    old ±3m-around-NIFTY-break rule dropped those and blocked system buy.
    """
    from datetime import timedelta

    o_at = _event_at(option)
    if o_at is None:
        return False
    o_n = _as_utc_naive(o_at)

    n_detect = nifty.detected_at
    n_break = nifty.confirmed_at or nifty.detected_at
    if n_detect is None and n_break is None:
        return False

    earliest = _as_utc_naive(n_detect or n_break) - timedelta(
        minutes=_OPTION_MATCH_MAX_MINUTES_BEFORE_DETECT
    )
    latest = _as_utc_naive(n_break or n_detect) + timedelta(
        minutes=_OPTION_MATCH_MAX_MINUTES_AFTER
    )
    return earliest <= o_n <= latest


def _matching_option_setups(
    nifty: TradeSetup,
    option_setups: list[TradeSetup],
    *,
    statuses: set[SetupStatus],
    require_proper: bool = True,
) -> list[TradeSetup]:
    """Option setups matching NIFTY direction/TF within recency, newest first."""
    matched: list[tuple[datetime, TradeSetup]] = []
    for s in option_setups:
        if s.status not in statuses:
            continue
        if s.asset_type != AssetType.OPTION:
            continue
        if not _option_matches_nifty_direction(s, nifty):
            continue
        if s.timeframe != nifty.timeframe:
            continue
        if require_proper and s.status == SetupStatus.CONFIRMED and not is_proper_option_setup(s):
            continue
        if not _option_timing_ok(nifty, s):
            continue
        s_at = _event_at(s)
        sort_at = _as_utc_naive(s_at) if s_at else datetime.min
        matched.append((sort_at, s))
    matched.sort(key=lambda t: t[0], reverse=True)
    return [s for _, s in matched]


def matching_option_setup(
    nifty: TradeSetup,
    option_setups: list[TradeSetup],
) -> TradeSetup | None:
    """Latest confirmed option setup matching NIFTY direction/TF within recency."""
    confirmed = _matching_option_setups(
        nifty, option_setups, statuses={SetupStatus.CONFIRMED}
    )
    return confirmed[0] if confirmed else None


def matching_option_setup_any(
    nifty: TradeSetup,
    option_setups: list[TradeSetup],
) -> TradeSetup | None:
    """Latest pending or confirmed option setup on the option chart."""
    any_match = _matching_option_setups(
        nifty,
        option_setups,
        statuses={SetupStatus.PENDING, SetupStatus.CONFIRMED},
        require_proper=False,
    )
    return any_match[0] if any_match else None


def is_dual_confirm_ready(
    nifty_setup: TradeSetup,
    option_setups: list[TradeSetup],
) -> bool:
    """True only when NIFTY + matching option are both proper confirmed breakouts."""
    if not is_proper_nifty_setup(nifty_setup):
        return False
    option = matching_option_setup(nifty_setup, option_setups)
    return option is not None and is_proper_option_setup(option)


def latest_dual_ready_setup(
    nifty_setups: list[TradeSetup],
    option_setups: list[TradeSetup],
) -> TradeSetup | None:
    """Single newest dual-confirmed NIFTY setup — incomplete PE must not beat ready CE."""
    ready: list[TradeSetup] = []
    for nifty in nifty_setups:
        if nifty.status != SetupStatus.CONFIRMED:
            continue
        if not is_dual_confirm_ready(nifty, option_setups):
            continue
        ready.append(nifty)
    if not ready:
        return None
    ready.sort(
        key=lambda s: _as_utc_naive(s.confirmed_at or s.detected_at or datetime.min),
        reverse=True,
    )
    return ready[0]


def build_auto_buy_checklist(
    *,
    nifty_setup: TradeSetup,
    option_setups: list[TradeSetup],
    signal: TradeSignal | None,
    sr_levels: list[SupportResistanceLevel],
    has_open_position: bool,
    nifty_ltp: Decimal | float | None = None,
) -> list[dict]:
    """
    Checklist rows for the Available trades card.

    Entry criteria: NIFTY breakout + matching ITM option breakout, plus whether
    the system buy window is open (ready for ``auto_buy_retry_window_minutes``
    after dual-confirm candle close, default 3m — same gates as auto-buy).

    Each item: {id, label, done, detail?}.
    """
    from app.services.auto_trade import (
        system_buy_skip_reason,
        system_buy_window_remaining_seconds,
    )
    from app.config import get_settings

    direction = nifty_setup.direction
    nifty_ok = is_proper_nifty_setup(nifty_setup)
    option_any = matching_option_setup_any(nifty_setup, option_setups)
    option = matching_option_setup(nifty_setup, option_setups)
    option_ok = option is not None and is_proper_option_setup(option)
    window_min = max(1, int(get_settings().auto_buy_retry_window_minutes))

    if option_ok and option:
        option_break_detail = f"{option.symbol}"
    elif option_any and option_any.status == SetupStatus.PENDING:
        option_break_detail = (
            f"Setup on chart ({option_any.symbol}) — waiting breakout"
        )
    else:
        option_break_detail = "Waiting for matching ITM option setup/breakout"

    buy_skip: str | None = "Waiting for dual confirmation"
    remaining_s: int | None = None
    if nifty_ok and option_ok and option is not None:
        ltp = Decimal(str(nifty_ltp or 0))
        buy_skip = system_buy_skip_reason(
            nifty_setup=nifty_setup,
            option_setup=option,
            nifty_ltp=ltp,
        )
        remaining_s = system_buy_window_remaining_seconds(nifty_setup, option)
    buy_ready = nifty_ok and option_ok and buy_skip is None

    if buy_ready and remaining_s is not None:
        buy_detail = (
            f"Eligible for auto-buy · {remaining_s}s left of {window_min}m window"
        )
    elif buy_ready:
        buy_detail = f"Eligible for auto-buy · {window_min}m after dual confirm closes"
    else:
        buy_detail = buy_skip or "Not eligible for auto-buy"

    return [
        {
            "id": "nifty_breakout",
            "label": "NIFTY breakout confirmed",
            "done": nifty_ok,
            "detail": (
                f"{direction.value} break @ {nifty_setup.setup_high if direction == Direction.CE else nifty_setup.setup_low}"
                if nifty_ok
                else "Waiting for NIFTY breakout"
            ),
        },
        {
            "id": "option_breakout",
            "label": "Option breakout confirmed",
            "done": option_ok,
            "detail": option_break_detail,
        },
        {
            "id": "system_buy_ready",
            "label": f"System buy ready ({window_min}m)",
            "done": buy_ready,
            "detail": buy_detail,
        },
    ]


def checklist_for_direction_signal(
    *,
    direction: Direction,
    nifty_setup: TradeSetup | None,
    option_setups: list[TradeSetup],
    signal: TradeSignal | None,
    sr_levels: list[SupportResistanceLevel],
    has_open_position: bool,
) -> list[dict]:
    """Build checklist even when only a signal exists (synthetic nifty from signal)."""
    if nifty_setup is None and signal is not None:
        # Minimal synthetic setup from signal levels — treat as confirmed NIFTY.
        nifty_setup = TradeSetup(
            direction=signal.direction,
            asset_type=AssetType.NIFTY,
            symbol="NIFTY",
            timeframe=signal.timeframe,
            setup_high=Decimal(str(signal.nifty_value)),
            setup_low=Decimal(str(signal.nifty_value)),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
            id=signal.nifty_setup_id,
            detected_at=signal.triggered_at,
            confirmed_at=signal.triggered_at,
        )
    if nifty_setup is None:
        return [
            {
                "id": "nifty_breakout",
                "label": "NIFTY breakout confirmed",
                "done": False,
                "detail": "No NIFTY setup",
            },
            {
                "id": "option_breakout",
                "label": "Option breakout confirmed",
                "done": False,
                "detail": "Waiting",
            },
        ]
    return build_auto_buy_checklist(
        nifty_setup=nifty_setup,
        option_setups=option_setups,
        signal=signal,
        sr_levels=sr_levels,
        has_open_position=has_open_position,
    )
