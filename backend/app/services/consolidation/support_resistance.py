"""Isolated support/resistance detector for consolidation scoring.

Intentionally separate from NIFTY sr15m / support_resistance services.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.domain.entities.candle import Candle


@dataclass(frozen=True)
class Zone:
    price: float
    touches: int
    strength: float


@dataclass(frozen=True)
class SRDetection:
    support: Zone | None
    resistance: Zone | None


def _atr(candles: list[Candle], period: int) -> float:
    if len(candles) < 2:
        return 0.0
    trs: list[float] = []
    for i in range(1, len(candles)):
        h = float(candles[i].high)
        l = float(candles[i].low)
        pc = float(candles[i - 1].close)
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if not trs:
        return 0.0
    window = trs[-period:] if len(trs) >= period else trs
    return sum(window) / len(window)


def _swing_lows(candles: list[Candle], left: int, right: int) -> list[tuple[int, float]]:
    out: list[tuple[int, float]] = []
    n = len(candles)
    for i in range(left, n - right):
        low = float(candles[i].low)
        if all(low <= float(candles[i - j].low) for j in range(1, left + 1)) and all(
            low <= float(candles[i + j].low) for j in range(1, right + 1)
        ):
            out.append((i, low))
    return out


def _swing_highs(candles: list[Candle], left: int, right: int) -> list[tuple[int, float]]:
    out: list[tuple[int, float]] = []
    n = len(candles)
    for i in range(left, n - right):
        high = float(candles[i].high)
        if all(high >= float(candles[i - j].high) for j in range(1, left + 1)) and all(
            high >= float(candles[i + j].high) for j in range(1, right + 1)
        ):
            out.append((i, high))
    return out


def _cluster(levels: list[float], tolerance: float) -> list[Zone]:
    if not levels:
        return []
    sorted_lv = sorted(levels)
    clusters: list[list[float]] = [[sorted_lv[0]]]
    for price in sorted_lv[1:]:
        if abs(price - clusters[-1][-1]) <= tolerance:
            clusters[-1].append(price)
        else:
            clusters.append([price])
    zones: list[Zone] = []
    for cluster in clusters:
        price = sum(cluster) / len(cluster)
        touches = len(cluster)
        zones.append(Zone(price=price, touches=touches, strength=float(touches)))
    return zones


def _count_boundary_touches(
    candles: list[Candle],
    level: float,
    tolerance: float,
    *,
    side: str,
) -> int:
    touches = 0
    for c in candles:
        if side == "support":
            if abs(float(c.low) - level) <= tolerance:
                # Rejection: close back above level
                if float(c.close) >= level - tolerance:
                    touches += 1
        else:
            if abs(float(c.high) - level) <= tolerance:
                if float(c.close) <= level + tolerance:
                    touches += 1
    return touches


class ConsolidationSupportResistanceDetector:
    def detect(
        self,
        candles: list[Candle],
        *,
        atr_period: int = 14,
        swing_left: int = 2,
        swing_right: int = 2,
        support_tol_atr: float = 0.35,
        resistance_tol_atr: float = 0.35,
    ) -> SRDetection:
        if len(candles) < swing_left + swing_right + 3:
            return SRDetection(support=None, resistance=None)

        atr = _atr(candles, atr_period) or max(
            float(candles[-1].close) * 0.005, 0.01
        )
        s_tol = atr * support_tol_atr
        r_tol = atr * resistance_tol_atr

        lows = [p for _, p in _swing_lows(candles, swing_left, swing_right)]
        highs = [p for _, p in _swing_highs(candles, swing_left, swing_right)]

        # Fallback: use lookback extremes if few swings
        if len(lows) < 2:
            lows = [float(c.low) for c in candles]
        if len(highs) < 2:
            highs = [float(c.high) for c in candles]

        support_zones = _cluster(lows, s_tol)
        resistance_zones = _cluster(highs, r_tol)

        last_close = float(candles[-1].close)
        support = None
        resistance = None
        if support_zones:
            below = [z for z in support_zones if z.price <= last_close + s_tol]
            support = max(below, key=lambda z: (z.touches, z.price), default=None) or min(
                support_zones, key=lambda z: abs(z.price - last_close)
            )
        if resistance_zones:
            above = [z for z in resistance_zones if z.price >= last_close - r_tol]
            resistance = max(above, key=lambda z: (z.touches, -z.price), default=None) or min(
                resistance_zones, key=lambda z: abs(z.price - last_close)
            )

        if support:
            touches = _count_boundary_touches(candles, support.price, s_tol, side="support")
            support = Zone(price=support.price, touches=max(support.touches, touches), strength=float(max(support.touches, touches)))
        if resistance:
            touches = _count_boundary_touches(candles, resistance.price, r_tol, side="resistance")
            resistance = Zone(
                price=resistance.price,
                touches=max(resistance.touches, touches),
                strength=float(max(resistance.touches, touches)),
            )

        return SRDetection(support=support, resistance=resistance)
