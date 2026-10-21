"""Full / incremental 15m S/R calculation pipeline."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.services.sr15m.atr import average_true_range
from app.services.sr15m.breakout import apply_breakouts
from app.services.sr15m.clusterer import cluster_swings, merge_nearby_levels
from app.services.sr15m.strength import score_level
from app.services.sr15m.swing_detector import find_swing_highs, find_swing_lows
from app.services.sr15m.types import LevelStatus, Sr15mLevel


class SR15mCalculator:
    """Pure calculator — no I/O. Callers supply closed 15m candles."""

    def __init__(
        self,
        *,
        left_bars: int = 3,
        right_bars: int = 3,
        lookback_candles: int = 800,
        atr_period: int = 14,
        atr_tolerance_mult: float = 0.45,
        fixed_tolerance_points: float | None = None,
        atr_merge_mult: float = 0.85,
        fixed_merge_points: float | None = None,
        min_touches: int = 2,
        min_strength: float = 15.0,
        breakout_buffer_atr_mult: float = 0.10,
        breakout_buffer_points: float | None = None,
        confirmation_candles: int = 1,
        enable_flip: bool = True,
        max_levels_per_side: int = 3,
    ) -> None:
        self.left_bars = left_bars
        self.right_bars = right_bars
        self.lookback_candles = lookback_candles
        self.atr_period = atr_period
        self.atr_tolerance_mult = atr_tolerance_mult
        self.fixed_tolerance_points = fixed_tolerance_points
        self.atr_merge_mult = atr_merge_mult
        self.fixed_merge_points = fixed_merge_points
        self.min_touches = min_touches
        self.min_strength = min_strength
        self.breakout_buffer_atr_mult = breakout_buffer_atr_mult
        self.breakout_buffer_points = breakout_buffer_points
        self.confirmation_candles = confirmation_candles
        self.enable_flip = enable_flip
        self.max_levels_per_side = max_levels_per_side

    def _window(self, candles: list[Candle]) -> list[Candle]:
        n = max(50, int(self.lookback_candles))
        return candles[-n:] if len(candles) > n else list(candles)

    def _tolerance(self, atr: Decimal) -> Decimal:
        """Swing-clustering tolerance (candidate level detection)."""
        if self.fixed_tolerance_points is not None and self.fixed_tolerance_points > 0:
            return Decimal(str(self.fixed_tolerance_points))
        if atr > 0:
            # Floor keeps NIFTY swings from splintering on quiet ATR days.
            return max(Decimal("15"), atr * Decimal(str(self.atr_tolerance_mult)))
        return Decimal("25")

    def _merge_threshold(self, atr: Decimal) -> Decimal:
        """Post-detection zone-merge threshold (ATR × ATR_MERGE_MULTIPLIER).

        Prefer fixed_merge_points when set; otherwise scale 15m ATR by
        atr_merge_mult so nearby / overlapping candidates collapse into zones.
        """
        if self.fixed_merge_points is not None and self.fixed_merge_points > 0:
            return Decimal(str(self.fixed_merge_points))
        if atr > 0:
            # Wider than swing tolerance; floor merges noisy neighbors on quiet days.
            return max(Decimal("25"), atr * Decimal(str(self.atr_merge_mult)))
        return Decimal("35")

    def _buffer(self, atr: Decimal) -> Decimal:
        if self.breakout_buffer_points is not None and self.breakout_buffer_points > 0:
            return Decimal(str(self.breakout_buffer_points))
        if atr > 0:
            return atr * Decimal(str(self.breakout_buffer_atr_mult))
        return Decimal("5")

    def compute(self, candles: list[Candle], *, now: datetime | None = None) -> list[Sr15mLevel]:
        """Recompute levels from a closed 15m candle series (lookback window)."""
        window = self._window(candles)
        need = self.left_bars + self.right_bars + 2
        if len(window) < need:
            return []

        atr = average_true_range(window, self.atr_period)
        tolerance = self._tolerance(atr)
        merge_threshold = self._merge_threshold(atr)
        buffer = self._buffer(atr)

        highs = find_swing_highs(
            window, left_bars=self.left_bars, right_bars=self.right_bars
        )
        lows = find_swing_lows(
            window, left_bars=self.left_bars, right_bars=self.right_bars
        )

        resistances = cluster_swings(
            highs, is_resistance=True, tolerance=tolerance, timeframe="15m"
        )
        supports = cluster_swings(
            lows, is_resistance=False, tolerance=tolerance, timeframe="15m"
        )
        levels = resistances + supports

        for lvl in levels:
            score_level(lvl, window, now=now)

        levels = apply_breakouts(
            levels,
            window,
            buffer=buffer,
            confirmation_candles=self.confirmation_candles,
            enable_flip=self.enable_flip,
        )
        # Zone merge: collapse overlapping / nearby same-type candidates.
        # Second pass after rescoring catches zones that expanded into neighbors.
        levels = merge_nearby_levels(levels, tolerance=merge_threshold)
        for lvl in levels:
            score_level(lvl, window, now=now)
        levels = merge_nearby_levels(levels, tolerance=merge_threshold)
        for lvl in levels:
            score_level(lvl, window, now=now)

        return self.filter_weak(levels)

    def filter_weak(self, levels: list[Sr15mLevel]) -> list[Sr15mLevel]:
        """Drop weak / archived levels; keep strong ACTIVE/TESTING/FLIPPED."""
        kept: list[Sr15mLevel] = []
        for lvl in levels:
            if lvl.status == LevelStatus.ARCHIVED:
                continue
            if lvl.status == LevelStatus.BROKEN:
                continue
            strong_single = (
                lvl.touch_count == 1 and lvl.strength_score >= Decimal(str(self.min_strength * 2))
            )
            if lvl.touch_count < self.min_touches and not strong_single:
                continue
            if lvl.strength_score < Decimal(str(self.min_strength)) and lvl.touch_count < max(
                3, self.min_touches
            ):
                continue
            kept.append(lvl)
        return kept

    def nearest_snapshot(
        self,
        levels: list[Sr15mLevel],
        current_price: Decimal,
        *,
        max_per_side: int | None = None,
    ) -> dict:
        """Nearest strong supports below / resistances above current price."""
        n = max_per_side if max_per_side is not None else self.max_levels_per_side
        n = max(1, int(n))
        price = Decimal(str(current_price))

        supports = [
            l
            for l in levels
            if l.is_support
            and l.price < price
            and l.status in (LevelStatus.ACTIVE, LevelStatus.TESTING, LevelStatus.FLIPPED)
        ]
        resistances = [
            l
            for l in levels
            if l.is_resistance
            and l.price > price
            and l.status in (LevelStatus.ACTIVE, LevelStatus.TESTING, LevelStatus.FLIPPED)
        ]

        # Sort by distance, then strength (desc)
        supports.sort(key=lambda l: (price - l.price, -float(l.strength_score)))
        resistances.sort(key=lambda l: (l.price - price, -float(l.strength_score)))

        def row(l: Sr15mLevel) -> dict:
            zone_low = float(l.zone_low if l.zone_low is not None else l.price)
            zone_high = float(l.zone_high if l.zone_high is not None else l.price)
            return {
                "price": float(l.price),
                "zone_low": zone_low,
                "zone_high": zone_high,
                "strength": float(l.strength_score),
                "touches": l.touch_count,
                "distance_points": float(abs(price - l.price)),
                "status": l.status.value,
            }

        return {
            "timeframe": "15m",
            "current_price": float(price),
            "supports": [row(l) for l in supports[:n]],
            "resistances": [row(l) for l in resistances[:n]],
        }
