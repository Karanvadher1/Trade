from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.domain.enums import LevelScope, LevelType
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.core.interfaces.repositories import ISupportResistanceRepository
from app.infrastructure.database.models import SupportResistanceLevelModel


def row_to_level(r: SupportResistanceLevelModel) -> SupportResistanceLevel:
    raw = r.level_type
    try:
        level_type = LevelType(raw)
    except ValueError:
        level_type = LevelType.SUPPORT if "support" in raw else LevelType.RESISTANCE
    try:
        scope = LevelScope(r.scope or "global")
    except ValueError:
        scope = LevelScope.GLOBAL
    return SupportResistanceLevel(
        id=r.id,
        symbol=r.symbol,
        level_type=level_type,
        price=Decimal(str(r.price)),
        touch_count=r.touch_count,
        volume_score=Decimal(str(r.volume_score or 0)),
        scope=scope,
        strength=Decimal(str(r.strength or 0)),
        swing_type=r.swing_type,
        source_data_timeframe=r.source_data_timeframe,
        calculation_version=r.calculation_version,
        period_start=r.period_start,
        period_end=r.period_end,
        active_from=r.active_from,
        active_until=r.active_until,
    )


class SupportResistanceRepository(ISupportResistanceRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_levels(self, levels: list[SupportResistanceLevel]) -> None:
        """Replace unversioned (legacy/ephemeral) levels for the symbol."""
        if not levels:
            return
        symbol = levels[0].symbol
        await self._session.execute(
            delete(SupportResistanceLevelModel).where(
                SupportResistanceLevelModel.symbol == symbol,
                SupportResistanceLevelModel.calculation_version.is_(None),
            )
        )
        for level in levels:
            self._session.add(
                SupportResistanceLevelModel(
                    symbol=level.symbol,
                    level_type=level.level_type.value,
                    scope=level.scope.value,
                    price=level.price,
                    touch_count=level.touch_count,
                    volume_score=level.volume_score,
                    strength=level.strength,
                    swing_type=level.swing_type,
                    source_data_timeframe=level.source_data_timeframe,
                    calculation_version=level.calculation_version,
                    period_start=level.period_start,
                    period_end=level.period_end,
                    active_from=level.active_from,
                    active_until=level.active_until,
                )
            )
        await self._session.flush()

    async def delete_levels_for_version(
        self,
        symbol: str,
        calculation_version: str,
        *,
        scope: str | None = None,
    ) -> int:
        """Remove all rows for a calculation version (used before 15m replace-persist)."""
        conditions = [
            SupportResistanceLevelModel.symbol == symbol,
            SupportResistanceLevelModel.calculation_version == calculation_version,
        ]
        if scope is not None:
            conditions.append(SupportResistanceLevelModel.scope == scope)
        result = await self._session.execute(
            delete(SupportResistanceLevelModel).where(and_(*conditions))
        )
        await self._session.flush()
        return int(result.rowcount or 0)

    async def upsert_versioned_levels(self, levels: list[SupportResistanceLevel]) -> int:
        if not levels:
            return 0
        inserted = 0
        for level in levels:
            if not level.calculation_version:
                continue
            stmt = (
                insert(SupportResistanceLevelModel)
                .values(
                    symbol=level.symbol,
                    level_type=level.level_type.value,
                    scope=level.scope.value,
                    price=level.price,
                    touch_count=level.touch_count,
                    volume_score=level.volume_score,
                    strength=level.strength,
                    swing_type=level.swing_type,
                    source_data_timeframe=level.source_data_timeframe,
                    calculation_version=level.calculation_version,
                    period_start=level.period_start,
                    period_end=level.period_end,
                    active_from=level.active_from,
                    active_until=level.active_until,
                )
                .on_conflict_do_nothing(constraint="uq_sr_level_version_price")
            )
            result = await self._session.execute(stmt)
            inserted += result.rowcount or 0
        await self._session.flush()
        return inserted

    async def version_exists(self, symbol: str, calculation_version: str) -> bool:
        result = await self._session.execute(
            select(SupportResistanceLevelModel.id)
            .where(
                SupportResistanceLevelModel.symbol == symbol,
                SupportResistanceLevelModel.calculation_version == calculation_version,
            )
            .limit(1)
        )
        return result.scalar_one_or_none() is not None

    async def close_previous_active_until(
        self,
        symbol: str,
        scope: str,
        active_until: datetime,
        *,
        exclude_version: str,
    ) -> None:
        result = await self._session.execute(
            select(SupportResistanceLevelModel).where(
                SupportResistanceLevelModel.symbol == symbol,
                SupportResistanceLevelModel.scope == scope,
                SupportResistanceLevelModel.calculation_version.is_not(None),
                SupportResistanceLevelModel.calculation_version != exclude_version,
                SupportResistanceLevelModel.active_until.is_(None),
                SupportResistanceLevelModel.active_from.is_not(None),
                SupportResistanceLevelModel.active_from < active_until,
            )
        )
        for row in result.scalars().all():
            row.active_until = active_until
        await self._session.flush()

    async def get_levels(self, symbol: str) -> list[SupportResistanceLevel]:
        return await self.get_levels_as_of(symbol, datetime.utcnow())

    async def get_levels_as_of(
        self,
        symbol: str,
        as_of: datetime,
        *,
        scope: str | None = None,
    ) -> list[SupportResistanceLevel]:
        as_of_aware = (
            as_of if as_of.tzinfo is not None else as_of.replace(tzinfo=ZoneInfo("UTC"))
        )
        conditions = [
            SupportResistanceLevelModel.symbol == symbol,
            SupportResistanceLevelModel.calculation_version.is_not(None),
            SupportResistanceLevelModel.active_from.is_not(None),
            SupportResistanceLevelModel.active_from <= as_of_aware,
            or_(
                SupportResistanceLevelModel.active_until.is_(None),
                SupportResistanceLevelModel.active_until > as_of_aware,
            ),
        ]
        if scope:
            conditions.append(SupportResistanceLevelModel.scope == scope)

        result = await self._session.execute(
            select(SupportResistanceLevelModel)
            .where(and_(*conditions))
            .order_by(SupportResistanceLevelModel.price)
        )
        levels = [row_to_level(r) for r in result.scalars().all()]
        if levels:
            return levels

        legacy = await self._session.execute(
            select(SupportResistanceLevelModel)
            .where(
                SupportResistanceLevelModel.symbol == symbol,
                SupportResistanceLevelModel.calculation_version.is_(None),
            )
            .order_by(SupportResistanceLevelModel.price)
        )
        return [row_to_level(r) for r in legacy.scalars().all()]

    async def get_levels_for_version(
        self, symbol: str, calculation_version: str
    ) -> list[SupportResistanceLevel]:
        result = await self._session.execute(
            select(SupportResistanceLevelModel)
            .where(
                SupportResistanceLevelModel.symbol == symbol,
                SupportResistanceLevelModel.calculation_version == calculation_version,
            )
            .order_by(SupportResistanceLevelModel.price)
        )
        return [row_to_level(r) for r in result.scalars().all()]
