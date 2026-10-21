from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.domain.entities.candle import Candle, OptionCandle
from app.core.interfaces.repositories import ICandleRepository, IOptionCandleRepository
from app.infrastructure.database.models import CandleModel, OptionCandleModel
from app.services.market_session import MarketSession, session_bounds


class CandleRepository(ICandleRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_candle(self, candle: Candle) -> None:
        stmt = insert(CandleModel).values(
            symbol=candle.symbol,
            timeframe=candle.timeframe,
            timestamp=candle.timestamp,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            volume=candle.volume,
            is_closed=True,
        ).on_conflict_do_nothing(constraint="uq_candle")
        await self._session.execute(stmt)

    async def upsert_candle(self, candle: Candle, *, is_closed: bool = True) -> None:
        stmt = (
            insert(CandleModel)
            .values(
                symbol=candle.symbol,
                timeframe=candle.timeframe,
                timestamp=candle.timestamp,
                open=candle.open,
                high=candle.high,
                low=candle.low,
                close=candle.close,
                volume=candle.volume,
                is_closed=is_closed,
            )
            .on_conflict_do_update(
                constraint="uq_candle",
                set_={
                    "open": candle.open,
                    "high": candle.high,
                    "low": candle.low,
                    "close": candle.close,
                    "volume": candle.volume,
                    "is_closed": is_closed,
                },
            )
        )
        await self._session.execute(stmt)

    def _to_entity(self, row: CandleModel) -> Candle:
        return Candle(
            symbol=row.symbol,
            timeframe=row.timeframe,
            timestamp=row.timestamp,
            open=Decimal(str(row.open)),
            high=Decimal(str(row.high)),
            low=Decimal(str(row.low)),
            close=Decimal(str(row.close)),
            volume=row.volume,
        )

    async def count_candles(self, symbol: str, timeframe: str) -> int:
        result = await self._session.execute(
            select(func.count())
            .select_from(CandleModel)
            .where(CandleModel.symbol == symbol, CandleModel.timeframe == timeframe)
        )
        return int(result.scalar() or 0)

    async def get_candles(self, symbol: str, timeframe: str, limit: int = 200) -> list[Candle]:
        result = await self._session.execute(
            select(CandleModel)
            .where(CandleModel.symbol == symbol, CandleModel.timeframe == timeframe)
            .order_by(CandleModel.timestamp.desc())
            .limit(limit)
        )
        rows = result.scalars().all()
        return [self._to_entity(r) for r in reversed(rows)]

    async def get_last_closed_candles(
        self, symbol: str, timeframe: str, limit: int = 5
    ) -> list[Candle]:
        result = await self._session.execute(
            select(CandleModel)
            .where(
                CandleModel.symbol == symbol,
                CandleModel.timeframe == timeframe,
                CandleModel.is_closed.is_(True),
            )
            .order_by(CandleModel.timestamp.desc())
            .limit(limit)
        )
        rows = result.scalars().all()
        return [self._to_entity(r) for r in reversed(rows)]

    async def get_closed_for_session(
        self, symbol: str, timeframe: str, session: MarketSession
    ) -> list[Candle]:
        start, end = session_bounds(session)
        start_utc = start.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
        end_utc = end.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
        result = await self._session.execute(
            select(CandleModel)
            .where(
                CandleModel.symbol == symbol,
                CandleModel.timeframe == timeframe,
                CandleModel.is_closed.is_(True),
                CandleModel.timestamp >= start_utc,
                CandleModel.timestamp <= end_utc,
            )
            .order_by(CandleModel.timestamp.asc())
        )
        return [self._to_entity(r) for r in result.scalars().all()]

    async def get_closed_in_range(
        self,
        symbol: str,
        timeframe: str,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[Candle]:
        """Closed candles with timestamp in [start_utc, end_utc] (UTC-naive)."""
        result = await self._session.execute(
            select(CandleModel)
            .where(
                CandleModel.symbol == symbol,
                CandleModel.timeframe == timeframe,
                CandleModel.is_closed.is_(True),
                CandleModel.timestamp >= start_utc,
                CandleModel.timestamp <= end_utc,
            )
            .order_by(CandleModel.timestamp.asc())
        )
        return [self._to_entity(r) for r in result.scalars().all()]

    async def get_forming_candle(self, symbol: str, timeframe: str) -> Candle | None:
        result = await self._session.execute(
            select(CandleModel)
            .where(
                CandleModel.symbol == symbol,
                CandleModel.timeframe == timeframe,
                CandleModel.is_closed.is_(False),
            )
            .order_by(CandleModel.timestamp.desc())
            .limit(1)
        )
        row = result.scalar_one_or_none()
        return self._to_entity(row) if row else None

    async def get_candle_by_timestamp(
        self, symbol: str, timeframe: str, timestamp: datetime
    ) -> Candle | None:
        result = await self._session.execute(
            select(CandleModel).where(
                CandleModel.symbol == symbol,
                CandleModel.timeframe == timeframe,
                CandleModel.timestamp == timestamp,
            )
        )
        row = result.scalar_one_or_none()
        return self._to_entity(row) if row else None

    async def update_forming_live_tick(
        self, symbol: str, timeframe: str, price: Decimal
    ) -> None:
        """Live tick — close updates every tick; high/low expand for wick tails."""
        forming = await self.get_forming_candle(symbol, timeframe)
        if not forming:
            return
        close = price
        high = max(forming.high, close)
        low = min(forming.low, close)
        await self._session.execute(
            update(CandleModel)
            .where(
                CandleModel.symbol == symbol,
                CandleModel.timeframe == timeframe,
                CandleModel.is_closed.is_(False),
            )
            .values(close=close, high=high, low=low)
        )

    async def update_forming_ohlc(
        self,
        symbol: str,
        timeframe: str,
        *,
        open: Decimal,
        high: Decimal,
        low: Decimal,
        close: Decimal,
        volume: int,
    ) -> None:
        """Apply broker 1m OHLC from full-feed marketOHLC (I1 interval)."""
        await self._session.execute(
            update(CandleModel)
            .where(
                CandleModel.symbol == symbol,
                CandleModel.timeframe == timeframe,
                CandleModel.is_closed.is_(False),
            )
            .values(open=open, high=high, low=low, close=close, volume=volume)
        )

    async def update_forming_tick(
        self,
        symbol: str,
        timeframe: str,
        *,
        close: Decimal,
        high: Decimal,
        low: Decimal,
        volume: int,
    ) -> None:
        await self._session.execute(
            update(CandleModel)
            .where(
                CandleModel.symbol == symbol,
                CandleModel.timeframe == timeframe,
                CandleModel.is_closed.is_(False),
            )
            .values(
                close=close,
                high=high,
                low=low,
                volume=volume,
            )
        )

    async def delete_forming(self, symbol: str, timeframe: str) -> None:
        await self._session.execute(
            delete(CandleModel).where(
                CandleModel.symbol == symbol,
                CandleModel.timeframe == timeframe,
                CandleModel.is_closed.is_(False),
            )
        )


class OptionCandleRepository(IOptionCandleRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    @staticmethod
    def _row_values(candle: OptionCandle) -> dict:
        return {
            "instrument_key": candle.instrument_key,
            "option_symbol": candle.option_symbol,
            "option_type": candle.option_type,
            "strike_price": candle.strike_price,
            "timeframe": candle.timeframe,
            "timestamp": candle.timestamp,
            "open": candle.open,
            "high": candle.high,
            "low": candle.low,
            "close": candle.close,
            "volume": candle.volume,
            "oi": candle.oi,
        }

    async def save_candle(self, candle: OptionCandle) -> None:
        stmt = (
            insert(OptionCandleModel)
            .values(**self._row_values(candle))
            .on_conflict_do_nothing(constraint="uq_option_candle")
        )
        await self._session.execute(stmt)

    async def upsert_candles(self, candles: list[OptionCandle]) -> int:
        """Bulk upsert option OHLC in one statement (sync / backfill path)."""
        if not candles:
            return 0
        values = [self._row_values(c) for c in candles]
        stmt = insert(OptionCandleModel).values(values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_option_candle",
            set_={
                "option_symbol": stmt.excluded.option_symbol,
                "option_type": stmt.excluded.option_type,
                "strike_price": stmt.excluded.strike_price,
                "open": stmt.excluded.open,
                "high": stmt.excluded.high,
                "low": stmt.excluded.low,
                "close": stmt.excluded.close,
                "volume": stmt.excluded.volume,
                "oi": stmt.excluded.oi,
            },
        )
        await self._session.execute(stmt)
        return len(candles)

    async def get_candles(
        self, instrument_key: str, timeframe: str, limit: int = 200
    ) -> list[OptionCandle]:
        result = await self._session.execute(
            select(OptionCandleModel)
            .where(
                OptionCandleModel.instrument_key == instrument_key,
                OptionCandleModel.timeframe == timeframe,
            )
            .order_by(OptionCandleModel.timestamp.desc())
            .limit(limit)
        )
        rows = result.scalars().all()
        return [
            OptionCandle(
                instrument_key=r.instrument_key,
                option_symbol=r.option_symbol,
                option_type=r.option_type,
                strike_price=Decimal(str(r.strike_price)),
                timeframe=r.timeframe,
                timestamp=r.timestamp,
                open=Decimal(str(r.open)),
                high=Decimal(str(r.high)),
                low=Decimal(str(r.low)),
                close=Decimal(str(r.close)),
                volume=r.volume,
                oi=r.oi,
            )
            for r in reversed(rows)
        ]
