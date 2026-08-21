from app.services.candle_service import ChartCandlePoint
from app.services.chart_live import chart_live_registry
from app.services.market_session import get_dual_chart_sessions


def test_roll_period_from_broker_advances_axis():
    from app.core.domain.entities.candle import Candle
    from decimal import Decimal
    from datetime import datetime

    dual = get_dual_chart_sessions()
    tf = "1m"
    chart_live_registry.load_live(
        tf,
        boundary_index=0,
        historical_last_time=1000,
        live_candle=ChartCandlePoint(
            time=1060,
            display_time="10:15",
            display_date="08 Jun",
            session="current",
            open=100,
            high=110,
            low=95,
            close=108,
            volume=10,
            timestamp="2026-06-08T04:45:00",
        ),
    )
    completed = Candle(
        symbol="NIFTY",
        timeframe="1m",
        timestamp=datetime(2026, 6, 8, 10, 15),
        open=Decimal("100"),
        high=Decimal("112"),
        low=Decimal("95"),
        close=Decimal("111"),
        volume=20,
    )
    forming = Candle(
        symbol="NIFTY",
        timeframe="1m",
        timestamp=datetime(2026, 6, 8, 10, 16),
        open=Decimal("111"),
        high=Decimal("113"),
        low=Decimal("110"),
        close=Decimal("112"),
        volume=5,
    )
    payload = chart_live_registry.roll_period_from_broker(
        tf, completed, forming, dual.current, "10:16", "08 Jun"
    )
    assert payload is not None
    assert payload["close"] == 111.0
    assert payload["high"] == 112.0
    snap = chart_live_registry.forming_snapshot(tf)
    assert snap is not None
    assert snap["time"] == 1120
    assert snap["open"] == 111.0


def test_period_advanced_fires_once_per_bucket():
    dual = get_dual_chart_sessions()
    tf = "1m"

    chart_live_registry.load_live(
        tf,
        boundary_index=0,
        historical_last_time=1000,
        live_candle=ChartCandlePoint(
            time=1060,
            display_time="10:15",
            display_date="08 Jun",
            session="current",
            open=100,
            high=110,
            low=95,
            close=108,
            volume=10,
            timestamp="2026-06-08T04:45:00",
        ),
    )

    assert not chart_live_registry.period_advanced(tf, "10:15", dual.current)
    assert chart_live_registry.period_advanced(tf, "10:16", dual.current)


def test_period_advanced_detects_new_bucket():
    dual = get_dual_chart_sessions()
    tf = "1m"

    chart_live_registry.load_live(
        tf,
        boundary_index=0,
        historical_last_time=1000,
        live_candle=ChartCandlePoint(
            time=1060,
            display_time="10:15",
            display_date="08 Jun",
            session="current",
            open=100,
            high=110,
            low=95,
            close=108,
            volume=10,
            timestamp="2026-06-08T04:45:00",
        ),
    )

    assert not chart_live_registry.period_advanced(tf, "10:15", dual.current)
    assert chart_live_registry.period_advanced(tf, "10:16", dual.current)
