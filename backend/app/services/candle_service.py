import hashlib
import logging
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.core.domain.entities.candle import Candle
from app.infrastructure.database.repositories.candle_repository import CandleRepository
from app.infrastructure.upstox.market_data import UpstoxMarketDataService
from app.services.market_session import (
    DualChartSessions,
    MarketSession,
    bucket_index_from_candle,
    candle_in_session,
    format_ist_date,
    format_ist_time,
    get_dual_chart_sessions,
    session_bounds,
)

logger = logging.getLogger(__name__)

# Upstox intervals — V3 intraday for minute TFs; V2 historical for past days
BASE_TIMEFRAME = "1m"
TIMEFRAME_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "30m": 30}
UPSTOX_V2_INTERVAL = {"1m": "1minute", "30m": "30minute"}
UPSTOX_V3_MINUTES = {1, 3, 5, 15, 30}

# Fixed epoch so x-axis reads as HH:MM (09:15–15:30) for the first session.
MARKET_CHART_BASE = 946_684_800  # 2000-01-01 00:00:00 UTC
LOGICAL_TIME_BASE = MARKET_CHART_BASE  # alias for live updates


def candle_market_clock_time(ts: datetime, session: MarketSession) -> int:
    """Map candle IST clock to chart seconds (09:15 → base+09:15, etc.)."""
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=ZoneInfo("UTC"))
    local = ts.astimezone(session.timezone)
    return MARKET_CHART_BASE + local.hour * 3600 + local.minute * 60


@dataclass
class ChartCandlePoint:
    time: int
    display_time: str
    display_date: str
    session: str
    open: float
    high: float
    low: float
    close: float
    volume: int
    timestamp: str


@dataclass
class DualChartResult:
    timeframe: str
    market_open: bool
    source: str
    paper_trading: bool
    sessions: list[dict]
    boundary_index: int
    candles: list[ChartCandlePoint] = field(default_factory=list)


@dataclass
class HistoricalChartResult:
    timeframe: str
    market_open: bool
    source: str
    paper_trading: bool
    sessions: list[dict]
    boundary_index: int
    candles: list[ChartCandlePoint] = field(default_factory=list)


@dataclass
class LiveCandleResult:
    timeframe: str
    market_open: bool
    source: str
    boundary_index: int = 0
    historical_last_time: int = 0
    candle: ChartCandlePoint | None = None


@dataclass
class ChartSplitResult:
    timeframe: str
    market_open: bool
    source: str
    paper_trading: bool
    sessions: list[dict]
    boundary_index: int
    historical_last_time: int
    historical: list[ChartCandlePoint] = field(default_factory=list)
    live: ChartCandlePoint | None = None


@dataclass
class _SessionCandleSplit:
    prev_candles: list[Candle]
    curr_completed: list[Candle]
    forming: Candle | None
    prev_live: bool
    curr_live: bool


def _seeded_float(seed: str, index: int, lo: float, hi: float) -> float:
    digest = hashlib.sha256(f"{seed}:{index}".encode()).hexdigest()
    ratio = int(digest[:8], 16) / 0xFFFFFFFF
    return lo + ratio * (hi - lo)


def _label_candles(candles: list[Candle], symbol: str, timeframe: str) -> list[Candle]:
    return [replace(c, symbol=symbol, timeframe=timeframe) for c in candles]


def _sandbox_day_target(symbol: str, session: MarketSession) -> Decimal:
    """Deterministic end-of-day price per session (sandbox only)."""
    settings = get_settings()
    seed = f"{symbol}:target:{session.session_date.isoformat()}"
    offset = _seeded_float(seed, 0, -120, -20)
    return Decimal(str(round(settings.sandbox_nifty_ltp + offset, 2)))


