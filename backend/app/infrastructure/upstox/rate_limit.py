"""Shared Upstox REST rate-limit backoff and per-endpoint throttling."""

from __future__ import annotations

from datetime import datetime, timedelta
from threading import Lock

_lock = Lock()
_backoff_until: datetime | None = None
_consecutive_429s: int = 0
_last_broker_positions_at: datetime | None = None
_last_order_book_at: datetime | None = None
_last_quote_at: datetime | None = None
_last_sync_at: datetime | None = None
_last_dashboard_market_refresh_at: datetime | None = None

DEFAULT_BACKOFF_SECONDS = 60
MAX_BACKOFF_SECONDS = 300
TIMEOUT_BACKOFF_SECONDS = 45

# Minimum spacing between identical Upstox REST call types.
QUOTE_MIN_INTERVAL_SECONDS = 4
ORDER_BOOK_MIN_INTERVAL_SECONDS = 12
POSITIONS_MIN_INTERVAL_SECONDS = 10
SYNC_MIN_INTERVAL_SECONDS = 15
DASHBOARD_MARKET_REFRESH_INTERVAL_SECONDS = 30


def _backoff_seconds_for_streak(streak: int) -> int:
    """Exponential backoff: 60s, 120s, 240s, capped at 300s."""
    multiplier = 2 ** min(max(streak - 1, 0), 2)
    return min(DEFAULT_BACKOFF_SECONDS * multiplier, MAX_BACKOFF_SECONDS)


def _in_backoff() -> bool:
    global _backoff_until, _consecutive_429s
    if _backoff_until is None:
        return False
    if datetime.utcnow() >= _backoff_until:
        _backoff_until = None
        _consecutive_429s = 0
        return False
    return True


def mark_rate_limited(seconds: int | None = None) -> None:
    """Extend REST backoff. Never shortens an active cooldown window."""
    global _backoff_until, _consecutive_429s
    with _lock:
        _consecutive_429s += 1
        backoff = seconds if seconds is not None else _backoff_seconds_for_streak(_consecutive_429s)
        new_until = datetime.utcnow() + timedelta(seconds=backoff)
        if _backoff_until is None or new_until > _backoff_until:
            _backoff_until = new_until


def is_rate_limited() -> bool:
    with _lock:
        return _in_backoff()


def seconds_until_retry() -> int:
    with _lock:
        if _backoff_until is None:
            return 0
        remaining = (_backoff_until - datetime.utcnow()).total_seconds()
        return max(0, int(remaining))


def note_successful_request() -> None:
    """Reset streak after a successful Upstox REST response."""
    global _consecutive_429s
    with _lock:
        if not _in_backoff():
            _consecutive_429s = 0


def _interval_elapsed(last_at: datetime | None, min_interval: int) -> bool:
    if last_at is None:
        return True
    return (datetime.utcnow() - last_at).total_seconds() >= min_interval


def _claim_slot(last_at: datetime | None, min_interval: int) -> tuple[bool, datetime | None]:
    """Return (allowed, new_last_at) when allowed."""
    if _in_backoff():
        return False, last_at
    if not _interval_elapsed(last_at, min_interval):
        return False, last_at
    return True, datetime.utcnow()


def should_fetch_quotes(min_interval: int = QUOTE_MIN_INTERVAL_SECONDS) -> bool:
    """Return True when market-quote API may be called."""
    global _last_quote_at
    with _lock:
        allowed, _last_quote_at = _claim_slot(_last_quote_at, min_interval)
        return allowed


def should_fetch_order_book(
    min_interval: int = ORDER_BOOK_MIN_INTERVAL_SECONDS,
) -> bool:
    """Return True when order book API may be called."""
    global _last_order_book_at
    with _lock:
        allowed, _last_order_book_at = _claim_slot(_last_order_book_at, min_interval)
        return allowed


def should_fetch_broker_positions(
    min_interval: int = POSITIONS_MIN_INTERVAL_SECONDS,
) -> bool:
    """Return True when broker positions API may be called."""
    global _last_broker_positions_at
    with _lock:
        allowed, _last_broker_positions_at = _claim_slot(
            _last_broker_positions_at, min_interval
        )
        return allowed


def should_sync_broker_state(min_interval: int = SYNC_MIN_INTERVAL_SECONDS) -> bool:
    """Return True when a full order-book + positions sync may run."""
    global _last_sync_at
    with _lock:
        allowed, _last_sync_at = _claim_slot(_last_sync_at, min_interval)
        return allowed


def should_refresh_dashboard_market(
    min_interval: int = DASHBOARD_MARKET_REFRESH_INTERVAL_SECONDS,
) -> bool:
    """Throttle dashboard-driven option quote refresh."""
    global _last_dashboard_market_refresh_at
    with _lock:
        allowed, _last_dashboard_market_refresh_at = _claim_slot(
            _last_dashboard_market_refresh_at, min_interval
        )
        return allowed


def note_rate_limited_from_error(exc: Exception) -> bool:
    """Mark backoff when Upstox returns 429, timeout, or overload errors."""
    status = getattr(exc, "status_code", None)
    if status == 429:
        mark_rate_limited()
        return True
    text = str(exc)
    lowered = text.lower()
    if status in (504, 408) or "timeout" in lowered or "timed out" in lowered:
        mark_rate_limited(TIMEOUT_BACKOFF_SECONDS)
        return True
    if "429" in text or "too many request" in lowered or "udapi10005" in lowered:
        mark_rate_limited()
        return True
    return False


def reset_rate_limit_state() -> None:
    """Test helper — clear backoff and throttle state."""
    global _backoff_until
    global _consecutive_429s
    global _last_broker_positions_at
    global _last_order_book_at
    global _last_quote_at
    global _last_sync_at
    global _last_dashboard_market_refresh_at
    with _lock:
        _backoff_until = None
        _consecutive_429s = 0
        _last_broker_positions_at = None
        _last_order_book_at = None
        _last_quote_at = None
        _last_sync_at = None
        _last_dashboard_market_refresh_at = None
