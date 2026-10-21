"""Add app_orders (intent) + broker_orders (Upstox truth) bridge tables.

Revision ID: 007
Revises: 006
Create Date: 2026-08-25
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "007"
down_revision: Union[str, None] = "006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "app_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tag", sa.String(40), nullable=False),
        sa.Column(
            "execution_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("trade_executions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "signal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("trade_signals.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("instrument_key", sa.String(50), nullable=False),
        sa.Column("option_symbol", sa.String(50), nullable=True),
        sa.Column("leg", sa.String(10), nullable=False),
        sa.Column("exit_role", sa.String(10), nullable=True),
        sa.Column("side", sa.String(10), nullable=False),
        sa.Column("order_type", sa.String(20), nullable=False),
        sa.Column("intent_price", sa.Numeric(12, 2), nullable=True),
        sa.Column("trigger_price", sa.Numeric(12, 2), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="created"),
        sa.Column("broker_order_id", sa.String(100), nullable=True),
        sa.Column("notes", sa.String(255), nullable=True),
        sa.Column("meta", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("tag", name="uq_app_orders_tag"),
    )
    op.create_index("ix_app_orders_execution_id", "app_orders", ["execution_id"])
    op.create_index("ix_app_orders_broker_order_id", "app_orders", ["broker_order_id"])

    op.create_table(
        "broker_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "app_order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("app_orders.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("broker_order_id", sa.String(100), nullable=False),
        sa.Column("tag", sa.String(40), nullable=True),
        sa.Column("status", sa.String(40), nullable=True),
        sa.Column("average_price", sa.Numeric(12, 2), nullable=True),
        sa.Column("price", sa.Numeric(12, 2), nullable=True),
        sa.Column("trigger_price", sa.Numeric(12, 2), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column("filled_quantity", sa.Integer(), nullable=True),
        sa.Column("pending_quantity", sa.Integer(), nullable=True),
        sa.Column("exchange_order_id", sa.String(100), nullable=True),
        sa.Column("trading_symbol", sa.String(80), nullable=True),
        sa.Column("instrument_key", sa.String(50), nullable=True),
        sa.Column("order_type", sa.String(20), nullable=True),
        sa.Column("transaction_type", sa.String(10), nullable=True),
        sa.Column("raw", postgresql.JSONB(), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("broker_order_id", name="uq_broker_orders_broker_order_id"),
    )
    op.create_index("ix_broker_orders_app_order_id", "broker_orders", ["app_order_id"])
    op.create_index("ix_broker_orders_tag", "broker_orders", ["tag"])


def downgrade() -> None:
    op.drop_index("ix_broker_orders_tag", table_name="broker_orders")
    op.drop_index("ix_broker_orders_app_order_id", table_name="broker_orders")
    op.drop_table("broker_orders")
    op.drop_index("ix_app_orders_broker_order_id", table_name="app_orders")
    op.drop_index("ix_app_orders_execution_id", table_name="app_orders")
    op.drop_table("app_orders")
