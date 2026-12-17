"""Session reports: `raw_input` subject `session` and its `session_id` link (V1, D-215).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-17

Frozen once committed: never edit, add a new revision instead (D-046).

The downgrade is refused while a session report exists: it would lose them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("raw_input", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_raw_input_subject"), type_="check")
        batch_op.add_column(sa.Column("session_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            op.f("fk_raw_input_session_id_session"), "session", ["session_id"], ["id"]
        )
        batch_op.create_check_constraint(op.f("ck_raw_input_subject"), "subject IN ('meal', 'session')")
        batch_op.create_check_constraint(
            op.f("ck_raw_input_session_fields"),
            "subject <> 'session' OR (local_date IS NOT NULL AND meal IS NULL)",
        )
        batch_op.create_check_constraint(
            op.f("ck_raw_input_session_link"),
            "session_id IS NULL OR (subject = 'session' AND status = 'committed')",
        )


def downgrade() -> None:
    count = (
        op.get_bind().execute(sa.text("SELECT COUNT(*) FROM raw_input WHERE subject = 'session'")).scalar()
    )
    if count:
        raise RuntimeError(f"cannot downgrade: {count} session report(s) would be lost")
    with op.batch_alter_table("raw_input", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_raw_input_session_link"), type_="check")
        batch_op.drop_constraint(op.f("ck_raw_input_session_fields"), type_="check")
        batch_op.drop_constraint(op.f("ck_raw_input_subject"), type_="check")
        batch_op.drop_constraint(op.f("fk_raw_input_session_id_session"), type_="foreignkey")
        batch_op.drop_column("session_id")
        batch_op.create_check_constraint(op.f("ck_raw_input_subject"), "subject IN ('meal')")
