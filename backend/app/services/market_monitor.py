import asyncio
import logging
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.core.domain.entities.candle import Candle
from app.core.exceptions import UpstoxAPIError
from app.infrastructure.database.repositories.candle_repository import CandleRepository
from app.infrastructure.upstox.feed_parse import MarketOhlcSnapshot, ParsedFeedTick
from app.infrastructure.upstox.instrument_keys import (
    filter_api_instrument_keys,
    is_synthetic_nifty_option_key,
    normalize_instrument_key,
)
from app.infrastructure.upstox.market_data import (
    UpstoxMarketDataService,
    resolve_quote,
)
from app.infrastructure.upstox.rate_limit import is_rate_limited, mark_rate_limited, seconds_until_retry
from app.services.alert_engine import AlertEngine
from app.services.candle_service import BASE_TIMEFRAME, CandleService
from app.services.candle_sync_service import (
    BROKER_RECONCILE_TAIL,
    HISTORICAL_RECONCILE_DELAY_SEC,
    CandleSyncService,
)
from app.services.market_session import get_dual_chart_sessions, is_market_open_now
from app.services.option_candle_sync import sync_itm_option_candles
from app.services.option_resolver import OptionResolverService
from app.services.option_selector import SelectedOption
from app.services.strategy_engine import StrategyEngine
from app.services.strategy_timeframe import get_algo_timeframe

logger = logging.getLogger(__name__)


class CandleAggregator:
    def __init__(self, timeframe: str) -> None:
        from app.services.candle_service import TIMEFRAME_MINUTES

        self._timeframe = timeframe
        self._minutes = TIMEFRAME_MINUTES.get(timeframe, 3)
        self._current: dict[str, Candle | None] = defaultdict(lambda: None)
        self._period_start: dict[str, datetime] = {}

    def _period_key(self, ts: datetime) -> datetime:
        settings = get_settings()
        ist = ZoneInfo(settings.timezone)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=ZoneInfo("UTC"))
        local = ts.astimezone(ist)
        open_parts = settings.market_open_time.split(":")
        open_mins = int(open_parts[0]) * 60 + int(open_parts[1])
        candle_mins = local.hour * 60 + local.minute
        mins_from_open = max(0, candle_mins - open_mins)
        bucket_idx = mins_from_open // self._minutes
        bucket_mins = open_mins + bucket_idx * self._minutes
        key_local = local.replace(
            hour=bucket_mins // 60,
            minute=bucket_mins % 60,
            second=0,
            microsecond=0,
        )
        return key_local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)

    def update(self, symbol: str, price: Decimal, volume: int = 0, ts: datetime | None = None) -> Candle | None:
        ts = ts or datetime.utcnow()
        period = self._period_key(ts)

        if symbol not in self._period_start or self._period_start[symbol] != period:
            completed = self._current[symbol]
            self._period_start[symbol] = period
            self._current[symbol] = Candle(
                symbol=symbol,
                timeframe=self._timeframe,
                timestamp=period,
                open=price,
                high=price,
                low=price,
                close=price,
                volume=volume,
            )
            return completed

        candle = self._current[symbol]
        if candle:
            candle = Candle(
                symbol=candle.symbol,
                timeframe=candle.timeframe,
                timestamp=candle.timestamp,
                open=candle.open,
                high=max(candle.high, price),
                low=min(candle.low, price),
                close=price,
                volume=candle.volume + volume,
            )
            self._current[symbol] = candle
        return None


