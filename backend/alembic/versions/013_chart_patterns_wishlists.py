"""Chart patterns: wishlists + pattern/trade-info validity columns.

Revision ID: 013
Revises: 012
Create Date: 2026-09-15
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "013"
down_revision: Union[str, None] = "012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "consolidation_results",
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "consolidation_results",
        sa.Column(
            "algorithm_version",
            sa.String(40),
            nullable=False,
            server_default="consolidation-v1",
        ),
    )
    op.create_index(
        "ix_consolidation_results_valid_until",
        "consolidation_results",
        ["valid_until"],
    )
    op.create_index(
        "ix_consolidation_results_candle_timestamp",
        "consolidation_results",
        ["candle_timestamp"],
    )
    op.create_index(
        "ix_consolidation_results_tf_score",
        "consolidation_results",
        ["timeframe", "score"],
    )

    op.add_column(
        "equity_trade_info",
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_equity_trade_info_valid_until",
        "equity_trade_info",
        ["valid_until"],
    )

    op.create_table(
        "wishlists",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "name", name="uq_wishlist_user_name"),
    )
    op.create_index("ix_wishlists_user_id", "wishlists", ["user_id"])

    op.create_table(
        "wishlist_stocks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "wishlist_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("wishlists.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "equity_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("equity_instruments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("wishlist_id", "equity_id", name="uq_wishlist_stock"),
    )
    op.create_index("ix_wishlist_stocks_wishlist_id", "wishlist_stocks", ["wishlist_id"])
    op.create_index("ix_wishlist_stocks_equity_id", "wishlist_stocks", ["equity_id"])


def downgrade() -> None:
    op.drop_table("wishlist_stocks")
    op.drop_table("wishlists")
    op.drop_index("ix_equity_trade_info_valid_until", table_name="equity_trade_info")
    op.drop_column("equity_trade_info", "valid_until")
    op.drop_index("ix_consolidation_results_tf_score", table_name="consolidation_results")
    op.drop_index("ix_consolidation_results_candle_timestamp", table_name="consolidation_results")
    op.drop_index("ix_consolidation_results_valid_until", table_name="consolidation_results")
    op.drop_column("consolidation_results", "algorithm_version")
    op.drop_column("consolidation_results", "valid_until")
