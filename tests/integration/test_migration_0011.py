"""Revision 0011 (V2): `raw_input` accepts the `audio_transcript` kind with its STT columns."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.storage import migrate
from upkeep.storage import schema as s

BASE = {
    "user_id": 1,
    "kind": "text",
    "subject": "session",
    "text": "t",
    "local_date": "2026-11-03",
    "meal": None,
    "status": "pending",
    "created_at": "2026-11-03T18:00:00Z",
}
AUDIO = {"kind": "audio_transcript", "stt_profile": "whisper", "stt_id": "stt-1"}


def insert(engine: Engine, **values: object) -> None:
    with engine.begin() as connection:
        connection.execute(sa.insert(s.raw_input).values({**BASE, **values}))


def _downgrade(engine: Engine, revision: str) -> None:
    with engine.begin() as connection:
        migrate.command.downgrade(migrate._config(connection), revision)


def test_an_audio_transcript_is_accepted_with_or_without_an_stt_id(migrated_engine: Engine) -> None:
    assert migrate.current_revision(migrated_engine) == "0011"
    insert(migrated_engine, **AUDIO)
    insert(migrated_engine, **{**AUDIO, "stt_id": None})
    insert(migrated_engine)  # a typed text keeps working


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "audio_transcript"},  # no profile
        {**AUDIO, "stt_profile": None},
        {**AUDIO, "subject": "meal", "meal": "lunch"},  # audio is for sessions only
        {"stt_profile": "whisper"},  # a profile on a typed row
        {"stt_id": "stt-1"},
        {"kind": "voice", "stt_profile": "whisper"},  # unknown kind
        {"kind": "audio"},
    ],
)
def test_each_check_refuses_its_case(migrated_engine: Engine, bad: dict[str, object]) -> None:
    with pytest.raises(sa.exc.IntegrityError):
        insert(migrated_engine, **bad)


def test_downgrade_to_0010_keeps_text_rows_and_upgrade_restores_the_columns(migrated_engine: Engine) -> None:
    insert(migrated_engine, text="kept")
    _downgrade(migrated_engine, "0010")
    assert migrate.current_revision(migrated_engine) == "0010"
    columns = {c["name"] for c in sa.inspect(migrated_engine).get_columns("raw_input")}
    assert not columns & {"stt_profile", "stt_id"}
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.text("SELECT text FROM raw_input")).scalar() == "kept"
    with pytest.raises(sa.exc.IntegrityError):  # the kind check is back to text only
        connection = migrated_engine.begin()
        with connection as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO raw_input (user_id, kind, subject, text, local_date, status, created_at) "
                    "VALUES (1, 'audio_transcript', 'session', 'x', '2026-11-03', 'pending', 'z')"
                )
            )
    migrate.upgrade_to_head(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0011"
    insert(migrated_engine, **AUDIO)
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.text("SELECT COUNT(*) FROM raw_input")).scalar() == 2


def test_downgrade_is_refused_while_an_audio_transcript_exists(migrated_engine: Engine) -> None:
    insert(migrated_engine, **AUDIO)
    with pytest.raises(RuntimeError, match="1 audio"):
        _downgrade(migrated_engine, "0010")
    assert migrate.current_revision(migrated_engine) == "0011"


def test_a_deleted_audio_transcript_still_blocks_the_downgrade(migrated_engine: Engine) -> None:
    insert(migrated_engine, **AUDIO, deleted_at="2026-11-03T19:00:00Z")
    with pytest.raises(RuntimeError):
        _downgrade(migrated_engine, "0010")
