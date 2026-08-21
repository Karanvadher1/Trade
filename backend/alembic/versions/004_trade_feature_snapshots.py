"""Add trade_feature_snapshots for ML data gathering

Revision ID: 004
Revises: 003
Create Date: 2026-08-21
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "trade_feature_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("signal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("execution_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("direction", sa.String(length=5), nullable=False),
        sa.Column("timeframe", sa.String(length=5), nullable=False),
        sa.Column("triggered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("features", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("execution", postgresql.JSONB(), nullable=True),
        sa.Column("outcome", postgresql.JSONB(), nullable=True),
        sa.Column("label", sa.String(length=20), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["signal_id"], ["trade_signals.id"]),
        sa.ForeignKeyConstraint(["execution_id"], ["trade_executions.id"]),
        sa.UniqueConstraint("signal_id", name="uq_trade_feature_snapshots_signal"),
    )
    op.create_index(
        "ix_trade_feature_snapshots_signal_id",
        "trade_feature_snapshots",
        ["signal_id"],
    )
    op.create_index(
        "ix_trade_feature_snapshots_execution_id",
        "trade_feature_snapshots",
        ["execution_id"],
    )
    op.create_index(
        "ix_trade_feature_snapshots_label",
        "trade_feature_snapshots",
        ["label"],
    )


def downgrade() -> None:
    op.drop_index("ix_trade_feature_snapshots_label", table_name="trade_feature_snapshots")
    op.drop_index(
        "ix_trade_feature_snapshots_execution_id", table_name="trade_feature_snapshots"
    )
    op.drop_index(
        "ix_trade_feature_snapshots_signal_id", table_name="trade_feature_snapshots"
    )
    op.drop_table("trade_feature_snapshots")
