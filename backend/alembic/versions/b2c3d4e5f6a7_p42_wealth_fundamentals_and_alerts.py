"""p42 wealth fundamentals and take-profit / stop-loss alerts

Extends `wealth_holdings` with per-holding take-profit / stop-loss thresholds
and AI-maintained fundamental health assessments:
- take_profit_pct: optional target gain (%) to trigger phased profit-taking review
- stop_loss_pct: optional drawdown threshold (%) (negative, e.g. -15.00) to trigger
  fundamental checkup or deteriorating stop-loss alert
- fundamental_status: healthy | watch | deteriorating
- fundamental_note: concise fundamental rationale shown in the App
- fundamental_updated_at: last fundamental evaluation timestamp

Revision ID: b2c3d4e5f6a7
Revises: f6a7b8c9d0e1
Create Date: 2026-12-17 10:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "b2c3d4e5f6a7"
down_revision: str | None = "f6a7b8c9d0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "wealth_holdings",
        sa.Column("take_profit_pct", sa.Numeric(precision=8, scale=2), nullable=True),
    )
    op.add_column(
        "wealth_holdings",
        sa.Column("stop_loss_pct", sa.Numeric(precision=8, scale=2), nullable=True),
    )
    op.add_column(
        "wealth_holdings",
        sa.Column(
            "fundamental_status",
            sqlmodel.sql.sqltypes.AutoString(length=16),
            nullable=False,
            server_default="healthy",
        ),
    )
    op.add_column(
        "wealth_holdings",
        sa.Column(
            "fundamental_note",
            sqlmodel.sql.sqltypes.AutoString(length=300),
            nullable=True,
        ),
    )
    op.add_column(
        "wealth_holdings",
        sa.Column("fundamental_updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("wealth_holdings", "fundamental_updated_at")
    op.drop_column("wealth_holdings", "fundamental_note")
    op.drop_column("wealth_holdings", "fundamental_status")
    op.drop_column("wealth_holdings", "stop_loss_pct")
    op.drop_column("wealth_holdings", "take_profit_pct")
