import uuid
from datetime import datetime, time

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.core.domain.enums import (
    AssetType,
    Direction,
    LevelType,
    NotificationChannel,
    NotificationStatus,
    OrderStatus,
    SetupStatus,
    SignalStatus,
    Timeframe,
)


class Base(DeclarativeBase):
    pass


class UserModel(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    upstox_user_id: Mapped[str | None] = mapped_column(String(100))
    access_token_encrypted: Mapped[str | None] = mapped_column(Text)
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )

    settings: Mapped["SettingsModel | None"] = relationship(back_populates="user", uselist=False)


class SettingsModel(Base):
    __tablename__ = "settings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), unique=True, nullable=False
    )
    timeframe: Mapped[str] = mapped_column(String(5), default=Timeframe.THREE_MIN.value)
    ce_itm_depth: Mapped[int] = mapped_column(Integer, default=1)
    pe_itm_depth: Mapped[int] = mapped_column(Integer, default=1)
    daily_max_trades: Mapped[int] = mapped_column(Integer, default=5)
    daily_loss_limit: Mapped[float] = mapped_column(Numeric(12, 2), default=5000)
    signal_cooldown_seconds: Mapped[int] = mapped_column(Integer, default=300)
    market_open_time: Mapped[time] = mapped_column(Time, default=time(9, 15))
    market_close_time: Mapped[time] = mapped_column(Time, default=time(15, 30))
    target_points: Mapped[float | None] = mapped_column(Numeric(12, 2))
    stop_loss_points: Mapped[float | None] = mapped_column(Numeric(12, 2))
    sr_min_setup_sr_gap_points: Mapped[float | None] = mapped_column(Numeric(12, 2))
    sr_max_favorable_sr_gap_points: Mapped[float | None] = mapped_column(Numeric(12, 2))
    paper_trading: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    auto_execute_trades: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    filters_enabled: Mapped[dict] = mapped_column(JSONB, default=dict)
    telegram_chat_id: Mapped[str | None] = mapped_column(String(100))
    notification_channels: Mapped[list] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )

    user: Mapped["UserModel"] = relationship(back_populates="settings")


class CandleModel(Base):
    __tablename__ = "candles"
    __table_args__ = (UniqueConstraint("symbol", "timeframe", "timestamp", name="uq_candle"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(5), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    high: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    low: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    close: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, default=0)
    is_closed: Mapped[bool] = mapped_column(default=True, nullable=False)


class OptionCandleModel(Base):
    __tablename__ = "option_candles"
    __table_args__ = (
        UniqueConstraint("instrument_key", "timeframe", "timestamp", name="uq_option_candle"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_key: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    option_symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    option_type: Mapped[str] = mapped_column(String(5), nullable=False)
    strike_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(5), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    high: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    low: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    close: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, default=0)
    oi: Mapped[int] = mapped_column(BigInteger, default=0)


class TradeSetupModel(Base):
    __tablename__ = "trade_setups"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    direction: Mapped[str] = mapped_column(String(5), nullable=False)
    asset_type: Mapped[str] = mapped_column(String(10), nullable=False)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    instrument_key: Mapped[str | None] = mapped_column(String(50))
    timeframe: Mapped[str] = mapped_column(String(5), nullable=False)
    setup_high: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    setup_low: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    candle_count: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default=SetupStatus.PENDING.value)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TradeSignalModel(Base):
    __tablename__ = "trade_signals"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    direction: Mapped[str] = mapped_column(String(5), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(5), nullable=False)
    nifty_value: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    option_symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    instrument_key: Mapped[str] = mapped_column(String(50), nullable=False)
    option_premium: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    entry_price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    nearest_support: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    nearest_resistance: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    signal_strength: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    nifty_setup_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("trade_setups.id"))
    option_setup_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("trade_setups.id"))
    status: Mapped[str] = mapped_column(String(20), default=SignalStatus.ACTIVE.value)
    triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    user_action: Mapped[str | None] = mapped_column(String(20))
    user_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TradeExecutionModel(Base):
    __tablename__ = "trade_executions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    signal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("trade_signals.id"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    order_id: Mapped[str | None] = mapped_column(String(100))
    instrument_key: Mapped[str] = mapped_column(String(50), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    order_type: Mapped[str] = mapped_column(String(20), default="MARKET")
    price: Mapped[float | None] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(20), default=OrderStatus.PENDING.value)
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    pnl: Mapped[float | None] = mapped_column(Numeric(12, 2))
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSONB)


