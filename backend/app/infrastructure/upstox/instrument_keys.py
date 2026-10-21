"""Upstox instrument key helpers — normalize and validate keys before REST/WS API calls."""

from __future__ import annotations

SEGMENT_NSE_FO = "NSE_FO"
SEGMENT_NSE_INDEX = "NSE_INDEX"
SEGMENT_NSE_EQ = "NSE_EQ"

# Synthetic UI keys look like NSE_FO|NIFTY26JUN23300CE (prefix + expiry + strike + CE/PE).
_SYNTHETIC_OPTION_PREFIXES = (
    "BANKNIFTY",
    "MIDCPNIFTY",
    "FINNIFTY",
    "NIFTY",
    "SENSEX",
    "BANKEX",
)


def normalize_instrument_key(key: str) -> str:
    """Upstox may return ':' or '|' in instrument keys."""
    return key.replace(":", "|").strip()


def instrument_token(key: str) -> str:
    return normalize_instrument_key(key).split("|")[-1]


def format_instrument_key(segment: str, token: str | int) -> str:
    return f"{segment}|{token}"


def is_synthetic_option_key(key: str) -> bool:
    """True for UI-only FO keys (trading-symbol shaped), not numeric broker tokens."""
    if not key:
        return True
    norm = normalize_instrument_key(key)
    segment = norm.split("|", 1)[0].upper() if "|" in norm else ""
    if segment.endswith("_INDEX"):
        return False
    token = instrument_token(norm)
    if token.isdigit():
        return False
    upper = token.upper()
    return any(upper.startswith(prefix) for prefix in _SYNTHETIC_OPTION_PREFIXES)


def is_synthetic_nifty_option_key(key: str) -> bool:
    """Backward-compatible alias for is_synthetic_option_key."""
    return is_synthetic_option_key(key)


def instrument_key_from_contract(
    contract: dict,
    *,
    segment: str = SEGMENT_NSE_FO,
) -> str:
    """Build a broker-ready instrument key from an option contract row."""
    raw = (
        contract.get("instrument_key")
        or contract.get("instrument_token")
        or contract.get("exchange_token")
        or ""
    )
    raw = str(raw).strip()
    if not raw:
        return ""
    if "|" in raw:
        return normalize_instrument_key(raw)
    return format_instrument_key(segment, raw)


def trading_symbol_from_contract(contract: dict, *, fallback: str = "") -> str:
    return str(
        contract.get("trading_symbol") or contract.get("symbol") or fallback
    ).strip()


def require_api_instrument_key(key: str, *, context: str = "Upstox API") -> str:
    """Return a key safe for Upstox REST/WS, or raise ValueError."""
    normalized = normalize_instrument_key(key)
    if not normalized or "|" not in normalized:
        raise ValueError(f"{context}: invalid instrument key {key!r}")
    if is_synthetic_option_key(normalized):
        raise ValueError(
            f"{context}: synthetic key {normalized!r} — resolve from option contracts first"
        )
    return normalized


def filter_api_instrument_keys(keys: list[str]) -> list[str]:
    """Drop empty/synthetic keys before quote or websocket subscribe calls."""
    out: list[str] = []
    seen: set[str] = set()
    for key in keys:
        norm = normalize_instrument_key(key)
        if not norm or is_synthetic_option_key(norm):
            continue
        if norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out
