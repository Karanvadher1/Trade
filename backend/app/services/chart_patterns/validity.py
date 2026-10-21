"""Candle / session aware validity helpers for pattern & market data."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.services.market_session import is_market_open_now

# Mirrored from consolidation.defaults to avoid circular imports.
TIMEFRAME_MINUTES = {
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "4h": 240,
    "1d": 375,
}


def _parse_hhmm(value: str) -> tuple[int, int]:
    hour, minute = value.split(":")
    return int(hour), int(minute)


def ensure_aware(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts


def next_weekday(d):
    nxt = d + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt


def compute_pattern_valid_until(
    candle_timestamp: datetime | None,
    timeframe: str,
    *,
    now: datetime | None = None,
) -> datetime:
    """Pattern stays valid until the next relevant candle for this timeframe closes.

    Uses candle bar start + timeframe minutes. Outside market hours, extends
    validity into the next weekday session so weekend idle time does not force
    recalculation.
    """
    settings = get_settings()
    tz = ZoneInfo(settings.timezone)
    now = ensure_aware(now or datetime.now(timezone.utc))
    minutes = TIMEFRAME_MINUTES.get(timeframe, 15)

    if candle_timestamp is None:
        return now + timedelta(minutes=max(minutes, 5))

    candle = ensure_aware(candle_timestamp).astimezone(tz)
    bar_end = candle + timedelta(minutes=minutes)

    if timeframe == "1d":
        next_day = next_weekday(candle.date())
        open_h, open_m = _parse_hhmm(settings.market_open_time)
        return datetime(next_day.year, next_day.month, next_day.day, open_h, open_m, tzinfo=tz)

    close_h, close_m = _parse_hhmm(settings.market_close_time)
    open_h, open_m = _parse_hhmm(settings.market_open_time)
    session_close_t = datetime(2000, 1, 1, close_h, close_m).time()

    past_session = bar_end.weekday() >= 5 or bar_end.time() > session_close_t
    if past_session:
        base = candle.date()
        if bar_end.weekday() >= 5 or bar_end.time() > session_close_t:
            base = next_weekday(candle.date())
        open_dt = datetime(base.year, base.month, base.day, open_h, open_m, tzinfo=tz)
        return (open_dt + timedelta(minutes=minutes)).astimezone(timezone.utc)

    return bar_end.astimezone(timezone.utc)


def is_still_valid(valid_until: datetime | None, *, now: datetime | None = None) -> bool:
    if valid_until is None:
        return False
    now = ensure_aware(now or datetime.now(timezone.utc))
    vu = ensure_aware(valid_until)
    return now < vu


def trade_info_valid_until(*, now: datetime | None = None) -> datetime:
    """Near-real-time NSE trade info: short TTL in session, hold over weekend/closed."""
    settings = get_settings()
    tz = ZoneInfo(settings.timezone)
    now_local = ensure_aware(now or datetime.now(timezone.utc)).astimezone(tz)

    if is_market_open_now():
        return now_local.astimezone(timezone.utc) + timedelta(minutes=5)

    open_h, open_m = _parse_hhmm(settings.market_open_time)
    if now_local.weekday() >= 5:
        d = next_weekday(now_local.date())
    elif now_local.time() < datetime(2000, 1, 1, open_h, open_m).time():
        d = now_local.date()
    else:
        d = next_weekday(now_local.date())

    open_dt = datetime(d.year, d.month, d.day, open_h, open_m, tzinfo=tz)
    return open_dt.astimezone(timezone.utc)
