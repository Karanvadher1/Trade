from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.core.domain.entities.candle import Candle
from app.services.candle_service import (
    MARKET_CHART_BASE,
    aggregate_forming_bucket,
    exclude_forming_bucket_1m,
    generate_session_candles,
    merge_sessions_continuous,
)
from app.services.market_session import format_ist_time
from app.services.market_session import get_dual_chart_sessions


class TestSessionCandles:
    def test_mock_candles_are_deterministic(self):
        dual = get_dual_chart_sessions()
        session = dual.previous
        a = generate_session_candles("NIFTY", "3m", session)
        b = generate_session_candles("NIFTY", "3m", session)
        assert len(a) == len(b)
        assert len(a) > 0
        for ca, cb in zip(a, b):
            assert ca.timestamp == cb.timestamp
            assert ca.open == cb.open
            assert ca.close == cb.close

    def test_merge_sessions_no_gap(self):
        dual = get_dual_chart_sessions()
        prev = generate_session_candles("NIFTY", "3m", dual.previous)
        curr = generate_session_candles("NIFTY", "3m", dual.current, full_day=False)
        merged, boundary = merge_sessions_continuous(
            prev, curr, dual.previous, dual.current, "3m"
        )
        assert boundary == len(prev)
        assert len(merged) == len(prev) + len(curr)
        if len(merged) > boundary:
            step = 3 * 60
            assert merged[boundary].time == merged[boundary - 1].time + step

    def test_previous_session_axis_uses_bucket_slots(self):
        dual = get_dual_chart_sessions()
        prev = generate_session_candles("NIFTY", "3m", dual.previous)
        merged, _ = merge_sessions_continuous(
            prev, [], dual.previous, dual.current, "3m"
        )
        step = 3 * 60
        assert merged[0].time == MARKET_CHART_BASE
        assert merged[0].display_time == "09:15"
        assert merged[1].time == MARKET_CHART_BASE + step
        times = [p.time for p in merged]
        assert len(times) == len(set(times))

    def test_duplicate_buckets_collapse(self):
        dual = get_dual_chart_sessions()
        prev = generate_session_candles("NIFTY", "1m", dual.previous)
        merged, _ = merge_sessions_continuous(
            [prev[0], prev[0]], [], dual.previous, dual.current, "1m"
        )
        assert len(merged) == 1

    def test_missing_bucket_leaves_gap(self):
        dual = get_dual_chart_sessions()
        prev = generate_session_candles("NIFTY", "1m", dual.previous)
        merged, _ = merge_sessions_continuous(
            [prev[0], prev[2]], [], dual.previous, dual.current, "1m"
        )
        assert len(merged) == 2
        assert merged[1].time - merged[0].time == 2 * 60

    def test_exclude_forming_bucket_removes_partial_higher_tf_rows(self):
        dual = get_dual_chart_sessions()
        tz = dual.current.timezone
        mk = lambda h, m: datetime(
            dual.current.session_date.year,
            dual.current.session_date.month,
            dual.current.session_date.day,
            h,
            m,
            tzinfo=tz,
        ).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)

        closed = [
            Candle("NIFTY", "1m", mk(14, 51), Decimal(1), Decimal(1), Decimal(1), Decimal(1), 1),
            Candle("NIFTY", "1m", mk(14, 52), Decimal(2), Decimal(2), Decimal(2), Decimal(2), 1),
            Candle("NIFTY", "1m", mk(14, 53), Decimal(3), Decimal(3), Decimal(3), Decimal(3), 1),
            Candle("NIFTY", "1m", mk(14, 54), Decimal(4), Decimal(4), Decimal(4), Decimal(4), 1),
            Candle("NIFTY", "1m", mk(14, 55), Decimal(5), Decimal(5), Decimal(5), Decimal(5), 1),
        ]
        forming = Candle("NIFTY", "1m", mk(14, 56), Decimal(6), Decimal(6), Decimal(6), Decimal(6), 1)
        trimmed = exclude_forming_bucket_1m(closed, forming, dual.current, 3)
        assert [c.timestamp for c in trimmed] == [c.timestamp for c in closed[:3]]

    def test_aggregate_forming_3m_bucket_uses_first_open_last_close(self):
        dual = get_dual_chart_sessions()
        tz = dual.current.timezone
        mk = lambda h, m, o, h_, l, c: Candle(
            "NIFTY",
            "1m",
            datetime(
                dual.current.session_date.year,
                dual.current.session_date.month,
                dual.current.session_date.day,
                h,
                m,
                tzinfo=tz,
            ).astimezone(ZoneInfo("UTC")).replace(tzinfo=None),
            Decimal(str(o)),
            Decimal(str(h_)),
            Decimal(str(l)),
            Decimal(str(c)),
            1,
        )

        closed = [
            mk(9, 15, 100, 105, 99, 102),
            mk(9, 16, 102, 108, 101, 104),
        ]
        forming = mk(9, 17, 104, 110, 103, 107)

        live_3m = aggregate_forming_bucket(closed, forming, 3, "3m", dual.current)

        assert format_ist_time(live_3m.timestamp, dual.current) == "09:15"
        assert live_3m.open == Decimal("100")
        assert live_3m.close == Decimal("107")
        assert live_3m.high == Decimal("110")
        assert live_3m.low == Decimal("99")
