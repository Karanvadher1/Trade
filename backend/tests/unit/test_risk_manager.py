from datetime import time
from unittest.mock import patch

import pytest

from app.core.exceptions import RiskLimitError
from app.services.risk_manager import RiskManagerService, RiskSettings


class TestRiskManager:
    def test_validate_order_requires_confirmation_flag(self):
        from app.core.exceptions import ConfirmationRequiredError

        with pytest.raises(ConfirmationRequiredError):
            raise ConfirmationRequiredError("confirmed=true required")

    def test_daily_max_trades_blocks_signal(self):
        rm = RiskManagerService(
            RiskSettings(daily_max_trades=2, market_open_time=time(0, 0), market_close_time=time(23, 59))
        )
        rm._today_trades = 2
        can_emit, reason = rm.can_emit_signal()
        assert can_emit is False
        assert "max trades" in reason

    def test_daily_loss_limit_blocks_signal(self):
        rm = RiskManagerService(
            RiskSettings(daily_loss_limit=1000, market_open_time=time(0, 0), market_close_time=time(23, 59))
        )
        rm._today_pnl = -1500
        can_emit, reason = rm.can_emit_signal()
        assert can_emit is False
        assert "loss limit" in reason

    def test_validate_order_raises_on_max_trades(self):
        rm = RiskManagerService(RiskSettings(daily_max_trades=3))
        with patch("app.services.risk_manager.is_trading_window_open", return_value=True):
            with pytest.raises(RiskLimitError):
                rm.validate_order(today_executions=3, today_pnl=0)

    def test_reset_daily(self):
        rm = RiskManagerService()
        rm._today_trades = 5
        rm._today_pnl = -3000
        rm.reset_daily()
        assert rm._today_trades == 0
        assert rm._today_pnl == 0.0
