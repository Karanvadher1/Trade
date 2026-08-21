from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.core.domain.entities.candle import Candle
from app.services.candle_service import aggregate_candles
from app.services.market_session import get_dual_chart_sessions


def _utc(hour: int, minute: int) -> datetime:
    ist = datetime(2025, 6, 5, hour, minute, tzinfo=ZoneInfo("Asia/Kolkata"))
    return ist.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


class TestAggregateCandles:
    def test_buckets_align_to_market_open(self):
        session = get_dual_chart_sessions().previous
        one_min = [
            Candle("NIFTY", "1m", _utc(9, 15), Decimal(100), Decimal(101), Decimal(99), Decimal(100), 1),
            Candle("NIFTY", "1m", _utc(9, 16), Decimal(100), Decimal(102), Decimal(99), Decimal(101), 1),
            Candle("NIFTY", "1m", _utc(9, 17), Decimal(101), Decimal(103), Decimal(100), Decimal(102), 1),
            Candle("NIFTY", "1m", _utc(9, 18), Decimal(102), Decimal(104), Decimal(101), Decimal(103), 1),
        ]
        agg = aggregate_candles(one_min, 3, "3m", session)
        assert len(agg) == 2
        local0 = agg[0].timestamp.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Asia/Kolkata"))
        local1 = agg[1].timestamp.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Asia/Kolkata"))
        assert local0.hour == 9 and local0.minute == 15
        assert local1.hour == 9 and local1.minute == 18
