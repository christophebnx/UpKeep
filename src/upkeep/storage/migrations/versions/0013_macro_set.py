"""Saved macro sets: the `macro_set` table and the link columns of `quick_entry` (N9, D-350).

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-20

Frozen once committed: never edit, add a new revision instead (D-046).

The downgrade drops the links and the sets; the quick entries keep their values, which are the
facts.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NUTRIENTS = ("energy", "protein", "carbohydrate", "sugars", "fat", "saturated_fat", "fibre", "salt")
PAIR = (
    "(macro_set_id IS NULL AND macro_set_count IS NULL) "
    "OR (macro_set_id IS NOT NULL AND macro_set_count IS NOT NULL)"
)


def upgrade() -> None:
    op.create_table(
        "macro_set",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        *[sa.Column(key, sa.Integer(), nullable=True) for key in NUTRIENTS],
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("archived_at", sa.Text(), nullable=True),
        *[sa.CheckConstraint(f"{key} >= 0", name=op.f(f"ck_macro_set_{key}")) for key in NUTRIENTS],
        sa.CheckConstraint("energy IS NOT NULL AND energy > 0", name=op.f("ck_macro_set_energy_required")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_macro_set")),
    )
    with op.batch_alter_table("macro_set", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_macro_set_user_id"), ["user_id"], unique=False)
    with op.batch_alter_table("quick_entry", schema=None) as batch_op:
        batch_op.add_column(sa.Column("macro_set_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("macro_set_count", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            op.f("fk_quick_entry_macro_set_id_macro_set"), "macro_set", ["macro_set_id"], ["id"]
        )
        batch_op.create_check_constraint(op.f("ck_quick_entry_macro_set_count"), "macro_set_count > 0")
        batch_op.create_check_constraint(op.f("ck_quick_entry_macro_set_pair"), PAIR)


def downgrade() -> None:
    with op.batch_alter_table("quick_entry", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_quick_entry_macro_set_pair"), type_="check")
        batch_op.drop_constraint(op.f("ck_quick_entry_macro_set_count"), type_="check")
        batch_op.drop_constraint(op.f("fk_quick_entry_macro_set_id_macro_set"), type_="foreignkey")
        batch_op.drop_column("macro_set_count")
        batch_op.drop_column("macro_set_id")
    with op.batch_alter_table("macro_set", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_macro_set_user_id"))
    op.drop_table("macro_set")
