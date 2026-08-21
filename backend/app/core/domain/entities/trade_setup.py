from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from app.core.domain.enums import AssetType, Direction, SetupStatus


@dataclass
class TradeSetup:
    direction: Direction
    asset_type: AssetType
    symbol: str
    timeframe: str
    setup_high: Decimal
    setup_low: Decimal
    candle_count: int
    status: SetupStatus = SetupStatus.PENDING
    instrument_key: str | None = None
    id: UUID = field(default_factory=uuid4)
    detected_at: datetime = field(default_factory=datetime.utcnow)
    confirmed_at: datetime | None = None
    expires_at: datetime | None = None

    def confirm(self, at: datetime | None = None) -> None:
        self.status = SetupStatus.CONFIRMED
        self.confirmed_at = at or datetime.utcnow()

    def expire(self) -> None:
        self.status = SetupStatus.EXPIRED

    def invalidate(self) -> None:
        self.status = SetupStatus.INVALIDATED