def generate_session_candles(
    symbol: str,
    timeframe: str,
    session: MarketSession,
    full_day: bool = True,
    start_price: Decimal | None = None,
    live_close: Decimal | None = None,
) -> list[Candle]:
    minutes = TIMEFRAME_MINUTES.get(timeframe, 3)
    start, end = session_bounds(session)
    tz = session.timezone

    if not full_day and session.label == "current":
        now = datetime.now(tz).replace(second=0, microsecond=0)
        end = min(end, now)

    seed = f"{symbol}:{timeframe}:{session.session_date.isoformat()}"
    day_target = live_close or _sandbox_day_target(symbol, session)
    price = start_price or (day_target - Decimal("80"))

    # Pre-count bars so the last candle can land on the session target price
    cursor = start
    bar_count = 0
    while cursor < end:
        bar_count += 1
        cursor += timedelta(minutes=minutes)

    candles: list[Candle] = []
    cursor = start
    for i in range(bar_count):
        open_p = price
        is_last = i == bar_count - 1
        if is_last:
            close_p = day_target
        else:
            drift = Decimal(str(round(_seeded_float(seed, i + 1, -18, 18), 2)))
            progress = Decimal(str((i + 1) / max(bar_count, 1)))
            toward_target = (day_target - price) * progress * Decimal("0.15")
            close_p = price + drift + toward_target
        wick = Decimal(str(round(_seeded_float(seed, i + 2, 2, 12), 2)))
        high_p = max(open_p, close_p) + wick
        low_p = min(open_p, close_p) - wick
        vol = int(_seeded_float(seed, i + 3, 40000, 150000))

        candles.append(
            Candle(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=cursor.astimezone(ZoneInfo("UTC")).replace(tzinfo=None),
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=vol,
            )
        )
        price = close_p
        cursor += timedelta(minutes=minutes)

    return candles


def _market_open_minutes(session: MarketSession) -> int:
    return session.open_time.hour * 60 + session.open_time.minute


def aggregate_candles(
    candles: list[Candle],
    target_minutes: int,
    timeframe: str,
    session: MarketSession,
) -> list[Candle]:
    """Aggregate 1m candles aligned to market open (09:15) like Upstox."""
    if not candles or target_minutes <= 1:
        return candles

    tz = session.timezone
    open_mins = _market_open_minutes(session)
    buckets: dict[datetime, list[Candle]] = {}

    for c in candles:
        local = c.timestamp.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)
        candle_mins = local.hour * 60 + local.minute
        mins_from_open = candle_mins - open_mins
        if mins_from_open < 0:
            continue
        bucket_idx = mins_from_open // target_minutes
        bucket_mins = open_mins + bucket_idx * target_minutes
        key = local.replace(
            hour=bucket_mins // 60,
            minute=bucket_mins % 60,
            second=0,
            microsecond=0,
        )
        buckets.setdefault(key, []).append(c)

    aggregated = []
    for ts in sorted(buckets.keys()):
        group = sorted(buckets[ts], key=lambda c: c.timestamp)
        aggregated.append(
            Candle(
                symbol=group[0].symbol,
                timeframe=timeframe,
                timestamp=ts.astimezone(ZoneInfo("UTC")).replace(tzinfo=None),
                open=group[0].open,
                high=max(c.high for c in group),
                low=min(c.low for c in group),
                close=group[-1].close,
                volume=sum(c.volume for c in group),
            )
        )
    return aggregated


def filter_session_candles(candles: list[Candle], session: MarketSession) -> list[Candle]:
    filtered = [c for c in candles if candle_in_session(c.timestamp, session)]
    return sorted(filtered, key=lambda c: c.timestamp)


def closed_1m_in_forming_bucket(
    closed_1m: list[Candle],
    forming_1m: Candle,
    session: MarketSession,
    target_minutes: int,
) -> list[Candle]:
    """Closed 1m rows that share the same aggregate bucket as the forming 1m bar."""
    forming_bucket = bucket_index_from_candle(forming_1m.timestamp, session, target_minutes)
    return sorted(
        [
            c
            for c in closed_1m
            if bucket_index_from_candle(c.timestamp, session, target_minutes) == forming_bucket
        ],
        key=lambda c: c.timestamp,
    )


