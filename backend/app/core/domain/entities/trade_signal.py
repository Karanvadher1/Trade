from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from app.core.domain.enums import Direction, SignalStatus


@dataclass
class TradeSignal:
    direction: Direction
    timeframe: str
    nifty_value: Decimal
    option_symbol: str
    instrument_key: str
    option_premium: Decimal
    entry_price: Decimal
    nearest_support: Decimal
    nearest_resistance: Decimal
    signal_strength: Decimal
    nifty_setup_id: UUID
    option_setup_id: UUID
    status: SignalStatus = SignalStatus.ACTIVE
    id: UUID = field(default_factory=uuid4)
    triggered_at: datetime = field(default_factory=datetime.utcnow)
    user_action: str | None = None
    user_action_at: datetime | None = None
