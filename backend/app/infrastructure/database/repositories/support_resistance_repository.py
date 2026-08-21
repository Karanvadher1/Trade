from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.domain.enums import LevelType
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.core.interfaces.repositories import ISupportResistanceRepository
from app.infrastructure.database.models import SupportResistanceLevelModel


class SupportResistanceRepository(ISupportResistanceRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_levels(self, levels: list[SupportResistanceLevel]) -> None:
        if not levels:
            return
        symbol = levels[0].symbol
        await self._session.execute(
            delete(SupportResistanceLevelModel).where(
                SupportResistanceLevelModel.symbol == symbol
            )
        )
        for level in levels:
            self._session.add(
                SupportResistanceLevelModel(
                    symbol=level.symbol,
                    level_type=level.level_type.value,
                    price=level.price,
                    touch_count=level.touch_count,
                    volume_score=level.volume_score,
                )
            )
        await self._session.flush()

    async def get_levels(self, symbol: str) -> list[SupportResistanceLevel]:
        result = await self._session.execute(
            select(SupportResistanceLevelModel)
            .where(SupportResistanceLevelModel.symbol == symbol)
            .order_by(SupportResistanceLevelModel.price)
        )
        return [
            SupportResistanceLevel(
                symbol=r.symbol,
                level_type=LevelType(r.level_type),
                price=Decimal(str(r.price)),
                touch_count=r.touch_count,
                volume_score=Decimal(str(r.volume_score)),
            )
            for r in result.scalars().all()
        ]
