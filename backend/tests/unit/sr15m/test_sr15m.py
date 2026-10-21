"""Unit tests for 15m Support/Resistance detection."""

from datetime import datetime, timedelta
from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.services.sr15m.atr import average_true_range
from app.services.sr15m.breakout import (
    apply_breakouts,
    is_resistance_breakout_confirmed,
    is_support_breakdown_confirmed,
)
from app.services.sr15m.calculator import SR15mCalculator
from app.services.sr15m.clusterer import cluster_swings, merge_nearby_levels
from app.services.sr15m.swing_detector import find_swing_highs, find_swing_lows
from app.services.sr15m.types import LevelStatus, Sr15mLevel, SwingPoint


def _c(ts: datetime, o: float, h: float, l: float, c: float, vol: int = 1000) -> Candle:
    return Candle(
        symbol="NIFTY",
        timeframe="15m",
        timestamp=ts,
        open=Decimal(str(o)),
        high=Decimal(str(h)),
        low=Decimal(str(l)),
        close=Decimal(str(c)),
        volume=vol,
    )


def _series_with_swing_high() -> list[Candle]:
    """Clear swing high at index 3 (left=3, right=3 needs indices 0..6)."""
    base = datetime(2026, 9, 8, 4, 0, 0)
    # lows around, peak in middle
    pattern = [
        (100, 101, 99, 100),
        (100, 102, 99, 101),
        (101, 103, 100, 102),
        (102, 110, 101, 108),  # swing high 110
        (108, 107, 104, 105),
        (105, 106, 103, 104),
        (104, 105, 102, 103),
    ]
    return [
        _c(base + timedelta(minutes=15 * i), *ohlc)
        for i, ohlc in enumerate(pattern)
    ]


def _series_with_swing_low() -> list[Candle]:
    base = datetime(2026, 9, 8, 4, 0, 0)
    pattern = [
        (110, 111, 109, 110),
        (110, 110, 108, 109),
        (109, 109, 107, 108),
        (108, 108, 100, 102),  # swing low 100
        (102, 104, 101, 103),
        (103, 105, 102, 104),
        (104, 106, 103, 105),
    ]
    return [
        _c(base + timedelta(minutes=15 * i), *ohlc)
        for i, ohlc in enumerate(pattern)
    ]


class TestSwingHighDetection:
    def test_detects_swing_high(self):
        candles = _series_with_swing_high()
        highs = find_swing_highs(candles, left_bars=3, right_bars=3)
        assert len(highs) == 1
        assert highs[0].index == 3
        assert highs[0].price == Decimal("110")
        assert highs[0].is_high is True

    def test_no_look_ahead_without_right_bars(self):
        candles = _series_with_swing_high()[:4]  # no right confirmation yet
        assert find_swing_highs(candles, left_bars=3, right_bars=3) == []


class TestSwingLowDetection:
    def test_detects_swing_low(self):
        candles = _series_with_swing_low()
        lows = find_swing_lows(candles, left_bars=3, right_bars=3)
        assert len(lows) == 1
        assert lows[0].index == 3
        assert lows[0].price == Decimal("100")


class TestLevelClustering:
    def test_nearby_swings_merge_to_median(self):
        base = datetime(2026, 9, 8, 4, 0, 0)
        swings = [
            SwingPoint(0, Decimal("100"), base, False),
            SwingPoint(1, Decimal("101"), base + timedelta(minutes=15), False),
            SwingPoint(2, Decimal("102"), base + timedelta(minutes=30), False),
            SwingPoint(3, Decimal("200"), base + timedelta(minutes=45), False),
        ]
        levels = cluster_swings(
            swings, is_resistance=False, tolerance=Decimal("3")
        )
        assert len(levels) == 2
        near = [l for l in levels if l.price < Decimal("150")][0]
        assert near.touch_count == 3
        assert near.price == Decimal("101.00")  # median of 100,101,102
        assert near.level_type == "support"
        assert near.zone_low == Decimal("100.00")
        assert near.zone_high == Decimal("102.00")


