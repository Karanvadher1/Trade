"""Orchestrates period calculation, candle loading, and versioned S/R persistence."""

from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.domain.enums import LevelScope
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.infrastructure.database.models import CandleModel
from app.infrastructure.database.repositories.candle_repository import CandleRepository
from app.infrastructure.database.repositories.support_resistance_repository import (
    SupportResistanceRepository,
)
from app.services.candle_service import TIMEFRAME_MINUTES, aggregate_candles
from app.services.market_session import MarketSession, session_bounds
from app.services.sr_periods import (
    CalculationPeriod,
    iter_completed_global_months,
    previous_completed_month,
    trading_days_in_range,
)
from app.services.support_resistance import SupportResistanceEngine

logger = logging.getLogger(__name__)

BASE_TF = "1m"


def _to_utc_naive(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


def _session_for_day(d) -> MarketSession:
    settings = get_settings()
    from datetime import time as time_cls

    open_t = time_cls.fromisoformat(settings.market_open_time)
    close_t = time_cls.fromisoformat(settings.market_close_time)
    return MarketSession(
        session_date=d,
        label="period",
        is_market_open=False,
        open_time=open_t,
        close_time=close_t,
        timezone=ZoneInfo(settings.timezone),
    )


class SRLevelService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        symbol: str | None = None,
        engine: SupportResistanceEngine | None = None,
    ) -> None:
        self._session = session
        self._settings = get_settings()
        self._symbol = symbol or self._settings.nifty_symbol
        self._candle_repo = CandleRepository(session)
        self._sr_repo = SupportResistanceRepository(session)
        self._engine = engine or SupportResistanceEngine(self._sr_repo, symbol=self._symbol)

    @property
    def repository(self) -> SupportResistanceRepository:
        return self._sr_repo

    @property
    def engine(self) -> SupportResistanceEngine:
        return self._engine

    async def _load_aggregated_candles(self, period: CalculationPeriod) -> list:
        tf = period.source_timeframe
        minutes = TIMEFRAME_MINUTES.get(tf, 5)
        days = trading_days_in_range(period.period_start.date(), period.period_end.date())
        all_agg = []
        for d in days:
            ms = _session_for_day(d)
            start, end = session_bounds(ms)
            candles_1m = await self._candle_repo.get_closed_in_range(
                self._symbol, BASE_TF, _to_utc_naive(start), _to_utc_naive(end)
            )
            if not candles_1m:
                continue
            if minutes <= 1:
                all_agg.extend(candles_1m)
            else:
                all_agg.extend(aggregate_candles(candles_1m, minutes, tf, ms))
        return sorted(all_agg, key=lambda c: c.timestamp)

    async def calculate_period(self, period: CalculationPeriod) -> list[SupportResistanceLevel]:
        if await self._sr_repo.version_exists(self._symbol, period.calculation_version):
            logger.info(
                "S/R skip duplicate version=%s symbol=%s",
                period.calculation_version,
                self._symbol,
            )
            return await self._sr_repo.get_levels_for_version(
                self._symbol, period.calculation_version
            )

        candles = await self._load_aggregated_candles(period)
        if len(candles) < 5:
            logger.warning(
                "S/R insufficient candles symbol=%s version=%s count=%d",
                self._symbol,
                period.calculation_version,
                len(candles),
            )
            return []

        scope = LevelScope(period.scope)
        levels = self._engine.compute_levels(
            candles,
            scope=scope,
            source_timeframe=period.source_timeframe,
            calculation_version=period.calculation_version,
            period_start=period.period_start,
            period_end=period.period_end,
            active_from=period.active_from,
            active_until=None,
            use_lookback=False,
        )
        await self._sr_repo.close_previous_active_until(
            self._symbol,
            period.scope,
            period.active_from,
            exclude_version=period.calculation_version,
        )
        n = await self._sr_repo.upsert_versioned_levels(levels)
        logger.info(
            "S/R persisted symbol=%s version=%s levels=%d inserted=%d period=%s..%s",
            self._symbol,
            period.calculation_version,
            len(levels),
            n,
            period.period_start.date(),
            period.period_end.date(),
        )
        return levels

    async def calculate_previous_global_month(
        self, as_of: datetime | None = None
    ) -> list[SupportResistanceLevel]:
        return await self.calculate_period(previous_completed_month(as_of))

    async def backfill_global(self, as_of: datetime | None = None) -> int:
        earliest = await self._earliest_candle_date()
        if earliest is None:
            return 0
        total = 0
        for period in iter_completed_global_months(earliest, as_of):
            levels = await self.calculate_period(period)
            total += len(levels)
        return total

    async def _earliest_candle_date(self):
        result = await self._session.execute(
            select(func.min(CandleModel.timestamp)).where(
                CandleModel.symbol == self._symbol,
                CandleModel.timeframe == BASE_TF,
                CandleModel.is_closed.is_(True),
            )
        )
        ts = result.scalar_one_or_none()
        if ts is None:
            return None
        if getattr(ts, "tzinfo", None) is None:
            ts = ts.replace(tzinfo=ZoneInfo("UTC"))
        return ts.astimezone(ZoneInfo(self._settings.timezone)).date()

    async def get_active_levels(
        self, as_of: datetime | None = None, *, scope: str | None = None
    ) -> list[SupportResistanceLevel]:
        when = as_of or datetime.now(ZoneInfo(self._settings.timezone))
        return await self._sr_repo.get_levels_as_of(self._symbol, when, scope=scope)
