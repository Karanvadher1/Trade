"""Orchestrates equity OHLCV → consolidation detection → result cache."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.upstox.client import UpstoxClient
from app.infrastructure.upstox.market_data import UpstoxMarketDataService
from app.services.consolidation.defaults import ConsolidationConfig, SUPPORTED_TIMEFRAMES
from app.services.consolidation.detector import ConsolidationDetector
from app.services.consolidation.equity_universe import EquityUniverseService
from app.services.consolidation.market_cap_service import MarketCapService, build_default_market_cap_service
from app.services.consolidation.ohlcv_service import EquityOHLCVService
from app.services.consolidation.result_repository import ConsolidationResultRepository
from app.services.consolidation.trade_info_service import EquityTradeInfoService

logger = logging.getLogger(__name__)


class ConsolidationScannerService:
    def __init__(
        self,
        session: AsyncSession,
        market_data: UpstoxMarketDataService,
        upstox_client: UpstoxClient,
        config: ConsolidationConfig | None = None,
    ) -> None:
        self._session = session
        self._config = config or ConsolidationConfig()
        self._universe = EquityUniverseService(session, self._config)
        self._ohlcv = EquityOHLCVService(session, market_data, self._config)
        self._detector = ConsolidationDetector(self._config)
        self._results = ConsolidationResultRepository(session, self._config)
        self._mcap = build_default_market_cap_service(session, upstox_client, self._config)
        self._trade_info = EquityTradeInfoService(session)
        self._market_data = market_data

    @property
    def results(self) -> ConsolidationResultRepository:
        return self._results

    @property
    def universe(self) -> EquityUniverseService:
        return self._universe

    @property
    def ohlcv(self) -> EquityOHLCVService:
        return self._ohlcv

    @property
    def market_cap(self) -> MarketCapService:
        return self._mcap

    @property
    def trade_info(self) -> EquityTradeInfoService:
        return self._trade_info

    async def sync_universe(self) -> dict[str, int]:
        return await self._universe.sync_nse_eq()

    async def scan_batch(
        self,
        *,
        timeframe: str | None = None,
        batch_size: int | None = None,
        job_name: str = "consolidation_scan",
    ) -> dict[str, int]:
        timeframe = (timeframe or self._config.default_timeframe).lower()
        if timeframe not in SUPPORTED_TIMEFRAMES:
            raise ValueError(f"Unsupported timeframe {timeframe}")
        batch_size = batch_size or self._config.scan_batch_size

        cursor = await self._results.get_cursor(job_name)
        equities = await self._universe.list_active(
            after_symbol=cursor.last_symbol, limit=batch_size
        )
        scanned = 0
        consolidating = 0
        errors = 0
        last_symbol = cursor.last_symbol
        last_id = cursor.last_equity_id

        for equity in equities:
            last_symbol = equity.trading_symbol
            last_id = equity.id
            try:
                ok = await self.scan_one(equity, timeframe)
                scanned += 1
                if ok:
                    consolidating += 1
            except Exception as exc:
                errors += 1
                logger.warning(
                    "Consolidation scan failed symbol=%s tf=%s err=%s",
                    equity.trading_symbol,
                    timeframe,
                    exc,
                )
            await self._ohlcv.pause()

        await self._results.set_cursor(
            job_name, last_symbol=last_symbol, last_equity_id=last_id
        )
        await self._session.flush()
        return {
            "scanned": scanned,
            "consolidating": consolidating,
            "errors": errors,
            "timeframe": timeframe,
        }

    async def scan_one(self, equity, timeframe: str) -> bool:
        existing = await self._results.get_raw(equity.id, timeframe)
        if self._results.is_result_fresh(existing) and existing is not None:
            return bool(existing.is_consolidating)

        candles = await self._ohlcv.get_candles(
            equity.instrument_key,
            timeframe,
            limit=self._config.lookback_candles + self._config.atr_period * 3,
            ensure_fresh=True,
        )
        analysis = self._detector.analyze(candles, timeframe)
        market_cap = None
        latest_mcap = await self._mcap.get_latest(equity.id)
        if latest_mcap and latest_mcap.market_cap:
            market_cap = float(latest_mcap.market_cap)
        elif latest_mcap and latest_mcap.outstanding_shares and analysis.current_price:
            market_cap = await self._mcap.update_market_cap_from_price(
                equity.id, analysis.current_price
            )
        elif analysis.current_price:
            # opportunistic light refresh only if missing
            if await self._mcap.needs_refresh(equity.id):
                try:
                    row = await self._mcap.refresh_equity(
                        equity, current_price=analysis.current_price
                    )
                    if row and row.market_cap:
                        market_cap = float(row.market_cap)
                except Exception as exc:
                    logger.debug("Skip fundamentals for %s: %s", equity.trading_symbol, exc)

        candle_ts = candles[-1].timestamp if candles else None
        await self._results.upsert_result(
            equity,
            timeframe,
            analysis,
            market_cap=market_cap,
            candle_timestamp=candle_ts,
            status="ok" if candles else "unavailable",
        )
        return analysis.is_consolidating

    async def get_chart(
        self,
        equity_id,
        timeframe: str,
        *,
        limit: int = 120,
    ) -> dict:
        equity = await self._universe.get_by_id(equity_id)
        if not equity:
            return {"candles": [], "overlay": None}
        candles = await self._ohlcv.get_candles(
            equity.instrument_key, timeframe, limit=limit, ensure_fresh=True
        )
        detail = await self._results.get_detail(equity_id, timeframe)
        return {
            "symbol": equity.trading_symbol,
            "company_name": equity.company_name,
            "instrument_key": equity.instrument_key,
            "timeframe": timeframe,
            "candles": [
                {
                    "time": int(
                        (
                            c.timestamp
                            if c.timestamp.tzinfo
                            else c.timestamp.replace(tzinfo=timezone.utc)
                        ).timestamp()
                    ),
                    "open": float(c.open),
                    "high": float(c.high),
                    "low": float(c.low),
                    "close": float(c.close),
                    "volume": int(c.volume or 0),
                }
                for c in candles
            ],
            "overlay": {
                "support": detail.get("support") if detail else None,
                "resistance": detail.get("resistance") if detail else None,
                "range_high": detail.get("range_high") if detail else None,
                "range_low": detail.get("range_low") if detail else None,
                "current_price": detail.get("current_price") if detail else None,
                "score": detail.get("score") if detail else None,
            },
            "detail": detail,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }

    async def quote(self, instrument_key: str) -> dict | None:
        """Isolated quote fetch — uses shared market-data helper, not NIFTY WS."""
        quotes = await self._market_data.get_quote([instrument_key])
        q = quotes.get(instrument_key)
        if not q:
            # try normalized match
            for k, v in quotes.items():
                if instrument_key in k or k in instrument_key:
                    q = v
                    break
        if not q:
            return None
        return {
            "instrument_key": q.instrument_key,
            "ltp": float(q.ltp),
            "open": float(q.open),
            "high": float(q.high),
            "low": float(q.low),
            "close": float(q.close),
            "volume": int(q.volume or 0),
            "timestamp": q.timestamp.isoformat() if q.timestamp else None,
        }
