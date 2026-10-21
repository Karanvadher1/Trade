"""Fetch 1m NIFTY history from Upstox, store in DB, drive live candle updates."""

import asyncio
import logging
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.core.domain.entities.candle import Candle
from app.core.exceptions import UpstoxAPIError
from app.infrastructure.database.repositories.candle_repository import CandleRepository
from app.infrastructure.upstox.feed_parse import MarketOhlcSnapshot, minute_ohlc_matches_forming
from app.infrastructure.upstox.market_data import UpstoxMarketDataService
from app.services.candle_service import (
    BASE_TIMEFRAME,
    CandleService,
    filter_session_candles,
)
from app.services.market_session import (
    bucket_index_from_display,
    current_forming_bucket,
    format_ist_time,
    get_dual_chart_sessions,
    is_market_open_now,
)

logger = logging.getLogger(__name__)

# After a new live candle starts, reconcile this many recent closed 1m rows from broker.
BROKER_RECONCILE_TAIL = 5
HISTORICAL_RECONCILE_DELAY_SEC = 5


class CandleSyncService:
    """1m candles in Postgres are the single source of truth for the chart."""

    def __init__(
        self,
        repo: CandleRepository,
        market_data: UpstoxMarketDataService,
        *,
        symbol: str | None = None,
        instrument_key: str | None = None,
    ) -> None:
        self._repo = repo
        self._market_data = market_data
        self._settings = get_settings()
        self._symbol = symbol or self._settings.nifty_symbol
        self._instrument_key = instrument_key or self._settings.nifty_instrument_key

    def _label(self, candle: Candle) -> Candle:
        return Candle(
            symbol=self._symbol,
            timeframe=BASE_TIMEFRAME,
            timestamp=candle.timestamp,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            volume=candle.volume,
        )

    async def _fetch_1m_historical_range(self) -> tuple[list[Candle], list[Candle]]:
        """
        Step 1 — one historical fetch for NIFTY 1m:
        from_date = yesterday (previous session), to_date = today (current session).
        """
        dual = get_dual_chart_sessions()
        from_date = dual.previous.session_date.strftime("%Y-%m-%d")
        to_date = dual.current.session_date.strftime("%Y-%m-%d")

        raw = await self._market_data.get_historical_candles_v3(
            self._instrument_key, 1, from_date, to_date
        )
        if not raw:
            raw = await self._market_data.get_historical_candles(
                self._instrument_key, "1minute", from_date, to_date
            )

        if not raw:
            # Never invent OHLC when the broker is silent — mock upserts corrupt
            # real NIFTY history (and mid-session gap fills). Caller can retry.
            logger.warning(
                "No 1m historical data for %s (%s → %s); skipping mock fill",
                self._symbol,
                from_date,
                to_date,
            )
            return [], []

        labeled = [self._label(c) for c in raw]
        prev_rows = filter_session_candles(labeled, dual.previous)
        today_rows = filter_session_candles(labeled, dual.current)

        # Today may be missing from historical while market is open — fill via intraday.
        if dual.market_open and not today_rows:
            intraday = await self._market_data.get_intraday_candles_v3(
                self._instrument_key, 1
            )
            if intraday:
                today_rows = filter_session_candles(
                    [self._label(c) for c in intraday], dual.current
                )

        if not prev_rows and not today_rows:
            logger.warning(
                "Broker returned candles but none matched dual sessions for %s",
                self._symbol,
            )

        logger.info(
            "Fetched 1m historical %s: %s → %s (%d prev, %d today)",
            self._symbol,
            from_date,
            to_date,
            len(prev_rows),
            len(today_rows),
        )
        return prev_rows, today_rows

    async def sync_dual_session_1m(self) -> int:
        """
        Fetch yesterday + today 1m from Upstox (or mock), upsert into DB.
        Completed candles → is_closed=True. Today's last row → is_closed=False when market open.
        """
        dual = get_dual_chart_sessions()
        prev_rows, today_rows = await self._fetch_1m_historical_range()
        count = 0

        for candle in prev_rows:
            await self._repo.upsert_candle(candle, is_closed=True)
            count += 1

        if not today_rows:
            await self._repo.delete_forming(self._symbol, BASE_TIMEFRAME)
            return count

        if dual.market_open:
            existing_forming = await self._repo.get_forming_candle(
                self._symbol, BASE_TIMEFRAME
            )
            completed = today_rows[:-1]
            broker_forming = self._ensure_wicks(today_rows[-1])
            for candle in completed:
                await self._repo.upsert_candle(candle, is_closed=True)
                count += 1
            if (
                existing_forming
                and self._normalize_ts(existing_forming.timestamp)
                == self._normalize_ts(broker_forming.timestamp)
            ):
                forming = CandleService.merge_with_broker_forming(
                    existing_forming, broker_forming
                )
            else:
                await self._repo.delete_forming(self._symbol, BASE_TIMEFRAME)
                forming = broker_forming
            await self._repo.upsert_candle(forming, is_closed=False)
            count += 1
        else:
            for candle in today_rows:
                await self._repo.upsert_candle(candle, is_closed=True)
                count += 1
            await self._repo.delete_forming(self._symbol, BASE_TIMEFRAME)

        logger.info("Synced %d 1m candles for %s into DB", count, self._symbol)
        return count

    async def ensure_synced(self) -> None:
        if await self._repo.count_candles(self._symbol, BASE_TIMEFRAME) == 0:
            await self.sync_dual_session_1m()
            return

        dual = get_dual_chart_sessions()
        prev_rows = await self._repo.get_closed_for_session(
            self._symbol, BASE_TIMEFRAME, dual.previous
        )
        if not prev_rows:
            broker_prev, _ = await self._fetch_1m_historical_range()
            for candle in broker_prev:
                await self._repo.upsert_candle(candle, is_closed=True)
            if broker_prev:
                logger.info(
                    "Backfilled %d previous-session 1m candles for %s",
                    len(broker_prev),
                    self._symbol,
                )

        # Heal mid-session holes (downtime / missed rolls) from broker.
        await self.backfill_missing_1m_from_broker()

    async def backfill_missing_1m_from_broker(
        self,
        *,
        broker_lookup: dict[datetime, Candle] | None = None,
    ) -> int:
        """
        Upsert any broker 1m bars that are missing from DB for yesterday+today.

        Live ticks only write the current forming minute; after downtime the
        intervening minutes never land unless we pull them from Upstox.
        """
        lookup = (
            broker_lookup
            if broker_lookup is not None
            else await self._load_broker_1m_lookup()
        )
        if not lookup:
            logger.warning("Backfill skipped — no broker 1m rows for %s", self._symbol)
            return 0

        dual = get_dual_chart_sessions()
        existing: set[datetime] = set()
        for sess in (dual.previous, dual.current):
            for row in await self._repo.get_closed_for_session(
                self._symbol, BASE_TIMEFRAME, sess
            ):
                existing.add(self._normalize_ts(row.timestamp))
        forming = await self._repo.get_forming_candle(self._symbol, BASE_TIMEFRAME)
        if forming:
            existing.add(self._normalize_ts(forming.timestamp))

        forming_bucket: datetime | None = None
        if dual.market_open:
            forming_bucket = self._normalize_ts(
                current_forming_bucket(dual.current, 1)[0]
            )

        # Restrict inserts to dual-session minutes (ignore stray broker keys).
        session_keys: set[datetime] = set()
        for sess in (dual.previous, dual.current):
            for c in filter_session_candles(list(lookup.values()), sess):
                session_keys.add(self._normalize_ts(c.timestamp))

        filled = 0
        for key in sorted(session_keys):
            if key in existing:
                continue
            if forming_bucket is not None and key >= forming_bucket:
                continue
            broker = lookup.get(key)
            if not broker:
                continue
            await self._repo.upsert_candle(self._ensure_wicks(broker), is_closed=True)
            filled += 1

        if filled:
            logger.info(
                "Backfilled %d missing 1m candles for %s from broker",
                filled,
                self._symbol,
            )
        return filled

    def is_period_complete(self, forming: Candle) -> bool:
        dual = get_dual_chart_sessions()
        _, incoming_display, _ = current_forming_bucket(dual.current, 1)
        forming_display = format_ist_time(forming.timestamp, dual.current)
        incoming_idx = bucket_index_from_display(incoming_display, dual.current, 1)
        forming_idx = bucket_index_from_display(forming_display, dual.current, 1)
        return incoming_idx > forming_idx

    def _normalize_ts(self, ts: datetime) -> datetime:
        """UTC-naive minute key — matches broker candles and DB timestamptz rows."""
        if ts.tzinfo is not None:
            ts = ts.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
        return ts.replace(second=0, microsecond=0)

    def _ensure_wicks(self, candle: Candle) -> Candle:
        """Guarantee high/low extend to cover open and close (visible wick tails)."""
        high = max(candle.open, candle.high, candle.close)
        low = min(candle.open, candle.low, candle.close)
        if high == candle.high and low == candle.low:
            return candle
        return replace(candle, high=high, low=low)

    async def _fetch_broker_1m_rows_once(self) -> list[Candle]:
        """Load intraday + historical 1m rows (today and yesterday→today)."""
        rows: list[Candle] = []
        rows.extend(
            self._label(c)
            for c in await self._market_data.get_intraday_candles_v3(
                self._instrument_key, 1
            )
        )

        dual = get_dual_chart_sessions()
        today = dual.current.session_date.strftime("%Y-%m-%d")
        yesterday = dual.previous.session_date.strftime("%Y-%m-%d")

        for from_date, to_date in ((today, today), (yesterday, today)):
            v3 = await self._market_data.get_historical_candles_v3(
                self._instrument_key, 1, from_date, to_date
            )
            rows.extend(self._label(c) for c in v3)

            v2 = await self._market_data.get_historical_candles(
                self._instrument_key, "1minute", from_date, to_date
            )
            rows.extend(self._label(c) for c in v2)

        return rows

    def _broker_lookup(self, rows: list[Candle]) -> dict[datetime, Candle]:
        lookup: dict[datetime, Candle] = {}
        for row in rows:
            lookup[self._normalize_ts(row.timestamp)] = row
        return lookup

    async def _load_broker_1m_lookup(
        self, *, retries: int = 3
    ) -> dict[datetime, Candle]:
        """Broker may lag ~1s after minute roll — retry briefly."""
        for attempt in range(retries):
            lookup = self._broker_lookup(await self._fetch_broker_1m_rows_once())
            if lookup:
                return lookup
            if attempt < retries - 1:
                await asyncio.sleep(0.4)
        return {}

    async def reconcile_last_closed_from_broker(
        self,
        *,
        tail: int = BROKER_RECONCILE_TAIL,
        broker_lookup: dict[datetime, Candle] | None = None,
    ) -> int:
        """
        Fetch broker historical/intraday and update the last N closed 1m rows in DB.
        Called ~5s after a new live candle starts so broker data has settled.
        """
        lookup = broker_lookup if broker_lookup is not None else await self._load_broker_1m_lookup()
        if not lookup:
            logger.warning("Broker reconcile: no 1m rows returned for %s", self._symbol)
            return 0

        dual = get_dual_chart_sessions()
        last_closed = await self._repo.get_last_closed_candles(
            self._symbol, BASE_TIMEFRAME, tail
        )
        updated = 0
        for local in last_closed:
            key = self._normalize_ts(local.timestamp)
            broker = lookup.get(key)
            if not broker:
                logger.debug(
                    "Broker reconcile miss %s key=%s (lookup has %d keys)",
                    self._symbol,
                    key.isoformat(),
                    len(lookup),
                )
                continue
            candle = self._ensure_wicks(broker)
            await self._repo.upsert_candle(candle, is_closed=True)
            updated += 1
            logger.info(
                "Reconciled %s %s from broker (O=%s H=%s L=%s C=%s)",
                self._symbol,
                format_ist_time(key, dual.current),
                candle.open,
                candle.high,
                candle.low,
                candle.close,
            )

        # Also insert any mid-session holes (not only rewrite last N).
        filled = await self.backfill_missing_1m_from_broker(broker_lookup=lookup)
        logger.info(
            "Broker reconcile %s: updated %d/%d recent closed, backfilled %d missing",
            self._symbol,
            updated,
            len(last_closed),
            filled,
        )
        return updated + filled

    async def finalize_completed_candle_from_broker(
        self,
        completed_ts: datetime,
        *,
        fallback: Candle | None = None,
        broker_lookup: dict[datetime, Candle] | None = None,
    ) -> Candle:
        """
        Live rolled forward (e.g. 15:24 started): close 15:23 using broker data
        (or local tick fallback), then caller reconciles last N closed rows.
        """
        target = self._normalize_ts(completed_ts)
        dual = get_dual_chart_sessions()
        display = format_ist_time(target, dual.current)

        lookup = broker_lookup if broker_lookup is not None else await self._load_broker_1m_lookup()
        broker = lookup.get(target)
        local = fallback or await self._repo.get_candle_by_timestamp(
            self._symbol, BASE_TIMEFRAME, target
        )

        if broker:
            completed = self._ensure_wicks(broker)
            source = "broker"
        elif local:
            completed = self._ensure_wicks(local)
            source = "local_ticks"
        else:
            raise ValueError(f"No candle to finalize at {display}")

        await self._repo.upsert_candle(completed, is_closed=True)
        logger.info(
            "Finalized %s %s candle at %s from %s (O=%s H=%s L=%s C=%s)",
            self._symbol,
            display,
            target.isoformat(),
            source,
            completed.open,
            completed.high,
            completed.low,
            completed.close,
        )
        return completed

    async def on_live_tick(
        self,
        price: Decimal,
        volume: int = 0,
        *,
        minute_ohlc: MarketOhlcSnapshot | None = None,
    ) -> Candle | None:
        """
        Persist forming 1m OHLC on every tick:
          open  — unchanged for this minute
          close — latest LTP
          high/low — max/min of stored, LTP, and broker I1
        """
        if not is_market_open_now():
            return None

        forming = await self._repo.get_forming_candle(self._symbol, BASE_TIMEFRAME)
        if not forming:
            await self.sync_dual_session_1m()
            forming = await self._repo.get_forming_candle(self._symbol, BASE_TIMEFRAME)
            if not forming:
                return None

        if self.is_period_complete(forming):
            return None

        merged = self._ensure_wicks(
            CandleService.merge_forming_tick(forming, price, minute_ohlc)
        )
        await self._repo.update_forming_ohlc(
            self._symbol,
            BASE_TIMEFRAME,
            open=merged.open,
            high=merged.high,
            low=merged.low,
            close=merged.close,
            volume=merged.volume,
        )
        return merged

    async def on_period_complete(
        self,
        price: Decimal,
        volume: int = 0,
        *,
        minute_ohlc: MarketOhlcSnapshot | None = None,
    ) -> tuple[Candle | None, Candle | None]:
        """
        Minute rolled (15:23 live done → 15:24 live starts):
        1. Fetch historical/intraday, find 15:23 candle, update DB row (is_closed=true).
        2. Create new forming row at 15:24.
        """
        if not is_market_open_now():
            return None, None

        forming = await self._repo.get_forming_candle(self._symbol, BASE_TIMEFRAME)
        if not forming:
            await self.sync_dual_session_1m()
            forming = await self._repo.get_forming_candle(self._symbol, BASE_TIMEFRAME)
            if not forming:
                return None, None

        completed_ts = self._normalize_ts(forming.timestamp)
        dual = get_dual_chart_sessions()
        new_bucket_ts, _, _ = current_forming_bucket(dual.current, 1)
        new_bucket_ts = self._normalize_ts(new_bucket_ts)

        try:
            broker_lookup = await self._load_broker_1m_lookup()
        except UpstoxAPIError as e:
            from app.infrastructure.upstox.rate_limit import (
                is_rate_limited,
                note_rate_limited_from_error,
            )

            note_rate_limited_from_error(e)
            if is_rate_limited() or e.status_code == 429:
                logger.debug("Period roll using local ticks (rate limit)")
                broker_lookup = {}
            else:
                raise

        completed = await self.finalize_completed_candle_from_broker(
            completed_ts, fallback=forming, broker_lookup=broker_lookup
        )

        # Downtime / missed ticks: forming can jump multiple minutes — save the gap.
        gap_minutes = int((new_bucket_ts - completed_ts).total_seconds() // 60)
        if gap_minutes > 1 and broker_lookup:
            filled = await self.backfill_missing_1m_from_broker(
                broker_lookup=broker_lookup
            )
            if filled:
                logger.info(
                    "Period roll gap %s: %d min jump, backfilled %d 1m bars",
                    self._symbol,
                    gap_minutes,
                    filled,
                )

        await self._repo.delete_forming(self._symbol, BASE_TIMEFRAME)
        if minute_ohlc and minute_ohlc_matches_forming(minute_ohlc, new_bucket_ts):
            new_forming = Candle(
                symbol=self._symbol,
                timeframe=BASE_TIMEFRAME,
                timestamp=new_bucket_ts,
                open=minute_ohlc.open,
                high=minute_ohlc.high,
                low=minute_ohlc.low,
                close=minute_ohlc.close,
                volume=minute_ohlc.volume,
            )
        else:
            new_forming = Candle(
                symbol=self._symbol,
                timeframe=BASE_TIMEFRAME,
                timestamp=new_bucket_ts,
                open=price,
                high=price,
                low=price,
                close=price,
                volume=volume,
            )
        await self._repo.upsert_candle(new_forming, is_closed=False)

        logger.info(
            "Period roll %s: %s → %s",
            self._symbol,
            format_ist_time(completed_ts, dual.current),
            format_ist_time(new_bucket_ts, dual.current),
        )
        return completed, new_forming
