from datetime import datetime
from zoneinfo import ZoneInfo

from app.infrastructure.upstox.market_data import UpstoxMarketDataService


class TestCandleTimestamp:
    def test_ist_offset_converts_to_utc(self):
        ts = UpstoxMarketDataService.normalize_candle_timestamp("2025-06-05T09:15:00+05:30")
        local = ts.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Asia/Kolkata"))
        assert local.hour == 9
        assert local.minute == 15

    def test_naive_timestamp_treated_as_ist(self):
        ts = UpstoxMarketDataService.normalize_candle_timestamp(
            datetime(2025, 6, 5, 9, 15, 0)
        )
        local = ts.replace(tzinfo=ZoneInfo("UTC")).astimezone(ZoneInfo("Asia/Kolkata"))
        assert local.hour == 9
        assert local.minute == 15
