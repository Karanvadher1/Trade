"""Tradable underlying (index/stock) identity — strike/lot/session live here, not NIFTY literals."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Underlying:
    """One cash/index underlier the strategy can run against."""

    id: str
    symbol: str
    instrument_key: str
    strike_interval: int
    default_lot_size: int
    option_symbol_prefix: str
    market_open_time: str = "09:15"
    market_close_time: str = "15:30"
    timezone: str = "Asia/Kolkata"

    @property
    def segment(self) -> str:
        key = self.instrument_key.upper()
        if "|" in key:
            return key.split("|", 1)[0]
        return "NSE_INDEX"
