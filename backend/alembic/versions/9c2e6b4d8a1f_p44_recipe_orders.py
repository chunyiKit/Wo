"""p44 recipe orders

Adds `recipe_orders` so visitors scanning a family's shared H5 menu link can
pick dishes and submit an order. Orders store a dish snapshot and timestamp
only (no kitchen/serving workflow statuses) and trigger family notifications.

Revision ID: 9c2e6b4d8a1f
Revises: 7e4d9a2c1b5f
Create Date: 2026-12-31 12:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9c2e6b4d8a1f"
down_revision: str | None = "7e4d9a2c1b5f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "recipe_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("family_id", sa.Uuid(), nullable=False),
        sa.Column("share_id", sa.Uuid(), nullable=True),
        sa.Column("diner_name", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=True),
        sa.Column("note", sqlmodel.sql.sqltypes.AutoString(length=200), nullable=True),
        sa.Column(
            "items",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["family_id"], ["families.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["share_id"], ["recipe_family_shares.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_recipe_orders_family_id"),
        "recipe_orders",
        ["family_id"],
    )
    op.create_index(
        "ix_recipe_orders_family_created",
        "recipe_orders",
        ["family_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_recipe_orders_family_created", table_name="recipe_orders")
    op.drop_index(op.f("ix_recipe_orders_family_id"), table_name="recipe_orders")
    op.drop_table("recipe_orders")
