"""Initial schema

Revision ID: 001
Revises:
Create Date: 2026-06-05
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(255), unique=True, nullable=False),
        sa.Column("upstox_user_id", sa.String(100)),
        sa.Column("access_token_encrypted", sa.Text),
        sa.Column("refresh_token_encrypted", sa.Text),
        sa.Column("token_expires_at", sa.DateTime(timezone=True)),
        sa.Column("is_active", sa.Boolean, default=True),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), unique=True),
        sa.Column("timeframe", sa.String(5), default="3m"),
        sa.Column("ce_itm_depth", sa.Integer, default=1),
        sa.Column("pe_itm_depth", sa.Integer, default=1),
        sa.Column("daily_max_trades", sa.Integer, default=5),
        sa.Column("daily_loss_limit", sa.Numeric(12, 2), default=5000),
        sa.Column("signal_cooldown_seconds", sa.Integer, default=300),
        sa.Column("market_open_time", sa.Time, default="09:15"),
        sa.Column("market_close_time", sa.Time, default="15:30"),
        sa.Column("target_points", sa.Numeric(12, 2)),
        sa.Column("stop_loss_points", sa.Numeric(12, 2)),
        sa.Column("filters_enabled", postgresql.JSONB, default={}),
        sa.Column("telegram_chat_id", sa.String(100)),
        sa.Column("notification_channels", postgresql.JSONB, default=[]),
        sa.Column("created_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "candles",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("symbol", sa.String(20), nullable=False, index=True),
        sa.Column("timeframe", sa.String(5), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(12, 2), nullable=False),
        sa.Column("high", sa.Numeric(12, 2), nullable=False),
        sa.Column("low", sa.Numeric(12, 2), nullable=False),
        sa.Column("close", sa.Numeric(12, 2), nullable=False),
        sa.Column("volume", sa.BigInteger, default=0),
        sa.UniqueConstraint("symbol", "timeframe", "timestamp", name="uq_candle"),
    )

    op.create_table(
        "option_candles",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("instrument_key", sa.String(50), nullable=False, index=True),
        sa.Column("option_symbol", sa.String(50), nullable=False),
        sa.Column("option_type", sa.String(5), nullable=False),
        sa.Column("strike_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("timeframe", sa.String(5), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(12, 2), nullable=False),
        sa.Column("high", sa.Numeric(12, 2), nullable=False),
        sa.Column("low", sa.Numeric(12, 2), nullable=False),
        sa.Column("close", sa.Numeric(12, 2), nullable=False),
        sa.Column("volume", sa.BigInteger, default=0),
        sa.Column("oi", sa.BigInteger, default=0),
        sa.UniqueConstraint("instrument_key", "timeframe", "timestamp", name="uq_option_candle"),
    )

    op.create_table(
        "trade_setups",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("direction", sa.String(5), nullable=False),
        sa.Column("asset_type", sa.String(10), nullable=False),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("instrument_key", sa.String(50)),
        sa.Column("timeframe", sa.String(5), nullable=False),
        sa.Column("setup_high", sa.Numeric(12, 2), nullable=False),
        sa.Column("setup_low", sa.Numeric(12, 2), nullable=False),
        sa.Column("candle_count", sa.Integer, nullable=False),
        sa.Column("status", sa.String(20), default="pending"),
        sa.Column("detected_at", sa.DateTime(timezone=True)),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "trade_signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("direction", sa.String(5), nullable=False),
        sa.Column("timeframe", sa.String(5), nullable=False),
        sa.Column("nifty_value", sa.Numeric(12, 2), nullable=False),
        sa.Column("option_symbol", sa.String(50), nullable=False),
        sa.Column("instrument_key", sa.String(50), nullable=False),
        sa.Column("option_premium", sa.Numeric(12, 2), nullable=False),
        sa.Column("entry_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("nearest_support", sa.Numeric(12, 2), nullable=False),
        sa.Column("nearest_resistance", sa.Numeric(12, 2), nullable=False),
        sa.Column("signal_strength", sa.Numeric(5, 2), nullable=False),
        sa.Column("nifty_setup_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("trade_setups.id")),
        sa.Column("option_setup_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("trade_setups.id")),
        sa.Column("status", sa.String(20), default="active"),
        sa.Column("triggered_at", sa.DateTime(timezone=True)),
        sa.Column("user_action", sa.String(20)),
        sa.Column("user_action_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "trade_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("signal_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("trade_signals.id")),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("order_id", sa.String(100)),
        sa.Column("instrument_key", sa.String(50), nullable=False),
        sa.Column("quantity", sa.Integer, nullable=False),
        sa.Column("order_type", sa.String(20), default="MARKET"),
        sa.Column("price", sa.Numeric(12, 2)),
        sa.Column("status", sa.String(20), default="pending"),
        sa.Column("executed_at", sa.DateTime(timezone=True)),
        sa.Column("pnl", sa.Numeric(12, 2)),
        sa.Column("metadata", postgresql.JSONB),
    )

    op.create_table(
        "notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("signal_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("trade_signals.id")),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("status", sa.String(20), default="pending"),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("metadata", postgresql.JSONB),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=False),
        sa.Column("entity_id", sa.String(100), nullable=False),
        sa.Column("details", postgresql.JSONB),
        sa.Column("ip_address", sa.String(45)),
        sa.Column("created_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "support_resistance_levels",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("symbol", sa.String(20), nullable=False, index=True),
        sa.Column("level_type", sa.String(30), nullable=False),
        sa.Column("price", sa.Numeric(12, 2), nullable=False),
        sa.Column("touch_count", sa.Integer, default=1),
        sa.Column("volume_score", sa.Numeric(5, 2), default=0),
        sa.Column("computed_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    for table in [
        "support_resistance_levels",
        "audit_logs",
        "notifications",
        "trade_executions",
        "trade_signals",
        "trade_setups",
        "option_candles",
        "candles",
        "settings",
        "users",
    ]:
        op.drop_table(table)
