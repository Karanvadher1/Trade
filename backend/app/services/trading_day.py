"""IST trading-day helpers for order listing and stats."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def today_ist() -> date:
    return datetime.now(IST).date()


def ist_day_bounds_utc(day: date | None = None) -> tuple[datetime, datetime]:
    """Return UTC-naive bounds for one IST calendar day (for DB timestamps)."""
    d = day or today_ist()
    start = datetime.combine(d, time.min, tzinfo=IST).astimezone(timezone.utc).replace(tzinfo=None)
    end = datetime.combine(d, time.max, tzinfo=IST).astimezone(timezone.utc).replace(tzinfo=None)
    return start, end


def is_today_ist(dt: datetime) -> bool:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST).date() == today_ist()