def aggregate_forming_bucket(
    closed_1m_all: list[Candle],
    forming_1m: Candle,
    target_minutes: int,
    timeframe: str,
    session: MarketSession,
) -> Candle:
    """
    Live higher-TF candle from 1m rows in the active bucket.

    Example 3m at 09:17 forming:
      closed 09:15 + 09:16 + forming 09:17
      open  = open of 09:15
      close = close of 09:17
      high  = max(high) across bucket
      low   = min(low) across bucket
    """
    if target_minutes <= 1:
        return forming_1m
    in_bucket = closed_1m_in_forming_bucket(
        closed_1m_all, forming_1m, session, target_minutes
    )
    rows = in_bucket + [forming_1m]
    aggregated = aggregate_candles(rows, target_minutes, timeframe, session)
    return aggregated[-1] if aggregated else forming_1m


def exclude_forming_bucket_1m(
    closed_1m: list[Candle],
    forming_1m: Candle | None,
    session: MarketSession,
    target_minutes: int,
) -> list[Candle]:
    """
    Drop closed 1m rows that belong to the same aggregate bucket as the forming bar.

    Prevents a partial higher-TF bucket from appearing in historical while the live
    bar is placed on the next slot (which looks like a missing second-to-last candle).
    """
    if not forming_1m or target_minutes <= 1:
        return closed_1m
    forming_bucket = bucket_index_from_candle(forming_1m.timestamp, session, target_minutes)
    return [
        c
        for c in closed_1m
        if bucket_index_from_candle(c.timestamp, session, target_minutes) < forming_bucket
    ]


def _max_prev_bucket(
    previous: list[Candle],
    previous_session: MarketSession,
    minutes: int,
) -> int:
    max_bucket = -1
    for c in previous:
        max_bucket = max(
            max_bucket, bucket_index_from_candle(c.timestamp, previous_session, minutes)
        )
    return max_bucket


def _candle_to_point(
    c: Candle,
    chart_time: int,
    session_role: str,
    session: MarketSession,
) -> ChartCandlePoint:
    return ChartCandlePoint(
        time=chart_time,
        display_time=format_ist_time(c.timestamp, session),
        display_date=format_ist_date(c.timestamp, session),
        session=session_role,
        open=float(c.open),
        high=float(c.high),
        low=float(c.low),
        close=float(c.close),
        volume=c.volume,
        timestamp=c.timestamp.isoformat(),
    )


def merge_sessions_continuous(
    previous: list[Candle],
    current: list[Candle],
    previous_session: MarketSession,
    current_session: MarketSession,
    timeframe: str,
) -> tuple[list[ChartCandlePoint], int]:
    """
    Merge two sessions on one axis aligned to Upstox buckets (09:15 = slot 0).

    - Each candle maps to (market-open bucket index) * timeframe step.
    - Duplicate buckets collapse to one bar (fixes repetitive candles).
    - Missing buckets leave a gap on the axis (fixes compressed/misplaced bars).
    - Current session continues after the previous session's last bucket (no overnight gap).
    """
    minutes = TIMEFRAME_MINUTES.get(timeframe, 3)
    step = minutes * 60
    by_time: dict[int, ChartCandlePoint] = {}

    max_prev_bucket = -1
    for c in sorted(previous, key=lambda x: x.timestamp):
        bucket = bucket_index_from_candle(c.timestamp, previous_session, minutes)
        max_prev_bucket = max(max_prev_bucket, bucket)
        chart_time = MARKET_CHART_BASE + bucket * step
        by_time[chart_time] = _candle_to_point(c, chart_time, "previous", previous_session)

    day2_offset = max_prev_bucket + 1 if previous else 0
    for c in sorted(current, key=lambda x: x.timestamp):
        bucket = bucket_index_from_candle(c.timestamp, current_session, minutes)
        chart_time = MARKET_CHART_BASE + (day2_offset + bucket) * step
        by_time[chart_time] = _candle_to_point(c, chart_time, "current", current_session)

    points = sorted(by_time.values(), key=lambda p: p.time)
    boundary = sum(1 for p in points if p.session == "previous")
    return points, boundary


