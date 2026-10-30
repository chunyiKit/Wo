"""支持植物照片逐张上传与统一提交。"""

import sqlalchemy as sa

from alembic import op

revision = "a2b3c4d5e6f7"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "plant_upload_batches",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("plant_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(500)),
        sa.Column("photos", sa.JSON(), nullable=False),
        sa.Column("finalized_log_id", sa.Uuid()),
        sa.Column("finalized_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["family_id"], ["families.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plant_id"], ["plant_plants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["finalized_log_id"], ["plant_logs.id"], ondelete="SET NULL"),
    )
    op.create_index(
        "ix_plant_upload_expiry", "plant_upload_batches", ["finalized_at", "created_at"]
    )


def downgrade():
    op.drop_table("plant_upload_batches")
