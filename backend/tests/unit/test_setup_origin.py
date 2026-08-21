from decimal import Decimal

from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction, SetupStatus
from app.services.setup_origin import is_ephemeral_manual_nifty_setup, strategy_nifty_setup


def _nifty_setup(*, high: str = "25100", low: str = "25000") -> TradeSetup:
    return TradeSetup(
        direction=Direction.CE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="3m",
        setup_high=Decimal(high),
        setup_low=Decimal(low),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
    )


def test_ephemeral_manual_nifty_setup_detected():
    setup = _nifty_setup(high="25050", low="25050")
    assert is_ephemeral_manual_nifty_setup(setup)
    assert not strategy_nifty_setup(setup)


def test_strategy_nifty_setup_has_range():
    setup = _nifty_setup()
    assert strategy_nifty_setup(setup)
    assert not is_ephemeral_manual_nifty_setup(setup)
