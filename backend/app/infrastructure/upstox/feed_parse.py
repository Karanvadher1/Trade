"""Parse Upstox Market Data Feed V3 payloads (full / ltpc modes)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.config import get_settings

OHLC_INTERVAL_1M = "I1"
OHLC_INTERVAL_1D = "1d"


@dataclass(frozen=True)
class MarketOhlcSnapshot:
    """OHLC from full-feed marketOHLC (I1 = current 1m candle, 1d = prior day)."""

    interval: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    bucket_ts: datetime


@dataclass
class ParsedFeedTick:
    instrument_key: str
    ltp: Decimal
    ltq: int
    minute_ohlc: MarketOhlcSnapshot | None = None
    day_ohlc: MarketOhlcSnapshot | None = None


def bucket_ts_from_epoch_ms(ts_ms: int | str) -> datetime:
    """Candle bucket start from Upstox OHLC ts (epoch milliseconds, UTC instant)."""
    return (
        datetime.fromtimestamp(int(ts_ms) / 1000, tz=ZoneInfo("UTC"))
        .replace(tzinfo=None, second=0, microsecond=0)
    )


def _parse_ohlc_entry(entry: dict) -> MarketOhlcSnapshot | None:
    interval = entry.get("interval")
    ts_raw = entry.get("ts")
    if not interval or ts_raw is None:
        return None
    try:
        return MarketOhlcSnapshot(
            interval=str(interval),
            open=Decimal(str(entry.get("open", 0))),
            high=Decimal(str(entry.get("high", 0))),
            low=Decimal(str(entry.get("low", 0))),
            close=Decimal(str(entry.get("close", 0))),
            volume=int(entry.get("vol") or entry.get("volume") or 0),
            bucket_ts=bucket_ts_from_epoch_ms(ts_raw),
        )
    except (TypeError, ValueError):
        return None


def _market_ohlc_list(feed_entry: dict) -> list[dict]:
    """Collect marketOHLC.ohlc from ltpc, indexFF, or marketFF full-feed shapes."""
    if "marketOHLC" in feed_entry:
        return feed_entry.get("marketOHLC", {}).get("ohlc", []) or []

    full = feed_entry.get("fullFeed", {})
    for branch in (full.get("indexFF", {}), full.get("marketFF", {})):
        ohlc = branch.get("marketOHLC", {}).get("ohlc", [])
        if ohlc:
            return ohlc
    return []


def _ltpc_dict(feed_entry: dict) -> dict:
    if "ltpc" in feed_entry:
        return feed_entry.get("ltpc", {}) or {}
    full = feed_entry.get("fullFeed", {})
    for branch in (full.get("indexFF", {}), full.get("marketFF", {})):
        ltpc = branch.get("ltpc")
        if ltpc:
            return ltpc
    return {}


def _pick_current_1m(entries: list[MarketOhlcSnapshot]) -> MarketOhlcSnapshot | None:
    one_min = [e for e in entries if e.interval == OHLC_INTERVAL_1M]
    if not one_min:
        return None
    return max(one_min, key=lambda e: e.bucket_ts)


def parse_feed_entry(instrument_key: str, feed_entry: dict) -> ParsedFeedTick | None:
    """
    Extract LTP + optional marketOHLC (I1 current minute, 1d prior day) from one feed item.
    """
    ltpc = _ltpc_dict(feed_entry)
    ltp_raw = ltpc.get("ltp")
    if ltp_raw is None:
        return None

    parsed_ohlc = [
        snap
        for entry in _market_ohlc_list(feed_entry)
        if (snap := _parse_ohlc_entry(entry)) is not None
    ]
    day = next((e for e in parsed_ohlc if e.interval == OHLC_INTERVAL_1D), None)

    return ParsedFeedTick(
        instrument_key=instrument_key,
        ltp=Decimal(str(ltp_raw)),
        ltq=int(ltpc.get("ltq", 0) or 0),
        minute_ohlc=_pick_current_1m(parsed_ohlc),
        day_ohlc=day,
    )


def minute_ohlc_matches_forming(
    minute: MarketOhlcSnapshot, forming_ts: datetime
) -> bool:
    """True when feed I1 bucket aligns with the DB forming row timestamp."""
    forming = forming_ts.replace(second=0, microsecond=0)
    return minute.bucket_ts == forming
