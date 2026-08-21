from app.core.exceptions import UpstoxAPIError
from app.infrastructure.upstox.errors import (
    STATIC_IP_MESSAGE,
    clear_static_ip_block,
    friendly_upstox_error,
    is_api_ip_blocked,
    is_static_ip_error,
    note_static_ip_block,
)


def setup_function() -> None:
    clear_static_ip_block()


def test_static_ip_error_detection() -> None:
    body = '{"errors":[{"errorCode":"UDAPI1154","message":"static IP"}]}'
    assert is_static_ip_error(body)


def test_friendly_static_ip_message() -> None:
    exc = UpstoxAPIError(f"403: {STATIC_IP_MESSAGE}", status_code=403)
    msg = friendly_upstox_error(exc)
    assert "static IP" in msg
    assert is_api_ip_blocked()


def test_clear_ip_block() -> None:
    note_static_ip_block()
    assert is_api_ip_blocked()
    clear_static_ip_block()
    assert not is_api_ip_blocked()