class NotificationModel(Base):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    signal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("trade_signals.id"))
    channel: Mapped[str] = mapped_column(
        Enum(
            NotificationChannel,
            name="notification_channel_enum",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        Enum(
            NotificationStatus,
            name="notification_status_enum",
            values_callable=lambda x: [e.value for e in x],
        ),
        default=NotificationStatus.PENDING.value,
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSONB)


class AuditLogModel(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[dict | None] = mapped_column(JSONB)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class SupportResistanceLevelModel(Base):
    __tablename__ = "support_resistance_levels"
    __table_args__ = (
        UniqueConstraint(
            "symbol",
            "calculation_version",
            "scope",
            "level_type",
            "price",
            name="uq_sr_level_version_price",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    level_type: Mapped[str] = mapped_column(String(30), nullable=False)
    scope: Mapped[str] = mapped_column(String(10), nullable=False, default="global")
    price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    touch_count: Mapped[int] = mapped_column(Integer, default=1)
    volume_score: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    strength: Mapped[float] = mapped_column(Numeric(8, 2), default=0)
    swing_type: Mapped[str | None] = mapped_column(String(20))
    source_data_timeframe: Mapped[str | None] = mapped_column(String(5))
    calculation_version: Mapped[str | None] = mapped_column(String(64), index=True)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )


class TradeFeatureSnapshotModel(Base):
    """ML training row: buy-time features + fill + exit label.

    Isolated from strategy — algo never reads this table to decide trades.
    """

    __tablename__ = "trade_feature_snapshots"
    __table_args__ = (UniqueConstraint("signal_id", name="uq_trade_feature_snapshots_signal"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    signal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("trade_signals.id"), nullable=False, index=True
    )
    execution_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("trade_executions.id"), index=True
    )
    direction: Mapped[str] = mapped_column(String(5), nullable=False)
    timeframe: Mapped[str] = mapped_column(String(5), nullable=False)
    triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    features: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    execution: Mapped[dict | None] = mapped_column(JSONB)
    outcome: Mapped[dict | None] = mapped_column(JSONB)
    # success = target hit, fail = SL hit, other = manual/cancel, null = open
    label: Mapped[str | None] = mapped_column(String(20), index=True)
    ml_score: Mapped[float | None] = mapped_column(Numeric(6, 4))
    ml_model_version: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )


class PriceSpikeEventModel(Base):
    """Sudden NIFTY / ITM option price spikes — for future strategy discovery.

    Observation-only. Strategy engine does not read this table.
    """

    __tablename__ = "price_spike_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    asset_kind: Mapped[str] = mapped_column(String(10), nullable=False, index=True)  # NIFTY | OPTION
    instrument_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    option_type: Mapped[str | None] = mapped_column(String(5))  # CE | PE
    spike_direction: Mapped[str] = mapped_column(String(5), nullable=False)  # up | down
    price_before: Mapped[float] = mapped_column(Numeric(14, 4), nullable=False)
    price_after: Mapped[float] = mapped_column(Numeric(14, 4), nullable=False)
    change_pts: Mapped[float] = mapped_column(Numeric(14, 4), nullable=False)
    change_pct: Mapped[float] = mapped_column(Numeric(10, 4), nullable=False)
    window_sec: Mapped[float] = mapped_column(Numeric(10, 4), nullable=False)
    pts_per_sec: Mapped[float | None] = mapped_column(Numeric(14, 4))
    volume: Mapped[int | None] = mapped_column(Integer)
    nifty_ltp: Mapped[float | None] = mapped_column(Numeric(12, 2))
    context: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class AppOrderModel(Base):
    """Table 1 — what we placed (intent). Tag bridges to Upstox responses."""

    __tablename__ = "app_orders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tag: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    execution_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("trade_executions.id", ondelete="SET NULL"), index=True
    )
    signal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("trade_signals.id", ondelete="SET NULL")
    )
    instrument_key: Mapped[str] = mapped_column(String(50), nullable=False)
    option_symbol: Mapped[str | None] = mapped_column(String(50))
    leg: Mapped[str] = mapped_column(String(10), nullable=False)  # buy | sell
    exit_role: Mapped[str | None] = mapped_column(String(10))  # target | sl | None
    side: Mapped[str] = mapped_column(String(10), nullable=False)  # BUY | SELL
    order_type: Mapped[str] = mapped_column(String(20), nullable=False)  # MARKET | LIMIT | SL
    intent_price: Mapped[float | None] = mapped_column(Numeric(12, 2))
    trigger_price: Mapped[float | None] = mapped_column(Numeric(12, 2))
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="created")
    broker_order_id: Mapped[str | None] = mapped_column(String(100), index=True)
    notes: Mapped[str | None] = mapped_column(String(255))
    meta: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    broker: Mapped["BrokerOrderModel | None"] = relationship(
        back_populates="app_order", uselist=False
    )


