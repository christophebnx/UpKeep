"""Raw inputs: the `raw_input` table (A1, D-160).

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
        "raw_input",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("local_date", sa.Text(), nullable=True),
        sa.Column("meal", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("run_id", sa.Text(), nullable=True),
        sa.Column("parse_json", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("upstream_code", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("processed_at", sa.Text(), nullable=True),
        sa.Column("committed_at", sa.Text(), nullable=True),
        sa.Column("deleted_at", sa.Text(), nullable=True),
        sa.CheckConstraint("kind IN ('text')", name=op.f("ck_raw_input_kind")),
        sa.CheckConstraint("subject IN ('meal')", name=op.f("ck_raw_input_subject")),
        sa.CheckConstraint(
            "meal IN ('breakfast', 'lunch', 'snack', 'dinner')", name=op.f("ck_raw_input_meal")
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'parsed', 'failed', 'committed')", name=op.f("ck_raw_input_status")
        ),
        sa.CheckConstraint(
            "subject <> 'meal' OR (local_date IS NOT NULL AND meal IS NOT NULL)",
            name=op.f("ck_raw_input_meal_fields"),
        ),
        sa.CheckConstraint(
            "status NOT IN ('parsed', 'committed') OR parse_json IS NOT NULL",
            name=op.f("ck_raw_input_parsed"),
        ),
        sa.CheckConstraint("status <> 'failed' OR error_code IS NOT NULL", name=op.f("ck_raw_input_failed")),
        sa.CheckConstraint(
            "(status <> 'committed' OR committed_at IS NOT NULL) AND "
            "(status = 'committed' OR committed_at IS NULL)",
            name=op.f("ck_raw_input_committed"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_raw_input")),
    )
    with op.batch_alter_table("raw_input", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_raw_input_user_id_id"), ["user_id", "id"], unique=False)
        batch_op.create_index(batch_op.f("ix_raw_input_user_id"), ["user_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("raw_input", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_raw_input_user_id"))
        batch_op.drop_index(batch_op.f("ix_raw_input_user_id_id"))
    op.drop_table("raw_input")
