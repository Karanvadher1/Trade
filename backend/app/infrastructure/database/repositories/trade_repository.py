from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.domain.entities.trade_setup import TradeSetup
from app.core.domain.entities.trade_signal import TradeSignal
from app.core.domain.enums import AssetType, Direction, SetupStatus, SignalStatus
from app.core.interfaces.repositories import ITradeSetupRepository, ITradeSignalRepository
from app.infrastructure.database.models import TradeExecutionModel, TradeSetupModel, TradeSignalModel


def _live_trade_execution_clause():
    """Only executions that count toward daily max trades."""
    meta = TradeExecutionModel.metadata_
    order_id = TradeExecutionModel.order_id
    sandbox_meta = or_(
        meta["sandbox"].astext.in_(["true", "True"]),
        meta["paper_trading"].astext.in_(["true", "True"]),
    )
    mock_order_id = or_(
        order_id.like("MOCK-%"),
        order_id.like("LIMIT-MOCK-%"),
    )
    return not_(or_(sandbox_meta, mock_order_id))


def _setup_to_entity(model: TradeSetupModel) -> TradeSetup:
    return TradeSetup(
        id=model.id,
        direction=Direction(model.direction),
        asset_type=AssetType(model.asset_type),
        symbol=model.symbol,
        instrument_key=model.instrument_key,
        timeframe=model.timeframe,
        setup_high=Decimal(str(model.setup_high)),
        setup_low=Decimal(str(model.setup_low)),
        candle_count=model.candle_count,
        status=SetupStatus(model.status),
        detected_at=model.detected_at,
        confirmed_at=model.confirmed_at,
        expires_at=model.expires_at,
    )


def _signal_to_entity(model: TradeSignalModel) -> TradeSignal:
    return TradeSignal(
        id=model.id,
        direction=Direction(model.direction),
        timeframe=model.timeframe,
        nifty_value=Decimal(str(model.nifty_value)),
        option_symbol=model.option_symbol,
        instrument_key=model.instrument_key,
        option_premium=Decimal(str(model.option_premium)),
        entry_price=Decimal(str(model.entry_price)),
        nearest_support=Decimal(str(model.nearest_support)),
        nearest_resistance=Decimal(str(model.nearest_resistance)),
        signal_strength=Decimal(str(model.signal_strength)),
        nifty_setup_id=model.nifty_setup_id,
        option_setup_id=model.option_setup_id,
        status=SignalStatus(model.status),
        triggered_at=model.triggered_at,
        user_action=model.user_action,
        user_action_at=model.user_action_at,
    )


class TradeSetupRepository(ITradeSetupRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, setup: TradeSetup) -> TradeSetup:
        model = TradeSetupModel(
            id=setup.id,
            direction=setup.direction.value,
            asset_type=setup.asset_type.value,
            symbol=setup.symbol,
            instrument_key=setup.instrument_key,
            timeframe=setup.timeframe,
            setup_high=setup.setup_high,
            setup_low=setup.setup_low,
            candle_count=setup.candle_count,
            status=setup.status.value,
            detected_at=setup.detected_at,
            confirmed_at=setup.confirmed_at,
            expires_at=setup.expires_at,
        )
        self._session.add(model)
        await self._session.flush()
        return setup

    async def get_by_id(self, setup_id: UUID) -> TradeSetup | None:
        result = await self._session.execute(
            select(TradeSetupModel).where(TradeSetupModel.id == setup_id)
        )
        model = result.scalar_one_or_none()
        return _setup_to_entity(model) if model else None

    async def get_active_setups(self, timeframe: str | None = None) -> list[TradeSetup]:
        query = select(TradeSetupModel).where(
            TradeSetupModel.status.in_([SetupStatus.CONFIRMED.value])
        )
        if timeframe:
            query = query.where(TradeSetupModel.timeframe == timeframe)
        result = await self._session.execute(query.order_by(TradeSetupModel.detected_at.desc()))
        return [_setup_to_entity(m) for m in result.scalars().all()]

    async def get_pending_setups(self, timeframe: str | None = None) -> list[TradeSetup]:
        query = select(TradeSetupModel).where(TradeSetupModel.status == SetupStatus.PENDING.value)
        if timeframe:
            query = query.where(TradeSetupModel.timeframe == timeframe)
        result = await self._session.execute(query.order_by(TradeSetupModel.detected_at.desc()))
        return [_setup_to_entity(m) for m in result.scalars().all()]

    async def update(self, setup: TradeSetup) -> TradeSetup:
        result = await self._session.execute(
            select(TradeSetupModel).where(TradeSetupModel.id == setup.id)
        )
        model = result.scalar_one()
        model.status = setup.status.value
        model.confirmed_at = setup.confirmed_at
        model.expires_at = setup.expires_at
        await self._session.flush()
        return setup

    async def expire_due_setups(self, now: datetime) -> list[TradeSetup]:
        result = await self._session.execute(
            select(TradeSetupModel).where(
                TradeSetupModel.status.in_(
                    [SetupStatus.PENDING.value, SetupStatus.CONFIRMED.value]
                ),
                TradeSetupModel.expires_at.isnot(None),
                TradeSetupModel.expires_at < now,
            )
        )
        expired: list[TradeSetup] = []
        for model in result.scalars().all():
            model.status = SetupStatus.EXPIRED.value
            entity = _setup_to_entity(model)
            entity.status = SetupStatus.EXPIRED
            expired.append(entity)
        await self._session.flush()
        return expired


