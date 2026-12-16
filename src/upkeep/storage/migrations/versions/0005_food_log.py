"""Recipes and the food log: `recipe`, `recipe_item`, `food_entry`, `food_day` (N3, D-140 to D-144).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-16

Frozen once committed: never edit, add a new revision instead (D-046).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "recipe",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("food_id", sa.Integer(), nullable=False),
        sa.Column("servings", sa.Integer(), nullable=False),
        sa.Column("cooked_grams", sa.Integer(), nullable=True),
        sa.CheckConstraint("servings BETWEEN 1 AND 100", name=op.f("ck_recipe_servings")),
        sa.CheckConstraint("cooked_grams > 0", name=op.f("ck_recipe_cooked_grams")),
        sa.ForeignKeyConstraint(["food_id"], ["food.id"], name=op.f("fk_recipe_food_id_food")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recipe")),
        sa.UniqueConstraint("food_id", name=op.f("uq_recipe_food_id")),
    )

    op.create_table(
        "recipe_item",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("recipe_id", sa.Integer(), nullable=False),
        sa.Column("food_id", sa.Integer(), nullable=False),
        sa.Column("grams", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("deleted_at", sa.Text(), nullable=True),
        sa.CheckConstraint("grams > 0", name=op.f("ck_recipe_item_grams")),
        sa.ForeignKeyConstraint(["food_id"], ["food.id"], name=op.f("fk_recipe_item_food_id_food")),
        sa.ForeignKeyConstraint(["recipe_id"], ["recipe.id"], name=op.f("fk_recipe_item_recipe_id_recipe")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recipe_item")),
    )
    with op.batch_alter_table("recipe_item", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_recipe_item_recipe_id"), ["recipe_id"], unique=False)

    op.create_table(
        "food_entry",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("local_date", sa.Text(), nullable=False),
        sa.Column("meal", sa.Text(), nullable=False),
        sa.Column("food_id", sa.Integer(), nullable=False),
        sa.Column("grams", sa.Integer(), nullable=True),
        sa.Column("servings", sa.Integer(), nullable=True),
        sa.Column("portion_id", sa.Integer(), nullable=True),
        sa.Column("precision", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("deleted_at", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "meal IN ('breakfast', 'lunch', 'snack', 'dinner')", name=op.f("ck_food_entry_meal")
        ),
        sa.CheckConstraint("precision IN ('weighed', 'estimated')", name=op.f("ck_food_entry_precision")),
        sa.CheckConstraint("grams > 0", name=op.f("ck_food_entry_grams")),
        sa.CheckConstraint("servings > 0", name=op.f("ck_food_entry_servings")),
        sa.CheckConstraint(
            "(grams IS NOT NULL AND servings IS NULL) OR (grams IS NULL AND servings IS NOT NULL)",
            name=op.f("ck_food_entry_quantity"),
        ),
        sa.CheckConstraint(
            "portion_id IS NULL OR grams IS NOT NULL", name=op.f("ck_food_entry_portion_grams")
        ),
        sa.ForeignKeyConstraint(["food_id"], ["food.id"], name=op.f("fk_food_entry_food_id_food")),
        sa.ForeignKeyConstraint(
            ["portion_id"], ["food_portion.id"], name=op.f("fk_food_entry_portion_id_food_portion")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_food_entry")),
    )
    with op.batch_alter_table("food_entry", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_food_entry_food_id"), ["food_id"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_food_entry_user_id_local_date"), ["user_id", "local_date"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_food_entry_user_id"), ["user_id"], unique=False)

    op.create_table(
        "food_day",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("local_date", sa.Text(), nullable=False),
        sa.Column("completed_at", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_food_day")),
        sa.UniqueConstraint("user_id", "local_date", name=op.f("uq_food_day_user_id_local_date")),
    )
    with op.batch_alter_table("food_day", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_food_day_user_id"), ["user_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("food_day", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_food_day_user_id"))
    op.drop_table("food_day")

    with op.batch_alter_table("food_entry", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_food_entry_user_id"))
        batch_op.drop_index(batch_op.f("ix_food_entry_user_id_local_date"))
        batch_op.drop_index(batch_op.f("ix_food_entry_food_id"))
    op.drop_table("food_entry")

    with op.batch_alter_table("recipe_item", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_recipe_item_recipe_id"))
    op.drop_table("recipe_item")

    op.drop_table("recipe")
