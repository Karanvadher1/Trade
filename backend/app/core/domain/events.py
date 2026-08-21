from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class SetupDetectedEvent:
    setup_id: UUID
    direction: str
    asset_type: str
    symbol: str
    detected_at: datetime


@dataclass(frozen=True)
class SignalTriggeredEvent:
    signal_id: UUID
    direction: str
    option_symbol: str
    signal_strength: float
    triggered_at: datetime


@dataclass(frozen=True)
class OrderExecutedEvent:
    execution_id: UUID
    signal_id: UUID
    order_id: str
    status: str
    executed_at: datetime


@dataclass(frozen=True)
class RiskLimitBreachedEvent:
    rule: str
    message: str
    breached_at: datetime
