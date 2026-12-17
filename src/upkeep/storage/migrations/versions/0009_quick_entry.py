"""Quick macro entries: the `quick_entry` table (N5, D-230).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-17

Frozen once committed: never edit, add a new revision instead (D-046).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NUTRIENTS = ("energy", "protein", "carbohydrate", "sugars", "fat", "saturated_fat", "fibre", "salt")


def upgrade() -> None:
    op.create_table(
        "quick_entry",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("local_date", sa.Text(), nullable=False),
        sa.Column("meal", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=True),
        *[sa.Column(key, sa.Integer(), nullable=True) for key in NUTRIENTS],
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("deleted_at", sa.Text(), nullable=True),
        *[sa.CheckConstraint(f"{key} >= 0", name=op.f(f"ck_quick_entry_{key}")) for key in NUTRIENTS],
        sa.CheckConstraint(
            "meal IN ('breakfast', 'lunch', 'snack', 'dinner')", name=op.f("ck_quick_entry_meal")
        ),
        sa.CheckConstraint("energy IS NOT NULL AND energy > 0", name=op.f("ck_quick_entry_energy_required")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quick_entry")),
    )
    with op.batch_alter_table("quick_entry", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_quick_entry_user_id"), ["user_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_quick_entry_user_id_local_date"), ["user_id", "local_date"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("quick_entry", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_quick_entry_user_id_local_date"))
        batch_op.drop_index(batch_op.f("ix_quick_entry_user_id"))
    op.drop_table("quick_entry")