def _lvl(
    price: float,
    level_type: str,
    *,
    touches: int = 2,
    strength: float = 40.0,
) -> Sr15mLevel:
    p = Decimal(str(price))
    return Sr15mLevel(
        price=p,
        level_type=level_type,
        touch_count=touches,
        strength_score=Decimal(str(strength)),
        source_swing_count=touches,
        source_prices=[p],
        zone_low=p,
        zone_high=p,
    )


class TestZoneMergePostProcess:
    """Post-detection clustering: nearby candidates → Support/Resistance zones."""

    def test_multiple_supports_within_merge_distance(self):
        levels = [
            _lvl(1000, "support", touches=2, strength=30),
            _lvl(1003, "support", touches=3, strength=50),
            _lvl(1006, "support", touches=1, strength=20),
            _lvl(1008, "support", touches=2, strength=35),
        ]
        merged = merge_nearby_levels(levels, tolerance=Decimal("10"))
        assert len(merged) == 1
        zone = merged[0]
        assert zone.is_support
        # Touch-weighted median of source swings (reaction center)
        assert zone.price == Decimal("1003.00")
        assert zone.zone_low == Decimal("1000.00")
        assert zone.zone_high == Decimal("1008.00")
        assert zone.touch_count == 8  # summed
        assert zone.strength_score == Decimal("65")  # 50 + 5*(4-1)

    def test_multiple_resistances_within_merge_distance(self):
        levels = [
            _lvl(1020, "resistance", touches=2, strength=30),
            _lvl(1024, "resistance", touches=1, strength=20),
            _lvl(1027, "resistance", touches=3, strength=55),
            _lvl(1029, "resistance", touches=2, strength=40),
        ]
        merged = merge_nearby_levels(levels, tolerance=Decimal("10"))
        assert len(merged) == 1
        zone = merged[0]
        assert zone.is_resistance
        assert zone.price == Decimal("1027.00")  # weighted median
        assert zone.zone_low == Decimal("1020.00")
        assert zone.zone_high == Decimal("1029.00")

    def test_levels_outside_merge_distance_stay_separate(self):
        levels = [
            _lvl(1000, "support"),
            _lvl(1100, "support"),
        ]
        merged = merge_nearby_levels(levels, tolerance=Decimal("10"))
        assert len(merged) == 2
        assert [float(l.price) for l in merged] == [1000.0, 1100.0]

    def test_mix_of_close_and_far_levels(self):
        levels = [
            _lvl(1000, "support", touches=2),
            _lvl(1005, "support", touches=2),
            _lvl(1010, "support", touches=2),
            _lvl(1100, "support", touches=3),
        ]
        merged = merge_nearby_levels(levels, tolerance=Decimal("6"))
        assert len(merged) == 2
        near, far = merged
        assert near.price == Decimal("1005.00")
        assert near.zone_low == Decimal("1000.00")
        assert near.zone_high == Decimal("1010.00")
        assert near.touch_count == 6
        assert far.price == Decimal("1100.00")
        assert far.zone_low == far.zone_high == Decimal("1100.00")

    def test_overlapping_zones_merge_even_if_centers_farther(self):
        wide_a = _lvl(1000, "support", touches=2, strength=40)
        wide_a.zone_low = Decimal("1000")
        wide_a.zone_high = Decimal("1020")
        wide_b = _lvl(1035, "support", touches=2, strength=45)
        wide_b.zone_low = Decimal("1025")
        wide_b.zone_high = Decimal("1040")
        # Centers 35 apart, but zone edge gap is 5 → merge with tol=10
        merged = merge_nearby_levels([wide_a, wide_b], tolerance=Decimal("10"))
        assert len(merged) == 1
        assert merged[0].zone_low == Decimal("1000.00")
        assert merged[0].zone_high == Decimal("1040.00")

    def test_no_duplicate_levels_after_merge(self):
        levels = [
            _lvl(1000, "support"),
            _lvl(1000, "support"),
            _lvl(1002, "support"),
        ]
        merged = merge_nearby_levels(levels, tolerance=Decimal("5"))
        prices = [l.price for l in merged]
        assert len(prices) == len(set(prices))
        assert len(merged) == 1

    def test_single_support_and_resistance_unchanged(self):
        levels = [
            _lvl(1000, "support", touches=4, strength=60),
            _lvl(1100, "resistance", touches=3, strength=50),
        ]
        merged = merge_nearby_levels(levels, tolerance=Decimal("10"))
        assert len(merged) == 2
        support = next(l for l in merged if l.is_support)
        resistance = next(l for l in merged if l.is_resistance)
        assert support.price == Decimal("1000.00")
        assert resistance.price == Decimal("1100.00")
        assert support.touch_count == 4
        assert resistance.touch_count == 3

    def test_support_and_resistance_never_cross_merged(self):
        levels = [
            _lvl(1000, "support"),
            _lvl(1005, "resistance"),
            _lvl(1008, "support"),
        ]
        merged = merge_nearby_levels(levels, tolerance=Decimal("20"))
        supports = [l for l in merged if l.is_support]
        resistances = [l for l in merged if l.is_resistance]
        assert len(supports) == 1
        assert len(resistances) == 1
        assert supports[0].zone_low == Decimal("1000.00")
        assert supports[0].zone_high == Decimal("1008.00")
        assert resistances[0].price == Decimal("1005.00")

    def test_empty_input(self):
        assert merge_nearby_levels([], tolerance=Decimal("10")) == []

    def test_calculator_merge_threshold_uses_atr_multiplier(self):
        calc = SR15mCalculator(
            atr_merge_mult=0.5,
            fixed_merge_points=None,
            fixed_tolerance_points=None,
            atr_tolerance_mult=0.2,
        )
        atr = Decimal("80")
        assert calc._merge_threshold(atr) == Decimal("40.0")  # 80 * 0.5 (> floor 25)
        assert calc._tolerance(atr) == Decimal("16.0")  # 80 * 0.2 (> floor 15)

    def test_calculator_merge_threshold_has_floor(self):
        calc = SR15mCalculator(atr_merge_mult=0.5, fixed_merge_points=None)
        # 40 * 0.5 = 20 → floored to 25
        assert calc._merge_threshold(Decimal("40")) == Decimal("25")

    def test_calculator_fixed_merge_points_override(self):
        calc = SR15mCalculator(atr_merge_mult=0.5, fixed_merge_points=12.0)
        assert calc._merge_threshold(Decimal("40")) == Decimal("12.0")


