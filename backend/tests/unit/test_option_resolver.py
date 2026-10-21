from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.config import Settings
from app.services.option_resolver import OptionResolverService
from app.services.option_selector import OptionSelectorService


@pytest.fixture
def settings():
    return Settings(
        nifty_instrument_key="NSE_INDEX|Nifty 50",
        default_ce_itm_depth=1,
        default_pe_itm_depth=1,
        strike_interval=50,
    )


@pytest.fixture
def resolver(settings):
    market_data = MagicMock()
    market_data.get_option_contracts = AsyncMock(
        return_value=[
            {"expiry": "2026-06-10", "instrument_type": "CE", "strike_price": 23150},
            {"expiry": "2026-06-10", "instrument_type": "PE", "strike_price": 23200},
        ]
    )
    market_data.get_option_chain = AsyncMock(
        return_value=[
            {
                "strike_price": 23150,
                "call_options": {
                    "instrument_key": "NSE_FO|111",
                    "market_data": {"ltp": 142.5},
                },
                "put_options": {"instrument_key": "NSE_FO|112", "market_data": {"ltp": 0}},
            },
            {
                "strike_price": 23200,
                "call_options": {"instrument_key": "NSE_FO|113", "market_data": {"ltp": 0}},
                "put_options": {
                    "instrument_key": "NSE_FO|114",
                    "market_data": {"ltp": 118.25},
                },
            },
        ]
    )
    market_data.get_quote = AsyncMock(return_value={})
    selector = OptionSelectorService(strike_interval=50)
    return OptionResolverService(market_data, selector, settings), market_data


class TestOptionResolver:
    @pytest.mark.asyncio
    async def test_resolves_itm_from_contracts(self, resolver):
        service, market_data = resolver
        market_data.get_option_contracts = AsyncMock(
            return_value=[
                {
                    "expiry": "2026-06-10",
                    "instrument_type": "CE",
                    "strike_price": 23150,
                    "instrument_key": "NSE_FO|111",
                    "trading_symbol": "NIFTY10JUN23150CE",
                },
                {
                    "expiry": "2026-06-10",
                    "instrument_type": "PE",
                    "strike_price": 23200,
                    "instrument_key": "NSE_FO|114",
                    "trading_symbol": "NIFTY10JUN23200PE",
                },
            ]
        )
        market_data.get_quote = AsyncMock(
            return_value={
                "NSE_FO|111": MagicMock(ltp=Decimal("140")),
                "NSE_FO|114": MagicMock(ltp=Decimal("115")),
            }
        )

        ce, pe = await service.resolve_itm_from_contracts(Decimal("23184.35"))

        assert ce.instrument_key == "NSE_FO|111"
        assert pe.instrument_key == "NSE_FO|114"
        assert ce.premium == Decimal("140")
        assert pe.premium == Decimal("115")

    @pytest.mark.asyncio
    async def test_resolves_itm_options_with_chain_ltp(self, resolver):
        service, _ = resolver
        ce, pe = await service.resolve_itm_options(Decimal("23184.35"))

        assert ce.instrument_key == "NSE_FO|111"
        assert pe.instrument_key == "NSE_FO|114"
        assert ce.premium == Decimal("142.5")
        assert pe.premium == Decimal("118.25")
        assert ce.strike_price == Decimal("23150")
        assert pe.strike_price == Decimal("23200")

    def test_nearest_expiry_skips_past_dates(self, settings):
        service = OptionResolverService(MagicMock(), OptionSelectorService(), settings)
        service._today_ist = lambda: date(2026, 6, 9)  # type: ignore[method-assign]
        expiry = service._nearest_expiry(
            [{"expiry": "2026-06-05"}, {"expiry": "2026-06-10"}, {"expiry": "2026-06-17"}]
        )
        assert expiry == "2026-06-10"

    @pytest.mark.asyncio
    async def test_chain_grid_strike_sections_relative_to_spot(self, resolver):
        """below_spot / above_spot must match strike vs NIFTY — not inverted."""
        service, _ = resolver
        spot = Decimal("24610")
        grid = await service.resolve_option_chain_grid(spot, depth=3)

        for row in grid["below_spot"]:
            assert row["strike"] < float(spot)
        for row in grid["above_spot"]:
            assert row["strike"] > float(spot)

        below_strikes = [r["strike"] for r in grid["below_spot"]]
        above_strikes = [r["strike"] for r in grid["above_spot"]]
        assert below_strikes == sorted(below_strikes)
        assert above_strikes == sorted(above_strikes)
        for row in grid["below_spot"]:
            if row.get("ce"):
                assert row["ce"]["moneyness"] == "itm"
            if row.get("pe"):
                assert row["pe"]["moneyness"] == "otm"
        for row in grid["above_spot"]:
            if row.get("ce"):
                assert row["ce"]["moneyness"] == "otm"
            if row.get("pe"):
                assert row["pe"]["moneyness"] == "itm"
