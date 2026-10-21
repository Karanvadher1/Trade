from datetime import datetime, time
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from app.core.exceptions import RiskLimitError
from app.services.market_session import is_trading_window_open
from app.services.risk_manager import RiskManagerService, RiskSettings


class TestTradingWindow:
    def test_is_trading_window_open_during_session(self):
        ist = ZoneInfo("Asia/Kolkata")
        with patch(
            "app.services.market_session.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(2025, 6, 5, 10, 30, tzinfo=ist)
            assert is_trading_window_open() is True

    def test_is_trading_window_closed_before_open(self):
        ist = ZoneInfo("Asia/Kolkata")
        with patch(
            "app.services.market_session.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(2025, 6, 5, 9, 20, tzinfo=ist)
            assert is_trading_window_open() is False

    def test_is_trading_window_closed_after_close(self):
        ist = ZoneInfo("Asia/Kolkata")
        with patch(
            "app.services.market_session.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(2025, 6, 5, 15, 15, tzinfo=ist)
            assert is_trading_window_open() is False

    def test_is_trading_window_open_at_boundaries(self):
        ist = ZoneInfo("Asia/Kolkata")
        with patch(
            "app.services.market_session.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(2025, 6, 5, 9, 30, tzinfo=ist)
            assert is_trading_window_open() is True
            mock_dt.now.return_value = datetime(2025, 6, 5, 15, 0, tzinfo=ist)
            assert is_trading_window_open() is True

    def test_validate_order_blocks_outside_trading_window(self):
        ist = ZoneInfo("Asia/Kolkata")
        rm = RiskManagerService(
            RiskSettings(market_open_time=time(0, 0), market_close_time=time(23, 59))
        )
        with patch(
            "app.services.market_session.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(2025, 6, 5, 9, 0, tzinfo=ist)
            with pytest.raises(RiskLimitError, match="Buying is only allowed"):
                rm.validate_order(today_executions=0, today_pnl=0.0)
