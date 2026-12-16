"""Foods: the `food`, `food_alias` and `food_portion` tables (N1, D-120, D-122).

Revision ID: 0004
Revises: 0002
Create Date: 2026-12-16

Frozen once committed: never edit, add a new revision instead (D-046).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NUTRIENTS = ("energy", "protein", "carbohydrate", "sugars", "fat", "saturated_fat", "fibre", "salt")


def upgrade() -> None:
    op.create_table(
        "food",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=True),
        *(sa.Column(key, sa.Integer(), nullable=True) for key in _NUTRIENTS),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Text(), nullable=True),
        sa.Column("ciqual_code", sa.Text(), nullable=True),
        sa.Column("copied_from_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("archived_at", sa.Text(), nullable=True),
        *(sa.CheckConstraint(f"{key} >= 0", name=op.f(f"ck_food_{key}")) for key in _NUTRIENTS),
        sa.CheckConstraint("source IN ('manual', 'ciqual', 'llm_estimate')", name=op.f("ck_food_source")),
        sa.CheckConstraint("confidence IN ('low', 'medium', 'high')", name=op.f("ck_food_confidence")),
        sa.CheckConstraint("state IN ('raw', 'cooked', 'as_sold')", name=op.f("ck_food_state")),
        sa.CheckConstraint(
            "(ciqual_code IS NOT NULL AND source = 'ciqual') OR "
            "(ciqual_code IS NULL AND (source IS NULL OR source <> 'ciqual'))",
            name=op.f("ck_food_ciqual_code"),
        ),
        sa.ForeignKeyConstraint(["copied_from_id"], ["food.id"], name=op.f("fk_food_copied_from_id_food")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_food")),
    )
    with op.batch_alter_table("food", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_food_user_id"), ["user_id"], unique=False)
        batch_op.create_index("uq_food_user_id_ciqual_code", ["user_id", "ciqual_code"], unique=True)

    op.create_table(
        "food_alias",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("food_id", sa.Integer(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.Column("alias_normalised", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["food_id"], ["food.id"], name=op.f("fk_food_alias_food_id_food")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_food_alias")),
        sa.UniqueConstraint(
            "food_id", "alias_normalised", name=op.f("uq_food_alias_food_id_alias_normalised")
        ),
    )
    with op.batch_alter_table("food_alias", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_food_alias_alias_normalised"), ["alias_normalised"], unique=False
        )

    op.create_table(
        "food_portion",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("food_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("label_key", sa.Text(), nullable=False),
        sa.Column("grams", sa.Integer(), nullable=False),
        sa.Column("deleted_at", sa.Text(), nullable=True),
        sa.CheckConstraint("grams > 0", name=op.f("ck_food_portion_grams")),
        sa.ForeignKeyConstraint(["food_id"], ["food.id"], name=op.f("fk_food_portion_food_id_food")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_food_portion")),
    )
    with op.batch_alter_table("food_portion", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_food_portion_food_id"), ["food_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("food_portion", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_food_portion_food_id"))
    op.drop_table("food_portion")

    with op.batch_alter_table("food_alias", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_food_alias_alias_normalised"))
    op.drop_table("food_alias")

    with op.batch_alter_table("food", schema=None) as batch_op:
        batch_op.drop_index("uq_food_user_id_ciqual_code")
        batch_op.drop_index(batch_op.f("ix_food_user_id"))
    op.drop_table("food")
