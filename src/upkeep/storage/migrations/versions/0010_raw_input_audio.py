"""Raw inputs for voice sessions: kinds, subjects and the speech-to-text columns (A2b, D-207).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-17

Frozen once committed: never edit, add a new revision instead (D-046).

On SQLite the batch rebuilds `raw_input`. The downgrade refuses while a `voice` or `session` row
exists, else it drops the columns and restores the A1 checks.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NEW_COLUMNS = ("stt_profile", "stt_engine", "stt_id", "language")
_NEW_CHECKS = {
    "voice": "kind <> 'voice' OR (stt_profile IS NOT NULL AND stt_engine IS NOT NULL)",
    "session_link": "committed_session_id IS NULL OR subject = 'session'",
    "session_committed": "subject <> 'session' OR status <> 'committed' OR committed_session_id IS NOT NULL",
}


def upgrade() -> None:
    with op.batch_alter_table("raw_input", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_raw_input_kind"), type_="check")
        batch_op.drop_constraint(op.f("ck_raw_input_subject"), type_="check")
        for name in _NEW_COLUMNS:
            batch_op.add_column(sa.Column(name, sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("committed_session_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            op.f("fk_raw_input_committed_session_id_session"), "session", ["committed_session_id"], ["id"]
        )
        batch_op.create_check_constraint(op.f("ck_raw_input_kind"), "kind IN ('text', 'voice')")
        batch_op.create_check_constraint(op.f("ck_raw_input_subject"), "subject IN ('meal', 'session')")
        for name, rule in _NEW_CHECKS.items():
            batch_op.create_check_constraint(op.f(f"ck_raw_input_{name}"), rule)


def downgrade() -> None:
    bind = op.get_bind()
    found = bind.execute(
        sa.text("SELECT COUNT(*) FROM raw_input WHERE kind = 'voice' OR subject = 'session'")
    )
    if found.scalar_one():
        raise RuntimeError("cannot downgrade 0010: voice or session raw inputs exist")
    with op.batch_alter_table("raw_input", schema=None) as batch_op:
        for name in _NEW_CHECKS:
            batch_op.drop_constraint(op.f(f"ck_raw_input_{name}"), type_="check")
        batch_op.drop_constraint(op.f("ck_raw_input_kind"), type_="check")
        batch_op.drop_constraint(op.f("ck_raw_input_subject"), type_="check")
        batch_op.drop_constraint(op.f("fk_raw_input_committed_session_id_session"), type_="foreignkey")
        batch_op.drop_column("committed_session_id")
        for name in _NEW_COLUMNS:
            batch_op.drop_column(name)
        batch_op.create_check_constraint(op.f("ck_raw_input_kind"), "kind IN ('text')")
        batch_op.create_check_constraint(op.f("ck_raw_input_subject"), "subject IN ('meal')")
