"""Consolidation scanner tables (equity master, mcap, candles, results)

Revision ID: 011
Revises: 010
Create Date: 2026-09-12
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "011"
down_revision: Union[str, None] = "010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "equity_instruments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("exchange", sa.String(10), nullable=False, server_default="NSE"),
        sa.Column("segment", sa.String(20), nullable=False, server_default="NSE_EQ"),
        sa.Column("instrument_key", sa.String(64), nullable=False),
        sa.Column("trading_symbol", sa.String(40), nullable=False),
        sa.Column("company_name", sa.String(255)),
        sa.Column("isin", sa.String(16)),
        sa.Column("instrument_type", sa.String(10), nullable=False, server_default="EQ"),
        sa.Column("security_type", sa.String(20)),
        sa.Column("series", sa.String(10)),
        sa.Column("tick_size", sa.Numeric(12, 4)),
        sa.Column("lot_size", sa.Integer()),
        sa.Column("expiry", sa.DateTime(timezone=True)),
        sa.Column("face_value", sa.Numeric(12, 4)),
        sa.Column("exchange_token", sa.String(32)),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("instrument_key", name="uq_equity_instrument_key"),
    )
    op.create_index("ix_equity_instruments_instrument_key", "equity_instruments", ["instrument_key"])
    op.create_index("ix_equity_instruments_trading_symbol", "equity_instruments", ["trading_symbol"])
    op.create_index("ix_equity_instruments_isin", "equity_instruments", ["isin"])
    op.create_index("ix_equity_instruments_is_active", "equity_instruments", ["is_active"])

    op.create_table(
        "equity_market_caps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "equity_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("equity_instruments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("market_cap", sa.Numeric(20, 2)),
        sa.Column("outstanding_shares", sa.Numeric(20, 2)),
        sa.Column("equity_capital", sa.Numeric(20, 2)),
        sa.Column("face_value", sa.Numeric(12, 4)),
        sa.Column("source", sa.String(40), nullable=False, server_default="upstox"),
        sa.Column("effective_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("financial_period", sa.String(40)),
        sa.Column("data_status", sa.String(20), nullable=False, server_default="ok"),
        sa.Column("raw", postgresql.JSONB()),
        sa.UniqueConstraint("equity_id", "effective_date", "source", name="uq_equity_mcap_period"),
    )
    op.create_index("ix_equity_market_caps_equity_id", "equity_market_caps", ["equity_id"])
    op.create_index("ix_equity_market_caps_effective_date", "equity_market_caps", ["effective_date"])

    op.create_table(
        "equity_candles",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("instrument_key", sa.String(64), nullable=False),
        sa.Column("timeframe", sa.String(5), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(14, 4), nullable=False),
        sa.Column("high", sa.Numeric(14, 4), nullable=False),
        sa.Column("low", sa.Numeric(14, 4), nullable=False),
        sa.Column("close", sa.Numeric(14, 4), nullable=False),
        sa.Column("volume", sa.BigInteger(), server_default="0"),
        sa.Column("is_closed", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("instrument_key", "timeframe", "timestamp", name="uq_equity_candle"),
    )
    op.create_index("ix_equity_candles_instrument_key", "equity_candles", ["instrument_key"])
    op.create_index("ix_equity_candles_timeframe", "equity_candles", ["timeframe"])
    op.create_index(
        "ix_equity_candles_key_tf_ts",
        "equity_candles",
        ["instrument_key", "timeframe", "timestamp"],
    )

    op.create_table(
        "consolidation_results",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "equity_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("equity_instruments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("timeframe", sa.String(5), nullable=False),
        sa.Column("is_consolidating", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("score", sa.Numeric(6, 2), nullable=False, server_default="0"),
        sa.Column("range_high", sa.Numeric(14, 4)),
        sa.Column("range_low", sa.Numeric(14, 4)),
        sa.Column("range_width_percent", sa.Numeric(10, 4)),
        sa.Column("support", sa.Numeric(14, 4)),
        sa.Column("resistance", sa.Numeric(14, 4)),
        sa.Column("support_touches", sa.Integer(), server_default="0"),
        sa.Column("resistance_touches", sa.Integer(), server_default="0"),
        sa.Column("atr", sa.Numeric(14, 4)),
        sa.Column("atr_compression", sa.Numeric(10, 4)),
        sa.Column("trend_slope", sa.Numeric(12, 6)),
        sa.Column("duration_candles", sa.Integer(), server_default="0"),
        sa.Column("duration_minutes", sa.Integer(), server_default="0"),
        sa.Column("current_price", sa.Numeric(14, 4)),
        sa.Column("market_cap", sa.Numeric(20, 2)),
        sa.Column("avg_volume", sa.Numeric(20, 2)),
        sa.Column("traded_value", sa.Numeric(20, 2)),
        sa.Column("pressure", sa.String(20)),
        sa.Column("candle_timestamp", sa.DateTime(timezone=True)),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="ok"),
        sa.Column("details", postgresql.JSONB()),
        sa.UniqueConstraint("equity_id", "timeframe", name="uq_consolidation_equity_tf"),
    )
    op.create_index("ix_consolidation_results_equity_id", "consolidation_results", ["equity_id"])
    op.create_index("ix_consolidation_results_timeframe", "consolidation_results", ["timeframe"])
    op.create_index("ix_consolidation_results_score", "consolidation_results", ["score"])
    op.create_index("ix_consolidation_results_market_cap", "consolidation_results", ["market_cap"])
    op.create_index("ix_consolidation_results_detected_at", "consolidation_results", ["detected_at"])
    op.create_index(
        "ix_consolidation_results_is_consolidating",
        "consolidation_results",
        ["is_consolidating"],
    )

    op.create_table(
        "consolidation_scan_cursors",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_name", sa.String(64), nullable=False),
        sa.Column("last_symbol", sa.String(40)),
        sa.Column("last_equity_id", postgresql.UUID(as_uuid=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("job_name", name="uq_consolidation_scan_cursor_job"),
    )


def downgrade() -> None:
    op.drop_table("consolidation_scan_cursors")
    op.drop_table("consolidation_results")
    op.drop_table("equity_candles")
    op.drop_table("equity_market_caps")
    op.drop_table("equity_instruments")
