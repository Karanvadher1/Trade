from abc import ABC, abstractmethod
from datetime import datetime
from uuid import UUID

from app.core.domain.entities.candle import Candle, OptionCandle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel


class ICandleRepository(ABC):
    @abstractmethod
    async def save_candle(self, candle: Candle) -> None: ...

    @abstractmethod
    async def upsert_candle(self, candle: Candle, *, is_closed: bool = True) -> None: ...

    @abstractmethod
    async def get_candles(
        self, symbol: str, timeframe: str, limit: int = 200
    ) -> list[Candle]: ...


class IOptionCandleRepository(ABC):
    @abstractmethod
    async def save_candle(self, candle: OptionCandle) -> None: ...

    @abstractmethod
    async def upsert_candles(self, candles: list[OptionCandle]) -> int: ...

    @abstractmethod
    async def get_candles(
        self, instrument_key: str, timeframe: str, limit: int = 200
    ) -> list[OptionCandle]: ...


class ITradeSetupRepository(ABC):
    @abstractmethod
    async def save(self, setup: TradeSetup) -> TradeSetup: ...

    @abstractmethod
    async def get_by_id(self, setup_id: UUID) -> TradeSetup | None: ...

    @abstractmethod
    async def get_active_setups(self, timeframe: str | None = None) -> list[TradeSetup]: ...

    @abstractmethod
    async def get_pending_setups(self, timeframe: str | None = None) -> list[TradeSetup]: ...

    @abstractmethod
    async def update(self, setup: TradeSetup) -> TradeSetup: ...

    @abstractmethod
    async def expire_due_setups(self, now: datetime) -> list[TradeSetup]: ...


class ITradeSignalRepository(ABC):
    @abstractmethod
    async def save(self, signal: TradeSignal) -> TradeSignal: ...

    @abstractmethod
    async def get_by_id(self, signal_id: UUID) -> TradeSignal | None: ...

    @abstractmethod
    async def get_active_signals(self) -> list[TradeSignal]: ...

    @abstractmethod
    async def get_triggered_signals(self, limit: int = 50) -> list[TradeSignal]: ...

    @abstractmethod
    async def update(self, signal: TradeSignal) -> TradeSignal: ...

    @abstractmethod
    async def count_today_executions(self) -> int: ...

    @abstractmethod
    async def count_today_buy_executions(self) -> int: ...

    @abstractmethod
    async def sum_today_pnl(self) -> float: ...

    @abstractmethod
    async def has_open_position(self) -> bool: ...

    @abstractmethod
    async def seconds_since_last_buy(self) -> float | None: ...

    @abstractmethod
    async def has_buy_for_setup_pair(
        self, nifty_setup_id: UUID, option_setup_id: UUID
    ) -> bool: ...

    @abstractmethod
    async def has_buy_for_nifty_setup(self, nifty_setup_id: UUID) -> bool: ...

    async def has_buy_for_signal(self, signal_id: UUID) -> bool: ...

    async def has_buy_for_instrument_today(self, instrument_key: str) -> bool: ...

    async def has_buy_for_equivalent_nifty_setup(
        self,
        direction,
        timeframe: str,
        setup_high,
        setup_low,
        *,
        confirmed_at=None,
    ) -> bool:
        """Block same breakout event (direction + confirmed time), not a later retest."""
        return False

    @abstractmethod
    async def has_pending_buy_for_signal(self, signal_id: UUID) -> bool: ...

    @abstractmethod
    async def has_pending_buy_for_setup_pair(
        self, nifty_setup_id: UUID, option_setup_id: UUID
    ) -> bool: ...

    @abstractmethod
    async def has_pending_buy_for_nifty_setup(self, nifty_setup_id: UUID) -> bool: ...


class ISupportResistanceRepository(ABC):
    @abstractmethod
    async def save_levels(self, levels: list[SupportResistanceLevel]) -> None: ...

    @abstractmethod
    async def get_levels(self, symbol: str) -> list[SupportResistanceLevel]: ...

    async def get_levels_as_of(
        self, symbol: str, as_of, *, scope: str | None = None
    ) -> list[SupportResistanceLevel]:
        return await self.get_levels(symbol)


class IAuditLogRepository(ABC):
    @abstractmethod
    async def log(
        self,
        action: str,
        entity_type: str,
        entity_id: str,
        details: dict,
        user_id: UUID | None = None,
    ) -> None: ...


class INotificationRepository(ABC):
    @abstractmethod
    async def save(
        self,
        user_id: UUID | None,
        signal_id: UUID | None,
        channel: str,
        title: str,
        body: str,
        status: str,
        metadata: dict | None = None,
    ) -> None: ...
