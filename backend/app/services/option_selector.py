from dataclasses import dataclass
from decimal import Decimal
from math import ceil, floor


@dataclass(frozen=True)
class SelectedOption:
    instrument_key: str
    option_symbol: str
    option_type: str
    strike_price: Decimal
    premium: Decimal
    lot_size: int = 65


class OptionSelectorService:
    def __init__(
        self,
        strike_interval: int = 50,
        *,
        option_symbol_prefix: str = "NIFTY",
        default_lot_size: int = 65,
    ) -> None:
        self._strike_interval = strike_interval
        self._option_symbol_prefix = option_symbol_prefix
        self._default_lot_size = default_lot_size

    def select_ce(self, spot: Decimal, depth: int = 1) -> Decimal:
        """Select ITM CE strike (below spot). Depth 1 = nearest strike below spot."""
        spot_f = float(spot)
        base = floor(spot_f / self._strike_interval) * self._strike_interval
        first_itm = base if spot_f > base else base - self._strike_interval
        return Decimal(str(first_itm - (depth - 1) * self._strike_interval))

    def select_pe(self, spot: Decimal, depth: int = 1) -> Decimal:
        """Select ITM PE strike (above spot). Depth 1 = nearest strike above spot."""
        spot_f = float(spot)
        base = ceil(spot_f / self._strike_interval) * self._strike_interval
        first_itm = base if spot_f < base else base + self._strike_interval
        return Decimal(str(first_itm + (depth - 1) * self._strike_interval))

    def select_ce_otm(self, spot: Decimal, depth: int = 1) -> Decimal:
        """Select OTM CE strike (above spot). Depth 1 = nearest strike above spot."""
        spot_f = float(spot)
        base = ceil(spot_f / self._strike_interval) * self._strike_interval
        first_otm = base if spot_f < base else base + self._strike_interval
        return Decimal(str(first_otm + (depth - 1) * self._strike_interval))

    def select_pe_otm(self, spot: Decimal, depth: int = 1) -> Decimal:
        """Select OTM PE strike (below spot). Depth 1 = nearest strike below spot."""
        spot_f = float(spot)
        base = floor(spot_f / self._strike_interval) * self._strike_interval
        first_otm = base if spot_f > base else base - self._strike_interval
        return Decimal(str(first_otm - (depth - 1) * self._strike_interval))

    def build_option_symbol(
        self, expiry: str, strike: Decimal, option_type: str
    ) -> str:
        strike_str = str(int(strike))
        return f"{self._option_symbol_prefix}{expiry}{strike_str}{option_type}"

    def select_options(
        self,
        nifty_spot: Decimal,
        ce_depth: int,
        pe_depth: int,
        expiry: str,
        ce_premium: Decimal = Decimal("0"),
        pe_premium: Decimal = Decimal("0"),
        ce_instrument_key: str = "",
        pe_instrument_key: str = "",
    ) -> tuple[SelectedOption, SelectedOption]:
        ce_strike = self.select_ce(nifty_spot, ce_depth)
        pe_strike = self.select_pe(nifty_spot, pe_depth)

        ce = SelectedOption(
            instrument_key=ce_instrument_key,
            option_symbol=self.build_option_symbol(expiry, ce_strike, "CE"),
            option_type="CE",
            strike_price=ce_strike,
            premium=ce_premium,
            lot_size=self._default_lot_size,
        )
        pe = SelectedOption(
            instrument_key=pe_instrument_key,
            option_symbol=self.build_option_symbol(expiry, pe_strike, "PE"),
            option_type="PE",
            strike_price=pe_strike,
            premium=pe_premium,
            lot_size=self._default_lot_size,
        )
        return ce, pe
