"""Add paper_trading and auto_execute_trades to settings

Revision ID: 003
Revises: 002
Create Date: 2026-07-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("settings", sa.Column("paper_trading", sa.Boolean(), nullable=True))
    op.add_column(
        "settings", sa.Column("auto_execute_trades", sa.Boolean(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("settings", "auto_execute_trades")
    op.drop_column("settings", "paper_trading")