class CandleService:
    def __init__(
        self,
        candle_repo: CandleRepository,
        market_data: UpstoxMarketDataService,
    ) -> None:
        self._repo = candle_repo
        self._market_data = market_data
        self._settings = get_settings()

    def _resolve_source(self, prev_live: bool, curr_live: bool) -> str:
        if prev_live and curr_live:
            return "upstox"
        if prev_live or curr_live:
            return "mixed"
        return "mock"

    def _aggregate_session(
        self,
        candles_1m: list[Candle],
        timeframe: str,
        session: MarketSession,
    ) -> list[Candle]:
        if timeframe == BASE_TIMEFRAME:
            return candles_1m
        target = TIMEFRAME_MINUTES.get(timeframe, 3)
        return aggregate_candles(candles_1m, target, timeframe, session)

    def _aggregate_forming(
        self,
        closed_1m_all: list[Candle],
        forming_1m: Candle | None,
        timeframe: str,
        session: MarketSession,
    ) -> Candle | None:
        if not forming_1m:
            return None
        target = TIMEFRAME_MINUTES.get(timeframe, 3)
        return aggregate_forming_bucket(
            closed_1m_all, forming_1m, target, timeframe, session
        )

    async def _load_dual_split(self, symbol: str, timeframe: str) -> tuple[_SessionCandleSplit, DualChartSessions]:
        """Load chart data from DB 1m candles; aggregate for higher timeframes."""
        dual = get_dual_chart_sessions()

        prev_1m = await self._repo.get_closed_for_session(symbol, BASE_TIMEFRAME, dual.previous)
        curr_closed_1m_all = await self._repo.get_closed_for_session(
            symbol, BASE_TIMEFRAME, dual.current
        )
        forming_1m = (
            await self._repo.get_forming_candle(symbol, BASE_TIMEFRAME)
            if dual.market_open
            else None
        )

        target_mins = TIMEFRAME_MINUTES.get(timeframe, 3)
        curr_closed_1m_hist = (
            exclude_forming_bucket_1m(
                curr_closed_1m_all, forming_1m, dual.current, target_mins
            )
            if forming_1m
            else curr_closed_1m_all
        )

        has_db = bool(prev_1m or curr_closed_1m_all or forming_1m)
        prev_live = has_db
        curr_live = has_db

        prev_candles = self._aggregate_session(prev_1m, timeframe, dual.previous)
        curr_completed = self._aggregate_session(
            curr_closed_1m_hist, timeframe, dual.current
        )
        forming = self._aggregate_forming(
            curr_closed_1m_all, forming_1m, timeframe, dual.current
        )

        split = _SessionCandleSplit(
            prev_candles=prev_candles,
            curr_completed=curr_completed,
            forming=forming,
            prev_live=prev_live,
            curr_live=curr_live,
        )
        return split, dual

    def _historical_last_time(self, historical: list[ChartCandlePoint]) -> int:
        return historical[-1].time if historical else 0

    def _live_chart_time(
        self,
        forming: Candle,
        timeframe: str,
        previous: list[Candle],
        previous_session: MarketSession,
        current_session: MarketSession,
    ) -> int:
        minutes = TIMEFRAME_MINUTES.get(timeframe, 3)
        step = minutes * 60
        bucket = bucket_index_from_candle(forming.timestamp, current_session, minutes)
        day2_offset = _max_prev_bucket(previous, previous_session, minutes) + 1
        if previous:
            return MARKET_CHART_BASE + (day2_offset + bucket) * step
        return MARKET_CHART_BASE + bucket * step

    def _forming_to_point(
        self,
        forming: Candle,
        chart_time: int,
        session: MarketSession,
    ) -> ChartCandlePoint:
        return ChartCandlePoint(
            time=chart_time,
            display_time=format_ist_time(forming.timestamp, session),
            display_date=format_ist_date(forming.timestamp, session),
            session="current",
            open=float(forming.open),
            high=float(forming.high),
            low=float(forming.low),
            close=float(forming.close),
            volume=forming.volume,
            timestamp=forming.timestamp.isoformat(),
        )

    def _build_from_split(
        self, symbol: str, timeframe: str, split: _SessionCandleSplit, dual: DualChartSessions
    ) -> ChartSplitResult:
        source = self._resolve_source(split.prev_live, split.curr_live)
        historical, boundary = merge_sessions_continuous(
            split.prev_candles,
            split.curr_completed,
            dual.previous,
            dual.current,
            timeframe,
        )
        hist_last_time = self._historical_last_time(historical)
        live_point: ChartCandlePoint | None = None
        if dual.market_open and split.forming:
            chart_time = self._live_chart_time(
                split.forming,
                timeframe,
                split.prev_candles,
                dual.previous,
                dual.current,
            )
            if hist_last_time > 0 and chart_time <= hist_last_time:
                step = TIMEFRAME_MINUTES.get(timeframe, 3) * 60
                chart_time = hist_last_time + step
            live_point = self._forming_to_point(split.forming, chart_time, dual.current)

        return ChartSplitResult(
            timeframe=timeframe,
            market_open=dual.market_open,
            source=source,
            paper_trading=self._settings.upstox_sandbox,
            sessions=[
                {"date": dual.previous.session_date.isoformat(), "role": "previous"},
                {"date": dual.current.session_date.isoformat(), "role": "current"},
            ],
            boundary_index=boundary,
            historical_last_time=hist_last_time,
            historical=historical,
            live=live_point,
        )

    async def get_chart_split(self, symbol: str, timeframe: str) -> ChartSplitResult:
        """Chart from DB 1m candles; higher timeframes are aggregated locally."""
        split, dual = await self._load_dual_split(symbol, timeframe)
        return self._build_from_split(symbol, timeframe, split, dual)

    def live_point_to_payload(self, live: ChartCandlePoint, historical_last_time: int) -> dict:
        return {
            "time": live.time,
            "chart_time": live.time,
            "timestamp": live.timestamp,
            "historical_last_time": historical_last_time,
            "open": live.open,
            "high": live.high,
            "low": live.low,
            "close": live.close,
            "volume": live.volume,
            "display_time": live.display_time,
            "display_date": live.display_date,
            "is_live": True,
        }

    @staticmethod
    def ensure_forming_wicks(candle: Candle) -> Candle:
        """Guarantee high/low cover open and close (visible wick tails)."""
        from dataclasses import replace

        high = max(candle.open, candle.high, candle.close)
        low = min(candle.open, candle.low, candle.close)
        if high == candle.high and low == candle.low:
            return candle
        return replace(candle, high=high, low=low)

    @staticmethod
    def merge_forming_tick(
        forming: Candle,
        price: Decimal,
        minute_ohlc: "MarketOhlcSnapshot | None" = None,
    ) -> Candle:
        """
        Merge one live tick into the forming 1m row.

        - open: broker I1 open when available, else unchanged
        - close: latest LTP (changes every tick)
        - high/low: expand with LTP, open, and broker I1
        - volume: from I1 when available, else unchanged
        """
        from app.infrastructure.upstox.feed_parse import minute_ohlc_matches_forming

        open_ = forming.open
        close = price
        high = max(forming.high, close)
        low = min(forming.low, close)
        volume = forming.volume
        if minute_ohlc and minute_ohlc_matches_forming(minute_ohlc, forming.timestamp):
            open_ = minute_ohlc.open
            high = max(high, minute_ohlc.high, open_, close)
            low = min(low, minute_ohlc.low, open_, close)
            volume = minute_ohlc.volume

        return CandleService.ensure_forming_wicks(
            Candle(
                symbol=forming.symbol,
                timeframe=forming.timeframe,
                timestamp=forming.timestamp,
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=volume,
            )
        )

    @staticmethod
    def merge_with_broker_forming(live: Candle, broker: Candle) -> Candle:
        """
        Combine tick-built forming row with broker historical partial minute.
        Used on sync/refresh — keeps live close, broker open, widest high/low.
        """
        open_ = broker.open
        close = live.close
        high = max(live.high, broker.high, open_, close)
        low = min(live.low, broker.low, open_, close)
        return CandleService.ensure_forming_wicks(
            Candle(
                symbol=live.symbol,
                timeframe=live.timeframe,
                timestamp=live.timestamp,
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=max(live.volume, broker.volume),
            )
        )

    @staticmethod
    def touch_forming_1m(
        forming: Candle,
        price: Decimal,
        minute_ohlc: "MarketOhlcSnapshot | None" = None,
    ) -> Candle:
        """Alias for merge_forming_tick (DB + chart use the same rules)."""
        return CandleService.merge_forming_tick(forming, price, minute_ohlc)

    def live_tick_payload_from_forming(
        self,
        *,
        forming_1m: Candle,
        timeframe: str,
        historical_last_time: int,
        curr_closed_1m_all: list[Candle],
        prev_candles_tf: list[Candle],
        dual: DualChartSessions,
    ) -> dict | None:
        """Build chart_tick payload without re-querying the database."""
        target = TIMEFRAME_MINUTES.get(timeframe, 3)
        if timeframe == BASE_TIMEFRAME:
            bar_candle = forming_1m
        else:
            bar_candle = aggregate_forming_bucket(
                curr_closed_1m_all, forming_1m, target, timeframe, dual.current
            )
            if not bar_candle:
                return None

        chart_time = self._live_chart_time(
            forming_1m, timeframe, prev_candles_tf, dual.previous, dual.current
        )
        if historical_last_time > 0 and chart_time <= historical_last_time:
            chart_time = historical_last_time + target * 60

        live_point = self._forming_to_point(bar_candle, chart_time, dual.current)
        payload = self.live_close_tick_to_payload(live_point, timeframe, historical_last_time)
        payload["close"] = live_point.close
        payload["volume"] = live_point.volume
        return payload

    def live_close_tick_to_payload(self, live: ChartCandlePoint, timeframe: str, historical_last_time: int) -> dict:
        """
        Live tick payload.

        Upstox WebSocket full mode sends marketOHLC I1; ltpc fallback derives high/low from LTP.
        We derive wicks in DB on each tick:
          high = max(running_high, ltp)
          low  = min(running_low, ltp)
        """
        return {
            "timeframe": timeframe,
            "chart_time": live.time,
            "timestamp": live.timestamp,
            "open": live.open,
            "high": live.high,
            "low": live.low,
            "close": live.close,
            "historical_last_time": historical_last_time,
        }

    def completed_point_to_payload(self, point: ChartCandlePoint, historical_last_time: int) -> dict:
        return {
            "time": point.time,
            "chart_time": point.time,
            "timestamp": point.timestamp,
            "historical_last_time": historical_last_time,
            "open": point.open,
            "high": point.high,
            "low": point.low,
            "close": point.close,
            "volume": point.volume,
            "display_time": point.display_time,
            "display_date": point.display_date,
            "is_live": False,
            "is_new": True,
        }

    async def get_historical_chart(self, symbol: str, timeframe: str) -> HistoricalChartResult:
        """Completed candles only — excludes today's forming bar."""
        chart = await self.get_chart_split(symbol, timeframe)
        return HistoricalChartResult(
            timeframe=chart.timeframe,
            market_open=chart.market_open,
            source=chart.source,
            paper_trading=chart.paper_trading,
            sessions=chart.sessions,
            boundary_index=chart.boundary_index,
            candles=chart.historical,
        )

    async def get_live_candle(self, symbol: str, timeframe: str) -> LiveCandleResult:
        """Today's forming candle only — uses same atomic split as historical."""
        chart = await self.get_chart_split(symbol, timeframe)
        return LiveCandleResult(
            timeframe=chart.timeframe,
            market_open=chart.market_open,
            source=chart.source,
            boundary_index=chart.boundary_index,
            historical_last_time=chart.historical_last_time,
            candle=chart.live,
        )

    async def get_dual_chart(self, symbol: str, timeframe: str) -> DualChartResult:
        historical = await self.get_historical_chart(symbol, timeframe)
        live = await self.get_live_candle(symbol, timeframe)
        candles = list(historical.candles)
        if live.candle:
            candles.append(live.candle)

        return DualChartResult(
            timeframe=timeframe,
            market_open=historical.market_open,
            source=historical.source,
            paper_trading=historical.paper_trading,
            sessions=historical.sessions,
            boundary_index=historical.boundary_index,
            candles=candles,
        )

    async def _load_session(
        self,
        symbol: str,
        timeframe: str,
        session: MarketSession,
        full_day: bool,
    ) -> tuple[list[Candle], bool]:
        upstox = await self._fetch_session_from_upstox(symbol, timeframe, session, full_day)
        if upstox:
            return upstox, True
        logger.info(
            "Using fallback mock candles for %s %s (token=%s)",
            session.session_date,
            timeframe,
            bool(self._market_data._client._access_token),
        )
        dual = get_dual_chart_sessions()
        live_close = (
            Decimal(str(self._settings.sandbox_nifty_ltp))
            if self._settings.upstox_sandbox
            and dual.market_open
            and session.label == "current"
            and not full_day
            else None
        )
        return (
            generate_session_candles(
                symbol, timeframe, session, full_day=full_day, live_close=live_close
            ),
            False,
        )

    async def _fetch_session_from_upstox(
        self,
        symbol: str,
        timeframe: str,
        session: MarketSession,
        full_day: bool,
    ) -> list[Candle]:
        if not self._market_data._client._access_token:
            return []

        instrument_key = self._settings.nifty_instrument_key
        target_mins = TIMEFRAME_MINUTES.get(timeframe, 3)

        try:
            dual = get_dual_chart_sessions()
            is_today = session.session_date == dual.current.session_date
            use_intraday = is_today and dual.market_open and not full_day

            # V3 native candles for today — matches Upstox chart exactly
            if is_today and target_mins in UPSTOX_V3_MINUTES:
                raw = await self._market_data.get_intraday_candles_v3(instrument_key, target_mins)
                if raw:
                    raw = _label_candles(raw, symbol, timeframe)
                    filtered = filter_session_candles(raw, session)
                    if filtered:
                        return filtered

            if use_intraday and timeframe in UPSTOX_V2_INTERVAL:
                interval = UPSTOX_V2_INTERVAL[timeframe]
                raw = await self._market_data.get_intraday_candles(instrument_key, interval)
            elif timeframe in UPSTOX_V2_INTERVAL:
                interval = UPSTOX_V2_INTERVAL[timeframe]
                d = session.session_date.strftime("%Y-%m-%d")
                raw = await self._market_data.get_historical_candles(
                    instrument_key, interval, d, d
                )
            else:
                d = session.session_date.strftime("%Y-%m-%d")
                raw = await self._market_data.get_historical_candles(
                    instrument_key, "1minute", d, d
                )
                if not raw and use_intraday:
                    raw = await self._market_data.get_intraday_candles(instrument_key, "1minute")
                raw = aggregate_candles(raw, target_mins, timeframe, session)

            if not raw:
                return []

            return filter_session_candles(_label_candles(raw, symbol, timeframe), session)
        except Exception as e:
            logger.warning("Upstox session fetch failed: %s", e)
            return []

    async def get_candles(self, symbol: str, timeframe: str, limit: int = 200) -> list[Candle]:
        result = await self.get_dual_chart(symbol, timeframe)
        return [
            Candle(
                symbol=symbol,
                timeframe=timeframe,
                timestamp=datetime.fromisoformat(p.timestamp),
                open=Decimal(str(p.open)),
                high=Decimal(str(p.high)),
                low=Decimal(str(p.low)),
                close=Decimal(str(p.close)),
                volume=p.volume,
            )
            for p in result.candles[-limit:]
        ]
