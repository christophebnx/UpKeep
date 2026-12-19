"""Quantities by portion count: `portion_count` on food entries and recipe items (N6, D-310).

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-19

Frozen once committed: never edit, add a new revision instead (D-046).

The upgrade backfills `food_entry.portion_count = 100` where a portion is stored: D-142 kept the
portion only while the grams equalled its grams, so every stored portion is exactly one portion.
The downgrade clears the portion of an entry counted other than once, so a 2.2.0 reader never
shows « un bol · 400 g »; the grams (the facts) are kept, the counts are lost.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PAIR = (
    "(portion_id IS NULL AND portion_count IS NULL) OR (portion_id IS NOT NULL AND portion_count IS NOT NULL)"
)


def upgrade() -> None:
    with op.batch_alter_table("food_entry", schema=None) as batch_op:
        batch_op.add_column(sa.Column("portion_count", sa.Integer(), nullable=True))
    op.execute("UPDATE food_entry SET portion_count = 100 WHERE portion_id IS NOT NULL")
    with op.batch_alter_table("food_entry", schema=None) as batch_op:
        batch_op.create_check_constraint(op.f("ck_food_entry_portion_count"), "portion_count > 0")
        batch_op.create_check_constraint(op.f("ck_food_entry_portion_pair"), PAIR)
    with op.batch_alter_table("recipe_item", schema=None) as batch_op:
        batch_op.add_column(sa.Column("portion_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("portion_count", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            op.f("fk_recipe_item_portion_id_food_portion"), "food_portion", ["portion_id"], ["id"]
        )
        batch_op.create_check_constraint(op.f("ck_recipe_item_portion_count"), "portion_count > 0")
        batch_op.create_check_constraint(op.f("ck_recipe_item_portion_pair"), PAIR)


def downgrade() -> None:
    op.execute(
        "UPDATE food_entry SET portion_id = NULL, portion_count = NULL "
        "WHERE portion_count IS NOT NULL AND portion_count <> 100"
    )
    with op.batch_alter_table("recipe_item", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_recipe_item_portion_pair"), type_="check")
        batch_op.drop_constraint(op.f("ck_recipe_item_portion_count"), type_="check")
        batch_op.drop_constraint(op.f("fk_recipe_item_portion_id_food_portion"), type_="foreignkey")
        batch_op.drop_column("portion_count")
        batch_op.drop_column("portion_id")
    with op.batch_alter_table("food_entry", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_food_entry_portion_pair"), type_="check")
        batch_op.drop_constraint(op.f("ck_food_entry_portion_count"), type_="check")
        batch_op.drop_column("portion_count")