class TradeSignalRepository(ITradeSignalRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save(self, signal: TradeSignal) -> TradeSignal:
        model = TradeSignalModel(
            id=signal.id,
            direction=signal.direction.value,
            timeframe=signal.timeframe,
            nifty_value=signal.nifty_value,
            option_symbol=signal.option_symbol,
            instrument_key=signal.instrument_key,
            option_premium=signal.option_premium,
            entry_price=signal.entry_price,
            nearest_support=signal.nearest_support,
            nearest_resistance=signal.nearest_resistance,
            signal_strength=signal.signal_strength,
            nifty_setup_id=signal.nifty_setup_id,
            option_setup_id=signal.option_setup_id,
            status=signal.status.value,
            triggered_at=signal.triggered_at,
            user_action=signal.user_action,
            user_action_at=signal.user_action_at,
        )
        self._session.add(model)
        await self._session.flush()
        return signal

    async def get_by_id(self, signal_id: UUID) -> TradeSignal | None:
        result = await self._session.execute(
            select(TradeSignalModel).where(TradeSignalModel.id == signal_id)
        )
        model = result.scalar_one_or_none()
        return _signal_to_entity(model) if model else None

    async def get_active_signals(self) -> list[TradeSignal]:
        result = await self._session.execute(
            select(TradeSignalModel)
            .where(TradeSignalModel.status == SignalStatus.ACTIVE.value)
            .order_by(TradeSignalModel.triggered_at.desc())
        )
        return [_signal_to_entity(m) for m in result.scalars().all()]

    async def get_triggered_signals(self, limit: int = 50) -> list[TradeSignal]:
        result = await self._session.execute(
            select(TradeSignalModel).order_by(TradeSignalModel.triggered_at.desc()).limit(limit)
        )
        return [_signal_to_entity(m) for m in result.scalars().all()]

    async def update(self, signal: TradeSignal) -> TradeSignal:
        result = await self._session.execute(
            select(TradeSignalModel).where(TradeSignalModel.id == signal.id)
        )
        model = result.scalar_one()
        model.status = signal.status.value
        model.user_action = signal.user_action
        model.user_action_at = signal.user_action_at
        await self._session.flush()
        return signal

    async def count_today_executions(self) -> int:
        """Count today's live broker executions (sandbox/paper trades excluded)."""
        today = datetime.now(timezone.utc).date()
        result = await self._session.execute(
            select(func.count())
            .select_from(TradeExecutionModel)
            .where(
                func.date(TradeExecutionModel.executed_at) == today,
                _live_trade_execution_clause(),
            )
        )
        return result.scalar() or 0

    async def count_today_buy_executions(self) -> int:
        """Count today's buy legs (paper + live) for daily trade limits."""
        today = datetime.now(timezone.utc).date()
        meta = TradeExecutionModel.metadata_
        result = await self._session.execute(
            select(func.count())
            .select_from(TradeExecutionModel)
            .where(
                func.date(TradeExecutionModel.executed_at) == today,
                TradeExecutionModel.order_type.ilike("%BUY%"),
                or_(meta["leg"].astext.is_(None), meta["leg"].astext != "sell"),
            )
        )
        return result.scalar() or 0

    async def sum_today_pnl(self) -> float:
        """Sum realized PnL for completed buy legs today (IST). Sell legs excluded."""
        from app.services.trading_day import ist_day_bounds_utc

        start, end = ist_day_bounds_utc()
        meta = TradeExecutionModel.metadata_
        result = await self._session.execute(
            select(func.coalesce(func.sum(TradeExecutionModel.pnl), 0))
            .select_from(TradeExecutionModel)
            .where(
                TradeExecutionModel.executed_at >= start,
                TradeExecutionModel.executed_at <= end,
                TradeExecutionModel.pnl.isnot(None),
                or_(meta["leg"].astext.is_(None), meta["leg"].astext != "sell"),
                or_(
                    meta["phase"].astext == "complete",
                    TradeExecutionModel.status.in_(["filled", "complete", "completed"]),
                ),
            )
        )
        return float(result.scalar() or 0)

    async def has_open_position(self) -> bool:
        meta = TradeExecutionModel.metadata_
        result = await self._session.execute(
            select(func.count())
            .select_from(TradeExecutionModel)
            .where(
                or_(meta["leg"].astext.is_(None), meta["leg"].astext != "sell"),
                meta["phase"].astext.in_(
                    ["submitting", "buy_pending", "awaiting_sell", "sell_pending"]
                ),
                TradeExecutionModel.status.notin_(["cancelled", "rejected", "failed"]),
            )
        )
        return (result.scalar() or 0) > 0

    def _buy_leg_clause(self):
        meta = TradeExecutionModel.metadata_
        return (
            TradeExecutionModel.order_type.ilike("%BUY%"),
            or_(meta["leg"].astext.is_(None), meta["leg"].astext != "sell"),
        )

    def _buy_execution_clause(self):
        return (
            *self._buy_leg_clause(),
            TradeExecutionModel.status.notin_(["cancelled", "rejected", "failed"]),
        )

    def _pending_buy_clause(self):
        meta = TradeExecutionModel.metadata_
        return and_(
            *self._buy_leg_clause(),
            TradeExecutionModel.status.notin_(
                ["cancelled", "rejected", "filled", "complete", "completed"]
            ),
            or_(
                meta["phase"].astext == "submitting",
                meta["phase"].astext == "buy_pending",
                and_(
                    meta["phase"].astext == "awaiting_sell",
                    or_(
                        meta["entry_status"].astext == "OPEN",
                        meta["entry_status"].astext.is_(None),
                    ),
                ),
                TradeExecutionModel.status.in_(
                    ["pending", "open", "placed", "active", "awaiting_sell"]
                ),
            ),
        )

    def _open_buy_phase_clause(self):
        """Buy still live — submitting through exits pending (not completed round-trip)."""
        meta = TradeExecutionModel.metadata_
        return and_(
            *self._buy_leg_clause(),
            TradeExecutionModel.status.notin_(["cancelled", "rejected", "failed"]),
            or_(
                meta["phase"].astext.in_(
                    ["submitting", "buy_pending", "awaiting_sell", "sell_pending"]
                ),
                TradeExecutionModel.status.in_(
                    ["pending", "open", "placed", "active", "awaiting_sell", "sell_pending"]
                ),
            ),
            # Completed round-trips keep status filled/completed with phase=complete.
            or_(
                meta["phase"].astext.is_(None),
                meta["phase"].astext != "complete",
            ),
        )

    async def seconds_since_last_buy(self) -> float | None:
        result = await self._session.execute(
            select(TradeExecutionModel.executed_at)
            .where(*self._buy_execution_clause())
            .order_by(TradeExecutionModel.executed_at.desc())
            .limit(1)
        )
        ts = result.scalar_one_or_none()
        if ts is None:
            return None
        now = datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return (now - ts).total_seconds()

    def _setup_buy_placed_clause(self):
        """Any non-failed buy for a setup — one buy(+sell) per setup id; completed blocks that id."""
        return and_(
            *self._buy_leg_clause(),
            TradeExecutionModel.status.notin_(["cancelled", "rejected", "failed"]),
        )

    def _today_ist_execution_clause(self):
        """True when executed_at falls on today's calendar date in Asia/Kolkata.

        ``executed_at`` is timestamptz. Use a single zone conversion — do not wrap
        ``timezone('UTC', …)`` first (that shifts IST mornings onto the prior day).
        """
        return func.date(
            func.timezone("Asia/Kolkata", TradeExecutionModel.executed_at)
        ) == func.date(func.timezone("Asia/Kolkata", func.now()))

    async def has_buy_for_signal(self, signal_id: UUID) -> bool:
        """True when this signal already has a non-failed buy (filled or closed)."""
        result = await self._session.execute(
            select(func.count())
            .select_from(TradeExecutionModel)
            .where(
                TradeExecutionModel.signal_id == signal_id,
                self._setup_buy_placed_clause(),
            )
        )
        return (result.scalar() or 0) > 0

    async def has_buy_for_setup_pair(
        self, nifty_setup_id: UUID, option_setup_id: UUID
    ) -> bool:
        result = await self._session.execute(
            select(func.count())
            .select_from(TradeExecutionModel)
            .join(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
            .where(
                TradeSignalModel.nifty_setup_id == nifty_setup_id,
                TradeSignalModel.option_setup_id == option_setup_id,
                self._setup_buy_placed_clause(),
            )
        )
        return (result.scalar() or 0) > 0

    async def has_buy_for_nifty_setup(self, nifty_setup_id: UUID) -> bool:
        result = await self._session.execute(
            select(func.count())
            .select_from(TradeExecutionModel)
            .join(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
            .where(
                TradeSignalModel.nifty_setup_id == nifty_setup_id,
                self._setup_buy_placed_clause(),
            )
        )
        return (result.scalar() or 0) > 0

    async def has_buy_for_instrument_today(self, instrument_key: str) -> bool:
        """True when this option still has an open/pending buy (not after Target/SL complete).

        A later breakout at a new time gets a new setup id and may buy the same
        contract again once the prior round-trip is complete.
        """
        from app.infrastructure.upstox.instrument_keys import normalize_instrument_key

        norm = normalize_instrument_key(instrument_key)
        if not norm:
            return False
        result = await self._session.execute(
            select(TradeExecutionModel.instrument_key).where(
                self._open_buy_phase_clause(),
                self._today_ist_execution_clause(),
            )
        )
        for (key,) in result.all():
            if key and normalize_instrument_key(str(key)) == norm:
                return True
        return False

    async def has_buy_for_equivalent_nifty_setup(
        self,
        direction: Direction | str,
        timeframe: str,
        setup_high: Decimal,
        setup_low: Decimal,
        *,
        confirmed_at: datetime | None = None,
    ) -> bool:
        """True when this breakout *event* was already bought (even after Target/SL).

        Identity is direction + confirmation time (±2 minutes). Levels and
        timeframe are ignored so a 1m/3m rescan or slight high/low drift cannot
        rebuy the same 10:15 breakout. A later 11:55 breakout stays allowed.
        """
        if confirmed_at is None:
            return False

        dir_val = direction.value if isinstance(direction, Direction) else str(direction)
        conf = confirmed_at
        if conf.tzinfo is not None:
            conf = conf.astimezone(timezone.utc).replace(tzinfo=None)

        result = await self._session.execute(
            select(
                TradeSetupModel.confirmed_at,
            )
            .select_from(TradeExecutionModel)
            .join(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
            .join(TradeSetupModel, TradeSignalModel.nifty_setup_id == TradeSetupModel.id)
            .where(
                self._setup_buy_placed_clause(),
                TradeSetupModel.direction == dir_val,
                TradeSetupModel.asset_type == AssetType.NIFTY.value,
                self._today_ist_execution_clause(),
            )
        )
        # ±2 minutes covers bucket edge / 1m vs 3m confirm skew for one event.
        window = timedelta(minutes=2)
        for (other_conf,) in result.all():
            if other_conf is None:
                continue
            other = other_conf
            if other.tzinfo is not None:
                other = other.astimezone(timezone.utc).replace(tzinfo=None)
            if abs(other - conf) <= window:
                return True
        return False

    async def has_pending_buy_for_signal(self, signal_id: UUID) -> bool:
        result = await self._session.execute(
            select(func.count())
            .select_from(TradeExecutionModel)
            .where(
                TradeExecutionModel.signal_id == signal_id,
                self._pending_buy_clause(),
            )
        )
        return (result.scalar() or 0) > 0

    async def has_pending_buy_for_setup_pair(
        self, nifty_setup_id: UUID, option_setup_id: UUID
    ) -> bool:
        result = await self._session.execute(
            select(func.count())
            .select_from(TradeExecutionModel)
            .join(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
            .where(
                TradeSignalModel.nifty_setup_id == nifty_setup_id,
                TradeSignalModel.option_setup_id == option_setup_id,
                self._pending_buy_clause(),
            )
        )
        return (result.scalar() or 0) > 0

    async def has_pending_buy_for_nifty_setup(self, nifty_setup_id: UUID) -> bool:
        result = await self._session.execute(
            select(func.count())
            .select_from(TradeExecutionModel)
            .join(TradeSignalModel, TradeExecutionModel.signal_id == TradeSignalModel.id)
            .where(
                TradeSignalModel.nifty_setup_id == nifty_setup_id,
                self._pending_buy_clause(),
            )
        )
        return (result.scalar() or 0) > 0
