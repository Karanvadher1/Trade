from abc import ABC, abstractmethod
from dataclasses import dataclass
from uuid import UUID


@dataclass
class AlertPayload:
    signal_id: UUID
    direction: str
    timeframe: str
    nifty_value: float
    option_symbol: str
    option_premium: float
    entry_price: float
    nearest_support: float
    nearest_resistance: float
    signal_strength: float
    triggered_at: str


class INotificationChannel(ABC):
    channel_name: str

    @abstractmethod
    async def send(self, payload: AlertPayload, recipient: str | None = None) -> bool: ...
