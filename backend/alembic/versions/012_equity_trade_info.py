"""Add equity_trade_info for NSE GetQuoteApi snapshots.

Revision ID: 012
Revises: 011
Create Date: 2026-09-15
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "012"
down_revision: Union[str, None] = "011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "equity_trade_info",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "equity_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("equity_instruments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("traded_volume", sa.Numeric(20, 2)),
        sa.Column("traded_value", sa.Numeric(24, 2)),
        sa.Column("total_market_cap", sa.Numeric(24, 2)),
        sa.Column("free_float_market_cap", sa.Numeric(24, 2)),
        sa.Column("impact_cost", sa.Numeric(12, 6)),
        sa.Column("face_value", sa.Numeric(12, 4)),
        sa.Column("applicable_margin_rate", sa.Numeric(10, 4)),
        sa.Column("delivery_to_traded_qty_pct", sa.Numeric(10, 4)),
        sa.Column("issued_size", sa.Numeric(20, 2)),
        sa.Column("last_price", sa.Numeric(14, 4)),
        sa.Column("raw", postgresql.JSONB()),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("equity_id", name="uq_equity_trade_info_equity"),
    )
    op.create_index("ix_equity_trade_info_equity_id", "equity_trade_info", ["equity_id"])


def downgrade() -> None:
    op.drop_table("equity_trade_info")
