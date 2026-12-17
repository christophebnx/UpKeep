"""Resolution of a parsed session report against the user's exercises (V1, D-213, D-214), pure:
which exercise, which values for which measure field, how sure, what to remember and what a commit
may contain. Nothing is stored: the resolution is computed again on every read (invariant 9).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from fractions import Fraction

from upkeep.domain import search
from upkeep.domain.ai_answer import LOW, MEDIUM, NameMatch, match_name
from upkeep.domain.catalog import CatalogError, Problem, choice_input, date_input, raise_if
from upkeep.domain.indicators import half_up
from upkeep.domain.session_report import ReportedExercise, ReportedSets, SessionReport
from upkeep.domain.sessions import WORK, SessionField, raw_texts
from upkeep.domain.vocabulary import SESSION_LOCATIONS

OK, CHECK, UNRESOLVED = "ok", "check", "unresolved"
OPEN, NEW = "open", "new"
TARGETS = (OPEN, NEW)
QUANTITIES = (
    ("reps", "reps"),
    ("weight_kg", "weight"),
    ("duration_s", "duration"),
    ("distance_m", "distance"),
)
"""Reported quantity → the core quantity (measure field name) it fills."""


@dataclass(frozen=True)
class ExerciseFacts:
    """What resolution needs to know of a matched or picked exercise."""

    name: str
    category: str
    aliases: tuple[str, ...] = ()
    measures: tuple[SessionField, ...] = ()


@dataclass(frozen=True)
class Dropped:
    """A said quantity the exercise does not record: its reported key and value."""

    quantity: str
    value: float | int


@dataclass(frozen=True)
class SetTexts:
    """A reported set as the set form would hold it: type, texts by field name, dropped quantities."""

    type: str
    texts: Mapping[str, str]
    dropped: tuple[Dropped, ...] = ()


@dataclass(frozen=True)
class ExerciseMatch:
    """One reported exercise (`key` "i") and its automatic match."""

    key: str
    reported: ReportedExercise
    match: NameMatch | None


def keys_of(report: SessionReport) -> list[str]:
    """Every key of a report: `i` per exercise, `i.j` per expanded set."""
    keys: list[str] = []
    for index, exercise in enumerate(report.exercises):
        keys.append(str(index))
        keys += [f"{index}.{n}" for n in range(exercise.set_count)]
    return keys


def expanded(exercise: ReportedExercise) -> list[ReportedSets]:
    """The lines of an exercise expanded by `count`: one entry per set, in order."""
    return [line for line in exercise.sets for _ in range(line.count)]


def matches(
    report: SessionReport, candidates: Sequence[search.Candidate | search.Prepared], recent: Sequence[int]
) -> tuple[ExerciseMatch, ...]:
    """The automatic match of every reported exercise; none is ever created (D-213)."""
    return tuple(
        ExerciseMatch(str(index), exercise, match_name(exercise.name, candidates, recent))
        for index, exercise in enumerate(report.exercises)
    )


def matched_ids(found: Sequence[ExerciseMatch]) -> list[int]:
    """Every exercise id a resolution may need facts of (matches and alternatives)."""
    ids: list[int] = []
    for item in found:
        if item.match is not None:
            ids += [item.match.id, *item.match.alternatives]
    return list(dict.fromkeys(ids))


def grams_of(kg: float) -> int:
    """A reported load in kilograms as canonical grams (half up on the exact decimal)."""
    return half_up(Fraction(repr(kg)) * 1000)


def set_texts(line: ReportedSets, measures: Sequence[SessionField]) -> SetTexts:
    """Each reported quantity goes to the core field of the same quantity, as the text the set form
    would hold (`sessions.raw_texts`), so the commit validates it as a typed set; a quantity the
    exercise does not record is dropped and named. `rm_test` is never produced."""
    recorded = {m.name for m in measures}
    values: dict[str, int] = {}
    dropped: list[Dropped] = []
    for reported, field_name in QUANTITIES:
        said = getattr(line, reported)
        if said is None:
            continue
        if field_name not in recorded:
            dropped.append(Dropped(reported, said))
        else:
            values[field_name] = grams_of(said) if reported == "weight_kg" else said
    texts = raw_texts([m for m in measures if m.name in values], values)
    return SetTexts(line.type or WORK, texts, tuple(dropped))


def set_state(confidence: str | None, texts: Mapping[str, str | None], dropped: Sequence[Dropped]) -> str:
    """`unresolved` without an exercise or any value, `check` for a dropped quantity or a medium or
    low exercise match, else `ok`."""
    if confidence is None or not any(texts.values()):
        return UNRESOLVED
    if dropped or confidence in (MEDIUM, LOW):
        return CHECK
    return OK


def row_state(states: Sequence[str], resolved: bool) -> str:
    """An exercise row takes the worst state of its sets (`unresolved` without an exercise)."""
    if not resolved or UNRESOLVED in states:
        return UNRESOLVED
    return CHECK if CHECK in states else OK


@dataclass(frozen=True)
class SetPick:
    """One set of the commit form: its key, type and texts by field name (raw)."""

    key: str
    type: str | None
    texts: Mapping[str, str | None] = field(default_factory=dict)


@dataclass(frozen=True)
class ExercisePick:
    """One exercise of the commit form: its key, the chosen exercise, remember and included sets."""

    key: str
    exercise_id: int | None
    remember: bool = False
    sets: tuple[SetPick, ...] = ()


@dataclass(frozen=True)
class CommitBody:
    """The commit form: where the sets go and what is included."""

    target: str | None
    local_date: str | None
    location: str | None
    exercises: tuple[ExercisePick, ...]


@dataclass(frozen=True)
class ReportPlan:
    """A validated commit: the target and, for a new session, its day and place."""

    target: str
    local_date: str | None
    location: str | None
    exercises: tuple[ExercisePick, ...]


def commit_plan(report: SessionReport, body: CommitBody, today: str, *, has_open_session: bool) -> ReportPlan:
    """Validate a commit: known keys once each, a set only with its exercise, at least one set, a
    target (`open` needs an open session, `new` a day not in the future and a place)."""
    problems: list[Problem] = []
    known = set(keys_of(report))
    seen: set[str] = set()
    for pick in body.exercises:
        _check_pick(problems, pick, known, seen)
    target = choice_input(problems, "target", body.target, TARGETS)
    local_date = location = None
    if target == NEW:
        local_date = date_input(problems, "local_date", body.local_date, today)
        location = choice_input(problems, "location", body.location, SESSION_LOCATIONS)
    raise_if(problems)
    if not any(pick.sets for pick in body.exercises):
        raise CatalogError([Problem("sets", "nothing_to_commit")])
    if target == OPEN and not has_open_session:
        raise CatalogError([Problem("target", "no_open_session")])
    assert target is not None
    return ReportPlan(target, local_date, location, tuple(p for p in body.exercises if p.sets))


def _check_pick(problems: list[Problem], pick: ExercisePick, known: set[str], seen: set[str]) -> None:
    if pick.key not in known or "." in pick.key or pick.key in seen:
        problems.append(Problem("exercises", "invalid_choice"))
    seen.add(pick.key)
    for item in pick.sets:
        owner = item.key.partition(".")[0]
        if item.key not in known or "." not in item.key or owner != pick.key or item.key in seen:
            problems.append(Problem("sets", "invalid_choice"))
        seen.add(item.key)
    if pick.sets and pick.exercise_id is None:
        problems.append(Problem("exercises", "invalid_choice"))
