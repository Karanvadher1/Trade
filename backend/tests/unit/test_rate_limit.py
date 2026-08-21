import time

from app.infrastructure.upstox.rate_limit import (
    is_rate_limited,
    mark_rate_limited,
    reset_rate_limit_state,
    seconds_until_retry,
)


def setup_function() -> None:
    reset_rate_limit_state()


def test_mark_rate_limited_extends_backoff_without_shortening() -> None:
    mark_rate_limited(120)
    assert is_rate_limited()
    assert seconds_until_retry() > 60

    mark_rate_limited(60)
    assert seconds_until_retry() > 60


def test_exponential_backoff_streak() -> None:
    mark_rate_limited()
    first = seconds_until_retry()
    assert 55 <= first <= 60

    mark_rate_limited()
    second = seconds_until_retry()
    assert second >= first

    mark_rate_limited()
    third = seconds_until_retry()
    assert third >= second
    assert third <= 300


def test_quote_throttle_spacing() -> None:
    from app.infrastructure.upstox.rate_limit import should_fetch_quotes

    assert should_fetch_quotes(min_interval=60)
    assert not should_fetch_quotes(min_interval=60)


def test_timeout_error_triggers_backoff() -> None:
    from app.infrastructure.upstox.rate_limit import note_rate_limited_from_error

    assert note_rate_limited_from_error(Exception("Upstox request timed out"))
    assert is_rate_limited()


def test_backoff_clears_after_expiry() -> None:
    mark_rate_limited(1)
    assert is_rate_limited()
    time.sleep(1.1)
    assert not is_rate_limited()
    assert seconds_until_retry() == 0
