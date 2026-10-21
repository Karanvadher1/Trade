"""Auto-buy checklist pairs NIFTY breakout with scanned ITM option breakouts."""

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import AssetType, Direction, SetupStatus
from app.services.auto_buy_checklist import build_auto_buy_checklist


def _nifty_confirmed(*, minutes_ago: float = 5) -> TradeSetup:
    at = datetime.utcnow() - timedelta(minutes=minutes_ago)
    return TradeSetup(
        id=uuid4(),
        direction=Direction.CE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="3m",
        setup_high=Decimal("100"),
        setup_low=Decimal("90"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        detected_at=at,
        confirmed_at=at,
    )


def _option_confirmed(*, minutes_ago: float = 3) -> TradeSetup:
    at = datetime.utcnow() - timedelta(minutes=minutes_ago)
    return TradeSetup(
        id=uuid4(),
        direction=Direction.CE,
        asset_type=AssetType.OPTION,
        symbol="NIFTY25000CE",
        instrument_key="NSE_FO|CE",
        timeframe="3m",
        setup_high=Decimal("200"),
        setup_low=Decimal("180"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        detected_at=at,
        confirmed_at=at,
    )


class TestAutoBuyChecklist:
    def test_option_breakout_from_candle_scan_marks_checklist_done(self):
        nifty = _nifty_confirmed(minutes_ago=10)
        option = _option_confirmed(minutes_ago=8)

        checklist = build_auto_buy_checklist(
            nifty_setup=nifty,
            option_setups=[option],
            signal=None,
            sr_levels=[],
            has_open_position=False,
        )

        by_id = {row["id"]: row for row in checklist}
        assert by_id["nifty_breakout"]["done"] is True
        assert by_id["option_breakout"]["done"] is True
        assert "NIFTY25000CE" in by_id["option_breakout"]["detail"]

    def test_option_breakout_outside_recency_window_stays_pending(self):
        nifty = _nifty_confirmed(minutes_ago=5)
        option = _option_confirmed(minutes_ago=90)

        checklist = build_auto_buy_checklist(
            nifty_setup=nifty,
            option_setups=[option],
            signal=None,
            sr_levels=[],
            has_open_position=False,
        )

        by_id = {row["id"]: row for row in checklist}
        assert by_id["nifty_breakout"]["done"] is True
        assert by_id["option_breakout"]["done"] is False
