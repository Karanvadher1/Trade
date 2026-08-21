from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from urllib.parse import quote
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.core.domain.entities.candle import Candle
from app.infrastructure.upstox.client import UpstoxClient
from app.infrastructure.upstox.instrument_keys import (
    filter_api_instrument_keys,
    normalize_instrument_key,
)

logger = logging.getLogger(__name__)

UPSTOX_V3_BASE = "https://api.upstox.com/v3"


def resolve_quote(quotes: dict[str, MarketQuote], instrument_key: str) -> MarketQuote | None:
    """Look up a quote by key, tolerating ':' vs '|' mismatch."""
    if instrument_key in quotes:
        return quotes[instrument_key]
    norm = normalize_instrument_key(instrument_key)
    for key, quote in quotes.items():
        if normalize_instrument_key(key) == norm:
            return quote
    return None


@dataclass
class MarketQuote:
    instrument_key: str
    ltp: Decimal
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    timestamp: datetime


class UpstoxMarketDataService:
    _quote_cache: dict[str, MarketQuote] = {}
    _quote_cache_at: datetime | None = None

    def __init__(self, client: UpstoxClient | None = None) -> None:
        self._settings = get_settings()
        self._client = client or UpstoxClient()

    @staticmethod
    def normalize_candle_timestamp(ts: datetime | str) -> datetime:
        """
        Upstox returns IST (+05:30). Store as UTC-naive for consistent session filtering.
        """
        settings = get_settings()
        ist = ZoneInfo(settings.timezone)

        if isinstance(ts, str):
            ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))

        if ts.tzinfo is None:
            # Bare timestamps from Upstox are IST market time
            ts = ts.replace(tzinfo=ist)

        return ts.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)

    async def get_option_contracts(
        self, instrument_key: str, expiry_date: str | None = None
    ) -> list[dict]:
        if not self._client._access_token:
            return []
        params: dict[str, str] = {"instrument_key": instrument_key}
        if expiry_date:
            params["expiry_date"] = expiry_date
        data = await self._client.get("/option/contract", params=params)
        return list(data.get("data") or [])

    async def get_option_chain(
        self, instrument_key: str, expiry_date: str
    ) -> list[dict]:
        if not self._client._access_token:
            return []
        data = await self._client.get(
            "/option/chain",
            params={"instrument_key": instrument_key, "expiry_date": expiry_date},
        )
        return list(data.get("data") or [])

    def _cached_quotes(self, instrument_keys: list[str]) -> dict[str, MarketQuote]:
        if not self._quote_cache:
            return {}
        out: dict[str, MarketQuote] = {}
        requested = {normalize_instrument_key(k): k for k in instrument_keys}
        for norm, original in requested.items():
            for key, quote in self._quote_cache.items():
                if normalize_instrument_key(key) == norm:
                    out[original] = quote
                    break
        return out

    async def get_quote(self, instrument_keys: list[str]) -> dict[str, MarketQuote]:
        if not self._client._access_token:
            return self._mock_quotes(instrument_keys)

        from app.infrastructure.upstox.rate_limit import should_fetch_quotes

        if not should_fetch_quotes():
            cached = self._cached_quotes(instrument_keys)
            if cached:
                return cached
            return {}

        keys = filter_api_instrument_keys(instrument_keys)
        if not keys:
            return {}

        keys_param = ",".join(keys)
        data = await self._client.get("/market-quote/quotes", params={"instrument_key": keys_param})
        requested = {normalize_instrument_key(k): k for k in instrument_keys}
        quotes: dict[str, MarketQuote] = {}
        for api_key, quote_data in data.get("data", {}).items():
            ohlc = quote_data.get("ohlc", {})
            lookup_key = requested.get(normalize_instrument_key(api_key), normalize_instrument_key(api_key))
            quotes[lookup_key] = MarketQuote(
                instrument_key=lookup_key,
                ltp=Decimal(str(quote_data.get("last_price", 0))),
                open=Decimal(str(ohlc.get("open", 0))),
                high=Decimal(str(ohlc.get("high", 0))),
                low=Decimal(str(ohlc.get("low", 0))),
                close=Decimal(str(ohlc.get("close", 0))),
                volume=int(quote_data.get("volume") or 0),
                timestamp=datetime.utcnow(),
            )
        if quotes:
            self._quote_cache = quotes
            self._quote_cache_at = datetime.utcnow()
        return quotes

    def _parse_candle_rows(self, rows: list, instrument_key: str, interval: str) -> list[Candle]:
        candles = []
        for row in rows:
            ts = self.normalize_candle_timestamp(row[0])
            candles.append(
                Candle(
                    symbol=instrument_key.split("|")[-1],
                    timeframe=interval,
                    timestamp=ts,
                    open=Decimal(str(row[1])),
                    high=Decimal(str(row[2])),
                    low=Decimal(str(row[3])),
                    close=Decimal(str(row[4])),
                    volume=int(row[5] or 0) if len(row) > 5 else 0,
                )
            )
        return sorted(candles, key=lambda c: c.timestamp)

    async def get_intraday_candles(self, instrument_key: str, interval: str = "1minute") -> list[Candle]:
        if not self._client._access_token:
            return []

        encoded = quote(instrument_key, safe="")
        data = await self._client.get(
            f"/historical-candle/intraday/{encoded}/{interval}",
        )
        rows = data.get("data", {}).get("candles", [])
        return self._parse_candle_rows(rows, instrument_key, interval)

    async def get_intraday_candles_v3(self, instrument_key: str, interval_minutes: int) -> list[Candle]:
        """Upstox V3 — native 1/3/5/15/30 min candles (matches Upstox chart)."""
        if not self._client._access_token:
            return []

        encoded = quote(instrument_key, safe="")
        url = f"{UPSTOX_V3_BASE}/historical-candle/intraday/{encoded}/minutes/{interval_minutes}"
        response = await self._client._client.get(url, headers=self._client._headers())
        if response.status_code >= 400:
            logger.warning("Upstox V3 intraday error %s: %s", response.status_code, response.text)
            return []
        data = response.json()
        rows = data.get("data", {}).get("candles", [])
        label = f"{interval_minutes}m"
        return self._parse_candle_rows(rows, instrument_key, label)

    async def get_historical_candles(
        self, instrument_key: str, interval: str, from_date: str, to_date: str
    ) -> list[Candle]:
        if not self._client._access_token:
            return []

        encoded = quote(instrument_key, safe="")
        data = await self._client.get(
            f"/historical-candle/{encoded}/{interval}/{to_date}/{from_date}",
        )
        rows = data.get("data", {}).get("candles", [])
        return self._parse_candle_rows(rows, instrument_key, interval)

    async def get_historical_candles_v3(
        self,
        instrument_key: str,
        interval_minutes: int,
        from_date: str,
        to_date: str,
    ) -> list[Candle]:
        """Upstox V3 historical — 1m from from_date through to_date (inclusive)."""
        if not self._client._access_token:
            return []

        encoded = quote(instrument_key, safe="")
        url = (
            f"{UPSTOX_V3_BASE}/historical-candle/{encoded}/minutes/"
            f"{interval_minutes}/{to_date}/{from_date}"
        )
        response = await self._client._client.get(url, headers=self._client._headers())
        if response.status_code >= 400:
            logger.warning(
                "Upstox V3 historical error %s: %s", response.status_code, response.text
            )
            return []
        data = response.json()
        rows = data.get("data", {}).get("candles", [])
        label = f"{interval_minutes}m"
        return self._parse_candle_rows(rows, instrument_key, label)

    def _mock_ltp_for_key(self, key: str) -> Decimal:
        ku = key.upper()
        if "CE" in ku:
            return Decimal("185.50")
        if "PE" in ku:
            return Decimal("142.25")
        if "NIFTY" in ku:
            return Decimal(str(self._settings.sandbox_nifty_ltp))
        return Decimal("100")

    def _mock_quotes(self, instrument_keys: list[str]) -> dict[str, MarketQuote]:
        quotes = {}
        for key in instrument_keys:
            ltp = self._mock_ltp_for_key(key)

            quotes[key] = MarketQuote(
                instrument_key=key,
                ltp=ltp,
                open=ltp - Decimal("5"),
                high=ltp + Decimal("10"),
                low=ltp - Decimal("10"),
                close=ltp,
                volume=100000,
                timestamp=datetime.utcnow(),
            )
        return quotes

    async def subscribe_websocket(self, instrument_keys: list[str]) -> None:
        logger.info("WebSocket subscription requested for %d instruments", len(instrument_keys))
