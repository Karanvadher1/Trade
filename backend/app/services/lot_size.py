"""Resolve NIFTY option lot size from Upstox contracts."""

from __future__ import annotations

import logging

from app.config import Settings, get_settings
from app.infrastructure.upstox.market_data import UpstoxMarketDataService, normalize_instrument_key

logger = logging.getLogger(__name__)

DEFAULT_NIFTY_LOT_SIZE = 65


class LotSizeService:
    def __init__(
        self,
        market_data: UpstoxMarketDataService,
        settings: Settings | None = None,
    ) -> None:
        self._market_data = market_data
        self._settings = settings or get_settings()
        self._cache: dict[str, int] = {}

    async def resolve(self, instrument_key: str) -> int:
        norm = normalize_instrument_key(instrument_key)
        if norm in self._cache:
            return self._cache[norm]

        lot_size = self._settings.default_nifty_lot_size
        try:
            contracts = await self._market_data.get_option_contracts(
                self._settings.nifty_instrument_key
            )
            for contract in contracts:
                key = contract.get("instrument_key") or contract.get("instrument_token") or ""
                if normalize_instrument_key(str(key)) != norm:
                    continue
                raw = contract.get("lot_size") or contract.get("minimum_lot")
                if raw is not None:
                    lot_size = int(raw)
                    break
        except Exception as exc:
            logger.warning("Lot size lookup failed for %s: %s", instrument_key, exc)

        self._cache[norm] = lot_size
        return lot_size

    def units_from_lots(self, lots: int, lot_size: int) -> int:
        if lots < 1:
            raise ValueError("lots must be at least 1")
        return lots * lot_size

    def validate_units(self, units: int, lot_size: int) -> None:
        if units < lot_size:
            raise ValueError(
                f"Quantity {units} is below one lot ({lot_size} units)"
            )
        if units % lot_size != 0:
            raise ValueError(
                f"Quantity {units} must be a multiple of lot size {lot_size}"
            )
