"""Support & Resistance engine: swings, periods, clustering, breakout gate, look-ahead."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from app.core.domain.entities.candle import Candle
from app.core.domain.enums import Direction, LevelScope, LevelType, SRBreakoutState
from app.core.domain.value_objects.support_resistance import SupportResistanceLevel
from app.services.sr_breakout import (
    SRBreakoutGate,
    evaluate_setup_favorable_sr,
    evaluate_setup_sr_gap,
)
from app.services.sr_periods import (
    iter_completed_global_months,
    previous_completed_month,
)
from app.services.support_resistance import SupportResistanceEngine


IST = ZoneInfo("Asia/Kolkata")


def _c(
    i: int,
    high: float,
    low: float,
    close: float | None = None,
    *,
    open_: float | None = None,
) -> Candle:
    o = Decimal(str(open_ if open_ is not None else (high + low) / 2))
    cl = Decimal(str(close if close is not None else (high + low) / 2))
    return Candle(
        symbol="NIFTY",
        timeframe="5m",
        timestamp=datetime(2025, 8, 1, 4, 0) + timedelta(minutes=i * 5),
        open=o,
        high=Decimal(str(high)),
        low=Decimal(str(low)),
        close=cl,
        volume=1000,
    )


class TestSwingDetection:
    def setup_method(self):
        self.engine = SupportResistanceEngine(repository=None)

    def test_clear_swing_high(self):
        # Flat then peak then flat — index 5 is clear swing high
        candles = []
        for i in range(12):
            if i == 5:
                candles.append(_c(i, 100, 90, 95))
            else:
                candles.append(_c(i, 92, 88, 90))
        highs = self.engine.find_swing_highs(candles)
        assert any(p == Decimal("100") for _, p in highs)

    def test_clear_swing_low(self):
        candles = []
        for i in range(12):
            if i == 5:
                candles.append(_c(i, 100, 80, 85))
            else:
                candles.append(_c(i, 100, 95, 98))
        lows = self.engine.find_swing_lows(candles)
        assert any(p == Decimal("80") for _, p in lows)

    def test_noisy_small_movements_filtered(self):
        candles = [_c(i, 100 + (i % 2), 99 + (i % 2), 99.5) for i in range(30)]
        highs = self.engine.find_swing_highs(candles)
        lows = self.engine.find_swing_lows(candles)
        # Tiny noise should not create many meaningful swings
        assert len(highs) + len(lows) < 15


class TestClustering:
    def setup_method(self):
        self.engine = SupportResistanceEngine(repository=None)

    def test_nearby_levels_merge(self):
        candles = [_c(i, 100, 90) for i in range(20)]
        # Two nearby resistance swing prices
        points = [(5, Decimal("100.0")), (10, Decimal("108.0")), (15, Decimal("200.0"))]
        levels = self.engine._cluster_levels(
            points,
            candles,
            is_resistance=True,
            scope=LevelScope.GLOBAL,
            source_timeframe="30m",
            calculation_version="test",
            period_start=None,
            period_end=None,
            active_from=None,
            active_until=None,
        )
        # 100 and 108 within 25pt tolerance → one cluster; 200 separate
        assert len(levels) == 2
        prices = sorted(l.price for l in levels)
        assert prices[0] < Decimal("110")
        assert prices[1] == Decimal("200.00")

    def test_distant_levels_remain_separate(self):
        candles = [_c(i, 100, 90) for i in range(10)]
        points = [(1, Decimal("100")), (2, Decimal("200")), (3, Decimal("300"))]
        levels = self.engine._cluster_levels(
            points,
            candles,
            is_resistance=True,
            scope=LevelScope.GLOBAL,
            source_timeframe="30m",
            calculation_version="t",
            period_start=None,
            period_end=None,
            active_from=None,
            active_until=None,
        )
        assert len(levels) == 3


class TestPeriods:
    def test_previous_month_excludes_current(self):
        as_of = datetime(2025, 9, 1, 8, 0, tzinfo=IST)
        p = previous_completed_month(as_of)
        assert p.period_start.date() == date(2025, 8, 1)
        assert p.period_end.date() == date(2025, 8, 31)
        assert p.active_from == datetime(2025, 9, 1, 8, 0, tzinfo=IST)
        assert p.calculation_version == "global:2025-08"
        assert p.scope == "global"

    def test_october_uses_september(self):
        as_of = datetime(2025, 10, 1, 8, 0, tzinfo=IST)
        p = previous_completed_month(as_of)
        assert p.calculation_version == "global:2025-09"
        assert p.period_end.date() == date(2025, 9, 30)

    def test_historical_months_exclude_incomplete(self):
        # Mid September — July and August completed, not September
        as_of = datetime(2025, 9, 15, 12, 0, tzinfo=IST)
        periods = iter_completed_global_months(date(2025, 7, 1), as_of)
        versions = [p.calculation_version for p in periods]
        assert "global:2025-07" in versions
        assert "global:2025-08" in versions
        assert "global:2025-09" not in versions


class TestBreakoutGateCALL:
    def setup_method(self):
        self.engine = SupportResistanceEngine(repository=None)
        self.gate = SRBreakoutGate(self.engine)
        self.levels = [
            SupportResistanceLevel(
                symbol="NIFTY",
                level_type=LevelType.RESISTANCE,
                price=Decimal("25495"),
                touch_count=2,
                volume_score=Decimal("1"),
                scope=LevelScope.GLOBAL,
            )
        ]

    def test_resistance_far_not_blocked(self):
        d = self.gate.evaluate(
            symbol="NIFTY",
            direction=Direction.CE,
            price=Decimal("25400"),
            levels=self.levels,
        )
        assert d.allowed is True
        assert d.state == SRBreakoutState.NORMAL

    def test_resistance_in_danger_zone_waits(self):
        d = self.gate.evaluate(
            symbol="NIFTY",
            direction=Direction.CE,
            price=Decimal("25480"),
            levels=self.levels,
        )
        assert d.allowed is False
        assert d.state == SRBreakoutState.WAITING_FOR_RESISTANCE_BREAKOUT

    def test_cross_without_close_still_waits(self):
        now = datetime(2025, 9, 1, 10, 0, tzinfo=IST)
        d = self.gate.evaluate(
            symbol="NIFTY",
            direction=Direction.CE,
            price=Decimal("25500"),
            levels=self.levels,
            now=now,
            last_closed_5m_close=Decimal("25490"),  # closed below
        )
        assert d.allowed is False
        assert d.state == SRBreakoutState.RESISTANCE_CROSSED

    def test_confirmed_after_hold_and_close(self):
        now = datetime(2025, 9, 1, 10, 0, tzinfo=IST)
        self.gate.evaluate(
            symbol="NIFTY",
            direction=Direction.CE,
            price=Decimal("25500"),
            levels=self.levels,
            now=now,
            last_closed_5m_close=None,
        )
        later = now + timedelta(minutes=5)
        d = self.gate.evaluate(
            symbol="NIFTY",
            direction=Direction.CE,
            price=Decimal("25510"),
            levels=self.levels,
            now=later,
            last_closed_5m_close=Decimal("25508"),
            last_closed_5m_time=later,
        )
        assert d.allowed is True
        assert d.state == SRBreakoutState.RESISTANCE_BREAKOUT_CONFIRMED


class TestBreakoutGatePUT:
    def setup_method(self):
        self.engine = SupportResistanceEngine(repository=None)
        self.gate = SRBreakoutGate(self.engine)
        self.levels = [
            SupportResistanceLevel(
                symbol="NIFTY",
                level_type=LevelType.SUPPORT,
                price=Decimal("25505"),
                touch_count=2,
                volume_score=Decimal("1"),
                scope=LevelScope.GLOBAL,
            )
        ]

    def test_support_far_not_blocked(self):
        d = self.gate.evaluate(
            symbol="NIFTY",
            direction=Direction.PE,
            price=Decimal("25600"),
            levels=self.levels,
        )
        assert d.allowed is True

    def test_support_in_danger_zone_waits(self):
        d = self.gate.evaluate(
            symbol="NIFTY",
            direction=Direction.PE,
            price=Decimal("25520"),
            levels=self.levels,
        )
        assert d.allowed is False
        assert d.state == SRBreakoutState.WAITING_FOR_SUPPORT_BREAKDOWN

    def test_cross_without_close_still_waits(self):
        now = datetime(2025, 9, 1, 10, 0, tzinfo=IST)
        d = self.gate.evaluate(
            symbol="NIFTY",
            direction=Direction.PE,
            price=Decimal("25490"),
            levels=self.levels,
            now=now,
            last_closed_5m_close=Decimal("25510"),
        )
        assert d.allowed is False
        assert d.state == SRBreakoutState.SUPPORT_CROSSED

    def test_confirmed_after_hold_and_close(self):
        now = datetime(2025, 9, 1, 10, 0, tzinfo=IST)
        self.gate.evaluate(
            symbol="NIFTY",
            direction=Direction.PE,
            price=Decimal("25490"),
            levels=self.levels,
            now=now,
        )
        later = now + timedelta(minutes=5)
        d = self.gate.evaluate(
            symbol="NIFTY",
            direction=Direction.PE,
            price=Decimal("25480"),
            levels=self.levels,
            now=later,
            last_closed_5m_close=Decimal("25485"),
            last_closed_5m_time=later,
        )
        assert d.allowed is True
        assert d.state == SRBreakoutState.SUPPORT_BREAKDOWN_CONFIRMED


class TestLookAheadBias:
    def test_august_trade_cannot_see_august_month_levels(self):
        """August levels activate Sep 1 — Aug 15 must not see them."""
        aug_levels_active = previous_completed_month(datetime(2025, 9, 1, 8, 0, tzinfo=IST))
        trade_time = datetime(2025, 8, 15, 12, 0, tzinfo=IST)
        assert aug_levels_active.active_from > trade_time

    def test_september_trade_sees_august_not_september(self):
        periods = iter_completed_global_months(
            date(2025, 7, 1), datetime(2025, 9, 20, 12, 0, tzinfo=IST)
        )
        versions = {p.calculation_version for p in periods}
        assert "global:2025-08" in versions
        assert "global:2025-09" not in versions


class TestSchedulerDates:
    def test_monthly_job_cron_shape(self):
        from app.scheduler.jobs import create_scheduler

        sched = create_scheduler()
        job = sched.get_job("sr_global_monthly")
        assert job is not None
        # APScheduler cron: day=1 hour=8
        trigger = str(job.trigger)
        assert "day" in trigger.lower() or "1" in trigger

    def test_local_weekly_job_removed(self):
        from app.scheduler.jobs import create_scheduler

        sched = create_scheduler()
        assert sched.get_job("sr_local_weekly") is None

    def test_period_idempotency_versions_stable(self):
        a = previous_completed_month(datetime(2025, 9, 1, 8, 0, tzinfo=IST))
        b = previous_completed_month(datetime(2025, 9, 1, 8, 5, tzinfo=IST))
        assert a.calculation_version == b.calculation_version


class TestChartLevelClassification:
    def test_labels(self):
        gs = SupportResistanceLevel(
            symbol="NIFTY",
            level_type=LevelType.SUPPORT,
            price=Decimal("25450"),
            touch_count=1,
            volume_score=Decimal("0"),
            scope=LevelScope.GLOBAL,
        )
        gr = SupportResistanceLevel(
            symbol="NIFTY",
            level_type=LevelType.RESISTANCE,
            price=Decimal("25610"),
            touch_count=1,
            volume_score=Decimal("0"),
            scope=LevelScope.GLOBAL,
        )
        assert gs.chart_label == "GS"
        assert gr.chart_label == "GR"


class TestComputeMountain:
    def test_compute_levels_from_structure(self):
        engine = SupportResistanceEngine(repository=None)
        candles = []
        # Build HH-HL style path with clear swings
        prices = [
            (100, 90),
            (102, 91),
            (110, 95),  # swing high region
            (108, 94),
            (105, 92),
            (103, 88),  # swing low
            (106, 90),
            (112, 96),  # higher high
            (110, 95),
            (108, 93),
            (107, 91),
            (106, 90),
            (105, 89),
            (104, 88),
            (103, 87),
            (102, 86),
            (101, 85),
            (100, 84),
            (99, 83),
            (98, 82),
        ]
        for i, (h, l) in enumerate(prices):
            candles.append(_c(i, h, l))
        levels = engine.compute_levels(
            candles,
            scope=LevelScope.GLOBAL,
            use_lookback=False,
            calculation_version="t",
            source_timeframe="30m",
        )
        assert isinstance(levels, list)


class TestSetupSrGap:
    def _res(self, price: str) -> SupportResistanceLevel:
        return SupportResistanceLevel(
            symbol="NIFTY",
            level_type=LevelType.RESISTANCE,
            price=Decimal(price),
            touch_count=2,
            volume_score=Decimal("1"),
            scope=LevelScope.GLOBAL,
        )

    def _sup(self, price: str) -> SupportResistanceLevel:
        return SupportResistanceLevel(
            symbol="NIFTY",
            level_type=LevelType.SUPPORT,
            price=Decimal(price),
            touch_count=2,
            volume_score=Decimal("1"),
            scope=LevelScope.GLOBAL,
        )

    def test_ce_gap_below_40_blocked(self):
        d = evaluate_setup_sr_gap(
            direction=Direction.CE,
            setup_high=Decimal("24500"),
            setup_low=Decimal("24450"),
            levels=[self._res("24530")],
            min_gap_points=40,
        )
        assert d.allowed is False
        assert d.distance == Decimal("30")

    def test_ce_gap_at_least_40_allowed(self):
        d = evaluate_setup_sr_gap(
            direction=Direction.CE,
            setup_high=Decimal("24500"),
            setup_low=Decimal("24450"),
            levels=[self._res("24540")],
            min_gap_points=40,
        )
        assert d.allowed is True
        assert d.distance == Decimal("40")

    def test_ce_no_resistance_allowed(self):
        d = evaluate_setup_sr_gap(
            direction=Direction.CE,
            setup_high=Decimal("24500"),
            setup_low=Decimal("24450"),
            levels=[self._sup("24400")],
            min_gap_points=40,
        )
        assert d.allowed is True

    def test_pe_gap_below_40_blocked(self):
        d = evaluate_setup_sr_gap(
            direction=Direction.PE,
            setup_high=Decimal("24550"),
            setup_low=Decimal("24500"),
            levels=[self._sup("24470")],
            min_gap_points=40,
        )
        assert d.allowed is False
        assert d.distance == Decimal("30")

    def test_pe_gap_at_least_40_allowed(self):
        d = evaluate_setup_sr_gap(
            direction=Direction.PE,
            setup_high=Decimal("24550"),
            setup_low=Decimal("24500"),
            levels=[self._sup("24460")],
            min_gap_points=40,
        )
        assert d.allowed is True
        assert d.distance == Decimal("40")


class TestSetupFavorableSR:
    def _res(self, price: str) -> SupportResistanceLevel:
        return SupportResistanceLevel(
            symbol="NIFTY",
            level_type=LevelType.RESISTANCE,
            price=Decimal(price),
            touch_count=2,
            volume_score=Decimal("1"),
            scope=LevelScope.GLOBAL,
        )

    def _sup(self, price: str) -> SupportResistanceLevel:
        return SupportResistanceLevel(
            symbol="NIFTY",
            level_type=LevelType.SUPPORT,
            price=Decimal(price),
            touch_count=2,
            volume_score=Decimal("1"),
            scope=LevelScope.GLOBAL,
        )

    def test_ce_near_support_allowed(self):
        d = evaluate_setup_favorable_sr(
            direction=Direction.CE,
            setup_high=Decimal("24520"),
            setup_low=Decimal("24500"),
            levels=[self._sup("24470")],
            max_near_points=40,
        )
        assert d.allowed is True
        assert d.distance == Decimal("30")

    def test_ce_far_from_support_blocked(self):
        d = evaluate_setup_favorable_sr(
            direction=Direction.CE,
            setup_high=Decimal("24520"),
            setup_low=Decimal("24500"),
            levels=[self._sup("24400")],
            max_near_points=40,
        )
        assert d.allowed is False
        assert d.distance == Decimal("100")

    def test_ce_no_support_blocked(self):
        d = evaluate_setup_favorable_sr(
            direction=Direction.CE,
            setup_high=Decimal("24520"),
            setup_low=Decimal("24500"),
            levels=[self._res("24600")],
            max_near_points=40,
        )
        assert d.allowed is False

    def test_pe_near_resistance_allowed(self):
        d = evaluate_setup_favorable_sr(
            direction=Direction.PE,
            setup_high=Decimal("24500"),
            setup_low=Decimal("24480"),
            levels=[self._res("24530")],
            max_near_points=40,
        )
        assert d.allowed is True
        assert d.distance == Decimal("30")

    def test_pe_far_from_resistance_blocked(self):
        d = evaluate_setup_favorable_sr(
            direction=Direction.PE,
            setup_high=Decimal("24500"),
            setup_low=Decimal("24480"),
            levels=[self._res("24600")],
            max_near_points=40,
        )
        assert d.allowed is False
        assert d.distance == Decimal("100")

    def test_pe_no_resistance_blocked(self):
        d = evaluate_setup_favorable_sr(
            direction=Direction.PE,
            setup_high=Decimal("24500"),
            setup_low=Decimal("24480"),
            levels=[self._sup("24400")],
            max_near_points=40,
        )
        assert d.allowed is False

    def test_user_example_ce_above_support(self):
        # Support 24500, CE setup 24510–24530 → buy (buyers at support)
        d = evaluate_setup_favorable_sr(
            direction=Direction.CE,
            setup_high=Decimal("24530"),
            setup_low=Decimal("24510"),
            levels=[self._sup("24500")],
            max_near_points=40,
        )
        assert d.allowed is True
        assert d.distance == Decimal("10")

    def test_user_example_pe_below_resistance(self):
        # Resistance 24500, PE setup 24470–24490 → buy (sellers at resistance)
        d = evaluate_setup_favorable_sr(
            direction=Direction.PE,
            setup_high=Decimal("24490"),
            setup_low=Decimal("24470"),
            levels=[self._res("24500")],
            max_near_points=40,
        )
        assert d.allowed is True
        assert d.distance == Decimal("10")
