from datetime import UTC, datetime
from decimal import Decimal

from app.infrastructure.upstox.feed_parse import (
    OHLC_INTERVAL_1D,
    OHLC_INTERVAL_1M,
    bucket_ts_from_epoch_ms,
    minute_ohlc_matches_forming,
    parse_feed_entry,
)


def test_parse_full_feed_index_with_i1_and_1d():
    feed = {
        "fullFeed": {
            "indexFF": {
                "ltpc": {"ltp": 24500.5, "ltq": "75", "ltt": "1740729552723", "cp": 24400},
                "marketOHLC": {
                    "ohlc": [
                        {
                            "interval": OHLC_INTERVAL_1D,
                            "open": 24400,
                            "high": 24600,
                            "low": 24350,
                            "close": 24500,
                            "vol": 1000000,
                            "ts": "1725840000000",
                        },
                        {
                            "interval": OHLC_INTERVAL_1M,
                            "open": 24490,
                            "high": 24510,
                            "low": 24485,
                            "close": 24500.5,
                            "vol": 12000,
                            "ts": "1725875940000",
                        },
                        {
                            "interval": OHLC_INTERVAL_1M,
                            "open": 24480,
                            "high": 24495,
                            "low": 24475,
                            "close": 24490,
                            "vol": 8000,
                            "ts": "1725875880000",
                        },
                    ]
                },
            }
        }
    }

    tick = parse_feed_entry("NSE_INDEX|Nifty 50", feed)
    assert tick is not None
    assert tick.ltp == Decimal("24500.5")
    assert tick.ltq == 75
    assert tick.minute_ohlc is not None
    assert tick.minute_ohlc.open == Decimal("24490")
    assert tick.minute_ohlc.close == Decimal("24500.5")
    assert tick.day_ohlc is not None
    assert tick.day_ohlc.interval == OHLC_INTERVAL_1D


def test_minute_ohlc_matches_forming_bucket():
    bucket = bucket_ts_from_epoch_ms("1725875940000")
    forming_ts = datetime.fromtimestamp(1725875940, tz=UTC).replace(tzinfo=None, second=0, microsecond=0)
    minute = parse_feed_entry(
        "NSE_INDEX|Nifty 50",
        {
            "fullFeed": {
                "indexFF": {
                    "ltpc": {"ltp": 1},
                    "marketOHLC": {
                        "ohlc": [
                            {
                                "interval": OHLC_INTERVAL_1M,
                                "open": 1,
                                "high": 2,
                                "low": 1,
                                "close": 1,
                                "vol": 1,
                                "ts": "1725875940000",
                            }
                        ]
                    },
                }
            }
        },
    )
    assert minute is not None
    assert minute.minute_ohlc is not None
    assert minute_ohlc_matches_forming(minute.minute_ohlc, forming_ts)


def test_parse_ltpc_only_fallback():
    tick = parse_feed_entry("NSE_INDEX|Nifty 50", {"ltpc": {"ltp": 100, "ltq": "10"}})
    assert tick is not None
    assert tick.ltp == Decimal("100")
    assert tick.minute_ohlc is None
