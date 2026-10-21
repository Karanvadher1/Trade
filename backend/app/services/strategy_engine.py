import logging
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app.config import get_settings
from app.core.domain.entities.candle import Candle, OptionCandle
from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import AssetType, Direction, SetupStatus, SignalStatus
from app.core.domain.underlying import Underlying
from app.core.interfaces.repositories import (
    ICandleRepository,
    IOptionCandleRepository,
    ITradeSetupRepository,
    ITradeSignalRepository,
)
from app.core.interfaces.strategy import SignalContext
from app.services.option_selector import OptionSelectorService, SelectedOption
from app.services.support_resistance import SupportResistanceEngine
from app.services.strategy_timeframe import MORNING_ALGO_TF, get_algo_timeframe
from app.services.underlying_registry import get_underlying_registry
from app.strategy.candle_analyzer import CandleAnalyzer
from app.strategy.ce_strategy import CEConfirmationChecker, CESetupDetector
from app.strategy.pe_strategy import PEConfirmationChecker, PESetupDetector
from app.services.setup_origin import strategy_nifty_setup
from app.services.setup_scanner import latest_setup_per_direction, scan_session_confirmed_setups
from app.strategy.signal_scorer import SignalScorer

logger = logging.getLogger(__name__)


def _as_utc_naive(dt: datetime) -> datetime:
    """Normalize DB/aware timestamps for safe compare with utcnow()."""
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


@dataclass
class StrategyEvent:
    event_type: str
    setup: TradeSetup


@dataclass
class StrategyState:
    nifty_ce_setup: TradeSetup | None = None
    nifty_pe_setup: TradeSetup | None = None
    option_ce_setup: TradeSetup | None = None
    option_pe_setup: TradeSetup | None = None
    nifty_ce_confirmed: bool = False
    nifty_pe_confirmed: bool = False
    pending_signals: list[TradeSignal] = field(default_factory=list)