class TestSupportResistanceCompute:
    def test_calculator_finds_support_and_resistance(self):
        base = datetime(2026, 9, 8, 3, 0, 0)
        candles: list[Candle] = []
        # Build a longer series with a trough then a peak.
        prices = [
            110, 109, 108, 100, 102, 104, 106,  # swing low near 100
            108, 110, 112, 120, 118, 116, 114,  # swing high near 120
            113, 112, 111, 110, 109, 108, 107,
        ]
        for i, p in enumerate(prices):
            candles.append(
                _c(
                    base + timedelta(minutes=15 * i),
                    p,
                    p + 1,
                    p - 1,
                    p,
                    vol=2000,
                )
            )
        # Carve clear swing high / low wicks
        candles[3] = _c(candles[3].timestamp, 108, 108, 95, 102, 5000)
        candles[10] = _c(candles[10].timestamp, 112, 130, 111, 118, 5000)

        calc = SR15mCalculator(
            left_bars=2,
            right_bars=2,
            lookback_candles=100,
            min_touches=1,
            min_strength=0,
            fixed_tolerance_points=5,
            atr_tolerance_mult=0.2,
        )
        levels = calc.compute(candles)
        assert any(l.is_support for l in levels)
        assert any(l.is_resistance for l in levels)


class TestBreakoutAndFlip:
    def test_resistance_breakout_confirmed_on_close(self):
        base = datetime(2026, 9, 8, 4, 0, 0)
        level = Sr15mLevel(
            price=Decimal("100"),
            level_type="resistance",
            touch_count=3,
            strength_score=Decimal("50"),
        )
        candles = [
            _c(base, 99, 101, 98, 99),
            _c(base + timedelta(minutes=15), 100, 105, 100, 104),  # close above
        ]
        assert (
            is_resistance_breakout_confirmed(
                level, candles, buffer=Decimal("1"), confirmation_candles=1
            )
            is True
        )

    def test_support_breakdown_confirmed_on_close(self):
        base = datetime(2026, 9, 8, 4, 0, 0)
        level = Sr15mLevel(
            price=Decimal("100"),
            level_type="support",
            touch_count=3,
            strength_score=Decimal("50"),
        )
        candles = [
            _c(base, 101, 102, 99, 101),
            _c(base + timedelta(minutes=15), 100, 100, 94, 95),
        ]
        assert (
            is_support_breakdown_confirmed(
                level, candles, buffer=Decimal("1"), confirmation_candles=1
            )
            is True
        )

    def test_resistance_flips_to_support(self):
        base = datetime(2026, 9, 8, 4, 0, 0)
        level = Sr15mLevel(
            price=Decimal("100"),
            level_type="resistance",
            touch_count=3,
            strength_score=Decimal("50"),
            status=LevelStatus.ACTIVE,
        )
        candles = [
            _c(base, 99, 101, 98, 99),
            _c(base + timedelta(minutes=15), 101, 106, 101, 105),
        ]
        out = apply_breakouts(
            [level],
            candles,
            buffer=Decimal("1"),
            confirmation_candles=1,
            enable_flip=True,
        )
        assert out[0].level_type == "support"
        assert out[0].status == LevelStatus.FLIPPED
        assert out[0].flipped_from == "resistance"

    def test_support_flips_to_resistance(self):
        base = datetime(2026, 9, 8, 4, 0, 0)
        level = Sr15mLevel(
            price=Decimal("100"),
            level_type="support",
            touch_count=3,
            strength_score=Decimal("50"),
            status=LevelStatus.ACTIVE,
        )
        candles = [
            _c(base, 101, 102, 99, 101),
            _c(base + timedelta(minutes=15), 99, 99, 90, 92),
        ]
        out = apply_breakouts(
            [level],
            candles,
            buffer=Decimal("1"),
            confirmation_candles=1,
            enable_flip=True,
        )
        assert out[0].level_type == "resistance"
        assert out[0].status == LevelStatus.FLIPPED


