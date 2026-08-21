"""In-memory sudden price-spike detector (NIFTY + ITM options).

Observation-only: never influences trade decisions.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Deque, Literal


AssetKind = Literal["NIFTY", "OPTION"]
SpikeDirection = Literal["up", "down"]


@dataclass(frozen=True)
class SpikeEvent:
    asset_kind: AssetKind
    instrument_key: str
    symbol: str
    option_type: str | None
    spike_direction: SpikeDirection
    price_before: float
    price_after: float
    change_pts: float
    change_pct: float
    window_sec: float
    volume: int | None
    nifty_ltp: float | None
    detected_at: datetime
    pts_per_sec: float


@dataclass
class _Tick:
    ts: datetime
    price: float
    volume: int


class SpikeDetector:
    """Rolling-window spike detector with per-instrument cooldown."""

    def __init__(
        self,
        *,
        nifty_points: float = 10.0,
        nifty_window_sec: float = 3.0,
        option_pct: float = 2.0,
        option_points: float = 3.0,
        option_window_sec: float = 3.0,
        cooldown_sec: float = 15.0,
        history_sec: float = 30.0,
    ) -> None:
        self.nifty_points = nifty_points
        self.nifty_window_sec = nifty_window_sec
        self.option_pct = option_pct
        self.option_points = option_points
        self.option_window_sec = option_window_sec
        self.cooldown_sec = cooldown_sec
        self.history_sec = history_sec
        self._ticks: dict[str, Deque[_Tick]] = defaultdict(deque)
        self._last_fire: dict[str, datetime] = {}

    def observe(
        self,
        *,
        instrument_key: str,
        symbol: str,
        price: Decimal | float,
        ts: datetime | None = None,
        volume: int = 0,
        asset_kind: AssetKind,
        option_type: str | None = None,
        nifty_ltp: Decimal | float | None = None,
    ) -> SpikeEvent | None:
        now = ts or datetime.utcnow()
        px = float(price)
        if px <= 0:
            return None

        key = instrument_key
        buf = self._ticks[key]
        buf.append(_Tick(ts=now, price=px, volume=int(volume or 0)))
        self._trim(buf, now)

        window_sec = (
            self.nifty_window_sec if asset_kind == "NIFTY" else self.option_window_sec
        )
        window = [t for t in buf if (now - t.ts).total_seconds() <= window_sec]
        if len(window) < 2:
            return None

        first = window[0]
        last = window[-1]
        change_pts = last.price - first.price
        abs_change = abs(change_pts)
        change_pct = (change_pts / first.price * 100.0) if first.price else 0.0
        elapsed = max((last.ts - first.ts).total_seconds(), 1e-3)

        if asset_kind == "NIFTY":
            triggered = abs_change >= self.nifty_points
        else:
            triggered = abs_change >= self.option_points or abs(change_pct) >= self.option_pct

        if not triggered:
            return None

        last_fire = self._last_fire.get(key)
        if last_fire and (now - last_fire).total_seconds() < self.cooldown_sec:
            return None

        self._last_fire[key] = now
        direction: SpikeDirection = "up" if change_pts >= 0 else "down"
        return SpikeEvent(
            asset_kind=asset_kind,
            instrument_key=instrument_key,
            symbol=symbol,
            option_type=option_type,
            spike_direction=direction,
            price_before=first.price,
            price_after=last.price,
            change_pts=change_pts,
            change_pct=change_pct,
            window_sec=elapsed,
            volume=last.volume or None,
            nifty_ltp=float(nifty_ltp) if nifty_ltp is not None else None,
            detected_at=now,
            pts_per_sec=change_pts / elapsed,
        )

    def _trim(self, buf: Deque[_Tick], now: datetime) -> None:
        cutoff = now - timedelta(seconds=self.history_sec)
        while buf and buf[0].ts < cutoff:
            buf.popleft()
