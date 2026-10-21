"""Auto-buy retry: near-break validity, 3-min post–dual-confirm-close window, single retry."""

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import AssetType, Direction, SetupStatus, SignalStatus
from app.services.auto_trade import (
    confirmation_candle_close_at,
    is_within_auto_buy_window,
    nifty_near_setup_break,
    retry_pending_auto_buys,
    system_buy_skip_reason,
)


class TestNiftyNearSetupBreak:
    def test_ce_just_above_break_ok(self):
        assert (
            nifty_near_setup_break(
                Direction.CE,
                Decimal("24510"),
                Decimal("24500"),
                Decimal("24450"),
                max_distance_points=50,
            )
            is True
        )

    def test_ce_below_break_rejected(self):
        assert (
            nifty_near_setup_break(
                Direction.CE,
                Decimal("24490"),
                Decimal("24500"),
                Decimal("24450"),
                max_distance_points=50,
            )
            is False
        )

    def test_ce_too_far_above_rejected(self):
        assert (
            nifty_near_setup_break(
                Direction.CE,
                Decimal("24560"),
                Decimal("24500"),
                Decimal("24450"),
                max_distance_points=50,
            )
            is False
        )

    def test_pe_just_below_break_ok(self):
        assert (
            nifty_near_setup_break(
                Direction.PE,
                Decimal("24490"),
                Decimal("24550"),
                Decimal("24500"),
                max_distance_points=50,
            )
            is True
        )

    def test_pe_above_break_rejected(self):
        assert (
            nifty_near_setup_break(
                Direction.PE,
                Decimal("24510"),
                Decimal("24550"),
                Decimal("24500"),
                max_distance_points=50,
            )
            is False
        )


