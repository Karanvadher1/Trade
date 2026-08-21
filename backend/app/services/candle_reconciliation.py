"""Reconciliation delegates to 1m DB sync (broker authoritative on period roll)."""

import logging

from app.infrastructure.database.repositories.candle_repository import CandleRepository
from app.infrastructure.upstox.market_data import UpstoxMarketDataService
from app.services.candle_sync_service import CandleSyncService

logger = logging.getLogger(__name__)

RECONCILE_TAIL = 10


class CandleReconciliationService:
    def __init__(
        self,
        market_data: UpstoxMarketDataService,
        session_factory,
        nifty_symbol: str,
        nifty_instrument_key: str,
    ) -> None:
        self._market_data = market_data
        self._session_factory = session_factory
        self._symbol = nifty_symbol

    async def upsert_recent_candles(self, timeframe: str, tail: int = RECONCILE_TAIL) -> int:
        if timeframe != "1m":
            return 0
        async with self._session_factory() as session:
            sync = CandleSyncService(CandleRepository(session), self._market_data)
            count = await sync.sync_dual_session_1m()
            await session.commit()
            return count
