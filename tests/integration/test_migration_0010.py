"""Migration 0010 (A2b, D-207): raw inputs for voice sessions. Up from an A1 database keeps its rows,
the new CHECKs refuse their cases, the downgrade refuses while a voice or session row exists."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.storage import migrate, schema

CREATED = "2026-12-17T10:00:00Z"


def _meal(**changes: object) -> dict[str, object]:
    return {
        "user_id": 1, "kind": "text", "subject": "meal", "text": "un yaourt", "local_date": "2026-12-16",
        "meal": "lunch", "status": "pending", "created_at": CREATED, **changes,
    }  # fmt: skip


def _voice(**changes: object) -> dict[str, object]:
    return {
        "user_id": 1, "kind": "voice", "subject": "session", "text": "j'ai fait du squat",
        "local_date": "2026-12-17", "status": "pending", "stt_profile": "dictation",
        "stt_engine": "fake@1", "created_at": CREATED, **changes,
    }  # fmt: skip


def _downgrade(engine: Engine, revision: str) -> None:
    with engine.connect() as connection, connection.begin():
        migrate.command.downgrade(migrate._config(connection), revision)


def _session(engine: Engine) -> int:
    with engine.begin() as connection:
        result = connection.execute(
            sa.insert(schema.session).values(
                user_id=1, local_date="2026-12-17", time_zone="Europe/Brussels", started_at=CREATED,
                location="gym", status="closed", ended_at=CREATED,
            )
        )  # fmt: skip
        return int(result.inserted_primary_key[0])


def test_an_a1_database_upgrades_keeping_its_rows(migrated_engine: Engine) -> None:
    _downgrade(migrated_engine, "0009")
    assert migrate.current_revision(migrated_engine) == "0009"
    columns = {c["name"] for c in sa.inspect(migrated_engine).get_columns("raw_input")}
    assert not columns & {"stt_profile", "stt_engine", "stt_id", "language", "committed_session_id"}
    old = _meal(status="committed", committed_at=CREATED, parse_json="{}", model="m", run_id="r")
    with migrated_engine.begin() as connection:
        connection.execute(sa.text(_insert_sql(old)), old)
        connection.execute(sa.text(_insert_sql(_meal())), _meal())
    migrate.upgrade_to_head(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0011"
    with migrated_engine.connect() as connection:
        rows = connection.execute(sa.select(schema.raw_input).order_by(schema.raw_input.c.id)).all()
    assert [(r.subject, r.kind, r.status, r.stt_profile, r.committed_session_id) for r in rows] == [
        ("meal", "text", "committed", None, None),
        ("meal", "text", "pending", None, None),
    ]
    assert rows[0].parse_json == "{}" and rows[0].run_id == "r" and rows[0].text == "un yaourt"
    with migrated_engine.begin() as connection:  # the new kinds are now accepted
        connection.execute(sa.insert(schema.raw_input).values(_voice()))


def _insert_sql(values: dict[str, object]) -> str:
    return f"INSERT INTO raw_input ({', '.join(values)}) VALUES ({', '.join(':' + k for k in values)})"


def test_the_downgrade_with_only_meals_restores_the_a1_checks_and_goes_up_again(
    migrated_engine: Engine,
) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.raw_input).values(_meal()))
    _downgrade(migrated_engine, "0009")
    columns = {c["name"] for c in sa.inspect(migrated_engine).get_columns("raw_input")}
    assert "stt_profile" not in columns and "committed_session_id" not in columns
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.text(_insert_sql(_meal(kind="voice"))), _meal(kind="voice"))
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.text(_insert_sql(_meal(subject="session"))), _meal(subject="session"))
    migrate.upgrade_to_head(migrated_engine)
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.raw_input)).scalar_one() == 1


@pytest.mark.parametrize("row", [_voice(), _voice(kind="text", stt_profile=None, stt_engine=None)])
def test_the_downgrade_is_refused_while_a_voice_or_session_row_exists(
    migrated_engine: Engine, row: dict[str, object]
) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.raw_input).values(row))
    with pytest.raises(RuntimeError, match="cannot downgrade 0010"):
        _downgrade(migrated_engine, "0009")
    assert migrate.current_revision(migrated_engine) == "0011"
    with migrated_engine.connect() as connection:  # the refusal rolled everything back
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.raw_input)).scalar_one() == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "audio"},
        {"subject": "workout"},
        {"stt_profile": None},  # a voice row names its profile
        {"stt_engine": None},  # and its engine
        {"committed_session_id": 1, "subject": "meal", "meal": "lunch"},  # only a session links a session
        {"status": "committed", "committed_at": CREATED, "parse_json": "{}"},  # committed needs its session
    ],
)
def test_the_new_checks_refuse_their_case(migrated_engine: Engine, changes: dict[str, object]) -> None:
    _session(migrated_engine)
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.raw_input).values(_voice(**changes)))


def test_the_new_checks_accept_a_complete_row_and_the_committed_link_is_a_foreign_key(
    migrated_engine: Engine,
) -> None:
    session_id = _session(migrated_engine)
    committed = _voice(
        status="committed", committed_at=CREATED, parse_json="{}", committed_session_id=session_id
    )
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.raw_input).values(committed))
        connection.execute(sa.insert(schema.raw_input).values(_voice(stt_id=None, language=None)))
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.raw_input).values({**committed, "committed_session_id": 999}))


def test_a_text_row_of_a_session_subject_needs_no_stt_columns(migrated_engine: Engine) -> None:
    # the voice check binds only `kind = 'voice'`
    with migrated_engine.begin() as connection:
        connection.execute(
            sa.insert(schema.raw_input).values(_voice(kind="text", stt_profile=None, stt_engine=None))
        )
