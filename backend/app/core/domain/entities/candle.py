from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

# Option setups may treat a trailing candle with body/range ≤ this as part of the run.
TINY_DOJI_BODY_RATIO = Decimal("0.10")


@dataclass(frozen=True)
class Candle:
    symbol: str
    timeframe: str
    timestamp: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int = 0

    @property
    def is_red(self) -> bool:
        return self.close < self.open

    @property
    def is_green(self) -> bool:
        return self.close > self.open

    @property
    def body_size(self) -> Decimal:
        return abs(self.close - self.open)

    @property
    def range_size(self) -> Decimal:
        return self.high - self.low

    @property
    def body_ratio(self) -> Decimal:
        """Body as a fraction of the full candle range (0 = flat doji)."""
        rng = self.range_size
        if rng <= 0:
            return Decimal("0")
        return self.body_size / rng

    @property
    def is_tiny_doji(self) -> bool:
        """Very small body relative to range (≤ 10%)."""
        return self.body_ratio <= TINY_DOJI_BODY_RATIO


@dataclass(frozen=True)
class OptionCandle:
    instrument_key: str
    option_symbol: str
    option_type: str
    strike_price: Decimal
    timeframe: str
    timestamp: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int = 0
    oi: int = 0

    @property
    def is_red(self) -> bool:
        return self.close < self.open

    @property
    def is_green(self) -> bool:
        return self.close > self.open

    @property
    def body_size(self) -> Decimal:
        return abs(self.close - self.open)

    @property
    def range_size(self) -> Decimal:
        return self.high - self.low

    @property
    def body_ratio(self) -> Decimal:
        rng = self.range_size
        if rng <= 0:
            return Decimal("0")
        return self.body_size / rng

    @property
    def is_tiny_doji(self) -> bool:
        return self.body_ratio <= TINY_DOJI_BODY_RATIO
