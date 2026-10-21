from dataclasses import dataclass
from datetime import datetime, time
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.core.exceptions import RiskLimitError
from app.services.app_settings import get_effective_settings
from app.services.market_session import is_trading_window_open


@dataclass
class RiskSettings:
    daily_max_trades: int = 5
    daily_loss_limit: float = 5000.0
    signal_cooldown_seconds: int = 300
    market_open_time: time = time(9, 15)
    market_close_time: time = time(15, 30)


def _parse_hhmm(value: str) -> time:
    parts = value.split(":")
    return time(int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)


def _resolve_risk_settings(override: RiskSettings | None = None) -> RiskSettings:
    if override is not None:
        return override
    effective = get_effective_settings()
    return RiskSettings(
        daily_max_trades=effective.daily_max_trades,
        daily_loss_limit=float(effective.daily_loss_limit),
        signal_cooldown_seconds=effective.signal_cooldown_seconds,
        market_open_time=_parse_hhmm(effective.market_open_time),
        market_close_time=_parse_hhmm(effective.market_close_time),
    )


class RiskManagerService:
    def __init__(self, settings: RiskSettings | None = None) -> None:
        app_settings = get_settings()
        self._override = settings
        self._timezone = ZoneInfo(app_settings.timezone)
        self._last_signal_at: datetime | None = None
        self._today_trades: int = 0
        self._today_pnl: float = 0.0

    def _settings(self) -> RiskSettings:
        return _resolve_risk_settings(self._override)

    def is_market_open(self) -> bool:
        settings = self._settings()
        now = datetime.now(self._timezone).time()
        return settings.market_open_time <= now <= settings.market_close_time

    def _effective_trade_count(self, today_executions: int | None) -> int:
        return max(self._today_trades, today_executions or 0)

    def _effective_pnl(self, today_pnl: float | None) -> float:
        if today_pnl is None:
            return self._today_pnl
        return min(self._today_pnl, today_pnl)

    def can_emit_signal(
        self,
        *,
        today_executions: int | None = None,
        today_pnl: float | None = None,
        check_market_hours: bool = True,
        check_cooldown: bool = True,
    ) -> tuple[bool, str]:
        settings = self._settings()
        if check_market_hours and not self.is_market_open():
            return False, "Market is closed"

        trades = self._effective_trade_count(today_executions)
        if trades >= settings.daily_max_trades:
            return False, f"Daily max trades ({settings.daily_max_trades}) reached"

        pnl = self._effective_pnl(today_pnl)
        if pnl <= -settings.daily_loss_limit:
            return False, f"Daily loss limit ({settings.daily_loss_limit}) breached"

        if check_cooldown and self._last_signal_at:
            elapsed = (datetime.utcnow() - self._last_signal_at).total_seconds()
            if elapsed < settings.signal_cooldown_seconds:
                return False, f"Signal cooldown active ({int(elapsed)}s elapsed)"

        return True, "OK"

    def record_signal(self) -> None:
        self._last_signal_at = datetime.utcnow()

    def record_trade(self, pnl: float = 0.0) -> None:
        self._today_trades += 1
        self._today_pnl += pnl

    def validate_order(self, today_executions: int, today_pnl: float) -> None:
        from app.services.trading_mode import is_paper_trading

        if not is_trading_window_open():
            app = get_settings()
            raise RiskLimitError(
                f"Buying is only allowed between {app.trade_start_time} and "
                f"{app.trade_end_time} IST"
            )

        can_trade, reason = self.can_emit_signal(
            today_executions=today_executions,
            today_pnl=today_pnl,
            check_market_hours=not is_paper_trading(),
            check_cooldown=False,
        )
        if not can_trade:
            raise RiskLimitError(reason)

    def reset_daily(self) -> None:
        self._today_trades = 0
        self._today_pnl = 0.0
