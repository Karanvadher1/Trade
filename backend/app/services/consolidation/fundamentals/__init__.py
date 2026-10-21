"""Fundamentals provider abstraction for market-cap / share data."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class FundamentalsSnapshot:
    isin: str
    market_cap: float | None = None
    outstanding_shares: float | None = None
    equity_capital: float | None = None  # INR (absolute, not crore)
    face_value: float | None = None
    source: str = "unknown"
    effective_date: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    financial_period: str | None = None
    data_status: str = "ok"  # ok | partial | missing | error
    raw: dict | None = None


class FundamentalsProvider(ABC):
    """Pluggable source for equity fundamentals / market-cap inputs."""

    name: str = "base"

    @abstractmethod
    async def fetch(self, isin: str, *, face_value: float | None = None) -> FundamentalsSnapshot:
        raise NotImplementedError


class FutureFundamentalsProvider(FundamentalsProvider):
    """Placeholder for a future dedicated market-cap vendor."""

    name = "future"

    async def fetch(self, isin: str, *, face_value: float | None = None) -> FundamentalsSnapshot:
        return FundamentalsSnapshot(
            isin=isin,
            face_value=face_value,
            source=self.name,
            data_status="missing",
        )
