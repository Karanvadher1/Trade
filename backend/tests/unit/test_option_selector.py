from decimal import Decimal

from app.services.option_selector import OptionSelectorService


class TestOptionSelector:
    def setup_method(self):
        self.selector = OptionSelectorService(strike_interval=50)

    def test_select_ce_itm_depth_1(self):
        strike = self.selector.select_ce(Decimal("25100"), depth=1)
        assert strike == Decimal("25050")

    def test_select_ce_nearest_itm_between_strikes(self):
        """Spot 23259 → nearest ITM CE is 23250 (not 23200)."""
        strike = self.selector.select_ce(Decimal("23259"), depth=1)
        assert strike == Decimal("23250")

    def test_select_ce_itm_depth_2(self):
        strike = self.selector.select_ce(Decimal("25100"), depth=2)
        assert strike == Decimal("25000")

    def test_select_pe_itm_depth_1(self):
        strike = self.selector.select_pe(Decimal("25100"), depth=1)
        assert strike == Decimal("25150")

    def test_select_pe_itm_depth_2(self):
        strike = self.selector.select_pe(Decimal("25100"), depth=2)
        assert strike == Decimal("25200")

    def test_select_ce_otm_depth_1(self):
        strike = self.selector.select_ce_otm(Decimal("24152"), depth=1)
        assert strike == Decimal("24200")

    def test_select_pe_otm_depth_1(self):
        strike = self.selector.select_pe_otm(Decimal("24152"), depth=1)
        assert strike == Decimal("24150")

    def test_select_ce_otm_depth_4(self):
        strike = self.selector.select_ce_otm(Decimal("24152"), depth=4)
        assert strike == Decimal("24350")

    def test_select_pe_otm_depth_4(self):
        strike = self.selector.select_pe_otm(Decimal("24152"), depth=4)
        assert strike == Decimal("24000")

    def test_build_option_symbol(self):
        symbol = self.selector.build_option_symbol("25JUN", Decimal("25050"), "CE")
        assert symbol == "NIFTY25JUN25050CE"

    def test_select_options_pair(self):
        ce, pe = self.selector.select_options(
            nifty_spot=Decimal("25100"),
            ce_depth=1,
            pe_depth=1,
            expiry="25JUN",
            ce_premium=Decimal("185.50"),
            pe_premium=Decimal("142.25"),
        )
        assert ce.option_type == "CE"
        assert pe.option_type == "PE"
        assert ce.strike_price == Decimal("25050")
        assert pe.strike_price == Decimal("25150")
        assert ce.instrument_key == ""
        assert pe.instrument_key == ""
