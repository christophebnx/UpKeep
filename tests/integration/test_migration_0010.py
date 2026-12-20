"""Revision 0010 (V1): `raw_input` accepts the `session` subject with a `session_id` link."""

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


DONE = {"status": "committed", "parse_json": "{}", "committed_at": "2026-11-03T18:05:00Z"}


def insert(engine: Engine, **values: object) -> None:
    with engine.begin() as connection:
        connection.execute(sa.insert(s.raw_input).values({**BASE, **values}))


def session_row(engine: Engine) -> int:
    with engine.begin() as connection:
        return int(
            connection.execute(
                sa.insert(s.session).values(
                    user_id=1,
                    local_date="2026-11-03",
                    time_zone="Europe/Brussels",
                    started_at="2026-11-03T18:00:00Z",
                    location="gym",
                    status="open",
                )
            ).inserted_primary_key[0]
        )


def test_head_is_0012_and_a_session_report_is_accepted(migrated_engine: Engine) -> None:
    assert migrate.current_revision(migrated_engine) == "0012"
    insert(migrated_engine)
    insert(migrated_engine, subject="meal", meal="lunch")


@pytest.mark.parametrize(
    "bad",
    [
        {"subject": "workout"},
        {"subject": "session", "local_date": None},
        {"subject": "session", "meal": "lunch"},
        {"subject": "meal", "meal": None},
        {"session_id": 1},  # a link on a pending report
        {**DONE, "subject": "meal", "meal": "lunch", "session_id": 1},
        {**DONE, "session_id": 999},  # unknown session
    ],
)
def test_each_check_refuses_its_case(migrated_engine: Engine, bad: dict[str, object]) -> None:
    session_row(migrated_engine)
    with pytest.raises(sa.exc.IntegrityError) as caught:
        insert(migrated_engine, **bad)
    assert (
        "ck_raw_input_parsed" not in str(caught.value)
        and "committed" not in str(caught.value).split("CHECK")[-1][:40]
    )


def test_a_committed_report_links_its_session(migrated_engine: Engine) -> None:
    session_id = session_row(migrated_engine)
    insert(migrated_engine, **DONE, session_id=session_id)
    insert(migrated_engine, **DONE, session_id=None)


def _downgrade(engine: Engine, revision: str) -> None:
    with engine.begin() as connection:
        migrate.command.downgrade(migrate._config(connection), revision)


def test_downgrade_to_0009_keeps_meals_and_upgrade_restores_the_columns(migrated_engine: Engine) -> None:
    insert(migrated_engine, subject="meal", meal="lunch", text="meal text")
    _downgrade(migrated_engine, "0009")
    assert migrate.current_revision(migrated_engine) == "0009"
    columns = {c["name"] for c in sa.inspect(migrated_engine).get_columns("raw_input")}
    assert "session_id" not in columns
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.text("SELECT text FROM raw_input")).scalar() == "meal text"
    with pytest.raises(sa.exc.IntegrityError):
        insert(migrated_engine)  # the subject check is back to meals only
    migrate.upgrade_to_head(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0012"
    insert(migrated_engine)
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.text("SELECT COUNT(*) FROM raw_input")).scalar() == 2


def test_downgrade_is_refused_while_a_session_report_exists(migrated_engine: Engine) -> None:
    insert(migrated_engine)
    with pytest.raises(RuntimeError, match="1 session report"):
        _downgrade(migrated_engine, "0009")
    assert migrate.current_revision(migrated_engine) == "0012"
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.text("SELECT COUNT(*) FROM raw_input")).scalar() == 1


def test_a_deleted_report_still_blocks_the_downgrade(migrated_engine: Engine) -> None:
    insert(migrated_engine, deleted_at="2026-11-03T19:00:00Z")
    with pytest.raises(RuntimeError):
        _downgrade(migrated_engine, "0009")
