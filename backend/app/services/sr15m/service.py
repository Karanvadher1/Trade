"""Orchestrates 15m S/R: load candles, calculate, persist, query helpers."""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.domain.enums import LevelScope, LevelType
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.infrastructure.database.repositories.candle_repository import CandleRepository
from app.infrastructure.database.repositories.support_resistance_repository import (
    SupportResistanceRepository,
)
from app.services.sr15m.breakout import (
    is_resistance_breakout_confirmed,
    is_support_breakdown_confirmed,
)
from app.services.sr15m.calculator import SR15mCalculator
from app.services.sr15m.types import LevelStatus, Sr15mLevel

logger = logging.getLogger(__name__)

BASE_TF = "1m"
SR15M_TF = "15m"


class SR15mService:
    """Live 15-minute Support/Resistance — does not touch 30m global monthly S/R."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        symbol: str | None = None,
        calculator: SR15mCalculator | None = None,
    ) -> None:
        settings = get_settings()
        self._session = session
        self._settings = settings
        self._symbol = symbol or settings.nifty_symbol
        self._candle_repo = CandleRepository(session)
        self._sr_repo = SupportResistanceRepository(session)
        self._calculator = calculator or self._calculator_from_settings()
        self._last_closed_ts: datetime | None = None
        self._cache: list[Sr15mLevel] = []

    def _calculator_from_settings(self) -> SR15mCalculator:
        s = self._settings
        return SR15mCalculator(
            left_bars=s.sr15m_swing_left_bars,
            right_bars=s.sr15m_swing_right_bars,
            lookback_candles=s.sr15m_lookback_candles,
            atr_period=s.sr15m_atr_period,
            atr_tolerance_mult=s.sr15m_atr_tolerance_mult,
            fixed_tolerance_points=s.sr15m_fixed_tolerance_points,
            atr_merge_mult=s.sr15m_atr_merge_mult,
            fixed_merge_points=s.sr15m_fixed_merge_points,
            min_touches=s.sr15m_min_touches,
            min_strength=s.sr15m_min_strength,
            breakout_buffer_atr_mult=s.sr15m_breakout_buffer_atr_mult,
            breakout_buffer_points=s.sr15m_breakout_buffer_points,
            confirmation_candles=s.sr15m_breakout_confirmation_candles,
            enable_flip=s.sr15m_enable_flip,
            max_levels_per_side=s.sr15m_max_levels_per_side,
        )

    def _version_for_today(self) -> str:
        tz = ZoneInfo(self._settings.timezone)
        day = datetime.now(tz).date().isoformat()
        return f"15m:{day}"

    async def _load_15m_candles(self) -> list:
        """Aggregate closed 1m DB candles into 15m bars (existing candle pipeline)."""
        from datetime import time as time_cls

        from app.services.candle_service import TIMEFRAME_MINUTES, aggregate_candles
        from app.services.market_session import MarketSession

        need_1m = max(500, self._calculator.lookback_candles * 15 + 60)
        rows = await self._candle_repo.get_candles(
            self._symbol, BASE_TF, limit=need_1m
        )
        if not rows:
            return []

        tz = ZoneInfo(self._settings.timezone)
        open_t = time_cls.fromisoformat(self._settings.market_open_time)
        close_t = time_cls.fromisoformat(self._settings.market_close_time)
        by_day: dict = {}
        for c in rows:
            ts = c.timestamp
            if ts.tzinfo is None:
                local = ts.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)
            else:
                local = ts.astimezone(tz)
            by_day.setdefault(local.date(), []).append(c)

        minutes = TIMEFRAME_MINUTES.get(SR15M_TF, 15)
        all_agg: list = []
        for d in sorted(by_day.keys()):
            ms = MarketSession(
                session_date=d,
                label="sr15m",
                is_market_open=False,
                open_time=open_t,
                close_time=close_t,
                timezone=tz,
            )
            day_candles = sorted(by_day[d], key=lambda x: x.timestamp)
            all_agg.extend(aggregate_candles(day_candles, minutes, SR15M_TF, ms))

        all_agg.sort(key=lambda c: c.timestamp)
        # Exclude the latest bucket — it may still be forming until the next 15m open.
        if len(all_agg) > 1:
            return all_agg[:-1]
        return all_agg

    async def refresh(self, *, force: bool = False) -> list[Sr15mLevel]:
        """Update levels when a new 15m candle has closed (or force=True)."""
        candles = await self._load_15m_candles()
        if len(candles) < self._calculator.left_bars + self._calculator.right_bars + 2:
            logger.debug("SR15m refresh skipped — insufficient 15m candles (%d)", len(candles))
            return list(self._cache)

        last_ts = candles[-1].timestamp
        if (
            not force
            and self._last_closed_ts is not None
            and last_ts == self._last_closed_ts
        ):
            return list(self._cache)

        levels = self._calculator.compute(candles, now=datetime.utcnow())
        await self._persist(levels)
        self._cache = levels
        self._last_closed_ts = last_ts
        logger.info(
            "SR15m refresh symbol=%s candles=%d supports=%d resistances=%d version=%s",
            self._symbol,
            len(candles),
            sum(1 for l in levels if l.is_support),
            sum(1 for l in levels if l.is_resistance),
            self._version_for_today(),
        )
        return levels

    async def _persist(self, levels: list[Sr15mLevel]) -> None:
        """Replace today's 15m versioned rows (full replace — no stale leftovers).

        Previous runs used insert-on-conflict-do-nothing, which left merged-away
        prices in the DB forever and made the chart keep drawing noisy neighbors.
        """
        version = self._version_for_today()
        mapped: list[SupportResistanceLevel] = []
        now = datetime.utcnow()
        for lvl in levels:
            if lvl.status in (LevelStatus.BROKEN, LevelStatus.ARCHIVED):
                continue
            mapped.append(
                SupportResistanceLevel(
                    symbol=self._symbol,
                    level_type=(
                        LevelType.SUPPORT if lvl.is_support else LevelType.RESISTANCE
                    ),
                    price=lvl.price,
                    touch_count=lvl.touch_count,
                    volume_score=lvl.volume_score,
                    scope=LevelScope.LOCAL,
                    strength=lvl.strength_score,
                    swing_type=f"{'swing_high' if lvl.is_resistance else 'swing_low'}:{lvl.status.value}",
                    source_data_timeframe=SR15M_TF,
                    calculation_version=version,
                    period_start=lvl.first_detected_at,
                    period_end=lvl.last_touched_at,
                    active_from=lvl.first_detected_at or now,
                    active_until=None,
                )
            )
        # Close prior active_until for older 15m versions of this symbol, then replace today.
        await self._sr_repo.close_previous_active_until(
            self._symbol,
            LevelScope.LOCAL.value,
            now,
            exclude_version=version,
        )
        await self._sr_repo.delete_levels_for_version(
            self._symbol,
            version,
            scope=LevelScope.LOCAL.value,
        )
        if mapped:
            await self._sr_repo.upsert_versioned_levels(mapped)

    async def get_levels(self, *, refresh_if_stale: bool = True) -> list[Sr15mLevel]:
        if refresh_if_stale or not self._cache:
            return await self.refresh()
        return list(self._cache)

    def get_nearest_support(
        self, current_price: Decimal, levels: list[Sr15mLevel] | None = None
    ) -> Sr15mLevel | None:
        lvls = levels if levels is not None else self._cache
        price = Decimal(str(current_price))
        supports = [
            l
            for l in lvls
            if l.is_support
            and l.price < price
            and l.status
            in (LevelStatus.ACTIVE, LevelStatus.TESTING, LevelStatus.FLIPPED)
        ]
        return max(supports, key=lambda l: l.price) if supports else None

    def get_nearest_resistance(
        self, current_price: Decimal, levels: list[Sr15mLevel] | None = None
    ) -> Sr15mLevel | None:
        lvls = levels if levels is not None else self._cache
        price = Decimal(str(current_price))
        resistances = [
            l
            for l in lvls
            if l.is_resistance
            and l.price > price
            and l.status
            in (LevelStatus.ACTIVE, LevelStatus.TESTING, LevelStatus.FLIPPED)
        ]
        return min(resistances, key=lambda l: l.price) if resistances else None

    def get_strong_supports(
        self,
        current_price: Decimal,
        max_distance: Decimal | float,
        *,
        levels: list[Sr15mLevel] | None = None,
        min_strength: float | None = None,
    ) -> list[Sr15mLevel]:
        lvls = levels if levels is not None else self._cache
        price = Decimal(str(current_price))
        dist = Decimal(str(max_distance))
        floor = Decimal(str(min_strength if min_strength is not None else self._settings.sr15m_min_strength))
        out = [
            l
            for l in lvls
            if l.is_support
            and price - dist <= l.price < price
            and l.strength_score >= floor
            and l.status
            in (LevelStatus.ACTIVE, LevelStatus.TESTING, LevelStatus.FLIPPED)
        ]
        out.sort(key=lambda l: (price - l.price, -float(l.strength_score)))
        return out[: self._calculator.max_levels_per_side]

    def get_strong_resistances(
        self,
        current_price: Decimal,
        max_distance: Decimal | float,
        *,
        levels: list[Sr15mLevel] | None = None,
        min_strength: float | None = None,
    ) -> list[Sr15mLevel]:
        lvls = levels if levels is not None else self._cache
        price = Decimal(str(current_price))
        dist = Decimal(str(max_distance))
        floor = Decimal(str(min_strength if min_strength is not None else self._settings.sr15m_min_strength))
        out = [
            l
            for l in lvls
            if l.is_resistance
            and price < l.price <= price + dist
            and l.strength_score >= floor
            and l.status
            in (LevelStatus.ACTIVE, LevelStatus.TESTING, LevelStatus.FLIPPED)
        ]
        out.sort(key=lambda l: (l.price - price, -float(l.strength_score)))
        return out[: self._calculator.max_levels_per_side]

    def is_resistance_breakout_confirmed(
        self, level: Sr15mLevel, candles_15m: list
    ) -> bool:
        from app.services.sr15m.atr import average_true_range

        atr = average_true_range(candles_15m, self._calculator.atr_period)
        buffer = self._calculator._buffer(atr)
        return is_resistance_breakout_confirmed(
            level,
            candles_15m,
            buffer=buffer,
            confirmation_candles=self._calculator.confirmation_candles,
        )

    def is_support_breakdown_confirmed(
        self, level: Sr15mLevel, candles_15m: list
    ) -> bool:
        from app.services.sr15m.atr import average_true_range

        atr = average_true_range(candles_15m, self._calculator.atr_period)
        buffer = self._calculator._buffer(atr)
        return is_support_breakdown_confirmed(
            level,
            candles_15m,
            buffer=buffer,
            confirmation_candles=self._calculator.confirmation_candles,
        )

    async def current_market_levels(self, current_price: Decimal | float) -> dict:
        levels = await self.get_levels()
        return self._calculator.nearest_snapshot(
            levels, Decimal(str(current_price))
        )
