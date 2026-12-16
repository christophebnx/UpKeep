"""Goals: the `goal` table (C1, D-103).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-16

Frozen once committed: never edit, add a new revision instead (D-046).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "goal",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("metric_key", sa.Text(), nullable=False),
        sa.Column("comparator", sa.Text(), nullable=False),
        sa.Column("target_value", sa.Integer(), nullable=False),
        sa.Column("exercise_id", sa.Integer(), nullable=True),
        sa.Column("min_distance_m", sa.Integer(), nullable=True),
        sa.Column("deadline", sa.Text(), nullable=True),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("status_changed_at", sa.Text(), nullable=True),
        sa.Column("deleted_at", sa.Text(), nullable=True),
        sa.CheckConstraint("comparator IN ('at_most', 'at_least')", name=op.f("ck_goal_comparator")),
        sa.CheckConstraint("min_distance_m > 0", name=op.f("ck_goal_min_distance_m")),
        sa.CheckConstraint(
            "min_distance_m IS NULL OR exercise_id IS NOT NULL", name=op.f("ck_goal_min_distance_exercise")
        ),
        sa.CheckConstraint("status IN ('active', 'reached', 'abandoned')", name=op.f("ck_goal_status")),
        sa.CheckConstraint(
            "(status = 'active' AND status_changed_at IS NULL) OR "
            "(status <> 'active' AND status_changed_at IS NOT NULL)",
            name=op.f("ck_goal_status_changed_at"),
        ),
        sa.CheckConstraint("target_value > 0", name=op.f("ck_goal_target_value")),
        sa.ForeignKeyConstraint(["exercise_id"], ["exercise.id"], name=op.f("fk_goal_exercise_id_exercise")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_goal")),
    )
    with op.batch_alter_table("goal", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_goal_user_id"), ["user_id"], unique=False)
        batch_op.create_index("ix_goal_exercise_id", ["exercise_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("goal", schema=None) as batch_op:
        batch_op.drop_index("ix_goal_exercise_id")
        batch_op.drop_index(batch_op.f("ix_goal_user_id"))

    op.drop_table("goal")