class TestSystemBuyWindow:
    """``confirmed_at`` = candle open; buy buffer starts at candle close (+ TF)."""

    TF_MIN = 3  # setups use timeframe="3m"

    def _nifty(self, *, confirmed_at: datetime) -> TradeSetup:
        return TradeSetup(
            direction=Direction.CE,
            asset_type=AssetType.NIFTY,
            symbol="NIFTY",
            timeframe="3m",
            setup_high=Decimal("23418.9"),
            setup_low=Decimal("23403.3"),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
            confirmed_at=confirmed_at,
            id=uuid4(),
        )

    def _option(self, *, confirmed_at: datetime) -> TradeSetup:
        return TradeSetup(
            direction=Direction.CE,
            asset_type=AssetType.OPTION,
            symbol="NIFTY 23400 CE",
            timeframe="3m",
            setup_high=Decimal("140"),
            setup_low=Decimal("120"),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
            confirmed_at=confirmed_at,
            id=uuid4(),
        )

    def _open_for_close_age(self, now: datetime, *, after_close: timedelta) -> datetime:
        """Candle open so that dual-confirm close was ``after_close`` ago."""
        return now - timedelta(minutes=self.TF_MIN) - after_close

    def test_confirmation_close_adds_timeframe(self):
        now = datetime.utcnow()
        open_at = now - timedelta(minutes=3)
        setup = self._nifty(confirmed_at=open_at)
        assert confirmation_candle_close_at(setup) == open_at + timedelta(minutes=3)

    def test_fresh_dual_confirm_eligible(self):
        """Just after completing candle closes → system buy buffer open."""
        now = datetime.utcnow()
        open_at = self._open_for_close_age(now, after_close=timedelta(seconds=30))
        assert (
            system_buy_skip_reason(
                nifty_setup=self._nifty(confirmed_at=open_at),
                option_setup=self._option(confirmed_at=open_at),
                nifty_ltp=Decimal("23422"),
                now=now,
            )
            is None
        )

    def test_option_lag_after_nifty_still_eligible(self):
        """Option often confirms a few minutes after NIFTY — window starts at dual close."""
        now = datetime.utcnow()
        nifty_open = self._open_for_close_age(now, after_close=timedelta(minutes=5))
        option_open = self._open_for_close_age(now, after_close=timedelta(seconds=20))
        assert (
            system_buy_skip_reason(
                nifty_setup=self._nifty(confirmed_at=nifty_open),
                option_setup=self._option(confirmed_at=option_open),
                nifty_ltp=Decimal("23422"),
                now=now,
            )
            is None
        )

    def test_ready_for_full_3_min_after_dual_close(self):
        """System buy stays ready through the full 3m buffer after dual candle close."""
        now = datetime.utcnow()
        open_at = self._open_for_close_age(
            now, after_close=timedelta(minutes=2, seconds=50)
        )
        assert (
            system_buy_skip_reason(
                nifty_setup=self._nifty(confirmed_at=open_at),
                option_setup=self._option(confirmed_at=open_at),
                nifty_ltp=Decimal("23422"),
                now=now,
            )
            is None
        )

    def test_closed_after_3_min_buffer(self):
        """After 3m from dual-confirm candle close, system buy is no longer ready."""
        now = datetime.utcnow()
        open_at = self._open_for_close_age(now, after_close=timedelta(minutes=3, seconds=5))
        reason = system_buy_skip_reason(
            nifty_setup=self._nifty(confirmed_at=open_at),
            option_setup=self._option(confirmed_at=open_at),
            nifty_ltp=Decimal("23422"),
            now=now,
        )
        assert reason is not None
        assert "window closed" in reason

    def test_closed_when_completing_leg_older_than_window(self):
        now = datetime.utcnow()
        nifty_open = self._open_for_close_age(now, after_close=timedelta(minutes=12))
        option_open = self._open_for_close_age(now, after_close=timedelta(minutes=10))
        reason = system_buy_skip_reason(
            nifty_setup=self._nifty(confirmed_at=nifty_open),
            option_setup=self._option(confirmed_at=option_open),
            nifty_ltp=Decimal("23422"),
            now=now,
        )
        assert reason is not None
        assert "window closed" in reason

    def test_not_near_break_blocked(self):
        now = datetime.utcnow()
        open_at = self._open_for_close_age(now, after_close=timedelta(seconds=30))
        reason = system_buy_skip_reason(
            nifty_setup=self._nifty(confirmed_at=open_at),
            option_setup=self._option(confirmed_at=open_at),
            nifty_ltp=Decimal("23300"),  # back below CE break
            now=now,
        )
        assert reason is not None
        assert "not near" in reason

    def test_window_helper(self):
        now = datetime.utcnow()
        assert is_within_auto_buy_window(now - timedelta(minutes=2), now=now) is True
        assert is_within_auto_buy_window(now - timedelta(minutes=5), now=now) is False
        assert is_within_auto_buy_window(None, now=now) is False


def _session_cm(session):
    class _CM:
        async def __aenter__(self):
            return session

        async def __aexit__(self, *args):
            return None

    return _CM()


