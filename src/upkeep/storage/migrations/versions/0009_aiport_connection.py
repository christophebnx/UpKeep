"""The aiport connection edited in the app: the `aiport_connection` table (A2a, D-201, D-202).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-17

Frozen once committed: never edit, add a new revision instead (D-046).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "aiport_connection",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("base_url", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False),
        sa.Column("stt_profile", sa.Text(), nullable=True),
        sa.Column("stt_language", sa.Text(), nullable=False, server_default="fr"),
        sa.Column("stt_timeout_seconds", sa.Integer(), nullable=False, server_default="180"),
        sa.Column("api_key", sa.Text(), nullable=True),
        sa.Column("api_key_set_at", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.CheckConstraint("timeout_seconds BETWEEN 5 AND 300", name=op.f("ck_aiport_connection_timeout")),
        sa.CheckConstraint(
            "stt_timeout_seconds BETWEEN 10 AND 900", name=op.f("ck_aiport_connection_stt_timeout")
        ),
        sa.CheckConstraint(
            "length(stt_language) BETWEEN 2 AND 3 AND stt_language = lower(stt_language)",
            name=op.f("ck_aiport_connection_stt_language"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_aiport_connection")),
        sa.UniqueConstraint("user_id", name=op.f("uq_aiport_connection_user_id")),
    )


def downgrade() -> None:
    op.drop_table("aiport_connection")
