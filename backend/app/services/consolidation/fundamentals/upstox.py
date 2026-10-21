"""Upstox fundamentals provider — equity capital via balance sheet.

Upstox does NOT expose company-level market cap directly (profile returns
sector market cap). We:

1. Fetch balance-sheet full statement for Equity Capital (₹ crore).
2. Convert to outstanding shares when face_value is known:
   shares = (equity_capital_crore * 1e7) / face_value
3. Market cap is left for MarketCapService to compute as price × shares.

Calls are sparse (quarterly refresh) — never on every scanner tick.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from app.infrastructure.upstox.client import UpstoxClient
from app.services.consolidation.fundamentals import FundamentalsProvider, FundamentalsSnapshot

logger = logging.getLogger(__name__)


class UpstoxFundamentalsProvider(FundamentalsProvider):
    name = "upstox"

    def __init__(self, client: UpstoxClient) -> None:
        self._client = client

    async def fetch(self, isin: str, *, face_value: float | None = None) -> FundamentalsSnapshot:
        isin = (isin or "").strip().upper()
        if not isin:
            return FundamentalsSnapshot(isin=isin, source=self.name, data_status="missing")

        try:
            data = await self._client.get(
                f"/fundamentals/{isin}/balance-sheet",
                params={"type": "consolidated", "fs": "true"},
            )
        except Exception as exc:
            logger.warning("Upstox fundamentals failed for %s: %s", isin, exc)
            return FundamentalsSnapshot(
                isin=isin,
                face_value=face_value,
                source=self.name,
                data_status="error",
                raw={"error": str(exc)},
            )

        payload = data.get("data") if isinstance(data, dict) else None
        equity_capital_crore, period = self._extract_equity_capital(payload)
        equity_capital_inr = (
            equity_capital_crore * 10_000_000 if equity_capital_crore is not None else None
        )

        outstanding = None
        if equity_capital_inr and face_value and face_value > 0:
            outstanding = equity_capital_inr / face_value

        status = "ok" if equity_capital_inr else "partial"
        if equity_capital_inr is None:
            status = "missing"

        return FundamentalsSnapshot(
            isin=isin,
            outstanding_shares=outstanding,
            equity_capital=equity_capital_inr,
            face_value=face_value,
            source=self.name,
            effective_date=datetime.now(timezone.utc),
            financial_period=period,
            data_status=status,
            raw={"balance_sheet_meta": {"period": period} if period else None},
        )

    def _extract_equity_capital(self, payload: dict | None) -> tuple[float | None, str | None]:
        if not payload or not isinstance(payload, dict):
            return None, None
        full = payload.get("full_statement") or []
        for row in full:
            particular = str(row.get("particular") or "").strip().lower()
            if particular in ("equity capital", "share capital", "equity share capital"):
                history = row.get("history") or []
                if not history:
                    continue
                latest = history[0]
                try:
                    value = float(latest.get("value"))
                except (TypeError, ValueError):
                    continue
                period = str(latest.get("period") or "") or None
                return value, period
        return None, None
