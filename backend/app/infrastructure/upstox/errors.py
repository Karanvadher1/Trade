"""Parse Upstox API errors into actionable user messages."""

from __future__ import annotations

from threading import Lock

from app.core.exceptions import UpstoxAPIError

_lock = Lock()
_api_ip_blocked = False

STATIC_IP_MESSAGE = (
    "Upstox blocked API access from this server — no static IP is whitelisted. "
    "Open Upstox Developer Apps → your app → Static IP and add this machine's public IP, "
    "or switch to Paper mode on the dashboard for simulated orders."
)


def is_static_ip_error(text: str) -> bool:
    lowered = text.lower()
    return "udapi1154" in lowered or "static ip" in lowered


def note_static_ip_block() -> None:
    global _api_ip_blocked
    with _lock:
        _api_ip_blocked = True


def clear_static_ip_block() -> None:
    global _api_ip_blocked
    with _lock:
        _api_ip_blocked = False


def is_api_ip_blocked() -> bool:
    with _lock:
        return _api_ip_blocked


def inspect_upstox_error(status_code: int | None, body: str) -> None:
    """Record known blocking conditions from an Upstox HTTP response."""
    if status_code == 403 and is_static_ip_error(body):
        note_static_ip_block()


def friendly_upstox_error(exc: UpstoxAPIError) -> str:
    message = str(exc)
    lower = message.lower()
    if is_static_ip_error(message):
        note_static_ip_block()
        return STATIC_IP_MESSAGE
    if exc.is_unauthorized:
        return "Upstox session expired — reconnect from Login"
    if "margin" in lower or "fund" in lower or "balance" in lower:
        return "Insufficient margin or funds — check your Upstox account"
    if "instrument" in lower or "token" in lower:
        return f"Invalid instrument for order: {message}"
    if exc.status_code == 400:
        return f"Upstox rejected the order: {message}"
    return f"Upstox order failed: {message}"
