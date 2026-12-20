"""Audio transcripts: `raw_input.kind` gains `audio_transcript`, with the STT provenance (V2, D-250).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-20

Frozen once committed: never edit, add a new revision instead (D-046).

The downgrade is refused while an audio transcript exists: it would lose them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("raw_input", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_raw_input_kind"), type_="check")
        batch_op.add_column(sa.Column("stt_profile", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("stt_id", sa.Text(), nullable=True))
        batch_op.create_check_constraint(op.f("ck_raw_input_kind"), "kind IN ('text', 'audio_transcript')")
        batch_op.create_check_constraint(
            op.f("ck_raw_input_audio_fields"),
            "(kind = 'audio_transcript' AND subject = 'session' AND stt_profile IS NOT NULL) OR "
            "(kind <> 'audio_transcript' AND stt_profile IS NULL AND stt_id IS NULL)",
        )


def downgrade() -> None:
    count = (
        op.get_bind()
        .execute(sa.text("SELECT COUNT(*) FROM raw_input WHERE kind = 'audio_transcript'"))
        .scalar()
    )
    if count:
        raise RuntimeError(f"cannot downgrade: {count} audio transcript(s) would be lost")
    with op.batch_alter_table("raw_input", schema=None) as batch_op:
        batch_op.drop_constraint(op.f("ck_raw_input_audio_fields"), type_="check")
        batch_op.drop_constraint(op.f("ck_raw_input_kind"), type_="check")
        batch_op.drop_column("stt_id")
        batch_op.drop_column("stt_profile")
        batch_op.create_check_constraint(op.f("ck_raw_input_kind"), "kind IN ('text')")
