"""S/R breakout / breakdown state machine for CE/PE trade gating."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.core.domain.enums import Direction, SRBreakoutState
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.services.support_resistance import SupportResistanceEngine

logger = logging.getLogger(__name__)


@dataclass
class BreakoutTrackerState:
    state: SRBreakoutState = SRBreakoutState.NORMAL
    level_price: Decimal | None = None
    level_scope: str | None = None
    crossed_at: datetime | None = None
    above_since: datetime | None = None  # continuous time above resistance / below support
    last_reason: str = ""


@dataclass
class SRGateDecision:
    allowed: bool
    state: SRBreakoutState
    reason: str
    nearest_level: SupportResistanceLevel | None = None
    distance: Decimal | None = None
    direction: Direction | None = None


def _nearest_resistance_above(
    price: Decimal, levels: list[SupportResistanceLevel]
) -> SupportResistanceLevel | None:
    cands = [l for l in levels if l.is_resistance and isinstance(l.price, Decimal) and l.price > price]
    return min(cands, key=lambda l: l.price) if cands else None


def _nearest_support_below(
    price: Decimal, levels: list[SupportResistanceLevel]
) -> SupportResistanceLevel | None:
    cands = [l for l in levels if l.is_support and isinstance(l.price, Decimal) and l.price < price]
    return max(cands, key=lambda l: l.price) if cands else None


def _highest_resistance_at_or_below(
    price: Decimal, levels: list[SupportResistanceLevel]
) -> SupportResistanceLevel | None:
    cands = [l for l in levels if l.is_resistance and isinstance(l.price, Decimal) and l.price <= price]
    return max(cands, key=lambda l: l.price) if cands else None


def _lowest_support_at_or_above(
    price: Decimal, levels: list[SupportResistanceLevel]
) -> SupportResistanceLevel | None:
    cands = [l for l in levels if l.is_support and isinstance(l.price, Decimal) and l.price >= price]
    return min(cands, key=lambda l: l.price) if cands else None


def evaluate_setup_sr_gap(
    *,
    direction: Direction,
    setup_high: Decimal,
    setup_low: Decimal,
    levels: list[SupportResistanceLevel],
    min_gap_points: Decimal | float | None = None,
) -> SRGateDecision:
    """Require ≥ min_gap between setup completion and the opposing S/R line.

    CE: setup_high → nearest resistance above must be ≥ min_gap away.
    PE: setup_low → nearest support below must be ≥ min_gap away.
    No opposing level ahead → allowed (open runway).
    """
    settings = get_settings()
    if not settings.sr_gate_enabled:
        return SRGateDecision(
            allowed=True,
            state=SRBreakoutState.NORMAL,
            reason="S/R gate disabled",
            direction=direction,
        )

    if min_gap_points is not None:
        gap_value = min_gap_points
    else:
        from app.api.v1.trade_helpers import sr_min_setup_sr_gap_points as runtime_gap

        gap_value = runtime_gap()
    min_gap = Decimal(str(gap_value))
    levels = [l for l in levels if isinstance(l, SupportResistanceLevel)]

    if direction == Direction.CE:
        completion = setup_high
        level = _nearest_resistance_above(completion, levels)
        if level is None:
            return SRGateDecision(
                True,
                SRBreakoutState.NORMAL,
                "no resistance above setup completion — gap OK",
                direction=direction,
            )
        gap = level.price - completion
        if gap >= min_gap:
            reason = (
                f"CALL allowed: setup completion {completion} → resistance "
                f"{level.price} gap={gap} pts (≥{min_gap})"
            )
            logger.info(reason)
            return SRGateDecision(
                True, SRBreakoutState.NORMAL, reason, level, gap, direction
            )
        reason = (
            f"CALL blocked: setup completion {completion} → resistance "
            f"{level.price} gap={gap} pts (<{min_gap} required)"
        )
        logger.info(reason)
        return SRGateDecision(
            False,
            SRBreakoutState.WAITING_FOR_RESISTANCE_BREAKOUT,
            reason,
            level,
            gap,
            direction,
        )

    completion = setup_low
    level = _nearest_support_below(completion, levels)
    if level is None:
        return SRGateDecision(
            True,
            SRBreakoutState.NORMAL,
            "no support below setup completion — gap OK",
            direction=direction,
        )
    gap = completion - level.price
    if gap >= min_gap:
        reason = (
            f"PUT allowed: setup completion {completion} → support "
            f"{level.price} gap={gap} pts (≥{min_gap})"
        )
        logger.info(reason)
        return SRGateDecision(
            True, SRBreakoutState.NORMAL, reason, level, gap, direction
        )
    reason = (
        f"PUT blocked: setup completion {completion} → support "
        f"{level.price} gap={gap} pts (<{min_gap} required)"
    )
    logger.info(reason)
    return SRGateDecision(
        False,
        SRBreakoutState.WAITING_FOR_SUPPORT_BREAKDOWN,
        reason,
        level,
        gap,
        direction,
    )


def evaluate_setup_favorable_sr(
    *,
    direction: Direction,
    setup_high: Decimal,
    setup_low: Decimal,
    levels: list[SupportResistanceLevel],
    max_near_points: Decimal | float | None = None,
) -> SRGateDecision:
    """Require setup to form near the favorable S/R side.

    CE: nearest support below setup_low must be within max_near points.
    PE: nearest resistance above setup_high must be within max_near points.
    No favorable level in range → blocked (need bounce/rejection context).
    """
    settings = get_settings()
    if not settings.sr_gate_enabled:
        return SRGateDecision(
            allowed=True,
            state=SRBreakoutState.NORMAL,
            reason="S/R gate disabled",
            direction=direction,
        )

    if max_near_points is not None:
        near_value = max_near_points
    else:
        from app.api.v1.trade_helpers import (
            sr_max_favorable_sr_gap_points as runtime_near,
        )

        near_value = runtime_near()
    max_near = Decimal(str(near_value))
    levels = [l for l in levels if isinstance(l, SupportResistanceLevel)]

    if direction == Direction.CE:
        # Bounce: CE setup sitting on/near support
        level = _nearest_support_below(setup_low, levels)
        if level is None:
            reason = (
                f"CALL blocked: no support below setup low {setup_low} "
                f"(need setup near support within {max_near} pts)"
            )
            logger.info(reason)
            return SRGateDecision(
                False, SRBreakoutState.NORMAL, reason, None, None, direction
            )
        gap = setup_low - level.price
        if gap <= max_near:
            reason = (
                f"CALL allowed: setup low {setup_low} near support "
                f"{level.price} gap={gap} pts (≤{max_near})"
            )
            logger.info(reason)
            return SRGateDecision(
                True, SRBreakoutState.NORMAL, reason, level, gap, direction
            )
        reason = (
            f"CALL blocked: setup low {setup_low} → support {level.price} "
            f"gap={gap} pts (>{max_near} — not near support)"
        )
        logger.info(reason)
        return SRGateDecision(
            False, SRBreakoutState.NORMAL, reason, level, gap, direction
        )

    # Rejection: PE setup forming under/near resistance
    level = _nearest_resistance_above(setup_high, levels)
    if level is None:
        reason = (
            f"PUT blocked: no resistance above setup high {setup_high} "
            f"(need setup near resistance within {max_near} pts)"
        )
        logger.info(reason)
        return SRGateDecision(
            False, SRBreakoutState.NORMAL, reason, None, None, direction
        )
    gap = level.price - setup_high
    if gap <= max_near:
        reason = (
            f"PUT allowed: setup high {setup_high} near resistance "
            f"{level.price} gap={gap} pts (≤{max_near})"
        )
        logger.info(reason)
        return SRGateDecision(
            True, SRBreakoutState.NORMAL, reason, level, gap, direction
        )
    reason = (
        f"PUT blocked: setup high {setup_high} → resistance {level.price} "
        f"gap={gap} pts (>{max_near} — not near resistance)"
    )
    logger.info(reason)
    return SRGateDecision(
        False, SRBreakoutState.NORMAL, reason, level, gap, direction
    )


@dataclass
class SRBreakoutGate:
    """In-memory breakout confirmation tracker (survives across candle updates in-process)."""

    engine: SupportResistanceEngine
    _by_key: dict[str, BreakoutTrackerState] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._settings = get_settings()

    def _key(self, symbol: str, direction: Direction) -> str:
        return f"{symbol}:{direction.value}"

    def _danger_band(self) -> tuple[Decimal, Decimal]:
        lo = Decimal(str(self._settings.sr_minimum_warning_distance_points))
        hi = Decimal(str(self._settings.sr_breakout_warning_distance_points))
        if lo > hi:
            lo, hi = hi, lo
        return lo, hi

    def evaluate(
        self,
        *,
        symbol: str,
        direction: Direction,
        price: Decimal,
        levels: list[SupportResistanceLevel],
        now: datetime | None = None,
        last_closed_5m_close: Decimal | None = None,
        last_closed_5m_time: datetime | None = None,
    ) -> SRGateDecision:
        if not self._settings.sr_gate_enabled:
            return SRGateDecision(
                allowed=True,
                state=SRBreakoutState.NORMAL,
                reason="S/R gate disabled",
                direction=direction,
            )

        # Ignore non-level objects (e.g. MagicMock pollution in tests)
        levels = [l for l in levels if isinstance(l, SupportResistanceLevel)]

        tz = ZoneInfo(self._settings.timezone)
        now = now or datetime.now(tz)
        if now.tzinfo is None:
            now = now.replace(tzinfo=tz)

        key = self._key(symbol, direction)
        tracker = self._by_key.setdefault(key, BreakoutTrackerState())
        min_d, max_d = self._danger_band()
        confirm_mins = self._settings.sr_confirmation_duration_minutes
        require_close = self._settings.sr_require_close_confirmation

        if direction == Direction.CE:
            level = _nearest_resistance_above(price, levels)
            if level is None:
                level = _highest_resistance_at_or_below(price, levels)
                if level is None:
                    tracker.state = SRBreakoutState.NORMAL
                    tracker.level_price = None
                    return SRGateDecision(
                        True, SRBreakoutState.NORMAL, "no resistance above", direction=direction
                    )
                distance_above = price - level.price
                if distance_above > max_d and (
                    tracker.level_price is None or tracker.level_price != level.price
                ):
                    tracker.state = SRBreakoutState.NORMAL
                    tracker.level_price = None
                    return SRGateDecision(
                        True,
                        SRBreakoutState.NORMAL,
                        f"CALL allowed: already clear of resistance {level.price}",
                        level,
                        distance_above,
                        direction,
                    )
                return self._progress_resistance_breakout(
                    tracker=tracker,
                    level=level,
                    price=price,
                    distance=price - level.price,
                    now=now,
                    confirm_mins=confirm_mins,
                    require_close=require_close,
                    last_closed_5m_close=last_closed_5m_close,
                    last_closed_5m_time=last_closed_5m_time,
                    direction=direction,
                )

            distance = level.price - price
            if distance > max_d:
                tracker.state = SRBreakoutState.NORMAL
                tracker.level_price = None
                tracker.crossed_at = None
                tracker.above_since = None
                reason = (
                    f"CALL allowed: resistance {level.price} is {distance} pts away "
                    f"(>{max_d} danger max)"
                )
                logger.info(
                    "CALL allowed price=%s resistance=%s distance=%s scope=%s state=%s",
                    price,
                    level.price,
                    distance,
                    level.scope.value,
                    tracker.state.value,
                )
                return SRGateDecision(
                    True, SRBreakoutState.NORMAL, reason, level, distance, direction
                )

            tracker.state = SRBreakoutState.WAITING_FOR_RESISTANCE_BREAKOUT
            tracker.level_price = level.price
            tracker.level_scope = level.scope.value
            tracker.above_since = None
            tracker.crossed_at = None
            reason = (
                f"CALL blocked: resistance {level.price} within danger zone "
                f"(distance={distance}, scope={level.scope.value})"
            )
            logger.info(
                "CALL blocked price=%s resistance=%s distance=%s scope=%s state=%s reason=%s",
                price,
                level.price,
                distance,
                level.scope.value,
                tracker.state.value,
                "resistance within configured danger zone",
            )
            return SRGateDecision(
                False, tracker.state, reason, level, distance, direction
            )

        # PE / PUT
        level = _nearest_support_below(price, levels)
        if level is None:
            level = _lowest_support_at_or_above(price, levels)
            if level is None:
                tracker.state = SRBreakoutState.NORMAL
                tracker.level_price = None
                return SRGateDecision(
                    True, SRBreakoutState.NORMAL, "no support below", direction=direction
                )
            distance_below = level.price - price
            if distance_below > max_d and (
                tracker.level_price is None or tracker.level_price != level.price
            ):
                tracker.state = SRBreakoutState.NORMAL
                tracker.level_price = None
                return SRGateDecision(
                    True,
                    SRBreakoutState.NORMAL,
                    f"PUT allowed: already clear of support {level.price}",
                    level,
                    distance_below,
                    direction,
                )
            return self._progress_support_breakdown(
                tracker=tracker,
                level=level,
                price=price,
                distance=level.price - price,
                now=now,
                confirm_mins=confirm_mins,
                require_close=require_close,
                last_closed_5m_close=last_closed_5m_close,
                last_closed_5m_time=last_closed_5m_time,
                direction=direction,
            )

        distance = price - level.price
        if distance > max_d:
            tracker.state = SRBreakoutState.NORMAL
            tracker.level_price = None
            tracker.crossed_at = None
            tracker.above_since = None
            reason = (
                f"PUT allowed: support {level.price} is {distance} pts away "
                f"(>{max_d} danger max)"
            )
            logger.info(
                "PUT allowed price=%s support=%s distance=%s scope=%s state=%s",
                price,
                level.price,
                distance,
                level.scope.value,
                tracker.state.value,
            )
            return SRGateDecision(
                True, SRBreakoutState.NORMAL, reason, level, distance, direction
            )

        tracker.state = SRBreakoutState.WAITING_FOR_SUPPORT_BREAKDOWN
        tracker.level_price = level.price
        tracker.level_scope = level.scope.value
        tracker.above_since = None
        tracker.crossed_at = None
        reason = (
            f"PUT blocked: support {level.price} within danger zone "
            f"(distance={distance}, scope={level.scope.value})"
        )
        logger.info(
            "PUT blocked price=%s support=%s distance=%s scope=%s state=%s reason=%s",
            price,
            level.price,
            distance,
            level.scope.value,
            tracker.state.value,
            "support within configured danger zone",
        )
        return SRGateDecision(False, tracker.state, reason, level, distance, direction)

    def _progress_resistance_breakout(
        self,
        *,
        tracker: BreakoutTrackerState,
        level: SupportResistanceLevel,
        price: Decimal,
        distance: Decimal,
        now: datetime,
        confirm_mins: int,
        require_close: bool,
        last_closed_5m_close: Decimal | None,
        last_closed_5m_time: datetime | None,
        direction: Direction,
    ) -> SRGateDecision:
        if tracker.level_price != level.price:
            tracker.level_price = level.price
            tracker.level_scope = level.scope.value
            tracker.crossed_at = now
            tracker.above_since = now
        elif tracker.above_since is None:
            tracker.above_since = now
            tracker.crossed_at = now

        tracker.state = SRBreakoutState.RESISTANCE_CROSSED
        held = (now - tracker.above_since) >= timedelta(minutes=confirm_mins)
        close_ok = True
        if require_close:
            close_ok = (
                last_closed_5m_close is not None
                and last_closed_5m_close > level.price
                and (
                    last_closed_5m_time is None
                    or last_closed_5m_time >= (tracker.crossed_at or now) - timedelta(minutes=1)
                )
            )

        if held and close_ok:
            tracker.state = SRBreakoutState.RESISTANCE_BREAKOUT_CONFIRMED
            reason = (
                f"CALL allowed: resistance {level.price} breakout confirmed "
                f"(5m close={last_closed_5m_close})"
            )
            logger.info(
                "CALL allowed resistance=%s close=%s breakout_confirmed=true",
                level.price,
                last_closed_5m_close,
            )
            return SRGateDecision(
                True, tracker.state, reason, level, distance, direction
            )

        reason = (
            f"CALL waiting: crossed resistance {level.price} but confirmation incomplete "
            f"(held={held}, close_ok={close_ok}, close={last_closed_5m_close})"
        )
        return SRGateDecision(False, tracker.state, reason, level, distance, direction)

    def _progress_support_breakdown(
        self,
        *,
        tracker: BreakoutTrackerState,
        level: SupportResistanceLevel,
        price: Decimal,
        distance: Decimal,
        now: datetime,
        confirm_mins: int,
        require_close: bool,
        last_closed_5m_close: Decimal | None,
        last_closed_5m_time: datetime | None,
        direction: Direction,
    ) -> SRGateDecision:
        if tracker.level_price != level.price:
            tracker.level_price = level.price
            tracker.level_scope = level.scope.value
            tracker.crossed_at = now
            tracker.above_since = now
        elif tracker.above_since is None:
            tracker.above_since = now
            tracker.crossed_at = now

        tracker.state = SRBreakoutState.SUPPORT_CROSSED
        held = (now - tracker.above_since) >= timedelta(minutes=confirm_mins)
        close_ok = True
        if require_close:
            close_ok = (
                last_closed_5m_close is not None
                and last_closed_5m_close < level.price
                and (
                    last_closed_5m_time is None
                    or last_closed_5m_time >= (tracker.crossed_at or now) - timedelta(minutes=1)
                )
            )

        if held and close_ok:
            tracker.state = SRBreakoutState.SUPPORT_BREAKDOWN_CONFIRMED
            reason = (
                f"PUT allowed: support {level.price} breakdown confirmed "
                f"(5m close={last_closed_5m_close})"
            )
            logger.info(
                "PUT allowed support=%s close=%s breakdown_confirmed=true",
                level.price,
                last_closed_5m_close,
            )
            return SRGateDecision(
                True, tracker.state, reason, level, distance, direction
            )

        reason = (
            f"PUT waiting: crossed support {level.price} but confirmation incomplete "
            f"(held={held}, close_ok={close_ok}, close={last_closed_5m_close})"
        )
        return SRGateDecision(False, tracker.state, reason, level, distance, direction)

    def reset(self, symbol: str, direction: Direction) -> None:
        self._by_key.pop(self._key(symbol, direction), None)