class StrategyEngine:
    SETUP_EXPIRY_MINUTES = 120  # pending setup waits for breakout (noon→~14:00 cases)

    # Pairing window for adopting a confirmed option breakout from candle history.
    # Option may break while NIFTY is still pending (after setup detected).
    # Not the auto-buy miss-retry window (that is auto_buy_retry_window_minutes).
    OPTION_ADOPT_MAX_MINUTES_AFTER = 30
    OPTION_ADOPT_MAX_MINUTES_BEFORE_DETECT = 3

    def __init__(
        self,
        candle_repo: ICandleRepository,
        option_candle_repo: IOptionCandleRepository,
        setup_repo: ITradeSetupRepository,
        signal_repo: ITradeSignalRepository,
        sr_engine: SupportResistanceEngine,
        option_selector: OptionSelectorService,
        timeframe: str = "3m",
        ce_itm_depth: int = 1,
        pe_itm_depth: int = 1,
        underlying: Underlying | None = None,
    ) -> None:
        settings = get_settings()
        self._candle_repo = candle_repo
        self._option_candle_repo = option_candle_repo
        self._setup_repo = setup_repo
        self._signal_repo = signal_repo
        self._sr_engine = sr_engine
        self._option_selector = option_selector
        self._timeframe = timeframe
        self._ce_itm_depth = ce_itm_depth
        self._pe_itm_depth = pe_itm_depth
        self._underlying = underlying or get_underlying_registry().primary()
        self._symbol = self._underlying.symbol
        self._buffer_size = max(50, settings.strategy_candle_buffer_size)
        self._sr_recompute_every = max(1, settings.sr_recompute_every_bars)

        self._analyzer = CandleAnalyzer()
        self._ce_detector = CESetupDetector(self._analyzer)
        self._pe_detector = PESetupDetector(self._analyzer)
        self._ce_checker = CEConfirmationChecker(self._analyzer)
        self._pe_checker = PEConfirmationChecker(self._analyzer)
        self._scorer = SignalScorer()
        self._state = StrategyState()
        self._ce_trade_tf: str | None = None
        self._pe_trade_tf: str | None = None
        self._current_ce: SelectedOption | None = None
        self._current_pe: SelectedOption | None = None
        self._sr_levels = []
        self._candle_buffer: list[Candle] = []
        self._option_candle_buffers: dict[str, list[Candle]] = {}
        self._sr_bars_since_recompute = 0

    def _lock_trade_timeframe(self, direction: Direction) -> None:
        """Pin calculation TF when a pipeline starts (1m morning trades stay 1m after 10:30)."""
        if direction == Direction.CE and not self._ce_trade_tf:
            self._ce_trade_tf = self._timeframe
        elif direction == Direction.PE and not self._pe_trade_tf:
            self._pe_trade_tf = self._timeframe

    def get_active_trade_timeframe(self, ts: datetime | None = None) -> str | None:
        """Return sticky TF while CE/PE trade pipeline is in progress."""
        # An unfinished morning pipeline must not hold the strategy on 1m after
        # the 10:30 cutoff; otherwise afternoon 3m candles are never evaluated.
        scheduled_tf = get_algo_timeframe(ts)
        locks: list[str] = []
        if self._state.nifty_ce_setup or self._state.option_ce_setup:
            if self._ce_trade_tf and (
                self._ce_trade_tf != MORNING_ALGO_TF
                or scheduled_tf == MORNING_ALGO_TF
            ):
                locks.append(self._ce_trade_tf)
        if self._state.nifty_pe_setup or self._state.option_pe_setup:
            if self._pe_trade_tf and (
                self._pe_trade_tf != MORNING_ALGO_TF
                or scheduled_tf == MORNING_ALGO_TF
            ):
                locks.append(self._pe_trade_tf)
        if not locks:
            return None
        if "1m" in locks:
            return "1m"
        return locks[0]

    async def hydrate_from_db(self) -> None:
        """Restore NIFTY + option setup state after process restart (uvicorn --reload)."""
        setups = await self._setup_repo.get_active_setups(self._timeframe)
        for setup in setups:
            if strategy_nifty_setup(setup):
                if setup.direction == Direction.CE:
                    self._state.nifty_ce_setup = setup
                    self._state.nifty_ce_confirmed = setup.status == SetupStatus.CONFIRMED
                    if setup.status in (SetupStatus.PENDING, SetupStatus.CONFIRMED):
                        self._lock_trade_timeframe(Direction.CE)
                elif setup.direction == Direction.PE:
                    self._state.nifty_pe_setup = setup
                    self._state.nifty_pe_confirmed = setup.status == SetupStatus.CONFIRMED
                    if setup.status in (SetupStatus.PENDING, SetupStatus.CONFIRMED):
                        self._lock_trade_timeframe(Direction.PE)
            elif setup.asset_type == AssetType.OPTION:
                if setup.direction == Direction.CE:
                    self._state.option_ce_setup = setup
                    if setup.status in (SetupStatus.PENDING, SetupStatus.CONFIRMED):
                        self._lock_trade_timeframe(Direction.CE)
                elif setup.direction == Direction.PE:
                    self._state.option_pe_setup = setup
                    if setup.status in (SetupStatus.PENDING, SetupStatus.CONFIRMED):
                        self._lock_trade_timeframe(Direction.PE)
        logger.info(
            "Strategy hydrated: NIFTY CE=%s PE=%s | option CE=%s PE=%s (tf=%s)",
            self._state.nifty_ce_setup.status.value if self._state.nifty_ce_setup else None,
            self._state.nifty_pe_setup.status.value if self._state.nifty_pe_setup else None,
            self._state.option_ce_setup.status.value if self._state.option_ce_setup else None,
            self._state.option_pe_setup.status.value if self._state.option_pe_setup else None,
            self._timeframe,
        )

    async def update_options(
        self,
        nifty_spot: Decimal,
        expiry: str,
        ce_premium: Decimal,
        pe_premium: Decimal,
        *,
        ce: SelectedOption | None = None,
        pe: SelectedOption | None = None,
    ) -> None:
        if ce is not None and pe is not None:
            await self._apply_option_selection(ce, pe)
            return
        selected_ce, selected_pe = self._option_selector.select_options(
            nifty_spot=nifty_spot,
            ce_depth=self._ce_itm_depth,
            pe_depth=self._pe_itm_depth,
            expiry=expiry,
            ce_premium=ce_premium,
            pe_premium=pe_premium,
        )
        await self._apply_option_selection(selected_ce, selected_pe)

    def set_options_sync(self, ce: SelectedOption, pe: SelectedOption) -> None:
        """Update CE/PE without DB I/O (offline/sync callers)."""
        prev_ce_key = self._current_ce.instrument_key if self._current_ce else None
        prev_pe_key = self._current_pe.instrument_key if self._current_pe else None
        self._current_ce = ce
        self._current_pe = pe
        if prev_ce_key and ce.instrument_key != prev_ce_key:
            self._state.option_ce_setup = None
            self.invalidate_option_candle_buffer(prev_ce_key)
            logger.info("CE option setup cleared in memory — ITM CE strike changed")
        if prev_pe_key and pe.instrument_key != prev_pe_key:
            self._state.option_pe_setup = None
            self.invalidate_option_candle_buffer(prev_pe_key)
            logger.info("PE option setup cleared in memory — ITM PE strike changed")

    async def _apply_option_selection(
        self, ce: SelectedOption, pe: SelectedOption
    ) -> None:
        prev_ce_key = self._current_ce.instrument_key if self._current_ce else None
        prev_pe_key = self._current_pe.instrument_key if self._current_pe else None
        self._current_ce = ce
        self._current_pe = pe
        if prev_ce_key and ce.instrument_key != prev_ce_key:
            self.invalidate_option_candle_buffer(prev_ce_key)
            await self._invalidate_option_setup(Direction.CE, reason="ITM CE strike changed")
        if prev_pe_key and pe.instrument_key != prev_pe_key:
            self.invalidate_option_candle_buffer(prev_pe_key)
            await self._invalidate_option_setup(Direction.PE, reason="ITM PE strike changed")

    async def _invalidate_option_setup(self, direction: Direction, *, reason: str) -> None:
        if direction == Direction.CE:
            setup = self._state.option_ce_setup
            if not setup:
                return
            setup.invalidate()
            await self._setup_repo.update(setup)
            self._state.option_ce_setup = None
            logger.info("CE option setup invalidated: %s", reason)
        else:
            setup = self._state.option_pe_setup
            if not setup:
                return
            setup.invalidate()
            await self._setup_repo.update(setup)
            self._state.option_pe_setup = None
            logger.info("PE option setup invalidated: %s", reason)

    def clear_expired_setup(self, setup: TradeSetup) -> None:
        if setup.asset_type == AssetType.NIFTY:
            if setup.direction == Direction.CE and self._state.nifty_ce_setup:
                if self._state.nifty_ce_setup.id == setup.id:
                    self._reset_state_for_direction(Direction.CE)
            elif setup.direction == Direction.PE and self._state.nifty_pe_setup:
                if self._state.nifty_pe_setup.id == setup.id:
                    self._reset_state_for_direction(Direction.PE)
        elif setup.asset_type == AssetType.OPTION:
            if setup.direction == Direction.CE and self._state.option_ce_setup:
                if self._state.option_ce_setup.id == setup.id:
                    self._state.option_ce_setup = None
            elif setup.direction == Direction.PE and self._state.option_pe_setup:
                if self._state.option_pe_setup.id == setup.id:
                    self._state.option_pe_setup = None

    def reset_morning_pipelines(self) -> None:
        """Release incomplete 1m CE/PE pipelines at the afternoon cutoff."""
        if self._ce_trade_tf == MORNING_ALGO_TF:
            self._reset_state_for_direction(Direction.CE)
        if self._pe_trade_tf == MORNING_ALGO_TF:
            self._reset_state_for_direction(Direction.PE)

    def reset_timeframe_buffers(self) -> None:
        """Discard candles collected at the previous strategy timeframe."""
        self._candle_buffer.clear()
        self.invalidate_option_candle_buffer()

    def update_option_premiums(self, ce_premium: Decimal, pe_premium: Decimal) -> None:
        if self._current_ce:
            self._current_ce = replace(self._current_ce, premium=ce_premium)
        if self._current_pe:
            self._current_pe = replace(self._current_pe, premium=pe_premium)

    def _append_candle_buffer(
        self, buffer: list[Candle], candle: Candle
    ) -> list[Candle]:
        """Merge closed candle into rolling window (replace same timestamp if present)."""
        if buffer and buffer[-1].timestamp == candle.timestamp:
            buffer[-1] = candle
        else:
            buffer.append(candle)
        if len(buffer) > self._buffer_size:
            del buffer[: len(buffer) - self._buffer_size]
        return buffer

    async def _underlying_candles_after_close(self, candle: Candle) -> list[Candle]:
        await self._candle_repo.save_candle(candle)
        if not self._candle_buffer:
            self._candle_buffer = await self._candle_repo.get_candles(
                candle.symbol or self._symbol,
                self._timeframe,
                limit=self._buffer_size,
            )
        self._append_candle_buffer(self._candle_buffer, candle)
        return self._candle_buffer

    async def _maybe_recompute_sr(self, candles: list[Candle], *, force: bool = False) -> None:
        self._sr_bars_since_recompute += 1
        if not (
            force or not self._sr_levels or self._sr_bars_since_recompute >= self._sr_recompute_every
        ):
            return
        # Prefer versioned persisted global levels (no look-ahead); fall back to swing lookback.
        persisted = await self._load_persisted_sr_levels()
        if persisted:
            self._sr_levels = persisted
        else:
            from app.core.domain.enums import LevelScope

            self._sr_levels = self._sr_engine.compute_levels(
                candles, scope=LevelScope.GLOBAL
            )
        self._sr_bars_since_recompute = 0

    async def _load_persisted_sr_levels(self) -> list:
        repo = getattr(self._sr_engine, "_repository", None)
        if repo is None or not hasattr(repo, "get_levels_as_of"):
            return []
        # Skip unittest MagicMock auto-attributes
        if type(repo).__module__.startswith("unittest"):
            return []
        try:
            return await repo.get_levels_as_of(self._symbol, datetime.utcnow(), scope="global")
        except Exception:
            logger.debug("Persisted S/R load failed; using lookback compute", exc_info=True)
            return []

    async def _last_closed_5m(self) -> tuple[Decimal | None, datetime | None]:
        """Last completed confirmation bar close (aggregates 1m → configured TF)."""
        try:
            from app.services.candle_service import TIMEFRAME_MINUTES, aggregate_candles
            from app.services.market_session import get_dual_chart_sessions

            tf = get_settings().sr_confirmation_timeframe
            minutes = TIMEFRAME_MINUTES.get(tf, 5)
            rows = await self._candle_repo.get_last_closed_candles(
                self._symbol, "1m", limit=max(minutes * 3, 15)
            )
            if not rows:
                return None, None
            sessions = get_dual_chart_sessions()
            session = sessions.current
            agg = aggregate_candles(rows, minutes, tf, session)
            if len(agg) < 2:
                # Need a completed prior bucket; single forming-ish bucket is unreliable
                if len(agg) == 1:
                    return agg[-1].close, agg[-1].timestamp
                return None, None
            # Last fully completed aggregate is the previous bucket if still forming
            completed = agg[-2] if len(agg) >= 2 else agg[-1]
            return completed.close, completed.timestamp
        except Exception:
            return None, None

    async def on_nifty_candle_close(
        self, candle: Candle
    ) -> tuple[list[TradeSignal], list[StrategyEvent]]:
        candles = await self._underlying_candles_after_close(candle)
        await self._maybe_recompute_sr(candles, force=not self._sr_levels)

        signals: list[TradeSignal] = []
        events: list[StrategyEvent] = []

        ce_signal, ce_events = await self._process_ce_strategy(candles, candle)
        events.extend(ce_events)
        if ce_signal:
            signals.append(ce_signal)

        pe_signal, pe_events = await self._process_pe_strategy(candles, candle)
        events.extend(pe_events)
        if pe_signal:
            signals.append(pe_signal)

        return signals, events

    async def on_option_candle_close(
        self, candle: Candle, option_type: str
    ) -> tuple[list[TradeSignal], list[StrategyEvent]]:
        """Trade is calculated only after option breakout confirms on a closed candle."""
        signals: list[TradeSignal] = []
        events: list[StrategyEvent] = []

        if option_type == "CE" and self._current_ce:
            ce_signal, _ = await self._process_option_ce_strategy(candle)
            if ce_signal:
                signals.append(ce_signal)
        elif option_type == "PE" and self._current_pe:
            pe_signal, _ = await self._process_option_pe_strategy(candle)
            if pe_signal:
                signals.append(pe_signal)

        return signals, events

    def _to_option_candle(self, candle: Candle, selected: SelectedOption) -> OptionCandle:
        return OptionCandle(
            instrument_key=selected.instrument_key,
            option_symbol=selected.option_symbol,
            option_type=selected.option_type,
            strike_price=selected.strike_price,
            timeframe=candle.timeframe,
            timestamp=candle.timestamp,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            volume=candle.volume,
        )

    def _option_rows_to_candles(
        self, selected: SelectedOption, opt_candles: list[OptionCandle]
    ) -> list[Candle]:
        return [
            Candle(
                symbol=selected.option_symbol,
                timeframe=c.timeframe,
                timestamp=c.timestamp,
                open=c.open,
                high=c.high,
                low=c.low,
                close=c.close,
                volume=c.volume,
            )
            for c in opt_candles
        ]

    async def _load_option_candles(self, selected: SelectedOption) -> list[Candle]:
        key = selected.instrument_key
        buffered = self._option_candle_buffers.get(key)
        # Empty list means cold/miss after ITM resolve — reload from DB.
        if buffered:
            return buffered
        opt_candles = await self._option_candle_repo.get_candles(
            key, self._timeframe, limit=self._buffer_size
        )
        converted = self._option_rows_to_candles(selected, opt_candles)
        self._option_candle_buffers[key] = converted
        return converted

    async def _save_and_buffer_option_candle(
        self, last_candle: Candle, selected: SelectedOption
    ) -> list[Candle]:
        option_candle = self._to_option_candle(last_candle, selected)
        await self._option_candle_repo.save_candle(option_candle)
        as_candle = Candle(
            symbol=selected.option_symbol,
            timeframe=last_candle.timeframe,
            timestamp=last_candle.timestamp,
            open=last_candle.open,
            high=last_candle.high,
            low=last_candle.low,
            close=last_candle.close,
            volume=last_candle.volume,
        )
        key = selected.instrument_key
        if not self._option_candle_buffers.get(key):
            await self._load_option_candles(selected)
        if key not in self._option_candle_buffers:
            self._option_candle_buffers[key] = []
        self._append_candle_buffer(self._option_candle_buffers[key], as_candle)
        return self._option_candle_buffers[key]

    def invalidate_option_candle_buffer(self, instrument_key: str | None = None) -> None:
        if instrument_key:
            self._option_candle_buffers.pop(instrument_key, None)
        else:
            self._option_candle_buffers.clear()

    async def _process_option_ce_strategy(
        self, last_candle: Candle
    ) -> tuple[TradeSignal | None, list[StrategyEvent]]:
        events: list[StrategyEvent] = []
        selected = self._current_ce
        if not selected or not self._state.nifty_ce_confirmed or not self._state.nifty_ce_setup:
            return None, events

        if (
            self._state.option_ce_setup
            and self._state.option_ce_setup.instrument_key
            and self._state.option_ce_setup.instrument_key != selected.instrument_key
        ):
            await self._invalidate_option_setup(Direction.CE, reason="option instrument mismatch")

        converted = await self._save_and_buffer_option_candle(last_candle, selected)

        signal = await self._ensure_option_leg(Direction.CE, converted, last_candle)
        return signal, events

    async def _process_option_pe_strategy(
        self, last_candle: Candle
    ) -> tuple[TradeSignal | None, list[StrategyEvent]]:
        events: list[StrategyEvent] = []
        selected = self._current_pe
        if not selected or not self._state.nifty_pe_confirmed or not self._state.nifty_pe_setup:
            return None, events

        if (
            self._state.option_pe_setup
            and self._state.option_pe_setup.instrument_key
            and self._state.option_pe_setup.instrument_key != selected.instrument_key
        ):
            await self._invalidate_option_setup(Direction.PE, reason="option instrument mismatch")

        converted = await self._save_and_buffer_option_candle(last_candle, selected)

        signal = await self._ensure_option_leg(Direction.PE, converted, last_candle)
        return signal, events

    async def _ensure_option_leg(
        self,
        direction: Direction,
        converted: list[Candle],
        last_candle: Candle | None = None,
    ) -> TradeSignal | None:
        """Require same TF setup+breakout on ITM option after Nifty confirms."""
        selected = self._current_ce if direction == Direction.CE else self._current_pe
        if not selected:
            logger.info(
                "%s NIFTY confirmed — waiting for ITM option selection before trade",
                direction.value,
            )
            return None

        option_setup = (
            self._state.option_ce_setup
            if direction == Direction.CE
            else self._state.option_pe_setup
        )

        if option_setup and option_setup.status == SetupStatus.CONFIRMED:
            if option_setup.timeframe != self._timeframe:
                logger.info(
                    "Trade skipped — option TF %s != algo TF %s",
                    option_setup.timeframe,
                    self._timeframe,
                )
                return None
            return await self._generate_signal(direction)

        # Prefer a completed option setup→breakout already present on this TF.
        adopted = await self._adopt_confirmed_option_from_history(direction, converted)
        if adopted:
            return await self._generate_signal(direction)

        detector = self._ce_detector if direction == Direction.CE else self._pe_detector
        checker = self._ce_checker if direction == Direction.CE else self._pe_checker

        if not option_setup:
            result = detector.detect_setup(
                converted, selected.option_symbol, self._timeframe
            )
            if result.setup:
                result.setup.instrument_key = selected.instrument_key
                result.setup.asset_type = AssetType.OPTION
                result.setup.expires_at = datetime.utcnow() + timedelta(
                    minutes=self.SETUP_EXPIRY_MINUTES
                )
                if direction == Direction.CE:
                    self._state.option_ce_setup = result.setup
                else:
                    self._state.option_pe_setup = result.setup
                await self._setup_repo.save(result.setup)
                option_setup = result.setup
                logger.info(
                    "%s option setup detected (pending): %s high=%s low=%s tf=%s",
                    direction.value,
                    selected.option_symbol,
                    result.setup.setup_high,
                    result.setup.setup_low,
                    self._timeframe,
                )

        if (
            option_setup
            and option_setup.status == SetupStatus.PENDING
            and last_candle is not None
        ):
            conf = checker.check_breakout(last_candle, option_setup)
            if conf.confirmed:
                option_setup.confirm(at=last_candle.timestamp)
                await self._setup_repo.update(option_setup)
                logger.info(
                    "%s option breakout confirmed on %s — dual Nifty+ITM ready",
                    direction.value,
                    self._timeframe,
                )
                return await self._generate_signal(direction)

        logger.info(
            "%s NIFTY confirmed — waiting for matching ITM %s setup/breakout on %s",
            direction.value,
            direction.value,
            self._timeframe,
        )
        return None

    async def _adopt_confirmed_option_from_history(
        self, direction: Direction, converted: list[Candle]
    ) -> TradeSetup | None:
        selected = self._current_ce if direction == Direction.CE else self._current_pe
        if not selected or len(converted) < CandleAnalyzer.MIN_SETUP_CANDLES + 1:
            return None

        scanned = scan_session_confirmed_setups(
            converted,
            self._timeframe,
            symbol=selected.option_symbol,
            asset_type=AssetType.OPTION,
            directions=(direction,),
        )
        matching = [
            s
            for s in latest_setup_per_direction(scanned)
            if s.direction == direction and s.timeframe == self._timeframe
        ]
        if not matching:
            return None

        setup = matching[0]
        setup.instrument_key = selected.instrument_key
        setup.asset_type = AssetType.OPTION
        setup.expires_at = datetime.utcnow() + timedelta(minutes=self.SETUP_EXPIRY_MINUTES)

        nifty_setup = (
            self._state.nifty_ce_setup
            if direction == Direction.CE
            else self._state.nifty_pe_setup
        )
        if setup.confirmed_at and nifty_setup:
            opt_at = _as_utc_naive(setup.confirmed_at)
            n_detect = nifty_setup.detected_at
            n_break = nifty_setup.confirmed_at or nifty_setup.detected_at
            if n_detect is None and n_break is None:
                return None
            earliest = _as_utc_naive(n_detect or n_break) - timedelta(
                minutes=self.OPTION_ADOPT_MAX_MINUTES_BEFORE_DETECT
            )
            latest = _as_utc_naive(n_break or n_detect) + timedelta(
                minutes=self.OPTION_ADOPT_MAX_MINUTES_AFTER
            )
            if opt_at < earliest:
                logger.info(
                    "ITM %s historical breakout is before NIFTY setup detect — not this event",
                    direction.value,
                )
                return None
            if opt_at > latest:
                logger.info(
                    "ITM %s historical breakout too late after NIFTY — not adopting",
                    direction.value,
                )
                return None
        elif setup.confirmed_at:
            age_minutes = (
                datetime.utcnow() - _as_utc_naive(setup.confirmed_at)
            ).total_seconds() / 60
            if age_minutes > self.OPTION_ADOPT_MAX_MINUTES_AFTER:
                logger.info(
                    "ITM %s historical breakout too old (%.0f min) — not adopting",
                    direction.value,
                    age_minutes,
                )
                return None

        from app.services.auto_buy_checklist import is_proper_option_setup

        if not is_proper_option_setup(setup):
            logger.info(
                "ITM %s historical breakout improper (high=%s low=%s) — not adopting",
                direction.value,
                setup.setup_high,
                setup.setup_low,
            )
            return None

        if not self._option_breakout_still_valid(direction, setup, self._resolved_option_premium(direction)):
            logger.info(
                "ITM %s historical breakout no longer valid at premium %s",
                direction.value,
                selected.premium,
            )
            return None

        await self._setup_repo.save(setup)
        if direction == Direction.CE:
            self._state.option_ce_setup = setup
        else:
            self._state.option_pe_setup = setup
        logger.info(
            "Adopted confirmed ITM %s setup from history: %s high=%s low=%s tf=%s",
            direction.value,
            selected.option_symbol,
            setup.setup_high,
            setup.setup_low,
            self._timeframe,
        )
        return setup

    async def _sync_option_leg_after_nifty(self, direction: Direction) -> TradeSignal | None:
        """After Nifty breakout, require matching ITM CE/PE setup on the same timeframe."""
        selected = self._current_ce if direction == Direction.CE else self._current_pe
        if not selected:
            logger.info(
                "%s NIFTY breakout confirmed — waiting for ITM option before trade",
                direction.value,
            )
            return None
        converted = await self._load_option_candles(selected)
        last = converted[-1] if converted else None
        return await self._ensure_option_leg(direction, converted, last)

    async def _process_ce_strategy(
        self, candles: list[Candle], last_candle: Candle
    ) -> tuple[TradeSignal | None, list[StrategyEvent]]:
        events: list[StrategyEvent] = []
        if not self._state.nifty_ce_setup:
            result = self._ce_detector.detect_setup(candles, self._symbol, self._timeframe)
            if result.setup:
                self._lock_trade_timeframe(Direction.CE)
                self._state.nifty_ce_setup = result.setup
                self._state.nifty_ce_setup.asset_type = AssetType.NIFTY
                self._state.nifty_ce_setup.expires_at = datetime.utcnow() + timedelta(
                    minutes=self.SETUP_EXPIRY_MINUTES
                )
                await self._setup_repo.save(self._state.nifty_ce_setup)
                events.append(StrategyEvent("setup_detected", self._state.nifty_ce_setup))
                logger.info(
                    "CE NIFTY setup detected (%s): high=%s low=%s",
                    self._timeframe,
                    result.setup.setup_high,
                    result.setup.setup_low,
                )

        if self._state.nifty_ce_setup and not self._state.nifty_ce_confirmed:
            conf = self._ce_checker.check_breakout(last_candle, self._state.nifty_ce_setup)
            if conf.confirmed:
                self._state.nifty_ce_confirmed = True
                self._state.nifty_ce_setup.confirm(at=last_candle.timestamp)
                await self._setup_repo.update(self._state.nifty_ce_setup)
                events.append(StrategyEvent("setup_confirmed", self._state.nifty_ce_setup))
                logger.info(
                    "CE NIFTY breakout confirmed — requiring matching ITM CE on %s",
                    self._timeframe,
                )
                signal = await self._sync_option_leg_after_nifty(Direction.CE)
                return signal, events

        return None, events

    async def _process_pe_strategy(
        self, candles: list[Candle], last_candle: Candle
    ) -> tuple[TradeSignal | None, list[StrategyEvent]]:
        events: list[StrategyEvent] = []
        if not self._state.nifty_pe_setup:
            result = self._pe_detector.detect_setup(candles, self._symbol, self._timeframe)
            if result.setup:
                self._lock_trade_timeframe(Direction.PE)
                self._state.nifty_pe_setup = result.setup
                self._state.nifty_pe_setup.asset_type = AssetType.NIFTY
                self._state.nifty_pe_setup.expires_at = datetime.utcnow() + timedelta(
                    minutes=self.SETUP_EXPIRY_MINUTES
                )
                await self._setup_repo.save(self._state.nifty_pe_setup)
                events.append(StrategyEvent("setup_detected", self._state.nifty_pe_setup))
                logger.info(
                    "PE NIFTY setup detected (%s): high=%s low=%s",
                    self._timeframe,
                    result.setup.setup_high,
                    result.setup.setup_low,
                )

        if self._state.nifty_pe_setup and not self._state.nifty_pe_confirmed:
            conf = self._pe_checker.check_breakout(last_candle, self._state.nifty_pe_setup)
            if conf.confirmed:
                self._state.nifty_pe_confirmed = True
                self._state.nifty_pe_setup.confirm(at=last_candle.timestamp)
                await self._setup_repo.update(self._state.nifty_pe_setup)
                events.append(StrategyEvent("setup_confirmed", self._state.nifty_pe_setup))
                logger.info(
                    "PE NIFTY breakout confirmed — requiring matching ITM PE on %s",
                    self._timeframe,
                )
                signal = await self._sync_option_leg_after_nifty(Direction.PE)
                return signal, events

        return None, events

    async def _generate_signal(self, direction: Direction) -> TradeSignal | None:
        if direction == Direction.CE:
            nifty_setup = self._state.nifty_ce_setup
            option_setup = self._state.option_ce_setup
            option = self._current_ce
        else:
            nifty_setup = self._state.nifty_pe_setup
            option_setup = self._state.option_pe_setup
            option = self._current_pe

        if not nifty_setup or not option_setup or not option:
            return None

        if nifty_setup.status != SetupStatus.CONFIRMED:
            logger.debug("Trade skipped — NIFTY breakout not confirmed yet")
            return None
        if option_setup.status != SetupStatus.CONFIRMED:
            logger.debug("Trade skipped — option breakout not confirmed yet")
            return None

        from app.services.auto_buy_checklist import (
            is_proper_nifty_setup,
            is_proper_option_setup,
        )

        if not is_proper_nifty_setup(nifty_setup):
            logger.info(
                "Trade skipped — improper NIFTY %s setup (high=%s low=%s)",
                direction.value,
                nifty_setup.setup_high,
                nifty_setup.setup_low,
            )
            return None
        if not is_proper_option_setup(option_setup):
            logger.info(
                "Trade skipped — improper option setup (high=%s low=%s)",
                option_setup.setup_high,
                option_setup.setup_low,
            )
            return None

        if nifty_setup.timeframe != option_setup.timeframe:
            logger.info(
                "Trade skipped — timeframe mismatch NIFTY=%s option=%s",
                nifty_setup.timeframe,
                option_setup.timeframe,
            )
            return None
        if nifty_setup.timeframe != self._timeframe or option_setup.timeframe != self._timeframe:
            logger.info(
                "Trade skipped — setups not on algo TF %s (NIFTY=%s option=%s)",
                self._timeframe,
                nifty_setup.timeframe,
                option_setup.timeframe,
            )
            return None
        if nifty_setup.direction != option_setup.direction:
            logger.info("Trade skipped — direction mismatch between NIFTY and option setups")
            return None

        now = datetime.utcnow()
        for setup in (nifty_setup, option_setup):
            if setup.expires_at and _as_utc_naive(setup.expires_at) < now:
                logger.info("Trade skipped — setup %s expired", setup.id)
                return None

        if await self._signal_repo.has_open_position():
            logger.info("Trade skipped — open position already exists")
            return None

        if await self._signal_repo.has_buy_for_nifty_setup(nifty_setup.id):
            logger.info(
                "Trade skipped — buy already placed for NIFTY setup %s",
                nifty_setup.id,
            )
            self._reset_state_for_direction(direction)
            return None

        if await self._signal_repo.has_buy_for_setup_pair(
            nifty_setup.id, option_setup.id
        ):
            logger.info(
                "Trade skipped — buy already placed for setup pair %s / %s",
                nifty_setup.id,
                option_setup.id,
            )
            self._reset_state_for_direction(direction)
            return None

        if await self._signal_repo.has_buy_for_equivalent_nifty_setup(
            direction,
            nifty_setup.timeframe,
            nifty_setup.setup_high,
            nifty_setup.setup_low,
            confirmed_at=nifty_setup.confirmed_at,
        ):
            logger.info(
                "Trade skipped — same NIFTY %s breakout event already traded "
                "(high=%s low=%s tf=%s confirmed=%s)",
                direction.value,
                nifty_setup.setup_high,
                nifty_setup.setup_low,
                nifty_setup.timeframe,
                nifty_setup.confirmed_at,
            )
            self._reset_state_for_direction(direction)
            return None

        if option.instrument_key and await self._signal_repo.has_buy_for_instrument_today(
            option.instrument_key
        ):
            logger.info(
                "Trade skipped — open buy still live on %s (wait for Target/SL)",
                option.option_symbol,
            )
            self._reset_state_for_direction(direction)
            return None

        candles = self._candle_buffer or await self._candle_repo.get_candles(
            self._symbol, self._timeframe, limit=self._buffer_size
        )
        if candles and not self._candle_buffer:
            self._candle_buffer = list(candles)
        nifty_value = candles[-1].close if candles else Decimal("0")
        option_premium = self._resolved_option_premium(direction)

        if not self._nifty_breakout_still_valid(direction, nifty_setup, nifty_value):
            logger.info("Trade skipped — NIFTY no longer beyond setup level")
            return None

        if not self._option_breakout_still_valid(direction, option_setup, option_premium):
            logger.info(
                "Trade skipped — ITM option no longer beyond setup level (premium=%s)",
                option_premium,
            )
            return None

        nearest_support = self._sr_engine.nearest_support(nifty_value, self._sr_levels)
        nearest_resistance = self._sr_engine.nearest_resistance(nifty_value, self._sr_levels)

        context = SignalContext(
            nifty_candles=candles,
            option_candles=[],
            nifty_setup=nifty_setup,
            option_setup=option_setup,
            nifty_value=nifty_value,
            option_symbol=option.option_symbol,
            instrument_key=option.instrument_key,
            option_premium=option_premium,
            nearest_support=nearest_support,
            nearest_resistance=nearest_resistance,
            timeframe=self._timeframe,
        )

        strength = self._scorer.score(context)
        signal = TradeSignal(
            direction=direction,
            timeframe=self._timeframe,
            nifty_value=nifty_value,
            option_symbol=option.option_symbol,
            instrument_key=option.instrument_key,
            option_premium=option_premium,
            entry_price=option_premium,
            nearest_support=nearest_support,
            nearest_resistance=nearest_resistance,
            signal_strength=strength,
            nifty_setup_id=nifty_setup.id,
            option_setup_id=option_setup.id,
            status=SignalStatus.ACTIVE,
        )
        await self._signal_repo.save(signal)
        self._collect_ml_features(
            signal=signal,
            nifty_setup=nifty_setup,
            option_setup=option_setup,
            option=option,
            nifty_candles=candles,
        )
        self._reset_state_for_direction(direction)
        logger.info(
            "Trade signal %s — dual confirm NIFTY+%s on %s",
            direction.value,
            option.option_symbol,
            self._timeframe,
        )
        return signal

    def _collect_ml_features(
        self,
        *,
        signal: TradeSignal,
        nifty_setup: TradeSetup,
        option_setup: TradeSetup,
        option: SelectedOption,
        nifty_candles: list[Candle],
    ) -> None:
        """Fire-and-forget ML snapshot — never affects trade decisions."""
        try:
            from app.api.v1.trade_helpers import stop_loss_points, target_points
            from app.ml_data.collector import record_signal_features
            from app.services.app_settings import get_effective_settings
            from app.services.auto_trade import auto_execute_enabled

            eff = get_effective_settings()
            itm_depth = (
                int(eff.ce_itm_depth or self._ce_itm_depth)
                if signal.direction == Direction.CE
                else int(eff.pe_itm_depth or self._pe_itm_depth)
            )
            record_signal_features(
                signal=signal,
                nifty_setup=nifty_setup,
                option_setup=option_setup,
                option=option,
                nifty_candles=nifty_candles,
                option_candles=[],
                sr_levels=list(self._sr_levels),
                sr_engine=self._sr_engine,
                itm_depth=itm_depth,
                target_pts=target_points(),
                stop_pts=stop_loss_points(),
                paper_trading=bool(eff.paper_trading),
                auto_execute=auto_execute_enabled(),
            )
        except Exception:
            logger.exception("ml_data signal collect failed for %s", signal.id)

    def _resolved_option_premium(self, direction: Direction) -> Decimal:
        """Prefer last closed option candle over a stale live tick."""
        selected = self._current_ce if direction == Direction.CE else self._current_pe
        if not selected:
            return Decimal("0")
        key = selected.instrument_key
        if key:
            buf = self._option_candle_buffers.get(key) or []
            if buf:
                return buf[-1].close
        if selected.premium and selected.premium > 0:
            return selected.premium
        return Decimal("0")

    def _nifty_breakout_still_valid(
        self, direction: Direction, nifty_setup: TradeSetup, nifty_value: Decimal
    ) -> bool:
        if direction == Direction.CE:
            return nifty_value > nifty_setup.setup_high
        return nifty_value < nifty_setup.setup_low

    def _option_breakout_still_valid(
        self, direction: Direction, option_setup: TradeSetup, premium: Decimal
    ) -> bool:
        """Long option: premium must remain above the breakout (setup high)."""
        if premium <= 0:
            return True
        return premium > option_setup.setup_high

    def _reset_state_for_direction(self, direction: Direction) -> None:
        if direction == Direction.CE:
            self._state.nifty_ce_setup = None
            self._state.option_ce_setup = None
            self._state.nifty_ce_confirmed = False
            self._ce_trade_tf = None
        else:
            self._state.nifty_pe_setup = None
            self._state.option_pe_setup = None
            self._state.nifty_pe_confirmed = False
            self._pe_trade_tf = None

    def release_setup_pipeline(self, direction: Direction) -> None:
        """Clear in-memory pipeline after manual trade or consumed setup."""
        self._reset_state_for_direction(direction)
        logger.info("Strategy pipeline released for %s (manual or consumed)", direction.value)

    def get_state(self) -> StrategyState:
        return self._state