class MarketMonitorService:
    REST_FALLBACK_INTERVAL = 10
    REST_OPTIONS_SYNC_INTERVAL = 45
    AUTH_PAUSE_INTERVAL = 60
    WS_STALE_SECONDS = 30
    RATE_LIMIT_BACKOFF_SECONDS = 30

    def __init__(
        self,
        market_data: UpstoxMarketDataService,
        strategy_engine: StrategyEngine,
        alert_engine: AlertEngine | None = None,
        option_resolver: OptionResolverService | None = None,
        timeframe: str = "3m",
        db_session=None,
    ) -> None:
        self._settings = get_settings()
        self._market_data = market_data
        self._strategy_engine = strategy_engine
        self._option_resolver = option_resolver
        self._alert_engine = alert_engine
        self._timeframe = timeframe
        self._db_session = db_session
        self._aggregator = CandleAggregator(timeframe)
        self._option_aggregators: dict[str, CandleAggregator] = {}
        self._running = False
        self._latest_nifty: Decimal = Decimal("0")
        self._callbacks: list = []
        self._ws_feed = None
        self._poll_task: asyncio.Task | None = None
        self._last_ws_tick_at: datetime | None = None
        self._ws_tick_count = 0
        self._active_chart_timeframe: str | None = "1m"
        self._last_emitted_hist_time: dict[str, int] = {}
        self._auth_paused = False
        # In-memory chart cache — emit chart_tick on every WS tick without full DB reload.
        self._forming_1m: Candle | None = None
        self._curr_closed_1m: list[Candle] = []
        self._prev_candles_tf: list[Candle] = []
        self._hist_last_time: int = 0
        self._chart_cache_tf: str | None = None
        self._historical_reconcile_task: asyncio.Task | None = None
        self._last_order_sync_at: datetime | None = None
        self._rate_limit_until: datetime | None = None
        self._live_ltps: dict[str, Decimal] = {}
        self._cached_ce_pe: tuple[SelectedOption, SelectedOption] | None = None
        self._last_option_quote_at: datetime | None = None
        self._order_instrument_keys: list[str] = []
        from app.infrastructure.database.session import async_session_factory

        self._session_factory = async_session_factory

    def _instrument_key_matches(self, received: str, expected: str) -> bool:
        a = normalize_instrument_key(received).upper()
        b = normalize_instrument_key(expected).upper()
        if a == b:
            return True
        return a.startswith("NSE_INDEX|") and b.startswith("NSE_INDEX|") and "NIFTY" in a

    def _is_nifty_tick(self, instrument_key: str) -> bool:
        return self._instrument_key_matches(
            instrument_key, self._settings.nifty_instrument_key
        )

    def _sync_algo_timeframe(self, ts: datetime) -> str:
        """Switch aggregator + strategy per trade schedule; sticky 1m while morning trade runs."""
        sticky = self._strategy_engine.get_active_trade_timeframe()
        algo_tf = get_algo_timeframe(ts, active_trade_timeframe=sticky)
        if algo_tf != self._timeframe:
            logger.info("Algo timeframe: %s → %s", self._timeframe, algo_tf)
            self._timeframe = algo_tf
            self._strategy_engine._timeframe = algo_tf
            self._aggregator = CandleAggregator(algo_tf)
            self._option_aggregators = {}
            asyncio.create_task(self._sync_current_option_candles())
        return algo_tf

    async def _sync_current_option_candles(self) -> None:
        """Backfill ITM CE/PE candles so dual confirmation can see matching setups."""
        ce = self._strategy_engine._current_ce
        pe = self._strategy_engine._current_pe
        if not ce and not pe:
            return
        try:
            await sync_itm_option_candles(
                ce,
                pe,
                self._timeframe,
                self._market_data,
                self._strategy_engine._option_candle_repo,
            )
            # Force strategy to reload buffers after bulk DB sync.
            self._strategy_engine.invalidate_option_candle_buffer()
            await self._commit_db()
        except Exception as e:
            logger.debug("ITM option candle sync skipped: %s", e)

    def _candle_sync(self, repo: CandleRepository) -> CandleSyncService:
        underlying = getattr(self._strategy_engine, "_underlying", None)
        if underlying is not None:
            return CandleSyncService(
                repo,
                self._market_data,
                symbol=underlying.symbol,
                instrument_key=underlying.instrument_key,
            )
        return CandleSyncService(repo, self._market_data)

    @property
    def strategy_engine(self) -> StrategyEngine:
        return self._strategy_engine

    def on_update(self, callback) -> None:
        self._callbacks.append(callback)

    @property
    def ws_healthy(self) -> bool:
        return self._ws_feed is not None and not self._ws_stale()

    def _store_live_ltp(self, instrument_key: str, price: Decimal) -> None:
        self._live_ltps[normalize_instrument_key(instrument_key)] = price

    @staticmethod
    def _synthetic_instrument_key(instrument_key: str) -> bool:
        return is_synthetic_nifty_option_key(instrument_key)

    def _resolve_live_ltp(self, instrument_key: str) -> Decimal | None:
        norm = normalize_instrument_key(instrument_key)
        if norm in self._live_ltps:
            return self._live_ltps[norm]
        for key, ltp in self._live_ltps.items():
            if normalize_instrument_key(key) == norm:
                return ltp
        return None

    def _is_tracked_instrument(self, instrument_key: str) -> bool:
        norm = normalize_instrument_key(instrument_key)
        for key in self._instrument_keys():
            if normalize_instrument_key(key) == norm:
                return True
        return False

    async def on_ws_tick(self, tick: ParsedFeedTick, ts: datetime) -> None:
        instrument_key = normalize_instrument_key(tick.instrument_key)
        price = tick.ltp
        volume = tick.ltq
        minute_ohlc = tick.minute_ohlc
        self._store_live_ltp(instrument_key, price)

        if self._is_nifty_tick(instrument_key):
            self._last_ws_tick_at = ts
            self._ws_tick_count += 1
            self._latest_nifty = price
            self._sync_algo_timeframe(ts)
            try:
                from app.ml_data.spike_collector import observe_price_tick

                observe_price_tick(
                    instrument_key=instrument_key,
                    symbol="NIFTY",
                    price=price,
                    ts=ts,
                    volume=volume,
                    asset_kind="NIFTY",
                    nifty_ltp=price,
                )
            except Exception:
                logger.debug("ml_data nifty spike observe skipped", exc_info=True)
            completed = self._aggregator.update("NIFTY", price, volume, ts)
            if completed:
                await self._on_candle_close(completed)
            await self._emit_market_options(float(price), ts, source="websocket")
            asyncio.create_task(
                self._broadcast_chart_live(price, volume, minute_ohlc=minute_ohlc)
            )
            return

        if not self._is_tracked_instrument(instrument_key):
            return

        ce = self._strategy_engine._current_ce
        pe = self._strategy_engine._current_pe
        if ce and self._instrument_key_matches(instrument_key, ce.instrument_key):
            self._sync_algo_timeframe(ts)
            try:
                from app.ml_data.spike_collector import observe_price_tick

                observe_price_tick(
                    instrument_key=instrument_key,
                    symbol=ce.option_symbol,
                    price=price,
                    ts=ts,
                    volume=volume,
                    asset_kind="OPTION",
                    option_type="CE",
                    nifty_ltp=self._latest_nifty,
                )
            except Exception:
                logger.debug("ml_data CE spike observe skipped", exc_info=True)
            if pe:
                self._strategy_engine.update_option_premiums(price, pe.premium)
            elif self._strategy_engine._current_ce:
                self._strategy_engine._current_ce = replace(
                    self._strategy_engine._current_ce, premium=price
                )
            await self._emit_option_tick("CE", ce, price, ts)
            await self._emit_market_options(float(self._latest_nifty), ts, source="websocket")
            completed = self._option_aggregator(instrument_key).update(
                ce.option_symbol, price, volume, ts
            )
            if completed:
                signals, events = await self._strategy_engine.on_option_candle_close(
                    completed, "CE"
                )
                for event in events:
                    event.setup._event_type = event.event_type  # type: ignore[attr-defined]
                    await self._emit("trade_setup", event.setup)
                for signal in signals:
                    await self._emit("trade_signal", signal)
                await self._commit_db()
        elif pe and self._instrument_key_matches(instrument_key, pe.instrument_key):
            self._sync_algo_timeframe(ts)
            try:
                from app.ml_data.spike_collector import observe_price_tick

                observe_price_tick(
                    instrument_key=instrument_key,
                    symbol=pe.option_symbol,
                    price=price,
                    ts=ts,
                    volume=volume,
                    asset_kind="OPTION",
                    option_type="PE",
                    nifty_ltp=self._latest_nifty,
                )
            except Exception:
                logger.debug("ml_data PE spike observe skipped", exc_info=True)
            if ce:
                self._strategy_engine.update_option_premiums(ce.premium, price)
            elif self._strategy_engine._current_pe:
                self._strategy_engine._current_pe = replace(
                    self._strategy_engine._current_pe, premium=price
                )
            await self._emit_option_tick("PE", pe, price, ts)
            await self._emit_market_options(float(self._latest_nifty), ts, source="websocket")
            completed = self._option_aggregator(instrument_key).update(
                pe.option_symbol, price, volume, ts
            )
            if completed:
                signals, events = await self._strategy_engine.on_option_candle_close(
                    completed, "PE"
                )
                for event in events:
                    event.setup._event_type = event.event_type  # type: ignore[attr-defined]
                    await self._emit("trade_setup", event.setup)
                for signal in signals:
                    await self._emit("trade_signal", signal)
                await self._commit_db()
        elif self._latest_nifty > 0:
            await self._emit_market_options(float(self._latest_nifty), ts, source="websocket")

    async def on_ws_connect(self) -> None:
        logger.info("WebSocket connected — syncing 1m candles to DB")
        await self.sync_historical_1m()
        self._last_ws_tick_at = None
        try:
            quotes = await self._market_data.get_quote([self._settings.nifty_instrument_key])
            nifty_quote = resolve_quote(quotes, self._settings.nifty_instrument_key)
            if nifty_quote:
                self._latest_nifty = nifty_quote.ltp
                await self._refresh_itm_options(nifty_quote.ltp)
        except Exception as e:
            logger.debug("WS connect bootstrap quote failed: %s", e)
            if self._latest_nifty > 0:
                self._bootstrap_itm_options_offline(self._latest_nifty)
        await self._refresh_order_instrument_keys()
        if self._ws_feed:
            self._ws_feed.set_instruments(self._instrument_keys())
        async with self._session_factory() as session:
            await self._refresh_chart_cache(
                session, self._active_chart_timeframe or "1m"
            )

    def set_active_chart_timeframe(self, timeframe: str) -> None:
        self._active_chart_timeframe = timeframe
        self._last_emitted_hist_time.pop(timeframe, None)
        if self._chart_cache_tf != timeframe:
            self._chart_cache_tf = None

    def _schedule_delayed_historical_reconcile(self) -> None:
        """Wait 5s after new live candle, then refresh last N closed bars from broker."""
        if self._historical_reconcile_task and not self._historical_reconcile_task.done():
            self._historical_reconcile_task.cancel()
        self._historical_reconcile_task = asyncio.create_task(
            self._delayed_historical_reconcile()
        )

    async def _delayed_historical_reconcile(self) -> None:
        try:
            await asyncio.sleep(HISTORICAL_RECONCILE_DELAY_SEC)
            if not is_market_open_now():
                return

            tf = self._active_chart_timeframe or "1m"
            async with self._session_factory() as session:
                sync = self._candle_sync(CandleRepository(session))
                updated = await sync.reconcile_last_closed_from_broker(
                    tail=BROKER_RECONCILE_TAIL
                )
                await session.commit()
                await self._refresh_chart_cache(session, tf)
                if updated > 0:
                    await self._emit_reconciled_historical(session, tf, updated)
                else:
                    logger.warning(
                        "Historical reconcile matched 0/%d candles — chart_refresh skipped",
                        BROKER_RECONCILE_TAIL,
                    )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("Delayed historical reconcile failed: %s", e)

    async def _emit_reconciled_historical(
        self, session, timeframe: str, reconciled_count: int
    ) -> None:
        service = CandleService(CandleRepository(session), self._market_data)
        chart = await service.get_chart_split(self._settings.nifty_symbol, timeframe)
        tail = chart.historical[-BROKER_RECONCILE_TAIL:]
        if not tail:
            return

        candles = [
            service.completed_point_to_payload(point, chart.historical_last_time)
            for point in tail
        ]
        live_payload = (
            service.live_point_to_payload(chart.live, chart.historical_last_time)
            if chart.live
            else None
        )

        await self._emit(
            "chart_refresh",
            {
                "timeframe": timeframe,
                "historical_last_time": chart.historical_last_time,
                "boundary_index": chart.boundary_index,
                "reconciled_count": reconciled_count,
                "historical": {"candles": candles},
                "live": {"candle": live_payload},
            },
        )
        logger.info(
            "Historical reconcile pushed %d candles to chart (%s)",
            len(candles),
            timeframe,
        )

    async def _refresh_chart_cache(self, session, timeframe: str) -> None:
        repo = CandleRepository(session)
        service = CandleService(repo, self._market_data)
        dual = get_dual_chart_sessions()
        split, dual = await service._load_dual_split(self._settings.nifty_symbol, timeframe)
        chart = service._build_from_split(
            self._settings.nifty_symbol, timeframe, split, dual
        )
        self._forming_1m = (
            await repo.get_forming_candle(self._settings.nifty_symbol, BASE_TIMEFRAME)
            if dual.market_open
            else None
        )
        self._curr_closed_1m = await repo.get_closed_for_session(
            self._settings.nifty_symbol, BASE_TIMEFRAME, dual.current
        )
        self._prev_candles_tf = split.prev_candles
        self._hist_last_time = chart.historical_last_time
        self._chart_cache_tf = timeframe

    async def sync_historical_1m(self) -> None:
        async with self._session_factory() as session:
            sync = self._candle_sync(CandleRepository(session))
            await sync.sync_dual_session_1m()
            await session.commit()

    async def emit_forming_tick(self, timeframe: str) -> None:
        async with self._session_factory() as session:
            repo = CandleRepository(session)
            forming = await repo.get_forming_candle(
                self._settings.nifty_symbol, BASE_TIMEFRAME
            )
            if not forming:
                return
            service = CandleService(repo, self._market_data)
            chart = await service.get_chart_split(self._settings.nifty_symbol, timeframe)
            if not chart.live:
                return
            payload = service.live_point_to_payload(chart.live, chart.historical_last_time)
            payload["is_new"] = True
            await self._emit("chart_tick", {"timeframe": timeframe, "candle": payload})

    async def _chart_close_tick_payload(self, timeframe: str) -> dict | None:
        """Read forming OHLC from DB after tick (high/low derived from LTP stream)."""
        async with self._session_factory() as session:
            service = CandleService(CandleRepository(session), self._market_data)
            chart = await service.get_chart_split(self._settings.nifty_symbol, timeframe)
            if not chart.live:
                return None
            return service.live_close_tick_to_payload(
                chart.live, timeframe, chart.historical_last_time
            )

    async def _chart_live_payload(self, timeframe: str, *, is_new: bool = False) -> dict | None:
        async with self._session_factory() as session:
            service = CandleService(CandleRepository(session), self._market_data)
            chart = await service.get_chart_split(self._settings.nifty_symbol, timeframe)
            if not chart.live:
                return None
            payload = service.live_point_to_payload(chart.live, chart.historical_last_time)
            if is_new:
                payload["is_new"] = True
            return payload

    async def _broadcast_chart_live(
        self,
        price: Decimal,
        volume: int,
        *,
        minute_ohlc: MarketOhlcSnapshot | None = None,
    ) -> None:
        if not is_market_open_now():
            return

        tf = self._active_chart_timeframe or "1m"
        dual = get_dual_chart_sessions()

        async with self._session_factory() as session:
            repo = CandleRepository(session)
            sync = self._candle_sync(repo)
            service = CandleService(repo, self._market_data)

            if self._chart_cache_tf != tf or self._forming_1m is None:
                await self._refresh_chart_cache(session, tf)

            forming = self._forming_1m
            if forming and sync.is_period_complete(forming):
                try:
                    await sync.on_period_complete(price, volume, minute_ohlc=minute_ohlc)
                except UpstoxAPIError as e:
                    if is_rate_limited() or self._rate_limited() or e.status_code == 429:
                        logger.debug("Chart period roll deferred (rate limit)")
                    else:
                        raise
                await session.commit()
                await self._refresh_chart_cache(session, tf)

                chart = await service.get_chart_split(self._settings.nifty_symbol, tf)
                if chart.historical:
                    last = chart.historical[-1]
                    if last.time > self._last_emitted_hist_time.get(tf, 0):
                        self._last_emitted_hist_time[tf] = last.time
                        await self._emit(
                            "chart_candle",
                            {
                                "timeframe": tf,
                                "candle": service.completed_point_to_payload(
                                    last, chart.historical_last_time
                                ),
                            },
                        )
                new_live = await self._chart_live_payload(tf, is_new=True)
                if new_live:
                    await self._emit("chart_tick", {"timeframe": tf, "candle": new_live})
                self._schedule_delayed_historical_reconcile()
                return

            updated = await sync.on_live_tick(price, volume, minute_ohlc=minute_ohlc)
            await session.commit()

            if updated:
                self._forming_1m = updated
            elif self._forming_1m is None:
                await self._refresh_chart_cache(session, tf)

            tick = service.live_tick_payload_from_forming(
                forming_1m=self._forming_1m,
                timeframe=tf,
                historical_last_time=self._hist_last_time,
                curr_closed_1m_all=self._curr_closed_1m,
                prev_candles_tf=self._prev_candles_tf,
                dual=dual,
            )
            if tick:
                await self._emit("chart_tick", {"timeframe": tf, "candle": tick})

    async def _handle_upstox_error(self, e: Exception) -> None:
        if not isinstance(e, UpstoxAPIError) or not e.is_unauthorized:
            logger.error("Market poll error: %s", e)
            return

        from app.app_state import get_app_state

        state = get_app_state()
        recovered = False
        if state and state.token_service:
            async with self._session_factory() as session:
                state.token_service._session = session
                recovered = await state.token_service.recover_from_unauthorized()

        if recovered:
            self._auth_paused = False
            logger.info("Upstox token recovered after 401 — resuming market poll")
            return

        if not self._auth_paused:
            self._auth_paused = True
            logger.error(
                "Upstox token invalid — market poll paused. Re-login at /login to restore live data."
            )
            if self._ws_feed:
                await self._ws_feed.stop()
                self._ws_feed = None
            await self._emit("auth_lost", {"reason": "invalid_token"})

    def _poll_interval(self) -> float:
        if self._auth_paused:
            return float(self.AUTH_PAUSE_INTERVAL)
        return (
            self.REST_FALLBACK_INTERVAL
            if is_market_open_now()
            else self.REST_OPTIONS_SYNC_INTERVAL
        )

    async def start(self) -> None:
        self._running = True
        try:
            await self.sync_historical_1m()
        except Exception as e:
            await self._handle_upstox_error(e)
        live_mode = "websocket" if self._ws_feed else "rest"
        logger.info("Market monitor live_mode=%s (timeframe=%s)", live_mode, self._timeframe)
        while self._running:
            try:
                if self._auth_paused:
                    from app.app_state import get_app_state

                    state = get_app_state()
                    if state and state.token_service and state.token_service.is_authenticated:
                        self._auth_paused = False
                        logger.info("Upstox token restored — resuming market poll")
                    else:
                        await asyncio.sleep(self._poll_interval())
                        continue

                if is_market_open_now():
                    await self._poll_live_chart()
                    await self._sync_order_statuses_if_due()
                if self.ws_healthy:
                    await self._sync_options_rest()
            except Exception as e:
                await self._handle_upstox_error(e)
            await asyncio.sleep(self._poll_interval())

    async def stop(self) -> None:
        self._running = False
        if self._historical_reconcile_task and not self._historical_reconcile_task.done():
            self._historical_reconcile_task.cancel()
        if self._ws_feed:
            await self._ws_feed.stop()

    def _bootstrap_itm_options_offline(self, nifty_spot: Decimal) -> tuple[SelectedOption, SelectedOption]:
        """Last-resort CE/PE from spot with synthetic keys when REST is unavailable."""
        from app.container import create_services

        selector = create_services()["option_selector"]
        settings = self._settings
        expiry = self._get_expiry_code()

        ce_strike = selector.select_ce(nifty_spot, settings.default_ce_itm_depth)
        pe_strike = selector.select_pe(nifty_spot, settings.default_pe_itm_depth)

        ce_key = ""
        pe_key = ""
        if self._cached_ce_pe:
            cached_ce, cached_pe = self._cached_ce_pe
            if cached_ce.strike_price == ce_strike and not self._synthetic_instrument_key(
                cached_ce.instrument_key
            ):
                ce_key = cached_ce.instrument_key
            if cached_pe.strike_price == pe_strike and not self._synthetic_instrument_key(
                cached_pe.instrument_key
            ):
                pe_key = cached_pe.instrument_key

        ce_ltp = self._resolve_live_ltp(ce_key) if ce_key else None
        pe_ltp = self._resolve_live_ltp(pe_key) if pe_key else None

        ce, pe = selector.select_options(
            nifty_spot,
            settings.default_ce_itm_depth,
            settings.default_pe_itm_depth,
            expiry,
            ce_premium=ce_ltp or Decimal("0"),
            pe_premium=pe_ltp or Decimal("0"),
            ce_instrument_key=ce_key,
            pe_instrument_key=pe_key,
        )
        lot = settings.default_nifty_lot_size
        ce = replace(ce, lot_size=lot)
        pe = replace(pe, lot_size=lot)

        self._strategy_engine.set_options_sync(ce, pe)
        return ce, pe

    async def _bootstrap_itm_options(self, nifty_spot: Decimal) -> None:
        if is_rate_limited() or self._rate_limited():
            if self._cached_ce_pe:
                cached_ce, cached_pe = self._cached_ce_pe
                if not self._synthetic_instrument_key(cached_ce.instrument_key):
                    ce_ltp = self._resolve_live_ltp(cached_ce.instrument_key) or cached_ce.premium
                    pe_ltp = self._resolve_live_ltp(cached_pe.instrument_key) or cached_pe.premium
                    await self._strategy_engine.update_options(
                        nifty_spot=nifty_spot,
                        expiry=self._get_expiry_code(),
                        ce_premium=ce_ltp,
                        pe_premium=pe_ltp,
                        ce=replace(cached_ce, premium=ce_ltp),
                        pe=replace(cached_pe, premium=pe_ltp),
                    )
                    return
            self._bootstrap_itm_options_offline(nifty_spot)
            return

        selector_strikes_match = False
        if self._cached_ce_pe:
            from app.container import create_services

            selector = create_services()["option_selector"]
            settings = self._settings
            cached_ce, cached_pe = self._cached_ce_pe
            ce_strike = selector.select_ce(nifty_spot, settings.default_ce_itm_depth)
            pe_strike = selector.select_pe(nifty_spot, settings.default_pe_itm_depth)
            if (
                cached_ce.strike_price == ce_strike
                and cached_pe.strike_price == pe_strike
                and not self._synthetic_instrument_key(cached_ce.instrument_key)
            ):
                selector_strikes_match = True
                ce_ltp = self._resolve_live_ltp(cached_ce.instrument_key) or cached_ce.premium
                pe_ltp = self._resolve_live_ltp(cached_pe.instrument_key) or cached_pe.premium
                ce = replace(cached_ce, premium=ce_ltp)
                pe = replace(cached_pe, premium=pe_ltp)
                await self._strategy_engine.update_options(
                    nifty_spot=nifty_spot,
                    expiry=self._get_expiry_code(),
                    ce_premium=ce.premium,
                    pe_premium=pe.premium,
                    ce=ce,
                    pe=pe,
                )
                return

        if not self._option_resolver:
            from app.container import create_services

            self._option_resolver = create_services()["option_resolver"]
        try:
            ce, pe = await self._option_resolver.resolve_itm_from_contracts(nifty_spot)
            if not self._synthetic_instrument_key(ce.instrument_key):
                self._cached_ce_pe = (ce, pe)
                await self._strategy_engine.update_options(
                    nifty_spot=nifty_spot,
                    expiry=self._get_expiry_code(),
                    ce_premium=ce.premium,
                    pe_premium=pe.premium,
                    ce=ce,
                    pe=pe,
                )
                await self._sync_current_option_candles()
                await self._retry_pending_option_legs()
                return
        except Exception as e:
            from app.infrastructure.upstox.rate_limit import note_rate_limited_from_error

            note_rate_limited_from_error(e)
            logger.debug("Contract-based ITM bootstrap failed: %s", e)

        if not selector_strikes_match:
            self._bootstrap_itm_options_offline(nifty_spot)

    def _itm_strikes_current(self, nifty_spot: Decimal) -> bool:
        """True when cached CE/PE still match ITM strikes for this spot."""
        ce = self._strategy_engine._current_ce
        pe = self._strategy_engine._current_pe
        if not ce or not pe:
            return False
        if self._synthetic_instrument_key(ce.instrument_key) or self._synthetic_instrument_key(
            pe.instrument_key
        ):
            return False
        from app.container import create_services

        selector = create_services()["option_selector"]
        settings = self._settings
        want_ce = selector.select_ce(nifty_spot, settings.default_ce_itm_depth)
        want_pe = selector.select_pe(nifty_spot, settings.default_pe_itm_depth)
        return ce.strike_price == want_ce and pe.strike_price == want_pe

    def ensure_offline_options(self, nifty_spot: Decimal) -> bool:
        """Populate CE/PE from spot without REST. Returns True when options are set."""
        if nifty_spot <= 0:
            return False
        if not self._itm_strikes_current(nifty_spot):
            self._bootstrap_itm_options_offline(nifty_spot)
        return bool(self._strategy_engine._current_ce and self._strategy_engine._current_pe)

    async def _ensure_itm_options(self, nifty_spot: Decimal) -> None:
        if nifty_spot <= 0:
            return
        # Re-resolve when Nifty moves to a new ITM strike (dashboard cards + WS feed).
        if self._itm_strikes_current(nifty_spot):
            return

        logger.info(
            "ITM strike roll at Nifty %s (was CE %s / PE %s) — refreshing",
            nifty_spot,
            getattr(self._strategy_engine._current_ce, "strike_price", None),
            getattr(self._strategy_engine._current_pe, "strike_price", None),
        )

        if is_rate_limited() or self._rate_limited():
            self._bootstrap_itm_options_offline(nifty_spot)
            return

        if not is_rate_limited() and not self._rate_limited():
            try:
                await self._refresh_itm_options(nifty_spot)
                return
            except Exception as e:
                from app.infrastructure.upstox.rate_limit import note_rate_limited_from_error

                note_rate_limited_from_error(e)
                logger.debug("ITM refresh failed — bootstrap: %s", e)

        await self._bootstrap_itm_options(nifty_spot)

    async def _refresh_itm_options(self, nifty_spot: Decimal) -> tuple[Decimal, Decimal]:
        if not self._option_resolver:
            from app.container import create_services

            self._option_resolver = create_services()["option_resolver"]

        ce, pe = await self._option_resolver.resolve_itm_options(nifty_spot)
        self._cached_ce_pe = (ce, pe)
        await self._strategy_engine.update_options(
            nifty_spot=nifty_spot,
            expiry=self._get_expiry_code(),
            ce_premium=ce.premium,
            pe_premium=pe.premium,
            ce=ce,
            pe=pe,
        )
        await self._sync_current_option_candles()
        await self._retry_pending_option_legs()
        return ce.premium, pe.premium

    async def _retry_pending_option_legs(self) -> None:
        """If Nifty already confirmed, re-check ITM after option candle backfill/roll."""
        from app.core.domain.enums import Direction

        state = self._strategy_engine.get_state()
        signals = []
        if state.nifty_ce_confirmed:
            signal = await self._strategy_engine._sync_option_leg_after_nifty(Direction.CE)
            if signal:
                signals.append(signal)
        if state.nifty_pe_confirmed:
            signal = await self._strategy_engine._sync_option_leg_after_nifty(Direction.PE)
            if signal:
                signals.append(signal)
        for signal in signals:
            await self._emit("trade_signal", signal)

    def _option_live_premium(self, opt: SelectedOption | None) -> float | None:
        if not opt:
            return None
        live = self._resolve_live_ltp(opt.instrument_key)
        if live is not None and live > 0:
            return float(live)
        if opt.premium and opt.premium > 0:
            return float(opt.premium)
        return None

    def _has_live_option_premiums(self) -> bool:
        """True only when CE/PE LTPs are in the WS tick cache (not static REST placeholders)."""
        ce = self._strategy_engine._current_ce
        pe = self._strategy_engine._current_pe
        if not ce or not pe:
            return False
        ce_live = self._resolve_live_ltp(ce.instrument_key)
        pe_live = self._resolve_live_ltp(pe.instrument_key)
        return ce_live is not None and ce_live > 0 and pe_live is not None and pe_live > 0

    async def _refresh_option_quotes(self) -> None:
        ce = self._strategy_engine._current_ce
        pe = self._strategy_engine._current_pe
        if not ce or not pe:
            return
        if self._synthetic_instrument_key(ce.instrument_key):
            return
        if is_rate_limited() or self._rate_limited():
            return

        now = datetime.utcnow()
        if (
            self._last_option_quote_at
            and (now - self._last_option_quote_at).total_seconds() < 30
        ):
            return
        self._last_option_quote_at = now

        try:
            quotes = await self._market_data.get_quote(
                [ce.instrument_key, pe.instrument_key]
            )
        except Exception as e:
            from app.infrastructure.upstox.rate_limit import note_rate_limited_from_error

            note_rate_limited_from_error(e)
            logger.debug("Option quote refresh skipped: %s", e)
            return

        ce_q = resolve_quote(quotes, ce.instrument_key)
        pe_q = resolve_quote(quotes, pe.instrument_key)
        if ce_q:
            self._store_live_ltp(ce.instrument_key, ce_q.ltp)
        if pe_q:
            self._store_live_ltp(pe.instrument_key, pe_q.ltp)
        if ce_q or pe_q:
            self._strategy_engine.update_option_premiums(
                ce_q.ltp if ce_q else ce.premium,
                pe_q.ltp if pe_q else pe.premium,
            )
            if self._latest_nifty > 0:
                emit_ts = datetime.utcnow()
                if ce_q and ce:
                    await self._emit_option_tick("CE", ce, ce_q.ltp, emit_ts, source="rest")
                if pe_q and pe:
                    await self._emit_option_tick("PE", pe, pe_q.ltp, emit_ts, source="rest")
                await self._emit_market_options(
                    float(self._latest_nifty), emit_ts, source="rest"
                )

    async def _sync_order_statuses_if_due(self) -> None:
        now = datetime.utcnow()
        if (
            self._last_order_sync_at
            and (now - self._last_order_sync_at).total_seconds() < 45
        ):
            return
        self._last_order_sync_at = now

        from app.api.websocket import market_ws
        from app.services.order_status_sync import sync_open_executions

        try:
            async with self._session_factory() as session:
                try:
                    updated_rows = await sync_open_executions(session)
                    if not updated_rows:
                        return
                    await session.commit()
                except Exception:
                    await session.rollback()
                    raise
                for item in updated_rows:
                    await market_ws.broadcast_market(
                        {"event": "order_update", "data": item.model_dump(mode="json")}
                    )
        except Exception as e:
            logger.debug("Background order sync skipped: %s", e)

    async def refresh_live_subscriptions(self) -> None:
        """Re-subscribe WS feed to include new open-order instruments."""
        await self._refresh_order_instrument_keys()
        if self._ws_feed:
            self._ws_feed.set_instruments(self._instrument_keys())

    async def _refresh_order_instrument_keys(self) -> None:
        from sqlalchemy import select

        from app.infrastructure.database.models import TradeExecutionModel
        from app.services.order_status_sync import TERMINAL_STATUSES

        try:
            async with self._session_factory() as session:
                result = await session.execute(
                    select(TradeExecutionModel.instrument_key).where(
                        TradeExecutionModel.instrument_key.isnot(None),
                        TradeExecutionModel.status.notin_(list(TERMINAL_STATUSES)),
                    )
                )
                keys = [
                    normalize_instrument_key(k)
                    for k in result.scalars().all()
                    if k
                ]
            self._order_instrument_keys = list(dict.fromkeys(keys))
        except Exception as e:
            logger.debug("Order instrument keys refresh failed: %s", e)

    async def _sync_options_rest(self) -> None:
        await self._refresh_order_instrument_keys()
        instrument_keys = self._instrument_keys()
        if self._ws_feed:
            self._ws_feed.set_instruments(instrument_keys)

        if is_rate_limited() or self._rate_limited():
            return

        # WS streams NIFTY + options when subscribed — skip duplicate full REST batch
        # only when both CE and PE premiums are already live.
        if self.ws_healthy and self._has_live_option_premiums():
            return

        if self.ws_healthy:
            await self._refresh_option_quotes()
            return

        if len(instrument_keys) <= 1:
            return

        quotes = await self._market_data.get_quote(instrument_keys)
        ce_key = self._strategy_engine._current_ce.instrument_key if self._strategy_engine._current_ce else ""
        pe_key = self._strategy_engine._current_pe.instrument_key if self._strategy_engine._current_pe else ""
        nifty_quote = resolve_quote(quotes, self._settings.nifty_instrument_key)
        if not nifty_quote:
            return

        self._latest_nifty = nifty_quote.ltp
        self._store_live_ltp(self._settings.nifty_instrument_key, nifty_quote.ltp)

        for key in instrument_keys:
            quote = resolve_quote(quotes, key)
            if quote:
                self._store_live_ltp(key, quote.ltp)

        ce_q = resolve_quote(quotes, ce_key) if ce_key else None
        pe_q = resolve_quote(quotes, pe_key) if pe_key else None
        if ce_q or pe_q:
            self._strategy_engine.update_option_premiums(
                ce_q.ltp if ce_q else self._strategy_engine._current_ce.premium if self._strategy_engine._current_ce else Decimal("0"),
                pe_q.ltp if pe_q else self._strategy_engine._current_pe.premium if self._strategy_engine._current_pe else Decimal("0"),
            )

        await self._emit_market_options(
            float(nifty_quote.ltp),
            datetime.utcnow(),
            source="rest" if not self.ws_healthy else "websocket",
        )

    async def _emit_option_tick(
        self,
        direction: str,
        opt: SelectedOption,
        premium: Decimal,
        ts: datetime,
        *,
        source: str = "websocket",
    ) -> None:
        """Lightweight per-option tick (mirrors chart_tick for NIFTY)."""
        await self._emit(
            "option_tick",
            {
                "direction": direction,
                "instrument_key": opt.instrument_key,
                "premium": float(premium),
                "symbol": opt.option_symbol,
                "strike": float(opt.strike_price),
                "timestamp": ts.isoformat(),
                "source": source,
            },
        )

    async def _emit_market_options(
        self,
        nifty: float,
        ts: datetime,
        *,
        source: str = "websocket",
    ) -> None:
        if nifty > 0:
            await self._ensure_itm_options(Decimal(str(nifty)))

        ce = self._strategy_engine._current_ce
        pe = self._strategy_engine._current_pe

        if self._ws_feed and ce and pe:
            self._ws_feed.set_instruments(self._instrument_keys())

        if self._option_live_premium(ce) is None or self._option_live_premium(pe) is None:
            if not is_rate_limited() and not self._rate_limited():
                await self._refresh_option_quotes()
            ce = self._strategy_engine._current_ce
            pe = self._strategy_engine._current_pe

        nifty_norm = normalize_instrument_key(self._settings.nifty_instrument_key)
        option_ltps = {
            key: float(ltp)
            for key, ltp in self._live_ltps.items()
            if key != nifty_norm
        }

        await self._emit(
            "market_update",
            {
                "nifty": nifty,
                "ce_premium": self._option_live_premium(ce),
                "pe_premium": self._option_live_premium(pe),
                "ce_strike": float(ce.strike_price) if ce else None,
                "pe_strike": float(pe.strike_price) if pe else None,
                "ce_symbol": ce.option_symbol if ce else None,
                "pe_symbol": pe.option_symbol if pe else None,
                "ce_instrument_key": ce.instrument_key if ce else None,
                "pe_instrument_key": pe.instrument_key if pe else None,
                "option_ltps": option_ltps,
                "timestamp": ts.isoformat(),
                "source": source,
            },
        )

    def _rate_limited(self) -> bool:
        if is_rate_limited():
            return True
        return (
            self._rate_limit_until is not None
            and datetime.utcnow() < self._rate_limit_until
        )

    async def _poll_live_chart(self) -> None:
        ts = datetime.utcnow()

        if self.ws_healthy and self._latest_nifty > 0:
            await self._emit_market_options(float(self._latest_nifty), ts, source="websocket")
            return

        if self._rate_limited():
            if self._latest_nifty > 0:
                await self._emit_market_options(float(self._latest_nifty), ts, source="cached")
            return

        instrument_keys = self._instrument_keys()
        try:
            quotes = await self._market_data.get_quote(instrument_keys)
        except UpstoxAPIError as e:
            if e.status_code == 429:
                mark_rate_limited()
                self._rate_limit_until = datetime.utcnow() + timedelta(
                    seconds=seconds_until_retry() or self.RATE_LIMIT_BACKOFF_SECONDS
                )
                logger.warning(
                    "Upstox rate limit — backing off %ds, using cached NIFTY if available",
                    self.RATE_LIMIT_BACKOFF_SECONDS,
                )
                if self._latest_nifty > 0:
                    await self._emit_market_options(float(self._latest_nifty), ts, source="cached")
                return
            raise

        nifty_quote = resolve_quote(quotes, self._settings.nifty_instrument_key)
        if not nifty_quote:
            if self._latest_nifty > 0:
                await self._emit_market_options(float(self._latest_nifty), ts, source="cached")
            return

        self._latest_nifty = nifty_quote.ltp
        if not self._strategy_engine._current_ce or not self._strategy_engine._current_pe:
            await self._refresh_itm_options(nifty_quote.ltp)
            instrument_keys = self._instrument_keys()

        if self._ws_feed:
            self._ws_feed.set_instruments(instrument_keys)

        if not self._ws_feed or self._ws_stale():
            self._sync_algo_timeframe(ts)
            completed = self._aggregator.update("NIFTY", nifty_quote.ltp, nifty_quote.volume, ts)
            if completed:
                await self._on_candle_close(completed)
            await self._broadcast_chart_live(nifty_quote.ltp, nifty_quote.volume)

        await self._emit_market_options(float(nifty_quote.ltp), ts, source="rest")

    def _instrument_keys(self) -> list[str]:
        keys = [self._settings.nifty_instrument_key]
        if self._strategy_engine._current_ce:
            keys.append(self._strategy_engine._current_ce.instrument_key)
        if self._strategy_engine._current_pe:
            keys.append(self._strategy_engine._current_pe.instrument_key)
        keys.extend(self._order_instrument_keys)
        return filter_api_instrument_keys(keys)

    def _ws_stale(self) -> bool:
        if not self._last_ws_tick_at:
            return True
        return (datetime.utcnow() - self._last_ws_tick_at).total_seconds() > self.WS_STALE_SECONDS

    async def _on_candle_close(self, candle: Candle) -> None:
        signals, events = await self._strategy_engine.on_nifty_candle_close(candle)
        reconcile_events, reconcile_signals = await self._reconcile_confirmed_setups(
            candle.timeframe
        )
        events.extend(reconcile_events)
        signals.extend(reconcile_signals)

        await self._emit("candle_close", {
            "symbol": candle.symbol,
            "timeframe": candle.timeframe,
            "close": float(candle.close),
            "timestamp": candle.timestamp.isoformat(),
        })
        for event in events:
            event.setup._event_type = event.event_type  # type: ignore[attr-defined]
            await self._emit("trade_setup", event.setup)
            if event.event_type == "setup_confirmed" and self._alert_engine:
                await self._alert_engine.process_breakout(event.setup)
        for signal in signals:
            await self._emit("trade_signal", signal)
        await self._commit_db()

    async def _reconcile_confirmed_setups(self, timeframe: str) -> tuple[list, list]:
        from app.core.domain.enums import Direction
        from app.infrastructure.database.repositories.candle_repository import CandleRepository
        from app.infrastructure.database.repositories.trade_repository import TradeSetupRepository
        from app.services.setup_scanner import reconcile_pending_setups
        from app.services.strategy_engine import StrategyEvent

        if self._db_session is None:
            return [], []

        candle_service = CandleService(CandleRepository(self._db_session), self._market_data)
        candles = await candle_service.get_candles(self._settings.nifty_symbol, timeframe)
        setup_repo = TradeSetupRepository(self._db_session)
        confirmed = await reconcile_pending_setups(setup_repo, candles, timeframe)
        events: list = []
        signals: list = []
        for setup in confirmed:
            events.append(StrategyEvent("setup_confirmed", setup))
            if setup.direction.value == "CE":
                self._strategy_engine._state.nifty_ce_setup = setup
                self._strategy_engine._state.nifty_ce_confirmed = True
                signal = await self._strategy_engine._sync_option_leg_after_nifty(
                    Direction.CE
                )
            else:
                self._strategy_engine._state.nifty_pe_setup = setup
                self._strategy_engine._state.nifty_pe_confirmed = True
                signal = await self._strategy_engine._sync_option_leg_after_nifty(
                    Direction.PE
                )
            if signal:
                signals.append(signal)
        return events, signals

    async def _commit_db(self) -> None:
        if self._db_session is None:
            return
        try:
            await self._db_session.commit()
        except Exception:
            logger.exception("DB commit failed — rolling back shared session")
            try:
                await self._db_session.rollback()
            except Exception:
                logger.exception("DB rollback failed after commit error")
            raise

    async def _emit(self, event_type: str, data) -> None:
        for cb in self._callbacks:
            try:
                await cb(event_type, data)
            except Exception as e:
                logger.error("Callback error for %s: %s", event_type, e)

    def _get_expiry_code(self) -> str:
        now = datetime.utcnow()
        months = "JANFEBMARAPRMAYJUNJULAUGSEPOCTNOVDEC"
        month_code = months[now.month * 3 - 3: now.month * 3]
        return f"{now.year % 100:02d}{month_code}"

    @property
    def latest_nifty(self) -> Decimal:
        return self._latest_nifty
