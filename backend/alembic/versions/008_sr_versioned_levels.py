"""Versioned support/resistance levels (global monthly + local weekly).

Revision ID: 008
Revises: 007
Create Date: 2026-08-26
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "support_resistance_levels",
        sa.Column("scope", sa.String(10), nullable=False, server_default="local"),
    )
    op.add_column(
        "support_resistance_levels",
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "support_resistance_levels",
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "support_resistance_levels",
        sa.Column("active_from", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "support_resistance_levels",
        sa.Column("active_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "support_resistance_levels",
        sa.Column("strength", sa.Numeric(8, 2), nullable=False, server_default="0"),
    )
    op.add_column(
        "support_resistance_levels",
        sa.Column("swing_type", sa.String(20), nullable=True),
    )
    op.add_column(
        "support_resistance_levels",
        sa.Column("source_data_timeframe", sa.String(5), nullable=True),
    )
    op.add_column(
        "support_resistance_levels",
        sa.Column("calculation_version", sa.String(64), nullable=True),
    )
    op.add_column(
        "support_resistance_levels",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.add_column(
        "support_resistance_levels",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_index(
        "ix_sr_levels_symbol_scope_type",
        "support_resistance_levels",
        ["symbol", "scope", "level_type"],
    )
    op.create_index(
        "ix_sr_levels_active_window",
        "support_resistance_levels",
        ["symbol", "active_from", "active_until"],
    )
    op.create_index(
        "ix_sr_levels_calc_version",
        "support_resistance_levels",
        ["symbol", "calculation_version"],
        unique=False,
    )
    op.create_index(
        "ix_sr_levels_price",
        "support_resistance_levels",
        ["symbol", "price"],
    )
    # Idempotent monthly/weekly sets: one row set per version+price+type+scope
    op.create_unique_constraint(
        "uq_sr_level_version_price",
        "support_resistance_levels",
        ["symbol", "calculation_version", "scope", "level_type", "price"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_sr_level_version_price", "support_resistance_levels", type_="unique")
    op.drop_index("ix_sr_levels_price", table_name="support_resistance_levels")
    op.drop_index("ix_sr_levels_calc_version", table_name="support_resistance_levels")
    op.drop_index("ix_sr_levels_active_window", table_name="support_resistance_levels")
    op.drop_index("ix_sr_levels_symbol_scope_type", table_name="support_resistance_levels")
    op.drop_column("support_resistance_levels", "updated_at")
    op.drop_column("support_resistance_levels", "created_at")
    op.drop_column("support_resistance_levels", "calculation_version")
    op.drop_column("support_resistance_levels", "source_data_timeframe")
    op.drop_column("support_resistance_levels", "swing_type")
    op.drop_column("support_resistance_levels", "strength")
    op.drop_column("support_resistance_levels", "active_until")
    op.drop_column("support_resistance_levels", "active_from")
    op.drop_column("support_resistance_levels", "period_end")
    op.drop_column("support_resistance_levels", "period_start")
    op.drop_column("support_resistance_levels", "scope")