def _fresh_setup(signal: TradeSignal) -> TradeSetup:
    # confirmed_at = candle open; close was ~30s ago on 3m TF → inside buy buffer
    return TradeSetup(
        direction=signal.direction,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="3m",
        setup_high=Decimal("24500") if signal.direction == Direction.CE else Decimal("24550"),
        setup_low=Decimal("24450") if signal.direction == Direction.CE else Decimal("24500"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        confirmed_at=datetime.utcnow() - timedelta(minutes=3, seconds=30),
        id=signal.nifty_setup_id,
    )


def _fresh_option(signal: TradeSignal) -> TradeSetup:
    return TradeSetup(
        direction=signal.direction,
        asset_type=AssetType.OPTION,
        symbol=signal.option_symbol or "NIFTY OPT",
        timeframe="3m",
        setup_high=Decimal("140"),
        setup_low=Decimal("120"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        confirmed_at=datetime.utcnow() - timedelta(minutes=3, seconds=15),
        id=signal.option_setup_id,
    )


def _setup_repo_for(signal: TradeSignal, nifty: TradeSetup | None = None, option: TradeSetup | None = None):
    nifty = nifty or _fresh_setup(signal)
    option = option or _fresh_option(signal)

    async def _get(sid):
        if sid == signal.nifty_setup_id:
            return nifty
        if sid == signal.option_setup_id:
            return option
        return None

    setup_repo = MagicMock()
    setup_repo.get_by_id = AsyncMock(side_effect=_get)
    return setup_repo


@pytest.mark.asyncio
async def test_retry_expires_when_breakout_window_closed():
    signal = TradeSignal(
        direction=Direction.PE,
        timeframe="3m",
        nifty_value=Decimal("24500"),
        option_symbol="NIFTY PE",
        instrument_key="NSE_FO|x",
        option_premium=Decimal("100"),
        entry_price=Decimal("100"),
        nearest_support=Decimal("24400"),
        nearest_resistance=Decimal("24600"),
        signal_strength=Decimal("1"),
        nifty_setup_id=uuid4(),
        option_setup_id=uuid4(),
        status=SignalStatus.ACTIVE,
        triggered_at=datetime.utcnow() - timedelta(minutes=7),
    )
    setup = TradeSetup(
        direction=Direction.PE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="3m",
        setup_high=Decimal("24550"),
        setup_low=Decimal("24500"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        # Candle open 7m ago → close 4m ago → outside 3m post-close buffer
        confirmed_at=datetime.utcnow() - timedelta(minutes=7),
        id=signal.nifty_setup_id,
    )

    signal_repo = MagicMock()
    signal_repo.get_active_signals = AsyncMock(return_value=[signal])
    signal_repo.update = AsyncMock(return_value=signal)
    signal_repo.has_pending_buy_for_signal = AsyncMock(return_value=False)
    signal_repo.has_buy_for_signal = AsyncMock(return_value=False)
    signal_repo.has_buy_for_instrument_today = AsyncMock(return_value=False)
    signal_repo.has_buy_for_equivalent_nifty_setup = AsyncMock(return_value=False)
    signal_repo.has_open_position = AsyncMock(return_value=False)

    setup_repo = _setup_repo_for(
        signal,
        nifty=setup,
        option=TradeSetup(
            direction=Direction.PE,
            asset_type=AssetType.OPTION,
            symbol="NIFTY PE",
            timeframe="3m",
            setup_high=Decimal("140"),
            setup_low=Decimal("120"),
            candle_count=3,
            status=SetupStatus.CONFIRMED,
            confirmed_at=datetime.utcnow() - timedelta(minutes=7),
            id=signal.option_setup_id,
        ),
    )

    session = MagicMock()
    session.commit = AsyncMock()

    with (
        patch("app.services.auto_trade.auto_execute_enabled", return_value=True),
        patch(
            "app.services.market_session.is_trading_window_open", return_value=True
        ),
        patch(
            "app.infrastructure.database.session.async_session_factory",
            return_value=_session_cm(session),
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSignalRepository",
            return_value=signal_repo,
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSetupRepository",
            return_value=setup_repo,
        ),
        patch("app.services.auto_trade._place_system_buy", new_callable=AsyncMock) as buy,
        patch.dict("app.services.auto_trade._buy_attempts", {}, clear=True),
    ):
        await retry_pending_auto_buys(Decimal("24490"))

    assert signal.status == SignalStatus.EXPIRED
    signal_repo.update.assert_awaited()
    buy.assert_not_awaited()


@pytest.mark.asyncio
async def test_retry_expires_when_dual_ready_outside_3m_even_if_signal_fresh():
    """Signal minted late must not buy after the 3m post–dual-confirm-close buffer."""
    signal = TradeSignal(
        direction=Direction.CE,
        timeframe="3m",
        nifty_value=Decimal("23422"),
        option_symbol="NIFTY 23400 CE",
        instrument_key="NSE_FO|47293",
        option_premium=Decimal("129.3"),
        entry_price=Decimal("129.3"),
        nearest_support=Decimal("23403.3"),
        nearest_resistance=Decimal("23418.9"),
        signal_strength=Decimal("1"),
        nifty_setup_id=uuid4(),
        option_setup_id=uuid4(),
        status=SignalStatus.ACTIVE,
        triggered_at=datetime.utcnow() - timedelta(seconds=5),
    )
    setup = TradeSetup(
        direction=Direction.CE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="3m",
        setup_high=Decimal("23418.9"),
        setup_low=Decimal("23403.3"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        confirmed_at=datetime.utcnow() - timedelta(minutes=35),
        id=signal.nifty_setup_id,
    )
    option = TradeSetup(
        direction=Direction.CE,
        asset_type=AssetType.OPTION,
        symbol="NIFTY 23400 CE",
        timeframe="3m",
        setup_high=Decimal("140"),
        setup_low=Decimal("120"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        confirmed_at=datetime.utcnow() - timedelta(minutes=35),
        id=signal.option_setup_id,
    )

    signal_repo = MagicMock()
    signal_repo.get_active_signals = AsyncMock(return_value=[signal])
    signal_repo.update = AsyncMock(return_value=signal)
    signal_repo.has_pending_buy_for_signal = AsyncMock(return_value=False)
    signal_repo.has_buy_for_signal = AsyncMock(return_value=False)
    signal_repo.has_buy_for_instrument_today = AsyncMock(return_value=False)
    signal_repo.has_buy_for_equivalent_nifty_setup = AsyncMock(return_value=False)
    signal_repo.has_open_position = AsyncMock(return_value=False)

    async def _get_setup(sid):
        if sid == signal.nifty_setup_id:
            return setup
        if sid == signal.option_setup_id:
            return option
        return None

    setup_repo = MagicMock()
    setup_repo.get_by_id = AsyncMock(side_effect=_get_setup)

    session = MagicMock()
    session.commit = AsyncMock()

    with (
        patch("app.services.auto_trade.auto_execute_enabled", return_value=True),
        patch(
            "app.services.market_session.is_trading_window_open", return_value=True
        ),
        patch(
            "app.infrastructure.database.session.async_session_factory",
            return_value=_session_cm(session),
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSignalRepository",
            return_value=signal_repo,
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSetupRepository",
            return_value=setup_repo,
        ),
        patch("app.services.auto_trade._place_system_buy", new_callable=AsyncMock) as buy,
        patch.dict("app.services.auto_trade._buy_attempts", {}, clear=True),
    ):
        await retry_pending_auto_buys(Decimal("23422"))

    assert signal.status == SignalStatus.EXPIRED
    buy.assert_not_awaited()


@pytest.mark.asyncio
async def test_retry_buys_when_option_lags_nifty():
    """NIFTY confirmed 5m ago + option just confirmed → still retry-buy."""
    signal = TradeSignal(
        direction=Direction.CE,
        timeframe="3m",
        nifty_value=Decimal("24510"),
        option_symbol="NIFTY CE",
        instrument_key="NSE_FO|y",
        option_premium=Decimal("100"),
        entry_price=Decimal("100"),
        nearest_support=Decimal("24400"),
        nearest_resistance=Decimal("24600"),
        signal_strength=Decimal("1"),
        nifty_setup_id=uuid4(),
        option_setup_id=uuid4(),
        status=SignalStatus.ACTIVE,
        triggered_at=datetime.utcnow() - timedelta(seconds=10),
    )
    nifty = TradeSetup(
        direction=Direction.CE,
        asset_type=AssetType.NIFTY,
        symbol="NIFTY",
        timeframe="3m",
        setup_high=Decimal("24500"),
        setup_low=Decimal("24450"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        # NIFTY close ~2m ago; option close ~15s ago → dual buffer still open
        confirmed_at=datetime.utcnow() - timedelta(minutes=5),
        id=signal.nifty_setup_id,
    )
    option = TradeSetup(
        direction=Direction.CE,
        asset_type=AssetType.OPTION,
        symbol="NIFTY CE",
        timeframe="3m",
        setup_high=Decimal("140"),
        setup_low=Decimal("120"),
        candle_count=3,
        status=SetupStatus.CONFIRMED,
        confirmed_at=datetime.utcnow() - timedelta(minutes=3, seconds=15),
        id=signal.option_setup_id,
    )

    signal_repo = MagicMock()
    signal_repo.get_active_signals = AsyncMock(return_value=[signal])
    signal_repo.update = AsyncMock(return_value=signal)
    signal_repo.has_pending_buy_for_signal = AsyncMock(return_value=False)
    signal_repo.has_buy_for_signal = AsyncMock(return_value=False)
    signal_repo.has_buy_for_instrument_today = AsyncMock(return_value=False)
    signal_repo.has_buy_for_equivalent_nifty_setup = AsyncMock(return_value=False)
    signal_repo.has_open_position = AsyncMock(return_value=False)

    async def _get_setup(sid):
        if sid == signal.nifty_setup_id:
            return nifty
        if sid == signal.option_setup_id:
            return option
        return None

    setup_repo = MagicMock()
    setup_repo.get_by_id = AsyncMock(side_effect=_get_setup)

    session = MagicMock()
    session.commit = AsyncMock()

    with (
        patch("app.services.auto_trade.auto_execute_enabled", return_value=True),
        patch(
            "app.services.market_session.is_trading_window_open", return_value=True
        ),
        patch(
            "app.infrastructure.database.session.async_session_factory",
            return_value=_session_cm(session),
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSignalRepository",
            return_value=signal_repo,
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSetupRepository",
            return_value=setup_repo,
        ),
        patch("app.services.auto_trade._place_system_buy", new_callable=AsyncMock) as buy,
        patch.dict("app.services.auto_trade._buy_attempts", {}, clear=True),
    ):
        await retry_pending_auto_buys(Decimal("24510"))

    buy.assert_awaited_once_with(signal.id)


@pytest.mark.asyncio
async def test_retry_buys_once_after_miss_within_3_min():
    signal = TradeSignal(
        direction=Direction.CE,
        timeframe="3m",
        nifty_value=Decimal("24510"),
        option_symbol="NIFTY CE",
        instrument_key="NSE_FO|y",
        option_premium=Decimal("100"),
        entry_price=Decimal("100"),
        nearest_support=Decimal("24400"),
        nearest_resistance=Decimal("24600"),
        signal_strength=Decimal("1"),
        nifty_setup_id=uuid4(),
        option_setup_id=uuid4(),
        status=SignalStatus.ACTIVE,
        triggered_at=datetime.utcnow() - timedelta(minutes=1),
    )
    setup = _fresh_setup(signal)

    signal_repo = MagicMock()
    signal_repo.get_active_signals = AsyncMock(return_value=[signal])
    signal_repo.update = AsyncMock(return_value=signal)
    signal_repo.has_pending_buy_for_signal = AsyncMock(return_value=False)
    signal_repo.has_buy_for_signal = AsyncMock(return_value=False)
    signal_repo.has_buy_for_instrument_today = AsyncMock(return_value=False)
    signal_repo.has_buy_for_equivalent_nifty_setup = AsyncMock(return_value=False)
    signal_repo.has_open_position = AsyncMock(return_value=False)

    setup_repo = _setup_repo_for(signal, nifty=setup)

    session = MagicMock()
    session.commit = AsyncMock()

    with (
        patch("app.services.auto_trade.auto_execute_enabled", return_value=True),
        patch(
            "app.services.market_session.is_trading_window_open", return_value=True
        ),
        patch(
            "app.infrastructure.database.session.async_session_factory",
            return_value=_session_cm(session),
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSignalRepository",
            return_value=signal_repo,
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSetupRepository",
            return_value=setup_repo,
        ),
        patch(
            "app.services.auto_trade._place_system_buy",
            new_callable=AsyncMock,
        ) as buy,
        # Simulate first attempt already missed.
        patch.dict(
            "app.services.auto_trade._buy_attempts",
            {signal.id: 1},
            clear=True,
        ),
    ):
        from app.services import auto_trade as at

        async def _place(sid):
            at._buy_attempts[sid] = at._buy_attempts.get(sid, 0) + 1
            return True

        buy.side_effect = _place
        await retry_pending_auto_buys(Decimal("24510"))
        await retry_pending_auto_buys(Decimal("24510"))

    # Only one retry — second call must not place again.
    buy.assert_awaited_once_with(signal.id)


@pytest.mark.asyncio
async def test_no_rebuy_when_signal_already_has_buy():
    """After a fill (and user sell), do not place another system buy on the same signal."""
    signal = TradeSignal(
        direction=Direction.CE,
        timeframe="3m",
        nifty_value=Decimal("24510"),
        option_symbol="NIFTY CE",
        instrument_key="NSE_FO|y",
        option_premium=Decimal("100"),
        entry_price=Decimal("100"),
        nearest_support=Decimal("24400"),
        nearest_resistance=Decimal("24600"),
        signal_strength=Decimal("1"),
        nifty_setup_id=uuid4(),
        option_setup_id=uuid4(),
        status=SignalStatus.ACTIVE,
        triggered_at=datetime.utcnow() - timedelta(minutes=1),
    )
    setup = _fresh_setup(signal)

    signal_repo = MagicMock()
    signal_repo.get_active_signals = AsyncMock(return_value=[signal])
    signal_repo.update = AsyncMock(return_value=signal)
    signal_repo.has_pending_buy_for_signal = AsyncMock(return_value=False)
    signal_repo.has_buy_for_signal = AsyncMock(return_value=True)
    signal_repo.has_buy_for_instrument_today = AsyncMock(return_value=False)
    signal_repo.has_buy_for_equivalent_nifty_setup = AsyncMock(return_value=False)
    signal_repo.has_open_position = AsyncMock(return_value=False)

    setup_repo = _setup_repo_for(signal, nifty=setup)

    session = MagicMock()
    session.commit = AsyncMock()

    with (
        patch("app.services.auto_trade.auto_execute_enabled", return_value=True),
        patch(
            "app.services.market_session.is_trading_window_open", return_value=True
        ),
        patch(
            "app.infrastructure.database.session.async_session_factory",
            return_value=_session_cm(session),
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSignalRepository",
            return_value=signal_repo,
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSetupRepository",
            return_value=setup_repo,
        ),
        patch("app.services.auto_trade._place_system_buy", new_callable=AsyncMock) as buy,
        patch.dict("app.services.auto_trade._buy_attempts", {}, clear=True),
    ):
        await retry_pending_auto_buys(Decimal("24510"))

    assert signal.status == SignalStatus.EXPIRED
    buy.assert_not_awaited()

    signal = TradeSignal(
        direction=Direction.CE,
        timeframe="3m",
        nifty_value=Decimal("24510"),
        option_symbol="NIFTY CE",
        instrument_key="NSE_FO|y",
        option_premium=Decimal("100"),
        entry_price=Decimal("100"),
        nearest_support=Decimal("24400"),
        nearest_resistance=Decimal("24600"),
        signal_strength=Decimal("1"),
        nifty_setup_id=uuid4(),
        option_setup_id=uuid4(),
        status=SignalStatus.ACTIVE,
        triggered_at=datetime.utcnow() - timedelta(minutes=1),
    )
    setup = _fresh_setup(signal)

    signal_repo = MagicMock()
    signal_repo.get_active_signals = AsyncMock(return_value=[signal])
    signal_repo.update = AsyncMock(return_value=signal)
    signal_repo.has_pending_buy_for_signal = AsyncMock(return_value=False)
    signal_repo.has_buy_for_signal = AsyncMock(return_value=False)
    signal_repo.has_buy_for_instrument_today = AsyncMock(return_value=False)
    signal_repo.has_buy_for_equivalent_nifty_setup = AsyncMock(return_value=False)
    signal_repo.has_open_position = AsyncMock(return_value=False)

    setup_repo = _setup_repo_for(signal, nifty=setup)

    session = MagicMock()
    session.commit = AsyncMock()

    with (
        patch("app.services.auto_trade.auto_execute_enabled", return_value=True),
        patch(
            "app.services.market_session.is_trading_window_open", return_value=True
        ),
        patch(
            "app.infrastructure.database.session.async_session_factory",
            return_value=_session_cm(session),
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSignalRepository",
            return_value=signal_repo,
        ),
        patch(
            "app.infrastructure.database.repositories.trade_repository.TradeSetupRepository",
            return_value=setup_repo,
        ),
        patch("app.services.auto_trade._place_system_buy", new_callable=AsyncMock) as buy,
        patch.dict(
            "app.services.auto_trade._buy_attempts",
            {signal.id: 2},
            clear=True,
        ),
    ):
        await retry_pending_auto_buys(Decimal("24510"))

    assert signal.status == SignalStatus.EXPIRED
    buy.assert_not_awaited()