class TestWeakLevelFiltering:
    def test_filters_single_weak_touch(self):
        calc = SR15mCalculator(min_touches=2, min_strength=30)
        weak = Sr15mLevel(
            price=Decimal("100"),
            level_type="support",
            touch_count=1,
            strength_score=Decimal("5"),
            status=LevelStatus.ACTIVE,
        )
        strong = Sr15mLevel(
            price=Decimal("90"),
            level_type="support",
            touch_count=4,
            strength_score=Decimal("60"),
            status=LevelStatus.ACTIVE,
        )
        kept = calc.filter_weak([weak, strong])
        assert kept == [strong]


class TestNearestSnapshot:
    def test_returns_nearest_supports_and_resistances(self):
        calc = SR15mCalculator(max_levels_per_side=2)
        levels = [
            Sr15mLevel(
                price=Decimal("90"),
                level_type="support",
                touch_count=3,
                strength_score=Decimal("40"),
            ),
            Sr15mLevel(
                price=Decimal("95"),
                level_type="support",
                touch_count=3,
                strength_score=Decimal("50"),
            ),
            Sr15mLevel(
                price=Decimal("110"),
                level_type="resistance",
                touch_count=3,
                strength_score=Decimal("55"),
            ),
            Sr15mLevel(
                price=Decimal("120"),
                level_type="resistance",
                touch_count=2,
                strength_score=Decimal("30"),
            ),
        ]
        snap = calc.nearest_snapshot(levels, Decimal("100"))
        assert snap["timeframe"] == "15m"
        assert snap["current_price"] == 100.0
        assert len(snap["supports"]) == 2
        assert snap["supports"][0]["price"] == 95.0  # nearest
        assert snap["resistances"][0]["price"] == 110.0


