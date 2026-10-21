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
    SUPPORT = "support"
    RESISTANCE = "resistance"
    # Legacy values kept for reading older rows / ML snapshots
    STRONG_SUPPORT = "strong_support"
    WEAK_SUPPORT = "weak_support"
    STRONG_RESISTANCE = "strong_resistance"
    WEAK_RESISTANCE = "weak_resistance"


class LevelScope(StrEnum):
    GLOBAL = "global"
    LOCAL = "local"


class SRBreakoutState(StrEnum):
    NORMAL = "normal"
    NEAR_RESISTANCE = "near_resistance"
    WAITING_FOR_RESISTANCE_BREAKOUT = "waiting_for_resistance_breakout"
    RESISTANCE_CROSSED = "resistance_crossed"
    RESISTANCE_BREAKOUT_CONFIRMED = "resistance_breakout_confirmed"
    NEAR_SUPPORT = "near_support"
    WAITING_FOR_SUPPORT_BREAKDOWN = "waiting_for_support_breakdown"
    SUPPORT_CROSSED = "support_crossed"
    SUPPORT_BREAKDOWN_CONFIRMED = "support_breakdown_confirmed"
