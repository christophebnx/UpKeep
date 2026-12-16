"""Energy facts: `exercise.energy_method` / `met_tenths`, `session.measured_kcal` / `source` (E1, D-170).

Revision ID: 0008
Revises: 0006
Create Date: 2026-12-16

Frozen once committed: never edit, add a new revision instead (D-046).

On SQLite a batch copies the table; the partial unique index `uq_session_one_open` is dropped
before the `session` batch and recreated after it with its `WHERE` clause, so it survives
whatever reflection keeps.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OPEN_ONLY = "status = 'open' AND deleted_at IS NULL"


def upgrade() -> None:
    with op.batch_alter_table("exercise", schema=None) as batch_op:
        batch_op.add_column(sa.Column("energy_method", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("met_tenths", sa.Integer(), nullable=True))
        batch_op.create_check_constraint(
            op.f("ck_exercise_energy_method"), "energy_method IN ('per_km', 'met', 'none')"
        )
        batch_op.create_check_constraint(op.f("ck_exercise_met_tenths"), "met_tenths BETWEEN 10 AND 200")

    op.drop_index("uq_session_one_open", table_name="session")
    with op.batch_alter_table("session", schema=None) as batch_op:
        batch_op.add_column(sa.Column("measured_kcal", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("source", sa.Text(), nullable=True))
        batch_op.create_check_constraint(op.f("ck_session_measured_kcal"), "measured_kcal BETWEEN 1 AND 5000")
        batch_op.create_check_constraint(op.f("ck_session_source"), "source IN ('device', 'manual')")
        batch_op.create_check_constraint(
            op.f("ck_session_source_needs_kcal"), "source IS NULL OR measured_kcal IS NOT NULL"
        )
    _create_open_index()


def _create_open_index() -> None:
    op.create_index(
        "uq_session_one_open",
        "session",
        ["user_id"],
        unique=True,
        sqlite_where=sa.text(_OPEN_ONLY),
        postgresql_where=sa.text(_OPEN_ONLY),
    )


def downgrade() -> None:
    op.drop_index("uq_session_one_open", table_name="session")
    with op.batch_alter_table("session", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_session_source_needs_kcal"), type_="check")
        batch_op.drop_constraint(op.f("ck_session_source"), type_="check")
        batch_op.drop_constraint(op.f("ck_session_measured_kcal"), type_="check")
        batch_op.drop_column("source")
        batch_op.drop_column("measured_kcal")
    _create_open_index()

    with op.batch_alter_table("exercise", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_exercise_met_tenths"), type_="check")
        batch_op.drop_constraint(op.f("ck_exercise_energy_method"), type_="check")
        batch_op.drop_column("met_tenths")
        batch_op.drop_column("energy_method")
