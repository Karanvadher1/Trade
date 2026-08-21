"""Track today's account opening equity and day PnL."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.services.trading_mode import is_paper_trading

logger = logging.getLogger(__name__)


@dataclass
class AccountDaySummary:
    opening_equity: float | None
    today_pnl: float | None
    current_equity: float | None = None
    source: str = "unavailable"

    def as_dict(self) -> dict:
        return {
            "opening_equity": self.opening_equity,
            "today_pnl": self.today_pnl,
            "current_equity": self.current_equity,
            "source": self.source,
        }


def _equity_total(equity: dict) -> float:
    """Total trading funds (available + blocked margin)."""
    return float(
        (equity.get("available_margin") or 0)
        + (equity.get("used_margin") or 0)
        + (equity.get("span_margin") or 0)
        + (equity.get("exposure_margin") or 0)
    )


def _day_pnl_from_positions(rows: list[dict]) -> float:
    total = 0.0
    for row in rows:
        realised = float(row.get("realised") or 0)
        unrealised = float(row.get("unrealised") or 0)
        total += realised + unrealised
    return total


def reset_account_day_snapshot() -> None:
    """No-op — opening is derived from live Upstox data."""


async def resolve_account_day(
    order_service,
    *,
    trade_pnl_fallback: float | None = None,
) -> AccountDaySummary:
    """
    Live Upstox:
      - Today PnL = sum(position.realised + position.unrealised) for the day
      - Opening balance = current equity − today PnL (start-of-day account value)
    Paper / offline: PnL from today's closed trades in our DB.
    """
    if is_paper_trading() or not getattr(order_service._client, "_access_token", None):
        return AccountDaySummary(
            opening_equity=None,
            today_pnl=trade_pnl_fallback,
            source="trades" if trade_pnl_fallback is not None else "unavailable",
        )

    positions = await order_service.get_short_term_positions()
    day_pnl = _day_pnl_from_positions(positions)

    funds = await order_service.get_funds_and_margin(segment="SEC")
    equity_block = funds.get("equity") if funds else None
    if equity_block:
        current = _equity_total(equity_block)
        opening = current - day_pnl
        return AccountDaySummary(
            opening_equity=opening,
            today_pnl=day_pnl,
            current_equity=current,
            source="upstox",
        )

    if positions:
        return AccountDaySummary(
            opening_equity=None,
            today_pnl=day_pnl,
            source="positions",
        )

    if trade_pnl_fallback is not None:
        return AccountDaySummary(
            opening_equity=None,
            today_pnl=trade_pnl_fallback,
            source="trades",
        )

    return AccountDaySummary(opening_equity=None, today_pnl=None, source="unavailable")
