"""新增微信到期管家一次性授权和事务发送队列。"""

import sqlalchemy as sa

from alembic import op

revision = "d9e0f1a2b3c4"
down_revision = "c8d9e0f1a2b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wechat_expiry_subscriptions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("app_id", sa.String(64), nullable=False),
        sa.Column("openid", sa.String(128), nullable=False),
        sa.Column("template_id", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["family_id"], ["families.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_wechat_expiry_owner",
        "wechat_expiry_subscriptions",
        ["user_id", "family_id", "created_at"],
    )
    op.create_table(
        "wechat_expiry_deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("subscription_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("notification_type", sa.String(32), nullable=False),
        sa.Column("planned_date", sa.Date(), nullable=True),
        sa.Column("context_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["wechat_expiry_subscriptions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["item_id"], ["expiry_items.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_wechat_expiry_delivery_status", "wechat_expiry_deliveries", ["status", "created_at"]
    )


def downgrade() -> None:
    op.drop_table("wechat_expiry_deliveries")
    op.drop_table("wechat_expiry_subscriptions")
