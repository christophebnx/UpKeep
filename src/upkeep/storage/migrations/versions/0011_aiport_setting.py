"""The aiport connection settings: the `aiport_setting` table (A2, D-271).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-19

Frozen once committed: never edit, add a new revision instead (D-046).

The downgrade drops the table: only settings are lost, the file defaults remain.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "aiport_setting",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("api_key", sa.Text(), nullable=True),
        sa.Column("timeout_seconds", sa.Integer(), nullable=True),
        sa.Column("stt_profile", sa.Text(), nullable=True),
        sa.Column("stt_language", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "timeout_seconds IS NULL OR timeout_seconds BETWEEN 5 AND 300",
            name=op.f("ck_aiport_setting_timeout_range"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_aiport_setting")),
        sa.UniqueConstraint("user_id", name=op.f("uq_aiport_setting_user_id")),
    )
    with op.batch_alter_table("aiport_setting", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_aiport_setting_user_id"), ["user_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("aiport_setting", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_aiport_setting_user_id"))
    op.drop_table("aiport_setting")
