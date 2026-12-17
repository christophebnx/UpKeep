"""Default nutrition plan: `nutrition_plan.is_default` and its partial unique index (N5, D-214).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-17

Frozen once committed: never edit, add a new revision instead (D-046).

The upgrade marks, per user, the live plan with the latest start (then highest id) as the default;
before N5 no live plans overlap, so no judgement changes. The downgrade refuses while two live plans
of a user share a day (release 0010 code assumes none), else drops the index and the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ONE_DEFAULT = "is_default AND deleted_at IS NULL"
_BACKFILL = """
UPDATE nutrition_plan SET is_default = TRUE
WHERE deleted_at IS NULL AND id = (
    SELECT p.id FROM nutrition_plan p
    WHERE p.user_id = nutrition_plan.user_id AND p.deleted_at IS NULL
    ORDER BY p.start_date DESC, p.id DESC LIMIT 1
)
"""
_OVERLAPS = """
SELECT COUNT(*) FROM nutrition_plan a JOIN nutrition_plan b
  ON a.user_id = b.user_id AND a.id < b.id
WHERE a.deleted_at IS NULL AND b.deleted_at IS NULL
  AND a.start_date <= COALESCE(b.end_date, '9999-12-31')
  AND b.start_date <= COALESCE(a.end_date, '9999-12-31')
"""


def upgrade() -> None:
    op.add_column(
        "nutrition_plan",
        sa.Column("is_default", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.execute(sa.text(_BACKFILL))
    op.create_index(
        "uq_nutrition_plan_one_default",
        "nutrition_plan",
        ["user_id"],
        unique=True,
        sqlite_where=sa.text(_ONE_DEFAULT),
        postgresql_where=sa.text(_ONE_DEFAULT),
    )


def downgrade() -> None:
    if op.get_bind().execute(sa.text(_OVERLAPS)).scalar_one():
        raise RuntimeError("cannot downgrade 0011: live nutrition plans overlap")
    op.drop_index("uq_nutrition_plan_one_default", table_name="nutrition_plan")
    with op.batch_alter_table("nutrition_plan", schema=None) as batch_op:
        batch_op.drop_column("is_default")