class TestAtrAndIncremental:
    def test_atr_positive_on_volatile_series(self):
        base = datetime(2026, 9, 8, 4, 0, 0)
        candles = [
            _c(base + timedelta(minutes=15 * i), 100 + i, 105 + i, 95 + i, 100 + i)
            for i in range(20)
        ]
        atr = average_true_range(candles, period=14)
        assert atr > 0

    def test_recompute_stable_when_same_window(self):
        candles = _series_with_swing_high() + _series_with_swing_low()
        # Pad to satisfy lookback
        base = candles[-1].timestamp
        for i in range(20):
            p = 105
            candles.append(
                _c(base + timedelta(minutes=15 * (i + 1)), p, p + 1, p - 1, p)
            )
        calc = SR15mCalculator(
            left_bars=2,
            right_bars=2,
            min_touches=1,
            min_strength=0,
            fixed_tolerance_points=10,
        )
        a = calc.compute(candles)
        b = calc.compute(candles)
        assert [ (l.price, l.level_type) for l in a ] == [
            (l.price, l.level_type) for l in b
        ]


class TestChartSelection:
    def _lvl(
        self,
        price: float,
        level_type: str,
        strength: float,
        *,
        status: LevelStatus = LevelStatus.ACTIVE,
    ) -> Sr15mLevel:
        return Sr15mLevel(
            price=Decimal(str(price)),
            level_type=level_type,
            strength_score=Decimal(str(strength)),
            touch_count=3,
            status=status,
        )

    def test_picks_one_primary_per_side(self):
        from app.services.sr15m.chart_selection import select_chart_levels

        levels = [
            self._lvl(24800, "support", 40),
            self._lvl(24700, "support", 80),  # stronger but farther
            self._lvl(25100, "resistance", 50),
            self._lvl(25200, "resistance", 90),
            self._lvl(24950, "support", 30),  # nearest weak support
        ]
        # spot 25000: support 24950 dist=50 score=30-6=24; 24800 dist=200 score=40-24=16;
        # 24700 dist=300 score=80-36=44 → primary support 24700
        # resistance 25100 dist=100 score=50-12=38; 25200 dist=200 score=90-24=66 → 25200
        selected = select_chart_levels(
            levels,
            25000,
            include_secondary=False,
            distance_penalty=0.12,
            min_strength=20,
        )
        assert len(selected) == 2
        roles = {(s.role, s.level.level_type, float(s.level.price)) for s in selected}
        assert ("primary", "support", 24700.0) in roles
        assert ("primary", "resistance", 25200.0) in roles

    def test_secondary_requires_proximity_and_strength(self):
        from app.services.sr15m.chart_selection import select_chart_levels

        levels = [
            self._lvl(24900, "support", 80),
            self._lvl(24880, "support", 70),  # close + strong enough → secondary
            self._lvl(24700, "support", 75),  # too far for secondary
            self._lvl(25100, "resistance", 60),
        ]
        selected = select_chart_levels(
            levels,
            25000,
            include_secondary=True,
            secondary_max_distance=150,
            secondary_strength_ratio=0.7,
            min_strength=20,
        )
        supports = [s for s in selected if s.level.level_type == "support"]
        assert len(supports) == 2
        assert supports[0].role == "primary"
        assert float(supports[0].level.price) == 24900.0
        assert supports[1].role == "secondary"
        assert float(supports[1].level.price) == 24880.0

    def test_ignores_levels_on_wrong_side_of_price(self):
        from app.services.sr15m.chart_selection import select_chart_levels

        levels = [
            self._lvl(25100, "support", 99),  # above spot — ignore
            self._lvl(24900, "resistance", 99),  # below spot — ignore
            self._lvl(24800, "support", 40),
            self._lvl(25200, "resistance", 40),
        ]
        selected = select_chart_levels(levels, 25000, include_secondary=False, min_strength=20)
        prices = sorted(float(s.level.price) for s in selected)
        assert prices == [24800.0, 25200.0]