class BrokerOrderModel(Base):
    """Table 2 — Upstox WS / API truth. UI should prefer these values."""

    __tablename__ = "broker_orders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    app_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("app_orders.id", ondelete="CASCADE"), index=True
    )
    broker_order_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    tag: Mapped[str | None] = mapped_column(String(40), index=True)
    status: Mapped[str | None] = mapped_column(String(40))
    average_price: Mapped[float | None] = mapped_column(Numeric(12, 2))
    price: Mapped[float | None] = mapped_column(Numeric(12, 2))
    trigger_price: Mapped[float | None] = mapped_column(Numeric(12, 2))
    quantity: Mapped[int | None] = mapped_column(Integer)
    filled_quantity: Mapped[int | None] = mapped_column(Integer)
    pending_quantity: Mapped[int | None] = mapped_column(Integer)
    exchange_order_id: Mapped[str | None] = mapped_column(String(100))
    trading_symbol: Mapped[str | None] = mapped_column(String(80))
    instrument_key: Mapped[str | None] = mapped_column(String(50))
    order_type: Mapped[str | None] = mapped_column(String(20))
    transaction_type: Mapped[str | None] = mapped_column(String(10))
    raw: Mapped[dict | None] = mapped_column(JSONB)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )

    app_order: Mapped["AppOrderModel | None"] = relationship(back_populates="broker")


# ---------------------------------------------------------------------------
# Consolidation Scanner (isolated equity module — do not reuse for NIFTY FO)
# ---------------------------------------------------------------------------


