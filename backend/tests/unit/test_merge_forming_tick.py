from datetime import datetime
from decimal import Decimal

from app.core.domain.entities.candle import Candle
from app.infrastructure.upstox.feed_parse import MarketOhlcSnapshot
from app.services.candle_service import BASE_TIMEFRAME, CandleService


def _forming(**kwargs) -> Candle:
    defaults = dict(
        symbol="NIFTY",
        timeframe=BASE_TIMEFRAME,
        timestamp=datetime(2026, 6, 9, 5, 24),
        open=Decimal("100"),
        high=Decimal("105"),
        low=Decimal("99"),
        close=Decimal("102"),
        volume=10,
    )
    defaults.update(kwargs)
    return Candle(**defaults)


def test_merge_keeps_open_updates_close_and_wicks():
    forming = _forming()
    merged = CandleService.merge_forming_tick(forming, Decimal("103"))
    assert merged.open == Decimal("100")
    assert merged.close == Decimal("103")
    assert merged.high == Decimal("105")
    assert merged.low == Decimal("99")


def test_merge_expands_high_low_from_ltp():
    forming = _forming()
    merged = CandleService.merge_forming_tick(forming, Decimal("110"))
    assert merged.high == Decimal("110")
    assert merged.low == Decimal("99")
    assert merged.close == Decimal("110")


def test_merge_combines_broker_i1_with_ltp():
    forming = _forming(open=Decimal("100"), high=Decimal("100"), low=Decimal("100"))
    minute = MarketOhlcSnapshot(
        interval="I1",
        open=Decimal("100"),
        high=Decimal("104"),
        low=Decimal("98"),
        close=Decimal("101"),
        volume=500,
        bucket_ts=datetime(2026, 6, 9, 5, 24),
    )
    merged = CandleService.merge_forming_tick(forming, Decimal("106"), minute)
    assert merged.open == Decimal("100")
    assert merged.close == Decimal("106")
    assert merged.high == Decimal("106")
    assert merged.low == Decimal("98")
    assert merged.volume == 500


def test_merge_with_broker_keeps_live_close_and_broker_open():
    live = _forming(
        open=Decimal("99"),
        high=Decimal("108"),
        low=Decimal("97"),
        close=Decimal("107"),
        volume=20,
    )
    broker = _forming(
        open=Decimal("100"),
        high=Decimal("105"),
        low=Decimal("99"),
        close=Decimal("104"),
        volume=500,
    )
    merged = CandleService.merge_with_broker_forming(live, broker)
    assert merged.open == Decimal("100")
    assert merged.close == Decimal("107")
    assert merged.high == Decimal("108")
    assert merged.low == Decimal("97")
    assert merged.volume == 500
