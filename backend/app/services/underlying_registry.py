"""Registry of underlyings built from settings — primary is NIFTY today; add more later."""

from __future__ import annotations

from functools import lru_cache

from app.config import Settings, get_settings
from app.core.domain.underlying import Underlying


class UnderlyingRegistry:
    def __init__(self, underlyings: list[Underlying], *, primary_id: str) -> None:
        if not underlyings:
            raise ValueError("UnderlyingRegistry requires at least one underlying")
        self._by_id = {u.id: u for u in underlyings}
        self._by_symbol = {u.symbol.upper(): u for u in underlyings}
        if primary_id not in self._by_id:
            raise ValueError(f"primary_id {primary_id!r} not in registry")
        self._primary_id = primary_id

    def primary(self) -> Underlying:
        return self._by_id[self._primary_id]

    def get(self, id_or_symbol: str) -> Underlying:
        key = id_or_symbol.strip()
        if key in self._by_id:
            return self._by_id[key]
        upper = key.upper()
        if upper in self._by_symbol:
            return self._by_symbol[upper]
        raise KeyError(f"Unknown underlying: {id_or_symbol!r}")

    def get_or_primary(self, id_or_symbol: str | None) -> Underlying:
        if not id_or_symbol:
            return self.primary()
        try:
            return self.get(id_or_symbol)
        except KeyError:
            return self.primary()

    def all(self) -> list[Underlying]:
        return list(self._by_id.values())

    def ids(self) -> list[str]:
        return list(self._by_id.keys())


def build_registry_from_settings(settings: Settings | None = None) -> UnderlyingRegistry:
    """Map current Settings nifty_* fields into a registry (extensible later)."""
    s = settings or get_settings()
    nifty = Underlying(
        id="nifty",
        symbol=s.nifty_symbol,
        instrument_key=s.nifty_instrument_key,
        strike_interval=s.strike_interval,
        default_lot_size=s.default_nifty_lot_size,
        option_symbol_prefix=s.nifty_symbol,
        market_open_time=s.market_open_time,
        market_close_time=s.market_close_time,
        timezone=s.timezone,
    )
    return UnderlyingRegistry([nifty], primary_id=nifty.id)


@lru_cache
def get_underlying_registry() -> UnderlyingRegistry:
    return build_registry_from_settings(get_settings())


def clear_underlying_registry_cache() -> None:
    get_underlying_registry.cache_clear()
