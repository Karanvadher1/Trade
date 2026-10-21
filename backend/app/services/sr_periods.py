"""Period helpers for monthly global S/R (market timezone, 30m source)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.services.market_session import previous_trading_day


@dataclass(frozen=True)
class CalculationPeriod:
    """Closed period used to compute levels (no look-ahead into current period)."""

    period_start: datetime
    period_end: datetime
    active_from: datetime
    calculation_version: str
    scope: str  # global
    source_timeframe: str

    @property
    def label(self) -> str:
        return self.calculation_version


def _tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def _aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=_tz())
    return dt.astimezone(_tz())


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _add_months(d: date, months: int) -> date:
    year = d.year + (d.month - 1 + months) // 12
    month = (d.month - 1 + months) % 12 + 1
    return date(year, month, 1)


def previous_completed_month(as_of: datetime | None = None) -> CalculationPeriod:
    """
    Global S/R period for the previous completed calendar month.

    Job on Sep 1 08:00 → period = Aug 1..Aug 31, active_from = Sep 1 08:00.
    """
    settings = get_settings()
    tz = _tz()
    now = _aware(as_of or datetime.now(tz))
    this_month = _month_start(now.date())
    prev_month = _add_months(this_month, -1)
    next_month = this_month
    open_t = time.fromisoformat(settings.market_open_time)
    close_t = time.fromisoformat(settings.market_close_time)

    period_start = datetime.combine(prev_month, open_t, tz)
    # Last calendar day of previous month at market close
    last_day = next_month - timedelta(days=1)
    period_end = datetime.combine(last_day, close_t, tz)
    active_from = datetime.combine(this_month, time(8, 0), tz)
    version = f"global:{prev_month.strftime('%Y-%m')}"
    return CalculationPeriod(
        period_start=period_start,
        period_end=period_end,
        active_from=active_from,
        calculation_version=version,
        scope="global",
        source_timeframe=settings.sr_global_timeframe,
    )


def iter_completed_global_months(
    data_start: date,
    as_of: datetime | None = None,
) -> list[CalculationPeriod]:
    """
    All completed months whose period_end is strictly before `as_of`'s month start.

    If as_of is mid-September, yields July, August (not September).
    """
    tz = _tz()
    now = _aware(as_of or datetime.now(tz))
    # Last month we may compute is the previous completed month relative to as_of
    cursor_as_of = datetime.combine(_month_start(now.date()), time(8, 0), tz)
    periods: list[CalculationPeriod] = []
    # Walk forward from first month after data_start's month
    month = _month_start(data_start)
    # First calculable month ends at end of `month` and activates on next month — need data in month
    while True:
        next_m = _add_months(month, 1)
        activation = datetime.combine(next_m, time(8, 0), tz)
        if activation > cursor_as_of and activation.date() > now.date():
            break
        if activation > now:
            break
        # Period for `month` activates on next_m
        period = previous_completed_month(activation)
        if period.period_end.date() < data_start:
            month = next_m
            continue
        if period.active_from > now:
            break
        periods.append(period)
        month = next_m
        if month >= _month_start(now.date()):
            break
    return periods


def trading_days_in_range(start: date, end: date) -> list[date]:
    """Weekday dates inclusive (no holiday calendar — matches market_session)."""
    days: list[date] = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def ensure_weekday(d: date) -> date:
    """If weekend, snap to previous trading day."""
    if d.weekday() < 5:
        return d
    return previous_trading_day(d)
