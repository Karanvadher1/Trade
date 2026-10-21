"""Support/Resistance engine: swing detection, clustering, and level computation."""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from app.config import get_settings
from app.core.domain.entities.candle import Candle
from app.core.domain.enums import LevelScope, LevelType
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.core.interfaces.repositories import ISupportResistanceRepository

logger = logging.getLogger(__name__)

TWOPLACES = Decimal("0.01")


def _q(price: Decimal) -> Decimal:
    return price.quantize(TWOPLACES, rounding=ROUND_HALF_UP)


class SupportResistanceEngine:
    def __init__(
        self,
        repository: ISupportResistanceRepository | None = None,
        *,
        symbol: str | None = None,
    ) -> None:
        self._repository = repository
        self._settings = get_settings()
        self._symbol = symbol or self._settings.nifty_symbol

    # ------------------------------------------------------------------ swings

    def find_swing_highs(self, candles: list[Candle]) -> list[tuple[int, Decimal]]:
        """Mountain-pattern swing highs with configurable left/right confirmation."""
        left = max(1, self._settings.sr_swing_left_bars)
        right = max(1, self._settings.sr_swing_right_bars)
        min_sep = max(1, self._settings.sr_swing_min_candle_separation)
        min_move = Decimal(str(self._settings.sr_swing_min_move_points))
        swings: list[tuple[int, Decimal]] = []
        last_idx = -min_sep

        for i in range(left, len(candles) - right):
            h = candles[i].high
            if any(h <= candles[i - j].high for j in range(1, left + 1)):
                continue
            if any(h <= candles[i + j].high for j in range(1, right + 1)):
                continue
            if i - last_idx < min_sep:
                continue
            if swings and abs(h - swings[-1][1]) < min_move and i - last_idx < min_sep * 2:
                continue
            swings.append((i, h))
            last_idx = i
        return swings

    def find_swing_lows(self, candles: list[Candle]) -> list[tuple[int, Decimal]]:
        left = max(1, self._settings.sr_swing_left_bars)
        right = max(1, self._settings.sr_swing_right_bars)
        min_sep = max(1, self._settings.sr_swing_min_candle_separation)
        min_move = Decimal(str(self._settings.sr_swing_min_move_points))
        swings: list[tuple[int, Decimal]] = []
        last_idx = -min_sep

        for i in range(left, len(candles) - right):
            lo = candles[i].low
            if any(lo >= candles[i - j].low for j in range(1, left + 1)):
                continue
            if any(lo >= candles[i + j].low for j in range(1, right + 1)):
                continue
            if i - last_idx < min_sep:
                continue
            if swings and abs(lo - swings[-1][1]) < min_move and i - last_idx < min_sep * 2:
                continue
            swings.append((i, lo))
            last_idx = i
        return swings

    # --------------------------------------------------------------- clustering

    def _cluster_tolerance(self) -> Decimal:
        points = Decimal(str(self._settings.sr_cluster_tolerance_points))
        if points > 0:
            return points
        # Fallback: pct of a typical NIFTY price via lookback setting path
        return Decimal("25")

    def _cluster_levels(
        self,
        points: list[tuple[int, Decimal]],
        candles: list[Candle],
        *,
        is_resistance: bool,
        scope: LevelScope,
        source_timeframe: str | None,
        calculation_version: str | None,
        period_start: datetime | None,
        period_end: datetime | None,
        active_from: datetime | None,
        active_until: datetime | None,
    ) -> list[SupportResistanceLevel]:
        if not points:
            return []

        tolerance = self._cluster_tolerance()
        clusters: list[list[tuple[int, Decimal]]] = []

        for idx, price in sorted(points, key=lambda x: x[1]):
            placed = False
            for cluster in clusters:
                ref_price = sum(p for _, p in cluster) / len(cluster)
                if abs(price - ref_price) <= tolerance:
                    cluster.append((idx, price))
                    placed = True
                    break
            if not placed:
                clusters.append([(idx, price)])

        levels: list[SupportResistanceLevel] = []
        for cluster in clusters:
            avg_price = _q(sum(p for _, p in cluster) / len(cluster))
            touch_count = len(cluster)

            vol_scores = []
            for idx, _ in cluster:
                if 0 <= idx < len(candles):
                    vol_scores.append(candles[idx].volume)
            avg_vol = sum(vol_scores) / len(vol_scores) if vol_scores else 0
            all_vols = [c.volume for c in candles if c.volume > 0]
            vol_confirm = avg_vol > (sum(all_vols) / len(all_vols)) if all_vols else False

            strength = Decimal(str(min(100, touch_count * 20 + (15 if vol_confirm else 0))))
            if scope == LevelScope.GLOBAL:
                strength = min(Decimal("100"), strength + Decimal("20"))

            # Prefer explicit support/resistance; mark strong via strength for legacy consumers
            if is_resistance:
                if touch_count >= self._settings.sr_strong_touch_min and vol_confirm:
                    level_type = LevelType.STRONG_RESISTANCE
                elif scope == LevelScope.GLOBAL or strength >= Decimal("50"):
                    level_type = LevelType.RESISTANCE
                else:
                    level_type = LevelType.WEAK_RESISTANCE
                # Normalize chart/API to support|resistance while keeping strong/weak for scoring
                if level_type in (LevelType.STRONG_RESISTANCE, LevelType.WEAK_RESISTANCE):
                    # Store canonical type for new engine; strength/is_strong carries weight
                    level_type = LevelType.RESISTANCE
            else:
                if touch_count >= self._settings.sr_strong_touch_min and vol_confirm:
                    level_type = LevelType.SUPPORT
                elif scope == LevelScope.GLOBAL or strength >= Decimal("50"):
                    level_type = LevelType.SUPPORT
                else:
                    level_type = LevelType.SUPPORT

            levels.append(
                SupportResistanceLevel(
                    symbol=self._symbol,
                    level_type=level_type,
                    price=avg_price,
                    touch_count=touch_count,
                    volume_score=Decimal(str(min(avg_vol / 1000, 100))) if avg_vol else Decimal("0"),
                    scope=scope,
                    strength=strength,
                    swing_type="swing_high" if is_resistance else "swing_low",
                    source_data_timeframe=source_timeframe,
                    calculation_version=calculation_version,
                    period_start=period_start,
                    period_end=period_end,
                    active_from=active_from,
                    active_until=active_until,
                )
            )
        return levels

    # --------------------------------------------------------------- compute

    def compute_levels(
        self,
        candles: list[Candle],
        *,
        scope: LevelScope = LevelScope.GLOBAL,
        source_timeframe: str | None = None,
        calculation_version: str | None = None,
        period_start: datetime | None = None,
        period_end: datetime | None = None,
        active_from: datetime | None = None,
        active_until: datetime | None = None,
        use_lookback: bool = True,
    ) -> list[SupportResistanceLevel]:
        lookback = (
            candles[-self._settings.sr_lookback_candles :] if use_lookback else candles
        )
        if len(lookback) < max(5, self._settings.sr_swing_left_bars + self._settings.sr_swing_right_bars + 1):
            return []

        highs = self.find_swing_highs(lookback)
        lows = self.find_swing_lows(lookback)
        resistance = self._cluster_levels(
            highs,
            lookback,
            is_resistance=True,
            scope=scope,
            source_timeframe=source_timeframe,
            calculation_version=calculation_version,
            period_start=period_start,
            period_end=period_end,
            active_from=active_from,
            active_until=active_until,
        )
        support = self._cluster_levels(
            lows,
            lookback,
            is_resistance=False,
            scope=scope,
            source_timeframe=source_timeframe,
            calculation_version=calculation_version,
            period_start=period_start,
            period_end=period_end,
            active_from=active_from,
            active_until=active_until,
        )
        levels = sorted(resistance + support, key=lambda l: l.price)
        logger.info(
            "S/R compute symbol=%s scope=%s tf=%s version=%s swings_high=%d swings_low=%d "
            "supports=%d resistances=%d",
            self._symbol,
            scope.value,
            source_timeframe,
            calculation_version,
            len(highs),
            len(lows),
            sum(1 for l in levels if l.is_support),
            sum(1 for l in levels if l.is_resistance),
        )
        return levels

    async def compute_and_persist(self, candles: list[Candle]) -> list[SupportResistanceLevel]:
        """Legacy path: compute from lookback and replace ephemeral levels for symbol.

        Prefer SRLevelService for versioned monthly/weekly persistence.
        """
        levels = self.compute_levels(candles)
        if self._repository is not None:
            await self._repository.save_levels(levels)
        return levels

    def nearest_support(
        self, price: Decimal, levels: list[SupportResistanceLevel]
    ) -> Decimal:
        supports = [l.price for l in levels if l.is_support and l.price < price]
        return max(supports) if supports else price - Decimal("100")

    def nearest_resistance(
        self, price: Decimal, levels: list[SupportResistanceLevel]
    ) -> Decimal:
        resistances = [l.price for l in levels if l.is_resistance and l.price > price]
        return min(resistances) if resistances else price + Decimal("100")

    def nearest_support_level(
        self, price: Decimal, levels: list[SupportResistanceLevel]
    ) -> SupportResistanceLevel | None:
        supports = [l for l in levels if l.is_support and l.price < price]
        return max(supports, key=lambda l: l.price) if supports else None

    def nearest_resistance_level(
        self, price: Decimal, levels: list[SupportResistanceLevel]
    ) -> SupportResistanceLevel | None:
        resistances = [l for l in levels if l.is_resistance and l.price > price]
        return min(resistances, key=lambda l: l.price) if resistances else None
