"""Resolution of a session report against the exercises (V1, D-213, D-214)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from upkeep.domain import report_resolution as res
from upkeep.domain.catalog import CatalogError, FieldKind, FieldParams
from upkeep.domain.search import Candidate
from upkeep.domain.session_report import ReportedExercise, ReportedSets, SessionReport
from upkeep.domain.sessions import SessionField, noon_on

REPS = SessionField("reps", FieldKind("int"), FieldParams(required=True, increment=1), core_quantity="reps")
WEIGHT = SessionField("weight", FieldKind("weight"), FieldParams(increment=2500), core_quantity="weight")
DURATION = SessionField("duration", FieldKind("duration"), FieldParams(), core_quantity="duration")
DISTANCE = SessionField("distance", FieldKind("distance"), FieldParams(), core_quantity="distance")


def line(**kw: object) -> ReportedSets:
    return ReportedSets(**kw)  # type: ignore[arg-type]


def report(*exercises: tuple[str, list[ReportedSets]]) -> SessionReport:
    return SessionReport(exercises=[ReportedExercise(name=n, sets=s) for n, s in exercises])


def test_keys_and_expansion_follow_counts() -> None:
    found = report(("a", [line(count=2, reps=5), line(reps=3)]), ("b", [line(count=1, reps=1)]))
    assert res.keys_of(found) == ["0", "0.0", "0.1", "0.2", "1", "1.0"]
    assert [s.reps for s in res.expanded(found.exercises[0])] == [5, 5, 3]
    assert res.keys_of(report()) == []


@pytest.mark.parametrize(
    ("kwargs", "texts"),
    [
        ({"reps": 8, "weight_kg": 80}, {"reps": "8", "weight": "80"}),
        ({"reps": 8, "weight_kg": 62.5}, {"reps": "8", "weight": "62,5"}),
        ({"reps": 8, "weight_kg": 0.5}, {"reps": "8", "weight": "0,5"}),
        ({"duration_s": 90, "distance_m": 5000}, {"duration": "1:30", "distance": "5"}),
    ],
)
def test_each_quantity_goes_to_its_field_as_the_form_text(
    kwargs: dict[str, object], texts: dict[str, str]
) -> None:
    got = res.set_texts(line(**kwargs), (REPS, WEIGHT, DURATION, DISTANCE))
    assert dict(got.texts) == texts and got.dropped == () and got.type == "work"


def test_kg_become_exact_grams() -> None:
    assert res.grams_of(80) == 80_000 and res.grams_of(62.5) == 62_500
    assert res.grams_of(0.5) == 500 and res.grams_of(0.0005) == 1 and res.grams_of(0.1 + 0.2) == 300
    assert res.grams_of(1000) == 1_000_000


def test_a_quantity_the_exercise_does_not_record_is_dropped_and_named() -> None:
    got = res.set_texts(line(reps=10, weight_kg=20), (REPS,))
    assert dict(got.texts) == {"reps": "10"} and got.dropped == (res.Dropped("weight_kg", 20),)
    got = res.set_texts(line(duration_s=60, distance_m=100), (REPS, WEIGHT))
    assert dict(got.texts) == {} and [d.quantity for d in got.dropped] == ["duration_s", "distance_m"]


def test_bodyweight_with_and_without_an_added_load() -> None:
    assert dict(res.set_texts(line(reps=10), (REPS, WEIGHT)).texts) == {"reps": "10"}
    assert dict(res.set_texts(line(reps=10, weight_kg=10), (REPS, WEIGHT)).texts) == {
        "reps": "10",
        "weight": "10",
    }


def test_the_type_is_kept_and_never_rm_test() -> None:
    assert res.set_texts(line(reps=5, type="warmup"), (REPS,)).type == "warmup"
    assert res.set_texts(line(reps=5), (REPS,)).type != "rm_test"


@pytest.mark.parametrize(
    ("confidence", "texts", "dropped", "state"),
    [
        ("high", {"reps": "5"}, (), res.OK),
        ("medium", {"reps": "5"}, (), res.CHECK),
        ("low", {"reps": "5"}, (), res.CHECK),
        ("high", {"reps": "5"}, (res.Dropped("weight_kg", 5),), res.CHECK),
        ("high", {}, (), res.UNRESOLVED),
        ("high", {"reps": ""}, (), res.UNRESOLVED),
        ("high", {"reps": None}, (), res.UNRESOLVED),
        (None, {"reps": "5"}, (), res.UNRESOLVED),
    ],
)
def test_set_states(
    confidence: str | None, texts: dict[str, str | None], dropped: tuple[res.Dropped, ...], state: str
) -> None:
    assert res.set_state(confidence, texts, dropped) == state


def test_a_row_takes_the_worst_state() -> None:
    assert res.row_state([res.OK, res.OK], True) == res.OK
    assert res.row_state([res.OK, res.CHECK], True) == res.CHECK
    assert res.row_state([res.CHECK, res.UNRESOLVED], True) == res.UNRESOLVED
    assert res.row_state([res.OK], False) == res.UNRESOLVED
    assert res.row_state([], True) == res.OK


def test_matches_never_create_and_prefer_recent_on_a_tie() -> None:
    candidates = [Candidate(1, "Curl barre"), Candidate(2, "Curl haltères")]
    found = res.matches(report(("curl", [line(reps=1)]), ("zzzz", [line(reps=1)])), candidates, [2])
    assert found[0].match is not None and found[0].match.id == 2 and found[1].match is None
    assert [m.key for m in found] == ["0", "1"]
    assert res.matched_ids(found) == [2, 1]
    best = res.matches(report(("curl", [line(reps=1)])), candidates, [1])[0].match
    assert best is not None and best.id == 1


def pick(key: str, exercise: int | None, *sets: str, remember: bool = False) -> res.ExercisePick:
    return res.ExercisePick(
        key, exercise, remember, tuple(res.SetPick(s, "work", {"reps": "5"}) for s in sets)
    )


def body(
    *picks: res.ExercisePick, target: str | None = "open", day: str | None = None, place: str | None = None
) -> res.CommitBody:
    return res.CommitBody(target, day, place, picks)


REPORT = report(("a", [line(count=2, reps=5)]), ("b", [line(reps=5)]))


def refused(
    commit: res.CommitBody, *, open_session: bool = True, today: str = "2026-11-03"
) -> list[tuple[str, str]]:
    with pytest.raises(CatalogError) as caught:
        res.commit_plan(REPORT, commit, today, has_open_session=open_session)
    return [(p.field, p.code) for p in caught.value.problems]


def test_a_valid_commit_keeps_only_exercises_with_sets() -> None:
    plan = res.commit_plan(
        REPORT, body(pick("0", 1, "0.0", "0.1"), pick("1", 2)), "2026-11-03", has_open_session=True
    )
    assert plan.target == "open" and [p.key for p in plan.exercises] == ["0"]
    new = res.commit_plan(
        REPORT,
        body(pick("0", 1, "0.0"), target="new", day="2026-11-01", place="home"),
        "2026-11-03",
        has_open_session=False,
    )
    assert (new.local_date, new.location) == ("2026-11-01", "home")


def test_commit_refusals() -> None:
    assert refused(body(pick("0", 1))) == [("sets", "nothing_to_commit")]
    assert refused(body()) == [("sets", "nothing_to_commit")]
    assert ("exercises", "invalid_choice") in refused(body(pick("9", 1, "9.0")))
    assert ("sets", "invalid_choice") in refused(body(pick("0", 1, "0.7")))
    assert ("sets", "invalid_choice") in refused(body(pick("0", 1, "1.0")))
    assert ("exercises", "invalid_choice") in refused(body(pick("0", None, "0.0")))
    assert ("exercises", "invalid_choice") in refused(body(pick("0.0", 1, "0.0")))
    assert ("exercises", "invalid_choice") in refused(body(pick("0", 1, "0.0"), pick("0", 1, "0.1")))
    assert ("sets", "invalid_choice") in refused(body(pick("0", 1, "0.0", "0.0")))
    assert ("target", "invalid_choice") in refused(body(pick("0", 1, "0.0"), target="elsewhere"))
    assert ("target", "invalid_choice") in refused(body(pick("0", 1, "0.0"), target=None)) or (
        "target",
        "required",
    ) in refused(body(pick("0", 1, "0.0"), target=None))
    assert refused(body(pick("0", 1, "0.0")), open_session=False) == [("target", "no_open_session")]


def test_a_new_session_needs_a_day_not_in_the_future_and_a_place() -> None:
    new = {"target": "new"}
    assert ("local_date", "date_in_future") in refused(
        body(pick("0", 1, "0.0"), day="2026-11-04", place="gym", **new)
    )
    assert ("local_date", "bad_date") in refused(body(pick("0", 1, "0.0"), day="x", place="gym", **new))
    assert ("location", "invalid_choice") in refused(
        body(pick("0", 1, "0.0"), day="2026-11-03", place="moon", **new)
    )
    assert refused(body(pick("0", 1, "0.0"), day="2026-11-03", place=None, **new))


def test_noon_on_is_local_noon_in_utc() -> None:
    brussels = ZoneInfo("Europe/Brussels")
    assert noon_on(date(2026, 11, 1), brussels) == datetime(2026, 11, 1, 11, tzinfo=UTC)
    assert noon_on(date(2026, 7, 1), brussels) == datetime(2026, 7, 1, 10, tzinfo=UTC)
    assert noon_on(date(2026, 3, 29), brussels) == datetime(2026, 3, 29, 10, tzinfo=UTC)  # DST change day
    assert noon_on(date(2026, 11, 1), UTC).tzinfo is UTC
    assert noon_on(date(2026, 11, 1), ZoneInfo("America/New_York")) == datetime(2026, 11, 1, 17, tzinfo=UTC)
