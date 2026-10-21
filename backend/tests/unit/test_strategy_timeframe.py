from datetime import datetime
from zoneinfo import ZoneInfo

from app.services.strategy_timeframe import (
    AFTERNOON_ALGO_TF,
    MORNING_ALGO_TF,
    get_algo_timeframe,
)


class TestStrategyTimeframe:
    def test_morning_uses_1m(self):
        ts = datetime(2025, 6, 5, 9, 45, tzinfo=ZoneInfo("Asia/Kolkata"))
        assert get_algo_timeframe(ts) == MORNING_ALGO_TF

    def test_morning_end_boundary_uses_3m(self):
        ts = datetime(2025, 6, 5, 10, 30, tzinfo=ZoneInfo("Asia/Kolkata"))
        assert get_algo_timeframe(ts) == AFTERNOON_ALGO_TF

    def test_afternoon_uses_3m(self):
        ts = datetime(2025, 6, 5, 12, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        assert get_algo_timeframe(ts) == AFTERNOON_ALGO_TF

    def test_sticky_ongoing_morning_trade_stays_1m(self):
        ts = datetime(2025, 6, 5, 10, 15, tzinfo=ZoneInfo("Asia/Kolkata"))
        assert get_algo_timeframe(ts, active_trade_timeframe=MORNING_ALGO_TF) == MORNING_ALGO_TF

    def test_stale_morning_lock_does_not_hold_after_cutoff(self):
        ts = datetime(2025, 6, 5, 10, 30, tzinfo=ZoneInfo("Asia/Kolkata"))
        assert get_algo_timeframe(ts, active_trade_timeframe=MORNING_ALGO_TF) == AFTERNOON_ALGO_TF
