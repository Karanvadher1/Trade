"""Add ml_score columns to trade_feature_snapshots

Revision ID: 006
Revises: 005
Create Date: 2026-08-21
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "006"
down_revision: Union[str, None] = "005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "trade_feature_snapshots",
        sa.Column("ml_score", sa.Numeric(6, 4), nullable=True),
    )
    op.add_column(
        "trade_feature_snapshots",
        sa.Column("ml_model_version", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("trade_feature_snapshots", "ml_model_version")
    op.drop_column("trade_feature_snapshots", "ml_score")
