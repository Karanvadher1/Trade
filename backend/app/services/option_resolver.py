"""Resolve ITM NIFTY option instrument keys and LTP via Upstox option chain."""

from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.config import Settings
from app.infrastructure.upstox.instrument_keys import (
    instrument_key_from_contract,
    normalize_instrument_key,
    trading_symbol_from_contract,
)
from app.infrastructure.upstox.market_data import UpstoxMarketDataService, resolve_quote
from app.services.option_selector import OptionSelectorService, SelectedOption

logger = logging.getLogger(__name__)


class OptionResolverService:
    def __init__(
        self,
        market_data: UpstoxMarketDataService,
        option_selector: OptionSelectorService,
        settings: Settings,
    ) -> None:
        self._market_data = market_data
        self._selector = option_selector
        self._settings = settings

    def _today_ist(self) -> date:
        return datetime.now(ZoneInfo(self._settings.timezone)).date()

    def _nearest_expiry(self, contracts: list[dict]) -> str | None:
        expiries = sorted({c.get("expiry") for c in contracts if c.get("expiry")})
        if not expiries:
            return None
        today = self._today_ist()
        for exp in expiries:
            try:
                if date.fromisoformat(exp) >= today:
                    return exp
            except ValueError:
                continue
        return expiries[-1]

    def _chain_row(
        self, chain: list[dict], strike: int, option_type: str
    ) -> dict | None:
        for row in chain:
            if int(row.get("strike_price", -1)) != strike:
                continue
            if option_type == "CE":
                return row.get("call_options") or None
            return row.get("put_options") or None
        return None

    def _contract_lot_size(self, contracts: list[dict], instrument_key: str) -> int:
        norm = normalize_instrument_key(instrument_key)
        for contract in contracts:
            key = contract.get("instrument_key") or contract.get("instrument_token") or ""
            if normalize_instrument_key(str(key)) != norm:
                continue
            raw = contract.get("lot_size") or contract.get("minimum_lot")
            if raw is not None:
                return int(raw)
        return self._settings.default_nifty_lot_size

    def _contract_symbol(
        self,
        contracts: list[dict],
        *,
        expiry: str,
        strike: int,
        option_type: str,
        fallback: str,
    ) -> str:
        for c in contracts:
            if (
                c.get("expiry") == expiry
                and c.get("instrument_type") == option_type
                and int(c.get("strike_price", -1)) == strike
            ):
                return c.get("trading_symbol") or fallback
        return fallback

    def _ltp_from_chain_leg(self, leg: dict | None) -> Decimal | None:
        if not leg:
            return None
        market = leg.get("market_data") or {}
        ltp = market.get("ltp")
        if ltp is None:
            return None
        return Decimal(str(ltp))

    def _contract_row(
        self,
        contracts: list[dict],
        *,
        expiry: str,
        strike: int,
        option_type: str,
    ) -> dict | None:
        for contract in contracts:
            if contract.get("expiry") != expiry:
                continue
            if contract.get("instrument_type") != option_type:
                continue
            if int(contract.get("strike_price", -1)) != strike:
                continue
            return contract
        return None

    async def resolve_itm_from_contracts(
        self,
        nifty_spot: Decimal,
        *,
        ce_depth: int | None = None,
        pe_depth: int | None = None,
    ) -> tuple[SelectedOption, SelectedOption]:
        """Resolve ITM CE/PE keys via /option/contract (no option chain call)."""
        ce_depth = ce_depth if ce_depth is not None else self._settings.default_ce_itm_depth
        pe_depth = pe_depth if pe_depth is not None else self._settings.default_pe_itm_depth
        ce_strike = self._selector.select_ce(nifty_spot, ce_depth)
        pe_strike = self._selector.select_pe(nifty_spot, pe_depth)

        underlying = self._settings.nifty_instrument_key
        contracts = await self._market_data.get_option_contracts(underlying)
        expiry = self._nearest_expiry(contracts)
        if not expiry:
            return self._fallback_options(nifty_spot, ce_depth, pe_depth, ce_strike, pe_strike)

        ce_row = self._contract_row(
            contracts, expiry=expiry, strike=int(ce_strike), option_type="CE"
        )
        pe_row = self._contract_row(
            contracts, expiry=expiry, strike=int(pe_strike), option_type="PE"
        )
        ce_key = instrument_key_from_contract(ce_row or {})
        pe_key = instrument_key_from_contract(pe_row or {})
        if not ce_key or not pe_key:
            expiry_code = self._expiry_code_from_date(expiry)
            return self._fallback_options(
                nifty_spot,
                ce_depth,
                pe_depth,
                ce_strike,
                pe_strike,
                expiry_code=expiry_code,
                lot_size=self._contract_lot_size(contracts, ce_key or pe_key),
            )

        ce_ltp: Decimal | None = None
        pe_ltp: Decimal | None = None
        try:
            quote_map = await self._market_data.get_quote([ce_key, pe_key])
            ce_q = resolve_quote(quote_map, ce_key)
            pe_q = resolve_quote(quote_map, pe_key)
            if ce_q:
                ce_ltp = ce_q.ltp
            if pe_q:
                pe_ltp = pe_q.ltp
        except Exception as exc:
            logger.debug("Option quote fetch skipped for ITM keys: %s", exc)

        expiry_code = self._expiry_code_from_date(expiry)
        ce_symbol = trading_symbol_from_contract(
            ce_row or {},
            fallback=self._selector.build_option_symbol(expiry_code, ce_strike, "CE"),
        )
        pe_symbol = trading_symbol_from_contract(
            pe_row or {},
            fallback=self._selector.build_option_symbol(expiry_code, pe_strike, "PE"),
        )
        lot_size = self._contract_lot_size(contracts, ce_key)
        return (
            SelectedOption(
                instrument_key=ce_key,
                option_symbol=ce_symbol,
                option_type="CE",
                strike_price=ce_strike,
                premium=ce_ltp or Decimal("0"),
                lot_size=lot_size,
            ),
            SelectedOption(
                instrument_key=pe_key,
                option_symbol=pe_symbol,
                option_type="PE",
                strike_price=pe_strike,
                premium=pe_ltp or Decimal("0"),
                lot_size=lot_size,
            ),
        )

    async def resolve_itm_options(
        self,
        nifty_spot: Decimal,
        *,
        ce_depth: int | None = None,
        pe_depth: int | None = None,
    ) -> tuple[SelectedOption, SelectedOption]:
        ce_depth = ce_depth if ce_depth is not None else self._settings.default_ce_itm_depth
        pe_depth = pe_depth if pe_depth is not None else self._settings.default_pe_itm_depth
        ce_strike = self._selector.select_ce(nifty_spot, ce_depth)
        pe_strike = self._selector.select_pe(nifty_spot, pe_depth)

        underlying = self._settings.nifty_instrument_key
        contracts = await self._market_data.get_option_contracts(underlying)
        expiry = self._nearest_expiry(contracts)

        if not expiry:
            return self._fallback_options(nifty_spot, ce_depth, pe_depth, ce_strike, pe_strike)

        chain = await self._market_data.get_option_chain(underlying, expiry)
        ce_leg = self._chain_row(chain, int(ce_strike), "CE")
        pe_leg = self._chain_row(chain, int(pe_strike), "PE")

        ce_key = instrument_key_from_contract(ce_leg or {})
        pe_key = instrument_key_from_contract(pe_leg or {})
        ce_ltp = self._ltp_from_chain_leg(ce_leg)
        pe_ltp = self._ltp_from_chain_leg(pe_leg)

        if ce_key and pe_key:
            quote_map = await self._market_data.get_quote([ce_key, pe_key])
            ce_q = resolve_quote(quote_map, ce_key)
            pe_q = resolve_quote(quote_map, pe_key)
            if ce_q:
                ce_ltp = ce_q.ltp
            if pe_q:
                pe_ltp = pe_q.ltp

        expiry_code = self._expiry_code_from_date(expiry)
        ce_symbol = self._contract_symbol(
            contracts,
            expiry=expiry,
            strike=int(ce_strike),
            option_type="CE",
            fallback=self._selector.build_option_symbol(expiry_code, ce_strike, "CE"),
        )
        pe_symbol = self._contract_symbol(
            contracts,
            expiry=expiry,
            strike=int(pe_strike),
            option_type="PE",
            fallback=self._selector.build_option_symbol(expiry_code, pe_strike, "PE"),
        )

        if not ce_key or not pe_key:
            logger.warning(
                "Option chain missing ITM legs (CE %s / PE %s @ %s) — using fallback keys",
                ce_strike,
                pe_strike,
                expiry,
            )
            return self._fallback_options(
                nifty_spot,
                ce_depth,
                pe_depth,
                ce_strike,
                pe_strike,
                expiry_code=expiry_code,
                ce_premium=ce_ltp,
                pe_premium=pe_ltp,
                lot_size=self._contract_lot_size(contracts, ce_key or pe_key),
            )

        ce_lot = self._contract_lot_size(contracts, ce_key)
        pe_lot = self._contract_lot_size(contracts, pe_key)

        return (
            SelectedOption(
                instrument_key=ce_key,
                option_symbol=ce_symbol,
                option_type="CE",
                strike_price=ce_strike,
                premium=ce_ltp or Decimal("0"),
                lot_size=ce_lot,
            ),
            SelectedOption(
                instrument_key=pe_key,
                option_symbol=pe_symbol,
                option_type="PE",
                strike_price=pe_strike,
                premium=pe_ltp or Decimal("0"),
                lot_size=pe_lot,
            ),
        )

    def _expiry_code_from_date(self, expiry: str) -> str:
        try:
            d = date.fromisoformat(expiry)
        except ValueError:
            return "MOCK"
        months = "JANFEBMARAPRMAYJUNJULAUGSEPOCTNOVDEC"
        month_code = months[d.month * 3 - 3 : d.month * 3]
        return f"{d.year % 100:02d}{month_code}"

    def _fallback_options(
        self,
        nifty_spot: Decimal,
        ce_depth: int,
        pe_depth: int,
        ce_strike: Decimal,
        pe_strike: Decimal,
        *,
        expiry_code: str = "MOCK",
        ce_premium: Decimal | None = None,
        pe_premium: Decimal | None = None,
        lot_size: int | None = None,
    ) -> tuple[SelectedOption, SelectedOption]:
        ce, pe = self._selector.select_options(
            nifty_spot=nifty_spot,
            ce_depth=ce_depth,
            pe_depth=pe_depth,
            expiry=expiry_code,
            ce_premium=ce_premium or Decimal("0"),
            pe_premium=pe_premium or Decimal("0"),
        )
        resolved_lot = lot_size or self._settings.default_nifty_lot_size
        return (
            SelectedOption(
                instrument_key=ce.instrument_key,
                option_symbol=ce.option_symbol,
                option_type=ce.option_type,
                strike_price=ce.strike_price,
                premium=ce.premium,
                lot_size=resolved_lot,
            ),
            SelectedOption(
                instrument_key=pe.instrument_key,
                option_symbol=pe.option_symbol,
                option_type=pe.option_type,
                strike_price=pe.strike_price,
                premium=pe.premium,
                lot_size=resolved_lot,
            ),
        )
