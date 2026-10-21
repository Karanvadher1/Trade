"""OHLCV fetch/cache for consolidation equities (separate from NIFTY candles)."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.domain.entities.candle import Candle
from app.infrastructure.database.models import EquityCandleModel
from app.infrastructure.upstox.market_data import UpstoxMarketDataService
from app.services.consolidation.defaults import TIMEFRAME_MINUTES, ConsolidationConfig

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")


class EquityOHLCVService:
    def __init__(
        self,
        session: AsyncSession,
        market_data: UpstoxMarketDataService,
        config: ConsolidationConfig | None = None,
    ) -> None:
        self._session = session
        self._market_data = market_data
        self._config = config or ConsolidationConfig()

    async def get_candles(
        self,
        instrument_key: str,
        timeframe: str,
        *,
        limit: int = 120,
        ensure_fresh: bool = True,
    ) -> list[Candle]:
        timeframe = timeframe.lower()
        if ensure_fresh:
            try:
                await self.sync_candles(instrument_key, timeframe)
            except Exception as exc:
                logger.warning("Candle sync failed %s %s: %s", instrument_key, timeframe, exc)

        result = await self._session.execute(
            select(EquityCandleModel)
            .where(
                EquityCandleModel.instrument_key == instrument_key,
                EquityCandleModel.timeframe == timeframe,
                EquityCandleModel.is_closed.is_(True),
            )
            .order_by(EquityCandleModel.timestamp.desc())
            .limit(limit)
        )
        rows = list(reversed(result.scalars().all()))
        return [
            Candle(
                symbol=instrument_key.split("|")[-1],
                timeframe=timeframe,
                timestamp=r.timestamp,
                open=Decimal(str(r.open)),
                high=Decimal(str(r.high)),
                low=Decimal(str(r.low)),
                close=Decimal(str(r.close)),
                volume=int(r.volume or 0),
            )
            for r in rows
        ]

    async def sync_candles(self, instrument_key: str, timeframe: str) -> int:
        timeframe = timeframe.lower()
        candles = await self._fetch_from_broker(instrument_key, timeframe)
        if not candles:
            return 0
        return await self._upsert_many(instrument_key, timeframe, candles)

    async def _fetch_from_broker(self, instrument_key: str, timeframe: str) -> list[Candle]:
        today = datetime.now(IST).date()
        lookback = self._config.lookback_candles + self._config.atr_period * 3 + 10

        if timeframe in ("5m", "15m", "30m"):
            minutes = TIMEFRAME_MINUTES[timeframe]
            # Prefer intraday; fall back to recent historical days
            intraday = await self._market_data.get_intraday_candles_v3(instrument_key, minutes)
            if len(intraday) >= lookback:
                return intraday
            from_d = (today - timedelta(days=10)).isoformat()
            hist = await self._market_data.get_historical_candles_v3(
                instrument_key, minutes, from_d, today.isoformat()
            )
            merged = _merge_candles(hist, intraday)
            return merged

        if timeframe == "1h":
            base = await self._fetch_from_broker(instrument_key, "30m")
            return _aggregate(base, 2, "1h")

        if timeframe == "4h":
            base = await self._fetch_from_broker(instrument_key, "30m")
            return _aggregate(base, 8, "4h")

        if timeframe == "1d":
            from_d = (today - timedelta(days=max(lookback + 30, 120))).isoformat()
            return await self._market_data.get_historical_candles(
                instrument_key, "day", from_d, today.isoformat()
            )

        raise ValueError(f"Unsupported timeframe: {timeframe}")

    async def _upsert_many(
        self, instrument_key: str, timeframe: str, candles: list[Candle]
    ) -> int:
        count = 0
        for c in candles:
            ts = c.timestamp
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            stmt = (
                insert(EquityCandleModel)
                .values(
                    instrument_key=instrument_key,
                    timeframe=timeframe,
                    timestamp=ts,
                    open=float(c.open),
                    high=float(c.high),
                    low=float(c.low),
                    close=float(c.close),
                    volume=int(c.volume or 0),
                    is_closed=True,
                    created_at=datetime.now(timezone.utc),
                )
                .on_conflict_do_update(
                    constraint="uq_equity_candle",
                    set_={
                        "open": float(c.open),
                        "high": float(c.high),
                        "low": float(c.low),
                        "close": float(c.close),
                        "volume": int(c.volume or 0),
                        "is_closed": True,
                    },
                )
            )
            await self._session.execute(stmt)
            count += 1
        await self._session.flush()
        return count

    async def pause(self) -> None:
        await asyncio.sleep(self._config.candle_fetch_pause_ms / 1000.0)


def _merge_candles(a: list[Candle], b: list[Candle]) -> list[Candle]:
    by_ts: dict[datetime, Candle] = {}
    for c in a + b:
        by_ts[c.timestamp] = c
    return sorted(by_ts.values(), key=lambda c: c.timestamp)


def _aggregate(candles: list[Candle], group_size: int, timeframe: str) -> list[Candle]:
    if group_size <= 1 or not candles:
        return candles
    out: list[Candle] = []
    for i in range(0, len(candles) - group_size + 1, group_size):
        chunk = candles[i : i + group_size]
        if len(chunk) < group_size:
            break
        out.append(
            Candle(
                symbol=chunk[0].symbol,
                timeframe=timeframe,
                timestamp=chunk[0].timestamp,
                open=chunk[0].open,
                high=max(c.high for c in chunk),
                low=min(c.low for c in chunk),
                close=chunk[-1].close,
                volume=sum(int(c.volume or 0) for c in chunk),
            )
        )
    return out