class EquityInstrumentModel(Base):
    """NSE equity (EQ) instrument master synchronized from Upstox BOD."""

    __tablename__ = "equity_instruments"
    __table_args__ = (
        UniqueConstraint("instrument_key", name="uq_equity_instrument_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    exchange: Mapped[str] = mapped_column(String(10), nullable=False, default="NSE")
    segment: Mapped[str] = mapped_column(String(20), nullable=False, default="NSE_EQ")
    instrument_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    trading_symbol: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    company_name: Mapped[str | None] = mapped_column(String(255))
    isin: Mapped[str | None] = mapped_column(String(16), index=True)
    instrument_type: Mapped[str] = mapped_column(String(10), nullable=False, default="EQ")
    security_type: Mapped[str | None] = mapped_column(String(20))
    series: Mapped[str | None] = mapped_column(String(10))
    tick_size: Mapped[float | None] = mapped_column(Numeric(12, 4))
    lot_size: Mapped[int | None] = mapped_column(Integer)
    expiry: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    face_value: Mapped[float | None] = mapped_column(Numeric(12, 4))
    exchange_token: Mapped[str | None] = mapped_column(String(32))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )

    market_caps: Mapped[list["EquityMarketCapModel"]] = relationship(back_populates="equity")
    trade_info: Mapped["EquityTradeInfoModel | None"] = relationship(
        back_populates="equity", uselist=False
    )
    consolidation_results: Mapped[list["ConsolidationResultModel"]] = relationship(
        back_populates="equity"
    )
    wishlist_entries: Mapped[list["WishlistStockModel"]] = relationship(
        back_populates="equity"
    )


class EquityTradeInfoModel(Base):
    """Latest NSE GetQuoteApi tradeInfo snapshot (company mcap, volume, margins)."""

    __tablename__ = "equity_trade_info"
    __table_args__ = (
        UniqueConstraint("equity_id", name="uq_equity_trade_info_equity"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    equity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("equity_instruments.id", ondelete="CASCADE"), index=True
    )
    traded_volume: Mapped[float | None] = mapped_column(Numeric(20, 2))
    traded_value: Mapped[float | None] = mapped_column(Numeric(24, 2))
    total_market_cap: Mapped[float | None] = mapped_column(Numeric(24, 2))
    free_float_market_cap: Mapped[float | None] = mapped_column(Numeric(24, 2))
    impact_cost: Mapped[float | None] = mapped_column(Numeric(12, 6))
    face_value: Mapped[float | None] = mapped_column(Numeric(12, 4))
    applicable_margin_rate: Mapped[float | None] = mapped_column(Numeric(10, 4))
    delivery_to_traded_qty_pct: Mapped[float | None] = mapped_column(Numeric(10, 4))
    issued_size: Mapped[float | None] = mapped_column(Numeric(20, 2))
    last_price: Mapped[float | None] = mapped_column(Numeric(14, 4))
    raw: Mapped[dict | None] = mapped_column(JSONB)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )

    equity: Mapped["EquityInstrumentModel"] = relationship(back_populates="trade_info")


class EquityMarketCapModel(Base):
    """Fundamentals / market-cap snapshot for an equity (quarterly refresh)."""

    __tablename__ = "equity_market_caps"
    __table_args__ = (
        UniqueConstraint("equity_id", "effective_date", "source", name="uq_equity_mcap_period"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    equity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("equity_instruments.id", ondelete="CASCADE"), index=True
    )
    market_cap: Mapped[float | None] = mapped_column(Numeric(20, 2))
    outstanding_shares: Mapped[float | None] = mapped_column(Numeric(20, 2))
    equity_capital: Mapped[float | None] = mapped_column(Numeric(20, 2))
    face_value: Mapped[float | None] = mapped_column(Numeric(12, 4))
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="upstox")
    effective_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    financial_period: Mapped[str | None] = mapped_column(String(40))
    data_status: Mapped[str] = mapped_column(String(20), nullable=False, default="ok")
    raw: Mapped[dict | None] = mapped_column(JSONB)

    equity: Mapped["EquityInstrumentModel"] = relationship(back_populates="market_caps")


class EquityCandleModel(Base):
    """OHLCV store for consolidation scanner equities (separate from NIFTY candles)."""

    __tablename__ = "equity_candles"
    __table_args__ = (
        UniqueConstraint(
            "instrument_key", "timeframe", "timestamp", name="uq_equity_candle"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    instrument_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(5), nullable=False, index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[float] = mapped_column(Numeric(14, 4), nullable=False)
    high: Mapped[float] = mapped_column(Numeric(14, 4), nullable=False)
    low: Mapped[float] = mapped_column(Numeric(14, 4), nullable=False)
    close: Mapped[float] = mapped_column(Numeric(14, 4), nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, default=0)
    is_closed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class ConsolidationResultModel(Base):
    """Cached consolidation detection results (denormalized mcap for filter speed)."""

    __tablename__ = "consolidation_results"
    __table_args__ = (
        UniqueConstraint("equity_id", "timeframe", name="uq_consolidation_equity_tf"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    equity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("equity_instruments.id", ondelete="CASCADE"), index=True
    )
    timeframe: Mapped[str] = mapped_column(String(5), nullable=False, index=True)
    is_consolidating: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    score: Mapped[float] = mapped_column(Numeric(6, 2), nullable=False, default=0, index=True)
    range_high: Mapped[float | None] = mapped_column(Numeric(14, 4))
    range_low: Mapped[float | None] = mapped_column(Numeric(14, 4))
    range_width_percent: Mapped[float | None] = mapped_column(Numeric(10, 4))
    support: Mapped[float | None] = mapped_column(Numeric(14, 4))
    resistance: Mapped[float | None] = mapped_column(Numeric(14, 4))
    support_touches: Mapped[int] = mapped_column(Integer, default=0)
    resistance_touches: Mapped[int] = mapped_column(Integer, default=0)
    atr: Mapped[float | None] = mapped_column(Numeric(14, 4))
    atr_compression: Mapped[float | None] = mapped_column(Numeric(10, 4))
    trend_slope: Mapped[float | None] = mapped_column(Numeric(12, 6))
    duration_candles: Mapped[int] = mapped_column(Integer, default=0)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=0)
    current_price: Mapped[float | None] = mapped_column(Numeric(14, 4))
    market_cap: Mapped[float | None] = mapped_column(Numeric(20, 2), index=True)
    avg_volume: Mapped[float | None] = mapped_column(Numeric(20, 2))
    traded_value: Mapped[float | None] = mapped_column(Numeric(20, 2))
    pressure: Mapped[str | None] = mapped_column(String(20))
    candle_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    algorithm_version: Mapped[str] = mapped_column(String(40), nullable=False, default="consolidation-v1")
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ok")
    details: Mapped[dict | None] = mapped_column(JSONB)

    equity: Mapped["EquityInstrumentModel"] = relationship(back_populates="consolidation_results")


class ConsolidationScanCursorModel(Base):
    """Round-robin cursor so batch jobs rotate through the equity universe."""

    __tablename__ = "consolidation_scan_cursors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    last_symbol: Mapped[str | None] = mapped_column(String(40))
    last_equity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )


# ---------------------------------------------------------------------------
# Chart Patterns — user wishlists (equities only; no FO crossover)
# ---------------------------------------------------------------------------


class WishlistModel(Base):
    __tablename__ = "wishlists"
    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_wishlist_user_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )

    stocks: Mapped[list["WishlistStockModel"]] = relationship(
        back_populates="wishlist", cascade="all, delete-orphan"
    )


class WishlistStockModel(Base):
    __tablename__ = "wishlist_stocks"
    __table_args__ = (
        UniqueConstraint("wishlist_id", "equity_id", name="uq_wishlist_stock"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    wishlist_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("wishlists.id", ondelete="CASCADE"), nullable=False, index=True
    )
    equity_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("equity_instruments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow
    )

    wishlist: Mapped["WishlistModel"] = relationship(back_populates="stocks")
    equity: Mapped["EquityInstrumentModel"] = relationship(back_populates="wishlist_entries")
