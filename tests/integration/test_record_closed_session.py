"""`sessions.record_closed_session_in` (A2b, D-210): a whole past session in the caller's transaction,
closed at once, sets completed at the end time, rolled back with its caller, beside an open session."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain.sessions import SetFacts
from upkeep.services import exercises, sessions, variables
from upkeep.services.exercises import ExerciseForm
from upkeep.services.sessions import RecordedExercise, RecordedSession
from upkeep.services.variables import VariableForm
from upkeep.storage import schema as s

USER = 1
TZ = ZoneInfo("Europe/Brussels")
START = datetime(2026, 12, 15, 18, 0, tzinfo=TZ)
END = START + timedelta(minutes=70)


class BoomError(Exception):
    pass


@pytest.fixture
def ids(migrated_engine: Engine) -> dict[str, int]:
    rpe = variables.create(migrated_engine, USER, VariableForm("RPE", "decimal", "set", scale="1"))
    resistance = variables.create(migrated_engine, USER, VariableForm("Résistance", "int", "setting"))
    bench = exercises.create(migrated_engine, USER, ExerciseForm("Développé couché", "strength", "gym"))
    rower = exercises.create(migrated_engine, USER, ExerciseForm("Rameur", "cardio", "gym"))
    exercises.add_field(migrated_engine, USER, bench, variable_id=rpe)
    exercises.add_field(migrated_engine, USER, rower, variable_id=resistance)
    return {"bench": bench, "rower": rower, "rpe": rpe, "resistance": resistance}


def recorded(engine: Engine, ids: dict[str, int], **changes: object) -> RecordedSession:
    with engine.connect() as connection:
        bench_fields, _ = sessions.exercise_fields(connection, ids["bench"])
        rower_fields, rower_settings = sessions.exercise_fields(connection, ids["rower"])
    rpe_name = f"var_{ids['rpe']}"
    base = RecordedSession(
        "2026-12-15",
        START,
        END,
        "gym",
        "felt good",
        (
            RecordedExercise(
                ids["rower"],
                rower_fields,
                {ids["resistance"]: 6},
                (SetFacts("warmup", {"duration": 300}),),
                "easy",
            ),
            RecordedExercise(
                ids["bench"],
                bench_fields,
                {},
                (
                    SetFacts("warmup", {"reps": 10, "weight": 40_000}),
                    SetFacts("work", {"reps": 8, "weight": 70_000, rpe_name: 85}),
                ),
            ),
        ),
    )
    del rower_settings
    return RecordedSession(**{**base.__dict__, **changes})


def write(engine: Engine, recorded_session: RecordedSession) -> int:
    with engine.begin() as connection:
        return sessions.record_closed_session_in(connection, USER, recorded_session, TZ)


def rows(engine: Engine, table: sa.Table) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(table).order_by(table.c.id)))


def test_a_whole_session_is_written_closed_with_its_rows_sets_values_and_settings(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    session_id = write(migrated_engine, recorded(migrated_engine, ids))
    (session,) = rows(migrated_engine, s.session)
    assert session.id == session_id and session.status == "closed" and session.template_id is None
    assert (session.local_date, session.location, session.notes) == ("2026-12-15", "gym", "felt good")
    assert (session.started_at, session.ended_at) == ("2026-12-15T17:00:00Z", "2026-12-15T18:10:00Z")
    assert session.time_zone == "Europe/Brussels"
    exercise_rows = rows(migrated_engine, s.session_exercise)
    assert [(r.exercise_id, r.position, r.notes) for r in exercise_rows] == [
        (ids["rower"], 0, "easy"),
        (ids["bench"], 1, None),
    ]
    sets = rows(migrated_engine, s.set_entry)
    assert [(x.type, x.reps, x.weight_g, x.duration_s) for x in sets] == [
        ("warmup", None, None, 300),
        ("warmup", 10, 40_000, None),
        ("work", 8, 70_000, None),
    ]
    assert {x.completed_at for x in sets} == {"2026-12-15T18:10:00Z"}  # D-210: the end time
    assert [(v.set_entry_id, v.value_int) for v in rows(migrated_engine, s.set_value)] == [(sets[2].id, 85)]
    assert [x.value_int for x in rows(migrated_engine, s.exercise_setting)] == [6]


def test_the_session_is_complete_for_the_history_and_the_summary(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    session_id = write(migrated_engine, recorded(migrated_engine, ids))
    summary = sessions.show(migrated_engine, USER, session_id)
    assert isinstance(summary, sessions.SummaryView)
    assert len(summary.rows) == 2 and sum(len(r.sets) for r in summary.rows) == 3


def test_a_failure_in_the_caller_rolls_everything_back(migrated_engine: Engine, ids: dict[str, int]) -> None:
    session = recorded(migrated_engine, ids)
    with pytest.raises(BoomError), migrated_engine.begin() as connection:
        sessions.record_closed_session_in(connection, USER, session, TZ)
        raise BoomError
    for table in (s.session, s.session_exercise, s.set_entry, s.set_value, s.exercise_setting):
        assert rows(migrated_engine, table) == []


def test_a_failure_inside_the_write_leaves_nothing_behind(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    session = recorded(migrated_engine, ids)
    broken = RecordedExercise(
        ids["bench"], session.exercises[1].fields, {}, (SetFacts("bogus", {"reps": 1}),)
    )
    with pytest.raises(sa.exc.IntegrityError):
        write(
            migrated_engine,
            RecordedSession(**{**session.__dict__, "exercises": (*session.exercises, broken)}),
        )
    assert rows(migrated_engine, s.session) == [] and rows(migrated_engine, s.set_entry) == []


def test_it_does_not_clash_with_an_open_session_and_leaves_it_open(
    migrated_engine: Engine, ids: dict[str, int]
) -> None:
    open_id = sessions.start(migrated_engine, USER, None, "gym", datetime(2026, 12, 17, 9, 0, tzinfo=UTC), TZ)
    closed_id = write(migrated_engine, recorded(migrated_engine, ids))
    found = {r.id: r.status for r in rows(migrated_engine, s.session)}
    assert found == {open_id: "open", closed_id: "closed"}
    again = write(migrated_engine, recorded(migrated_engine, ids))  # and several past sessions coexist
    assert again != closed_id


def test_a_session_without_rows_is_written_as_is(migrated_engine: Engine, ids: dict[str, int]) -> None:
    session_id = write(migrated_engine, recorded(migrated_engine, ids, exercises=(), notes=None))
    assert rows(migrated_engine, s.session)[0].id == session_id
    assert rows(migrated_engine, s.session_exercise) == [] and rows(migrated_engine, s.set_entry) == []


def test_the_summer_offset_is_taken_from_the_start(migrated_engine: Engine, ids: dict[str, int]) -> None:
    start = datetime(2026, 7, 1, 18, 0, tzinfo=TZ)
    write(
        migrated_engine,
        recorded(migrated_engine, ids, started_at=start, ended_at=start, local_date="2026-07-01"),
    )
    (session,) = rows(migrated_engine, s.session)
    assert session.started_at == "2026-07-01T16:00:00Z" == session.ended_at
