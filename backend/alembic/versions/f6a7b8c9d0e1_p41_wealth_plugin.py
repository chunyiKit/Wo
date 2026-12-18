"""p41 wealth plugin

Creates the 家庭理财 (wealth) plugin tables:
- wealth_configs: per-family editable target asset allocations, safety cushion
  settings, rebalance drift threshold, QDII premium redline, and valuation cutoffs.
- wealth_holdings: penetrated multi-channel holdings (broker / alipay / bank)
  across core asset buckets, legacy exit zone, and isolated satellite zone.
- wealth_watchlist: tracked ETFs / indices with valuation metrics and 5-level signals.
- wealth_briefings: structured AI macro/news briefings pushed by Antigravity or family AI.
- wealth_decisions: family investment execution & review log.

Revision ID: f6a7b8c9d0e1
Revises: a2b3c4d5e6f7
Create Date: 2026-12-16 15:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f6a7b8c9d0e1"
down_revision: str | None = "a2b3c4d5e6f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "wealth_configs",
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("emergency_fund_target", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("living_expense_months", sa.Integer(), nullable=False),
        sa.Column("monthly_invest_ratio", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("rebalance_drift_pct", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("qdii_max_premium_pct", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("target_allocations", sa.JSON(), nullable=False),
        sa.Column("valuation_thresholds", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["family_id"], ["families.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("family_id"),
    )

    op.create_table(
        "wealth_holdings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=60), nullable=False),
        sa.Column("code", sqlmodel.sql.sqltypes.AutoString(length=20), nullable=True),
        sa.Column("channel", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column("share_class", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column("bucket", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column("owner_label", sqlmodel.sql.sqltypes.AutoString(length=24), nullable=True),
        sa.Column("market_value", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("cost_basis", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("holding_pnl", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("shares", sa.Numeric(precision=16, scale=4), nullable=True),
        sa.Column("unit_cost", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("current_price", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("exit_target_note", sqlmodel.sql.sqltypes.AutoString(length=300), nullable=True),
        sa.Column("auto_dca_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["family_id"], ["families.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_wealth_holdings_family_id"), "wealth_holdings", ["family_id"])
    op.create_index(op.f("ix_wealth_holdings_created_at"), "wealth_holdings", ["created_at"])

    op.create_table(
        "wealth_watchlist",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("code", sqlmodel.sql.sqltypes.AutoString(length=20), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=60), nullable=False),
        sa.Column("bucket", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column("valuation_kind", sqlmodel.sql.sqltypes.AutoString(length=24), nullable=False),
        sa.Column("index_code", sqlmodel.sql.sqltypes.AutoString(length=20), nullable=True),
        sa.Column("latest_price", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("change_pct", sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column("pe", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("pe_percentile_10y", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("pb", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("pb_percentile_10y", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("dividend_yield", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("china_10y_yield", sa.Numeric(precision=6, scale=3), nullable=True),
        sa.Column("erp_pct", sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column("erp_percentile_10y", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("ma250_deviation_pct", sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column("qdii_premium_pct", sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column("signal_level", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column("dca_multiplier", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("signal_reason", sqlmodel.sql.sqltypes.AutoString(length=240), nullable=True),
        sa.Column("data_source", sqlmodel.sql.sqltypes.AutoString(length=40), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["family_id"], ["families.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_wealth_watchlist_family_id"), "wealth_watchlist", ["family_id"])

    op.create_table(
        "wealth_briefings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("period_label", sqlmodel.sql.sqltypes.AutoString(length=40), nullable=False),
        sa.Column("title", sqlmodel.sql.sqltypes.AutoString(length=120), nullable=False),
        sa.Column(
            "market_temperature", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False
        ),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("news_highlights", sa.JSON(), nullable=False),
        sa.Column("action_items", sa.JSON(), nullable=False),
        sa.Column("legacy_exit_notes", sa.Text(), nullable=True),
        sa.Column("risk_warnings", sa.JSON(), nullable=False),
        sa.Column("raw_markdown", sa.Text(), nullable=False),
        sa.Column("model_name", sqlmodel.sql.sqltypes.AutoString(length=60), nullable=False),
        sa.Column("source", sqlmodel.sql.sqltypes.AutoString(length=24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["family_id"], ["families.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_wealth_briefings_family_id"), "wealth_briefings", ["family_id"])
    op.create_index(op.f("ix_wealth_briefings_created_at"), "wealth_briefings", ["created_at"])

    op.create_table(
        "wealth_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("briefing_id", sa.Uuid(), nullable=True),
        sa.Column("holding_id", sa.Uuid(), nullable=True),
        sa.Column("action_type", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column("target_name", sqlmodel.sql.sqltypes.AutoString(length=60), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("rationale", sqlmodel.sql.sqltypes.AutoString(length=500), nullable=False),
        sa.Column("snapshot_signal", sqlmodel.sql.sqltypes.AutoString(length=20), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["family_id"], ["families.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["briefing_id"], ["wealth_briefings.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["holding_id"], ["wealth_holdings.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_wealth_decisions_family_id"), "wealth_decisions", ["family_id"])
    op.create_index(op.f("ix_wealth_decisions_executed_at"), "wealth_decisions", ["executed_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_wealth_decisions_executed_at"), table_name="wealth_decisions")
    op.drop_index(op.f("ix_wealth_decisions_family_id"), table_name="wealth_decisions")
    op.drop_table("wealth_decisions")

    op.drop_index(op.f("ix_wealth_briefings_created_at"), table_name="wealth_briefings")
    op.drop_index(op.f("ix_wealth_briefings_family_id"), table_name="wealth_briefings")
    op.drop_table("wealth_briefings")

    op.drop_index(op.f("ix_wealth_watchlist_family_id"), table_name="wealth_watchlist")
    op.drop_table("wealth_watchlist")

    op.drop_index(op.f("ix_wealth_holdings_created_at"), table_name="wealth_holdings")
    op.drop_index(op.f("ix_wealth_holdings_family_id"), table_name="wealth_holdings")
    op.drop_table("wealth_holdings")

    op.drop_table("wealth_configs")
