"""Nutrition plans and food exclusions: `nutrition_plan`, `food_exclusion` (N4, D-150, D-153).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16

Frozen once committed: never edit, add a new revision instead (D-046).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "nutrition_plan",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=True),
        sa.Column("start_date", sa.Text(), nullable=False),
        sa.Column("end_date", sa.Text(), nullable=True),
        sa.Column("energy", sa.Integer(), nullable=True),
        sa.Column("protein", sa.Integer(), nullable=True),
        sa.Column("carbohydrate", sa.Integer(), nullable=True),
        sa.Column("sugars", sa.Integer(), nullable=True),
        sa.Column("fat", sa.Integer(), nullable=True),
        sa.Column("saturated_fat", sa.Integer(), nullable=True),
        sa.Column("fibre", sa.Integer(), nullable=True),
        sa.Column("salt", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("deleted_at", sa.Text(), nullable=True),
        sa.CheckConstraint("energy > 0", name=op.f("ck_nutrition_plan_energy")),
        sa.CheckConstraint("protein > 0", name=op.f("ck_nutrition_plan_protein")),
        sa.CheckConstraint("carbohydrate > 0", name=op.f("ck_nutrition_plan_carbohydrate")),
        sa.CheckConstraint("sugars > 0", name=op.f("ck_nutrition_plan_sugars")),
        sa.CheckConstraint("fat > 0", name=op.f("ck_nutrition_plan_fat")),
        sa.CheckConstraint("saturated_fat > 0", name=op.f("ck_nutrition_plan_saturated_fat")),
        sa.CheckConstraint("fibre > 0", name=op.f("ck_nutrition_plan_fibre")),
        sa.CheckConstraint("salt > 0", name=op.f("ck_nutrition_plan_salt")),
        sa.CheckConstraint(
            "end_date IS NULL OR end_date >= start_date", name=op.f("ck_nutrition_plan_period")
        ),
        sa.CheckConstraint("energy IS NOT NULL", name=op.f("ck_nutrition_plan_energy_required")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_nutrition_plan")),
    )
    with op.batch_alter_table("nutrition_plan", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_nutrition_plan_user_id"), ["user_id"], unique=False)

    op.create_table(
        "food_exclusion",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("food_id", sa.Integer(), nullable=True),
        sa.Column("term", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("deleted_at", sa.Text(), nullable=True),
        sa.CheckConstraint("kind IN ('refused', 'limited')", name=op.f("ck_food_exclusion_kind")),
        sa.CheckConstraint(
            "(food_id IS NOT NULL AND term IS NULL) OR (food_id IS NULL AND term IS NOT NULL)",
            name=op.f("ck_food_exclusion_target"),
        ),
        sa.ForeignKeyConstraint(["food_id"], ["food.id"], name=op.f("fk_food_exclusion_food_id_food")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_food_exclusion")),
    )
    with op.batch_alter_table("food_exclusion", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_food_exclusion_user_id"), ["user_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("food_exclusion", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_food_exclusion_user_id"))
    op.drop_table("food_exclusion")

    with op.batch_alter_table("nutrition_plan", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_nutrition_plan_user_id"))
    op.drop_table("nutrition_plan")
