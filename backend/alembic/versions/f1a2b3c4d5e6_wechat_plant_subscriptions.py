"""新增微信植物养护一次性授权和事务发送队列。"""

import sqlalchemy as sa

from alembic import op

revision = "f1a2b3c4d5e6"
down_revision = "e0f1a2b3c4d5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wechat_plant_subscriptions",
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
        "ix_wechat_plant_owner",
        "wechat_plant_subscriptions",
        ["user_id", "family_id", "created_at"],
    )
    op.create_table(
        "wechat_plant_deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("subscription_id", sa.Uuid(), nullable=False),
        sa.Column("plant_id", sa.Uuid(), nullable=False),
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
            ["subscription_id"], ["wechat_plant_subscriptions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["plant_id"], ["plant_plants.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_wechat_plant_delivery_status", "wechat_plant_deliveries", ["status", "created_at"]
    )


def downgrade() -> None:
    op.drop_table("wechat_plant_deliveries")
    op.drop_table("wechat_plant_subscriptions")
