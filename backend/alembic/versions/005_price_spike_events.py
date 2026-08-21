"""Add price_spike_events for sudden NIFTY/option move capture

Revision ID: 005
Revises: 004
Create Date: 2026-08-21
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "price_spike_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("asset_kind", sa.String(length=10), nullable=False),
        sa.Column("instrument_key", sa.String(length=80), nullable=False),
        sa.Column("symbol", sa.String(length=50), nullable=False),
        sa.Column("option_type", sa.String(length=5), nullable=True),
        sa.Column("spike_direction", sa.String(length=5), nullable=False),
        sa.Column("price_before", sa.Numeric(14, 4), nullable=False),
        sa.Column("price_after", sa.Numeric(14, 4), nullable=False),
        sa.Column("change_pts", sa.Numeric(14, 4), nullable=False),
        sa.Column("change_pct", sa.Numeric(10, 4), nullable=False),
        sa.Column("window_sec", sa.Numeric(10, 4), nullable=False),
        sa.Column("pts_per_sec", sa.Numeric(14, 4), nullable=True),
        sa.Column("volume", sa.Integer(), nullable=True),
        sa.Column("nifty_ltp", sa.Numeric(12, 2), nullable=True),
        sa.Column("context", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_price_spike_events_detected_at", "price_spike_events", ["detected_at"])
    op.create_index("ix_price_spike_events_asset_kind", "price_spike_events", ["asset_kind"])
    op.create_index(
        "ix_price_spike_events_instrument_key", "price_spike_events", ["instrument_key"]
    )


def downgrade() -> None:
    op.drop_index("ix_price_spike_events_instrument_key", table_name="price_spike_events")
    op.drop_index("ix_price_spike_events_asset_kind", table_name="price_spike_events")
    op.drop_index("ix_price_spike_events_detected_at", table_name="price_spike_events")
    op.drop_table("price_spike_events")
