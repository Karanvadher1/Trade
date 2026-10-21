from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.config import get_settings


@dataclass(frozen=True)
class MarketSession:
    session_date: date
    label: str
    is_market_open: bool
    open_time: time
    close_time: time
    timezone: ZoneInfo


@dataclass(frozen=True)
class DualChartSessions:
    """Two consecutive trading sessions for the combined chart."""
    previous: MarketSession
    current: MarketSession
    market_open: bool


def _parse_time(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def _is_weekday(d: date) -> bool:
    return d.weekday() < 5


def previous_trading_day(from_date: date) -> date:
    d = from_date - timedelta(days=1)
    while not _is_weekday(d):
        d -= timedelta(days=1)
    return d


def _make_session(session_date: date, label: str, is_market_open: bool) -> MarketSession:
    settings = get_settings()
    return MarketSession(
        session_date=session_date,
        label=label,
        is_market_open=is_market_open,
        open_time=_parse_time(settings.market_open_time),
        close_time=_parse_time(settings.market_close_time),
        timezone=ZoneInfo(settings.timezone),
    )


def is_market_open_now() -> bool:
    settings = get_settings()
    tz = ZoneInfo(settings.timezone)
    now = datetime.now(tz)
    today = now.date()
    if not _is_weekday(today):
        return False
    open_t = _parse_time(settings.market_open_time)
    close_t = _parse_time(settings.market_close_time)
    return open_t <= now.time() <= close_t


def is_trading_window_open() -> bool:
    """True when option buys are allowed (default 09:30–15:00 IST, weekdays)."""
    settings = get_settings()
    tz = ZoneInfo(settings.timezone)
    now = datetime.now(tz)
    if not _is_weekday(now.date()):
        return False
    start_t = _parse_time(settings.trade_start_time)
    end_t = _parse_time(settings.trade_end_time)
    return start_t <= now.time() <= end_t


def get_dual_chart_sessions() -> DualChartSessions:
    """
    Pair of sessions for the combined chart:
    - Market open:  previous = yesterday full, current = today live
    - Market closed: previous + current = last two completed trading days
    """
    settings = get_settings()
    tz = ZoneInfo(settings.timezone)
    now = datetime.now(tz)
    today = now.date()
    open_t = _parse_time(settings.market_open_time)
    close_t = _parse_time(settings.market_close_time)
    open_now = _is_weekday(today) and open_t <= now.time() <= close_t

    if open_now:
        current = _make_session(today, "current", True)
        previous = _make_session(previous_trading_day(today), "previous", False)
        return DualChartSessions(previous=previous, current=current, market_open=True)

    if _is_weekday(today) and now.time() > close_t:
        last_complete = today
    else:
        last_complete = previous_trading_day(today)

    current = _make_session(last_complete, "current", False)
    previous = _make_session(previous_trading_day(last_complete), "previous", False)
    return DualChartSessions(previous=previous, current=current, market_open=False)


def session_bounds(session: MarketSession) -> tuple[datetime, datetime]:
    start = datetime.combine(session.session_date, session.open_time, session.timezone)
    end = datetime.combine(session.session_date, session.close_time, session.timezone)
    return start, end


def candle_in_session(ts: datetime, session: MarketSession) -> bool:
    start, end = session_bounds(session)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=ZoneInfo("UTC")).astimezone(session.timezone)
    else:
        ts = ts.astimezone(session.timezone)
    return start <= ts <= end


def format_ist_time(ts: datetime, session: MarketSession) -> str:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=ZoneInfo("UTC"))
    local = ts.astimezone(session.timezone)
    return local.strftime("%H:%M")


def format_ist_date(ts: datetime, session: MarketSession) -> str:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=ZoneInfo("UTC"))
    local = ts.astimezone(session.timezone)
    return local.strftime("%d %b")


def bucket_index_from_candle(candle_ts: datetime, session: MarketSession, minutes: int) -> int:
    """IST bucket index from market open for a candle timestamp."""
    return bucket_index_from_display(format_ist_time(candle_ts, session), session, minutes)


def bucket_index_from_display(display_time: str, session: MarketSession, minutes: int) -> int:
    """IST bucket index from market open (09:15), aligned with Upstox candles."""
    open_mins = session.open_time.hour * 60 + session.open_time.minute
    hour, minute = map(int, display_time.split(":"))
    mins_from_open = max(0, hour * 60 + minute - open_mins)
    return mins_from_open // minutes


def current_forming_bucket(
    session: MarketSession, timeframe_minutes: int
) -> tuple[datetime, str, str]:
    """UTC bucket start + IST labels for the active forming candle."""
    tz = session.timezone
    now = datetime.now(tz)
    open_mins = session.open_time.hour * 60 + session.open_time.minute
    candle_mins = now.hour * 60 + now.minute
    mins_from_open = max(0, candle_mins - open_mins)
    bucket_idx = mins_from_open // timeframe_minutes
    bucket_mins = open_mins + bucket_idx * timeframe_minutes
    bucket_local = now.replace(
        hour=bucket_mins // 60,
        minute=bucket_mins % 60,
        second=0,
        microsecond=0,
    )
    utc_ts = bucket_local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    return utc_ts, format_ist_time(utc_ts, session), format_ist_date(utc_ts, session)
