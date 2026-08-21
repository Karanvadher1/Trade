from decimal import Decimal

from app.core.domain.underlying import Underlying
from app.services.option_selector import OptionSelectorService
from app.services.underlying_registry import UnderlyingRegistry, build_registry_from_settings


def test_build_registry_from_settings_primary_nifty():
    registry = build_registry_from_settings()
    primary = registry.primary()
    assert primary.id == "nifty"
    assert primary.symbol == "NIFTY"
    assert primary.strike_interval == 50
    assert registry.get("NIFTY").id == "nifty"


def test_registry_multi_underlying_lookup():
    nifty = Underlying(
        id="nifty",
        symbol="NIFTY",
        instrument_key="NSE_INDEX|Nifty 50",
        strike_interval=50,
        default_lot_size=65,
        option_symbol_prefix="NIFTY",
    )
    bank = Underlying(
        id="banknifty",
        symbol="BANKNIFTY",
        instrument_key="NSE_INDEX|Nifty Bank",
        strike_interval=100,
        default_lot_size=15,
        option_symbol_prefix="BANKNIFTY",
    )
    registry = UnderlyingRegistry([nifty, bank], primary_id="nifty")
    assert registry.get("banknifty").strike_interval == 100
    assert registry.get("BANKNIFTY").id == "banknifty"


def test_option_selector_uses_prefix():
    selector = OptionSelectorService(
        strike_interval=100,
        option_symbol_prefix="BANKNIFTY",
        default_lot_size=15,
    )
    symbol = selector.build_option_symbol("25JUN", Decimal("48000"), "CE")
    assert symbol == "BANKNIFTY25JUN48000CE"
    ce, pe = selector.select_options(
        nifty_spot=Decimal("48150"),
        ce_depth=1,
        pe_depth=1,
        expiry="25JUN",
    )
    assert ce.lot_size == 15
    assert ce.strike_price == Decimal("48100")
    assert pe.strike_price == Decimal("48200")
