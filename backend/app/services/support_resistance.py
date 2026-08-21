from decimal import Decimal

from app.config import get_settings
from app.core.domain.entities.candle import Candle
from app.core.domain.enums import LevelType
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.core.interfaces.repositories import ISupportResistanceRepository


class SupportResistanceEngine:
    def __init__(
        self,
        repository: ISupportResistanceRepository,
        *,
        symbol: str | None = None,
    ) -> None:
        self._repository = repository
        self._settings = get_settings()
        self._symbol = symbol or self._settings.nifty_symbol

    def find_swing_highs(self, candles: list[Candle]) -> list[tuple[int, Decimal]]:
        swings = []
        for i in range(1, len(candles) - 1):
            if candles[i].high > candles[i - 1].high and candles[i].high > candles[i + 1].high:
                swings.append((i, candles[i].high))
        return swings

    def find_swing_lows(self, candles: list[Candle]) -> list[tuple[int, Decimal]]:
        swings = []
        for i in range(1, len(candles) - 1):
            if candles[i].low < candles[i - 1].low and candles[i].low < candles[i + 1].low:
                swings.append((i, candles[i].low))
        return swings

    def _cluster_levels(
        self, points: list[tuple[int, Decimal]], candles: list[Candle], is_resistance: bool
    ) -> list[SupportResistanceLevel]:
        if not points:
            return []

        tolerance = Decimal(str(self._settings.sr_touch_tolerance_pct)) / Decimal("100")
        clusters: list[list[tuple[int, Decimal]]] = []

        for idx, price in sorted(points, key=lambda x: x[1]):
            placed = False
            for cluster in clusters:
                ref_price = cluster[0][1]
                if ref_price > 0 and abs(price - ref_price) / ref_price <= tolerance:
                    cluster.append((idx, price))
                    placed = True
                    break
            if not placed:
                clusters.append([(idx, price)])

        levels: list[SupportResistanceLevel] = []
        for cluster in clusters:
            avg_price = sum(p for _, p in cluster) / len(cluster)
            touch_count = len(cluster)

            vol_scores = []
            for idx, _ in cluster:
                if 0 <= idx < len(candles):
                    vol_scores.append(candles[idx].volume)
            avg_vol = sum(vol_scores) / len(vol_scores) if vol_scores else 0
            all_vols = [c.volume for c in candles if c.volume > 0]
            vol_confirm = avg_vol > (sum(all_vols) / len(all_vols)) if all_vols else False

            if is_resistance:
                if touch_count >= self._settings.sr_strong_touch_min and vol_confirm:
                    level_type = LevelType.STRONG_RESISTANCE
                else:
                    level_type = LevelType.WEAK_RESISTANCE
            else:
                if touch_count >= self._settings.sr_strong_touch_min and vol_confirm:
                    level_type = LevelType.STRONG_SUPPORT
                else:
                    level_type = LevelType.WEAK_SUPPORT

            levels.append(
                SupportResistanceLevel(
                    symbol=self._symbol,
                    level_type=level_type,
                    price=avg_price,
                    touch_count=touch_count,
                    volume_score=Decimal(str(min(avg_vol / 1000, 100))) if avg_vol else Decimal("0"),
                )
            )
        return levels

    def compute_levels(self, candles: list[Candle]) -> list[SupportResistanceLevel]:
        lookback = candles[-self._settings.sr_lookback_candles :]
        if len(lookback) < 5:
            return []

        resistance = self._cluster_levels(
            self.find_swing_highs(lookback), lookback, is_resistance=True
        )
        support = self._cluster_levels(
            self.find_swing_lows(lookback), lookback, is_resistance=False
        )
        return sorted(resistance + support, key=lambda l: l.price)

    async def compute_and_persist(self, candles: list[Candle]) -> list[SupportResistanceLevel]:
        levels = self.compute_levels(candles)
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
