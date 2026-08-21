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
    OptionType,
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
    option_type: Mapped[str] = mapped_column(
        Enum(OptionType, name="option_type_enum", values_callable=lambda x: [e.value for e in x]),
        nullable=False,
    )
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

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    level_type: Mapped[str] = mapped_column(String(30), nullable=False)
    price: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    touch_count: Mapped[int] = mapped_column(Integer, default=1)
    volume_score: Mapped[float] = mapped_column(Numeric(5, 2), default=0)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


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
