class TradeAlertError(Exception):
    """Base exception for the trade alert system."""


class UpstoxAPIError(TradeAlertError):
    """Raised when Upstox API returns an error."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code

    @property
    def is_unauthorized(self) -> bool:
        return self.status_code == 401

    @property
    def is_ip_restricted(self) -> bool:
        from app.infrastructure.upstox.errors import is_static_ip_error

        return self.status_code == 403 and is_static_ip_error(str(self))


class OrderExecutionError(TradeAlertError):
    """Raised when order execution fails."""


class RiskLimitError(TradeAlertError):
    """Raised when a risk management rule blocks an action."""


class SignalNotFoundError(TradeAlertError):
    """Raised when a trade signal is not found."""


class ConfirmationRequiredError(TradeAlertError):
    """Raised when order is attempted without user confirmation."""
