from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.enums import Direction


@dataclass
class SetupResult:
    setup: TradeSetup | None
    reason: str = ""


@dataclass
class ConfirmationResult:
    confirmed: bool
    reason: str = ""


class ISetupDetector(ABC):
    direction: Direction

    @abstractmethod
    def detect_setup(self, candles: list[Candle], symbol: str, timeframe: str) -> SetupResult: ...


class IConfirmationChecker(ABC):
    direction: Direction

    @abstractmethod
    def check_breakout(self, candle: Candle, setup: TradeSetup) -> ConfirmationResult: ...


@dataclass
class SignalContext:
    nifty_candles: list[Candle]
    option_candles: list[Candle]
    nifty_setup: TradeSetup | None
    option_setup: TradeSetup | None
    nifty_value: Decimal
    option_symbol: str
    instrument_key: str
    option_premium: Decimal
    nearest_support: Decimal
    nearest_resistance: Decimal
    timeframe: str


class ISignalScorer(ABC):
    @abstractmethod
    def score(self, context: SignalContext) -> Decimal: ...
