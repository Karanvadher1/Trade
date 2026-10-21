"""Unit tests for ML feature snapshot builder (no DB)."""

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from app.core.domain.entities.candle import Candle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import AssetType, Direction, SetupStatus, SignalStatus
from app.ml_data.feature_builder import build_signal_features
from app.ml_data.repository import _label_from_exit_role
from app.services.option_selector import SelectedOption
from app.services.support_resistance import SupportResistanceEngine


class _FakeSRRepo:
    async def save_levels(self, levels):
        return None

    async def get_levels(self, symbol: str):
        return []

    async def get_levels_as_of(self, symbol: str, as_of, *, scope: str | None = None):
        return []


def _candle(close: float, volume: int = 1000) -> Candle:
    c = Decimal(str(close))
    return Candle(
        symbol="NIFTY",
        timeframe="3m",
        timestamp=datetime.utcnow(),
        open=c - Decimal("5"),
        high=c + Decimal("10"),
        low=c - Decimal("10"),
        close=c,
        volume=volume,
    )


def test_label_from_exit_role():
    assert _label_from_exit_role("target") == "success"
    assert _label_from_exit_role("sl") == "fail"
    assert _label_from_exit_role("manual") == "other"
    assert _label_from_exit_role(None) == "other"


def test_build_signal_features_has_core_columns():
    nifty_setup = TradeSetup(
        id=uuid4(),
        direction=Direction.CE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        instrument_key="NSE_INDEX|Nifty 50",
        timeframe="3m",
        setup_high=Decimal("25000"),
        setup_low=Decimal("24950"),
        candle_count=4,
        status=SetupStatus.CONFIRMED,
        detected_at=datetime.utcnow(),
        confirmed_at=datetime.utcnow(),
    )
    option_setup = TradeSetup(
        id=uuid4(),
        direction=Direction.CE,
        asset_type=AssetType.OPTION,
        symbol="NIFTY25000CE",
        instrument_key="NSE_FO|x",
        timeframe="3m",
        setup_high=Decimal("120"),
        setup_low=Decimal("110"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        detected_at=datetime.utcnow(),
        confirmed_at=datetime.utcnow(),
    )
    option = SelectedOption(
        instrument_key="NSE_FO|x",
        option_symbol="NIFTY25000CE",
        option_type="CE",
        strike_price=Decimal("24950"),
        premium=Decimal("125"),
        lot_size=65,
    )
    signal = TradeSignal(
        id=uuid4(),
        direction=Direction.CE,
        timeframe="3m",
        nifty_value=Decimal("25020"),
        option_symbol="NIFTY25000CE",
        instrument_key="NSE_FO|x",
        option_premium=Decimal("125"),
        entry_price=Decimal("125"),
        nearest_support=Decimal("24900"),
        nearest_resistance=Decimal("25100"),
        signal_strength=Decimal("62"),
        nifty_setup_id=nifty_setup.id,
        option_setup_id=option_setup.id,
        status=SignalStatus.ACTIVE,
        triggered_at=datetime.utcnow(),
    )
    candles = [_candle(24900 + i * 5) for i in range(60)]
    candles[-1] = _candle(25020, volume=5000)
    engine = SupportResistanceEngine(_FakeSRRepo())
    levels = engine.compute_levels(candles)

    features = build_signal_features(
        signal=signal,
        nifty_setup=nifty_setup,
        option_setup=option_setup,
        option=option,
        nifty_candles=candles,
        option_candles=[],
        sr_levels=levels,
        sr_engine=engine,
        itm_depth=1,
        target_pts=15.0,
        stop_pts=15.0,
        paper_trading=True,
        auto_execute=True,
    )

    assert features["direction"] == "CE"
    assert features["nifty_setup_high"] == 25000.0
    assert features["nifty_setup_low"] == 24950.0
    assert features["option_premium_signal"] == 125.0
    assert features["strike_price"] == 24950.0
    assert features["target_points"] == 15.0
    assert features["local_support"] is None
    assert "global_resistance" in features
    assert "nearest_support" in features
    assert features["signal_strength"] == 62.0
    assert "vwap" in features
    assert "ema20" in features
