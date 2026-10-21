"""NSE GetQuoteApi client — company tradeInfo (incl. real market cap).

Endpoint:
  GET /api/NextApi/apiClient/GetQuoteApi
      ?functionName=getSymbolData&marketType=N&series=EQ&symbol=RELIANCE

Unlike Upstox profile (sector mcap), tradeInfo.totalMarketCap is company-level.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

NSE_HOME = "https://www.nseindia.com"
NSE_QUOTE_PATH = "/api/NextApi/apiClient/GetQuoteApi"

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass(frozen=True)
class NseTradeInfo:
    """Normalized tradeInfo snapshot from NSE GetQuoteApi."""

    symbol: str
    traded_volume: float | None = None  # shares
    traded_volume_lakhs: float | None = None
    traded_value: float | None = None  # INR
    traded_value_cr: float | None = None
    total_market_cap: float | None = None  # INR
    total_market_cap_cr: float | None = None
    free_float_market_cap: float | None = None  # INR
    free_float_market_cap_cr: float | None = None
    impact_cost: float | None = None
    face_value: float | None = None
    applicable_margin_rate: float | None = None
    delivery_to_traded_qty_pct: float | None = None
    issued_size: float | None = None
    last_price: float | None = None
    fetched_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    raw: dict[str, Any] = field(default_factory=dict)

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "traded_volume": self.traded_volume,
            "traded_volume_lakhs": self.traded_volume_lakhs,
            "traded_value": self.traded_value,
            "traded_value_cr": self.traded_value_cr,
            "total_market_cap": self.total_market_cap,
            "total_market_cap_cr": self.total_market_cap_cr,
            "free_float_market_cap": self.free_float_market_cap,
            "free_float_market_cap_cr": self.free_float_market_cap_cr,
            "impact_cost": self.impact_cost,
            "face_value": self.face_value,
            "applicable_margin_rate": self.applicable_margin_rate,
            "delivery_to_traded_qty_pct": self.delivery_to_traded_qty_pct,
            "issued_size": self.issued_size,
            "last_price": self.last_price,
            "fetched_at": self.fetched_at.isoformat(),
        }


def _f(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_trade_info(payload: dict[str, Any], *, symbol: str) -> NseTradeInfo:
    """Extract tradeInfo from GetQuoteApi JSON (equityResponse[0].tradeInfo)."""
    row: dict[str, Any] | None = None
    equity_resp = payload.get("equityResponse")
    if isinstance(equity_resp, list) and equity_resp:
        first = equity_resp[0]
        if isinstance(first, dict):
            row = first
    elif isinstance(payload.get("tradeInfo"), dict):
        row = payload

    trade = (row or {}).get("tradeInfo") if row else None
    if not isinstance(trade, dict):
        # Legacy quote-equity shape: marketDeptOrderBook.tradeInfo
        mdo = payload.get("marketDeptOrderBook")
        if isinstance(mdo, dict) and isinstance(mdo.get("tradeInfo"), dict):
            trade = mdo["tradeInfo"]
            sec = payload.get("securityWiseDP") if isinstance(payload.get("securityWiseDP"), dict) else {}
            var = mdo.get("valueAtRisk") if isinstance(mdo.get("valueAtRisk"), dict) else {}
            trade = {
                **trade,
                "deliveryToTradedQuantity": sec.get("deliveryToTradedQuantity"),
                "applicableMargin": var.get("applicableMargin"),
                "faceValue": trade.get("faceValue"),
            }
        else:
            trade = {}

    meta = (row or {}).get("metaData") if row else payload.get("info") or {}
    if not isinstance(meta, dict):
        meta = {}

    sym = str(meta.get("symbol") or symbol or "").strip().upper()
    volume = _f(trade.get("totalTradedVolume"))
    traded_value = _f(trade.get("totalTradedValue"))
    mcap = _f(trade.get("totalMarketCap"))
    ffmc = _f(trade.get("ffmc"))
    face = _f(trade.get("faceValue"))
    impact = _f(trade.get("impactCost"))
    margin = _f(trade.get("applicableMargin"))
    delivery = _f(trade.get("deliveryToTradedQuantity"))
    issued = _f(trade.get("issuedSize"))
    order_book = (row or {}).get("orderBook") if row else None
    order_last = order_book.get("lastPrice") if isinstance(order_book, dict) else None
    last = _f(trade.get("lastPrice") or meta.get("lastPrice") or order_last)

    return NseTradeInfo(
        symbol=sym,
        traded_volume=volume,
        traded_volume_lakhs=(volume / 100_000.0) if volume is not None else None,
        traded_value=traded_value,
        traded_value_cr=(traded_value / 10_000_000.0) if traded_value is not None else None,
        total_market_cap=mcap,
        total_market_cap_cr=(mcap / 10_000_000.0) if mcap is not None else None,
        free_float_market_cap=ffmc,
        free_float_market_cap_cr=(ffmc / 10_000_000.0) if ffmc is not None else None,
        impact_cost=impact,
        face_value=face,
        applicable_margin_rate=margin,
        delivery_to_traded_qty_pct=delivery,
        issued_size=issued,
        last_price=last,
        raw={"tradeInfo": trade, "metaData": meta},
    )


class NseQuoteClient:
    def __init__(self, *, timeout: float = 20.0) -> None:
        self._timeout = timeout

    async def fetch_symbol_data(
        self,
        symbol: str,
        *,
        series: str = "EQ",
        market_type: str = "N",
    ) -> NseTradeInfo:
        symbol = (symbol or "").strip().upper()
        if not symbol:
            raise ValueError("symbol required")

        headers = {
            **_DEFAULT_HEADERS,
            "Referer": f"{NSE_HOME}/get-quotes/equity?symbol={symbol}",
        }
        async with httpx.AsyncClient(
            headers=headers,
            timeout=self._timeout,
            follow_redirects=True,
        ) as client:
            try:
                await client.get(NSE_HOME + "/")
            except Exception as exc:
                logger.debug("NSE cookie warm skipped: %s", exc)

            resp = await client.get(
                NSE_HOME + NSE_QUOTE_PATH,
                params={
                    "functionName": "getSymbolData",
                    "marketType": market_type,
                    "series": series,
                    "symbol": symbol,
                },
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"NSE GetQuoteApi HTTP {resp.status_code}")
            data = resp.json()
            if not isinstance(data, dict):
                raise RuntimeError("NSE GetQuoteApi returned non-object JSON")
            return parse_trade_info(data, symbol=symbol)
