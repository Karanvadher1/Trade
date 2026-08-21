try:
    from enum import StrEnum
except ImportError:
    from enum import Enum

    class StrEnum(str, Enum):
        pass


class Timeframe(StrEnum):
    ONE_MIN = "1m"
    THREE_MIN = "3m"
    FIVE_MIN = "5m"


class Direction(StrEnum):
    CE = "CE"
    PE = "PE"


class AssetType(StrEnum):
    NIFTY = "NIFTY"
    OPTION = "OPTION"


class OptionType(StrEnum):
    CE = "CE"
    PE = "PE"


class SetupStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    EXPIRED = "expired"
    INVALIDATED = "invalidated"


class SignalStatus(StrEnum):
    ACTIVE = "active"
    IGNORED = "ignored"
    EXECUTED = "executed"
    EXPIRED = "expired"


class OrderStatus(StrEnum):
    SUBMITTING = "submitting"
    PENDING = "pending"
    FILLED = "filled"
    FAILED = "failed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class NotificationChannel(StrEnum):
    DESKTOP = "desktop"
    BROWSER = "browser"
    TELEGRAM = "telegram"
    WHATSAPP = "whatsapp"


class NotificationStatus(StrEnum):
    SENT = "sent"
    FAILED = "failed"
    PENDING = "pending"


class LevelType(StrEnum):
    STRONG_SUPPORT = "strong_support"
    WEAK_SUPPORT = "weak_support"
    STRONG_RESISTANCE = "strong_resistance"
    WEAK_RESISTANCE = "weak_resistance"
