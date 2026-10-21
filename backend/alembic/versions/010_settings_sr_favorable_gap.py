"""Add sr_max_favorable_sr_gap_points to settings

Revision ID: 010
Revises: 009
Create Date: 2026-08-27
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "010"
down_revision: Union[str, None] = "009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "settings",
        sa.Column("sr_max_favorable_sr_gap_points", sa.Numeric(12, 2), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("settings", "sr_max_favorable_sr_gap_points")
