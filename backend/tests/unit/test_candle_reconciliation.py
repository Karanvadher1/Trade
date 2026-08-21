from datetime import datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.domain.entities.candle import Candle
from app.services.candle_reconciliation import CandleReconciliationService


@pytest.mark.asyncio
async def test_upsert_recent_candles_uses_broker_tail():
    market_data = MagicMock()
    market_data.get_intraday_candles_v3 = AsyncMock(
        return_value=[
            Candle(
                symbol="NIFTY",
                timeframe="1m",
                timestamp=datetime(2026, 6, 8, 10, 14),
                open=Decimal("100"),
                high=Decimal("110"),
                low=Decimal("95"),
                close=Decimal("108"),
                volume=1000,
            ),
            Candle(
                symbol="NIFTY",
                timeframe="1m",
                timestamp=datetime(2026, 6, 8, 10, 15),
                open=Decimal("108"),
                high=Decimal("112"),
                low=Decimal("95"),
                close=Decimal("111"),
                volume=1200,
            ),
            Candle(
                symbol="NIFTY",
                timeframe="1m",
                timestamp=datetime(2026, 6, 8, 10, 16),
                open=Decimal("111"),
                high=Decimal("113"),
                low=Decimal("110"),
                close=Decimal("112"),
                volume=500,
            ),
        ]
    )

    session = AsyncMock()
    session.commit = AsyncMock()
    session_factory = MagicMock()
    session_factory.return_value.__aenter__ = AsyncMock(return_value=session)
    session_factory.return_value.__aexit__ = AsyncMock(return_value=None)

    repo = MagicMock()
    repo.upsert_candle = AsyncMock()

    service = CandleReconciliationService(
        market_data=market_data,
        session_factory=session_factory,
        nifty_symbol="NIFTY",
        nifty_instrument_key="NSE_INDEX|Nifty 50",
    )

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "app.services.candle_reconciliation.get_dual_chart_sessions",
            lambda: MagicMock(
                market_open=True,
                current=MagicMock(
                    session_date=datetime(2026, 6, 8).date(),
                    timezone=__import__("zoneinfo").ZoneInfo("Asia/Kolkata"),
                    open_time=datetime.strptime("09:15", "%H:%M").time(),
                    close_time=datetime.strptime("15:30", "%H:%M").time(),
                ),
            ),
        )
        mp.setattr(
            "app.services.candle_reconciliation.filter_session_candles",
            lambda candles, _session: candles,
        )
        mp.setattr(
            "app.services.candle_reconciliation.CandleRepository",
            lambda _session: repo,
        )

        count = await service.upsert_recent_candles("1m", tail=10)

    assert count == 2
    assert repo.upsert_candle.await_count == 2
    last_call = repo.upsert_candle.await_args_list[-1]
    assert last_call.args[0].close == Decimal("111")
    assert last_call.kwargs["is_closed"] is True
