import logging
from dataclasses import dataclass

from app.core.domain.entities.candle import Candle
from app.services.candle_service import MARKET_CHART_BASE, TIMEFRAME_MINUTES, ChartCandlePoint
from app.services.market_session import (
    MarketSession,
    bucket_index_from_display,
    format_ist_date,
    format_ist_time,
    get_dual_chart_sessions,
)

logger = logging.getLogger(__name__)

CHART_TIMEFRAMES = ["1m", "3m", "5m", "15m", "30m"]


@dataclass
class ChartLiveState:
    timeframe: str
    boundary_index: int
    logical_step: int
    historical_last_time: int
    last_chart_time: int
    active_bucket_idx: int
    form_open: float
    form_high: float
    form_low: float
    form_close: float
    form_volume: int
    form_display_time: str
    form_display_date: str


class ChartLiveRegistry:
    """Live forming candle state — always positioned AFTER the last historical bar."""

    def __init__(self) -> None:
        self._states: dict[str, ChartLiveState] = {}

    def _expected_live_time(self, historical_last_time: int, step: int) -> int:
        if historical_last_time > 0:
            return historical_last_time + step
        return MARKET_CHART_BASE + step

    def _active_bucket_idx(
        self, display_time: str, timeframe: str, session: MarketSession
    ) -> int:
        minutes = TIMEFRAME_MINUTES.get(timeframe, 3)
        return bucket_index_from_display(display_time, session, minutes)

    def load_live(
        self,
        timeframe: str,
        boundary_index: int,
        historical_last_time: int,
        live_candle: ChartCandlePoint,
    ) -> None:
        step = TIMEFRAME_MINUTES.get(timeframe, 3) * 60
        live_time = self._expected_live_time(historical_last_time, step)
        dual = get_dual_chart_sessions()
        state = ChartLiveState(
            timeframe=timeframe,
            boundary_index=boundary_index,
            logical_step=step,
            historical_last_time=historical_last_time,
            last_chart_time=live_time,
            active_bucket_idx=self._active_bucket_idx(
                live_candle.display_time, timeframe, dual.current
            ),
            form_open=live_candle.open,
            form_high=live_candle.high,
            form_low=live_candle.low,
            form_close=live_candle.close,
            form_volume=live_candle.volume,
            form_display_time=live_candle.display_time,
            form_display_date=live_candle.display_date,
        )
        self._states[timeframe] = state

    def reload_live(
        self,
        timeframe: str,
        historical_last_time: int,
        live_candle: ChartCandlePoint,
    ) -> None:
        state = self._states.get(timeframe)
        if not state:
            self.load_live(timeframe, 0, historical_last_time, live_candle)
            return
        state.historical_last_time = historical_last_time
        state.last_chart_time = self._expected_live_time(historical_last_time, state.logical_step)
        state.form_open = live_candle.open
        state.form_high = live_candle.high
        state.form_low = live_candle.low
        state.form_close = live_candle.close
        state.form_volume = live_candle.volume
        state.form_display_time = live_candle.display_time
        state.form_display_date = live_candle.display_date
        dual = get_dual_chart_sessions()
        state.active_bucket_idx = self._active_bucket_idx(
            live_candle.display_time, timeframe, dual.current
        )

    def touch_forming_labels(
        self, timeframe: str, display_time: str, display_date: str
    ) -> None:
        state = self._states.get(timeframe)
        if not state:
            return
        state.form_display_time = display_time
        state.form_display_date = display_date

    def _forming_payload(self, state: ChartLiveState) -> dict | None:
        dual = get_dual_chart_sessions()
        if not dual.market_open:
            return None

        return {
            "time": state.last_chart_time,
            "historical_last_time": state.historical_last_time,
            "open": state.form_open,
            "high": state.form_high,
            "low": state.form_low,
            "close": state.form_close,
            "volume": state.form_volume,
            "display_time": state.form_display_time,
            "display_date": state.form_display_date,
            "is_live": True,
            "is_new": False,
        }

    def apply_live_price(
        self, timeframe: str, price: float, volume: int = 0
    ) -> dict | None:
        state = self._states.get(timeframe)
        if not state:
            return None

        dual = get_dual_chart_sessions()
        if not dual.market_open:
            return None

        state.form_close = price
        state.form_high = max(state.form_high, price)
        state.form_low = min(state.form_low, price)
        if volume:
            state.form_volume += volume
        return self._forming_payload(state)

    def patch_forming_from_candle(
        self, timeframe: str, candle: Candle, session: MarketSession
    ) -> None:
        state = self._states.get(timeframe)
        if not state:
            return
        state.form_open = float(candle.open)
        state.form_high = float(candle.high)
        state.form_low = float(candle.low)
        state.form_close = float(candle.close)
        state.form_volume = candle.volume

    def period_advanced(
        self,
        timeframe: str,
        incoming_display: str,
        session: MarketSession,
    ) -> bool:
        """True once per bucket when wall-clock period moves ahead of the live slot."""
        state = self._states.get(timeframe)
        if not state:
            return False

        minutes = TIMEFRAME_MINUTES.get(timeframe, 3)
        incoming_idx = bucket_index_from_display(incoming_display, session, minutes)
        return incoming_idx > state.active_bucket_idx

    def advance_period_local(
        self,
        timeframe: str,
        incoming_display: str,
        incoming_date: str,
        price: float,
        volume: int = 0,
    ) -> dict | None:
        """Finalize forming bar locally when broker snapshot is unavailable."""
        state = self._states.get(timeframe)
        if not state:
            return None

        dual = get_dual_chart_sessions()
        if not dual.market_open:
            return None

        payload = {
            "time": state.last_chart_time,
            "historical_last_time": state.historical_last_time,
            "open": state.form_open,
            "high": state.form_high,
            "low": state.form_low,
            "close": state.form_close,
            "volume": state.form_volume,
            "display_time": state.form_display_time,
            "display_date": state.form_display_date,
            "is_live": False,
            "is_new": True,
        }
        state.historical_last_time = state.last_chart_time
        state.last_chart_time = state.historical_last_time + state.logical_step
        minutes = TIMEFRAME_MINUTES.get(timeframe, 3)
        state.active_bucket_idx = bucket_index_from_display(
            incoming_display, dual.current, minutes
        )
        state.form_open = price
        state.form_high = price
        state.form_low = price
        state.form_close = price
        state.form_volume = volume
        state.form_display_time = incoming_display
        state.form_display_date = incoming_date
        return payload

    def roll_period_from_broker(
        self,
        timeframe: str,
        completed: Candle,
        forming: Candle,
        session: MarketSession,
        incoming_display: str,
        incoming_date: str,
    ) -> dict | None:
        """Finalize completed bar with broker OHLC and start new live bar."""
        state = self._states.get(timeframe)
        if not state:
            return None

        payload = {
            "time": state.last_chart_time,
            "historical_last_time": state.historical_last_time,
            "open": float(completed.open),
            "high": float(completed.high),
            "low": float(completed.low),
            "close": float(completed.close),
            "volume": completed.volume,
            "display_time": format_ist_time(completed.timestamp, session),
            "display_date": format_ist_date(completed.timestamp, session),
            "is_live": False,
            "is_new": True,
        }
        state.historical_last_time = state.last_chart_time
        state.last_chart_time = state.historical_last_time + state.logical_step
        self.patch_forming_from_candle(timeframe, forming, session)
        minutes = TIMEFRAME_MINUTES.get(timeframe, 3)
        state.active_bucket_idx = bucket_index_from_display(
            incoming_display, session, minutes
        )
        state.form_display_time = incoming_display
        state.form_display_date = incoming_date
        return payload

    def forming_snapshot(self, timeframe: str) -> dict | None:
        state = self._states.get(timeframe)
        if not state:
            return None
        return self._forming_payload(state)


chart_live_registry = ChartLiveRegistry()
