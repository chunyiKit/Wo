"""p43 recipe family menu share

Adds `recipe_family_shares` so each family can generate a permanent, revocable
capability URL / QR code for read-only H5 browsing of the family's recipes.

Revision ID: 7e4d9a2c1b5f
Revises: b2c3d4e5f6a7
Create Date: 2026-12-30 19:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "7e4d9a2c1b5f"
down_revision: str | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "recipe_family_shares",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("token", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["family_id"], ["families.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_recipe_family_shares_family_id"),
        "recipe_family_shares",
        ["family_id"],
    )
    op.create_index(
        op.f("ix_recipe_family_shares_token"),
        "recipe_family_shares",
        ["token"],
        unique=True,
    )
    # Guarantee at most one active (unrevoked) share link per family even under
    # concurrent enable requests.
    op.create_index(
        "uq_recipe_family_shares_active_family",
        "recipe_family_shares",
        ["family_id"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_recipe_family_shares_active_family",
        table_name="recipe_family_shares",
    )
    op.drop_index(
        op.f("ix_recipe_family_shares_token"),
        table_name="recipe_family_shares",
    )
    op.drop_index(
        op.f("ix_recipe_family_shares_family_id"),
        table_name="recipe_family_shares",
    )
    op.drop_table("recipe_family_shares")
