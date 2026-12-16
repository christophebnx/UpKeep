"""Goal rules (D-103), refusals as `catalog.CatalogError` problems on the form fields `comparator`,
`target`, `exercise`, `min_distance`, `deadline`, `name` (D-050).

A goal aims a metric of the catalogue (`domain/metrics`) at a target in the metric's canonical
unit, optionally by a local deadline. Progress is G1's; nothing here reads facts.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from upkeep.domain import metrics, units
from upkeep.domain.catalog import CatalogError, Problem, choice_input, raise_if, text_input
from upkeep.domain.metrics import MetricDefinition
from upkeep.domain.timestamps import parse_day
from upkeep.domain.vocabulary import CORE_QUANTITIES, GOAL_STATUSES

NAME_MAX = 60
ACTIVE = "active"


@dataclass(frozen=True)
class GoalDraft:
    """A valid goal: the metric key, comparator, target (canonical unit), the exercise and
    minimum distance in metres (performance only), the local deadline and the optional name."""

    metric_key: str
    comparator: str
    target_value: int
    exercise_id: int | None
    min_distance_m: int | None
    deadline: str | None
    name: str | None


def _comparator(problems: list[Problem], metric: MetricDefinition, raw: str | None) -> str:
    """The metric's only comparator (imposed), else the chosen one; empty → the default."""
    if len(metric.comparators) == 1 or not (raw or "").strip():
        return metric.comparators[0]
    chosen = choice_input(problems, "comparator", raw, metric.comparators)
    return chosen or metric.comparators[0]


def _canonical(problems: list[Problem], field: str, kind: str, raw: str | None) -> int | None:
    text = (raw or "").strip()
    if not text:
        problems.append(Problem(field, "required"))
        return None
    try:
        return units.parse(kind, text)
    except units.UnitError as error:
        problems.append(Problem(field, error.code))
        return None


def _target(problems: list[Problem], metric: MetricDefinition, raw: str | None) -> int | None:
    value = _canonical(problems, "target", metric.kind, raw)
    if value is None:
        return None
    try:
        metrics.check_value(metric, value)
    except metrics.MetricError as error:
        problems.append(Problem("target", error.code))
        return None
    return value


def _exercise(problems: list[Problem], metric: MetricDefinition, exercise_id: int | None) -> int | None:
    if metric.family != metrics.PERFORMANCE:
        if exercise_id is not None:
            problems.append(Problem("exercise", "invalid_choice"))
        return None
    if exercise_id is None:
        problems.append(Problem("exercise", "exercise_required"))
    return exercise_id


def _min_distance(problems: list[Problem], metric: MetricDefinition, raw: str | None) -> int | None:
    if not metric.needs_min_distance:
        if (raw or "").strip():
            problems.append(Problem("min_distance", "invalid_choice"))
        return None
    value = _canonical(problems, "min_distance", units.DISTANCE, raw)
    if value is not None and value <= 0:
        problems.append(Problem("min_distance", "must_be_positive"))
        return None
    return value


def _deadline(problems: list[Problem], raw: str | None, today: str, previous: str | None) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    day = parse_day(text)
    if day is None:
        problems.append(Problem("deadline", "bad_date"))
        return None
    if day < date.fromisoformat(today) and text != previous:
        problems.append(Problem("deadline", "deadline_past"))
        return None
    return day.isoformat()


def goal_draft(
    metric: MetricDefinition,
    raw_comparator: str | None,
    raw_target: str | None,
    exercise_id: int | None,
    raw_min_distance: str | None,
    raw_deadline: str | None,
    raw_name: str | None,
    *,
    today: str,
    previous_deadline: str | None = None,
) -> GoalDraft:
    """The goal typed in the form, for `metric`: a comparator the metric allows (a single one is
    imposed), a target in display units (unit codes, `must_be_positive`, `percent_too_large`),
    an exercise for a performance metric only (`exercise_required`), a minimum distance for the
    best pace only, an optional ISO deadline not before `today` (`bad_date`, `deadline_past`,
    unless it is the goal's `previous_deadline`), an optional name of 1 to 60 characters. Every
    problem at once (`CatalogError`)."""
    problems: list[Problem] = []
    comparator = _comparator(problems, metric, raw_comparator)
    target = _target(problems, metric, raw_target)
    exercise = _exercise(problems, metric, exercise_id)
    min_distance = _min_distance(problems, metric, raw_min_distance)
    deadline = _deadline(problems, raw_deadline, today, previous_deadline)
    name = text_input(problems, "name", raw_name, NAME_MAX, required=False)
    raise_if(problems)
    assert target is not None
    return GoalDraft(metric.key, comparator, target, exercise, min_distance, deadline, name)


def check_exercise(
    metric: MetricDefinition,
    core_quantities: Collection[str],
    archived: bool,
    *,
    exercise_id: int,
    current_id: int | None = None,
) -> None:
    """The exercise of a performance goal must record what the metric needs
    (`exercise_not_allowed`, with the quantity keys as `needs`) and not be archived
    (`exercise_unavailable`) unless it is the goal's current exercise (D-058 pattern)."""
    if not metrics.allows(metric, core_quantities):
        needs = tuple(quantity for quantity in CORE_QUANTITIES if quantity in metric.needs)
        raise CatalogError([Problem("exercise", "exercise_not_allowed", {"needs": needs})])
    if archived and exercise_id != current_id:
        raise CatalogError([Problem("exercise", "exercise_unavailable")])


def check_status(raw: str | None) -> str:
    """One of `vocabulary.GOAL_STATUSES` (else `invalid_choice`)."""
    problems: list[Problem] = []
    status = choice_input(problems, "status", raw, GOAL_STATUSES)
    raise_if(problems)
    assert status is not None
    return status


class GoalLike(Protocol):
    """What `grouped` reads of a goal."""

    @property
    def metric_key(self) -> str: ...
    @property
    def status(self) -> str: ...
    @property
    def deadline(self) -> str | None: ...
    @property
    def created_at(self) -> str: ...
    @property
    def status_changed_at(self) -> str | None: ...


@dataclass(frozen=True)
class GoalGroup[T: GoalLike]:
    """The goals of one family: the active ones, then the reached and abandoned ones."""

    family: str
    active: tuple[T, ...]
    closed: tuple[T, ...]

    @property
    def is_empty(self) -> bool:
        """True when the family holds no goal at all."""
        return not self.active and not self.closed


def grouped[T: GoalLike](goals: Iterable[T]) -> list[GoalGroup[T]]:
    """One group per family in `metrics.FAMILIES` order (empty families kept); active goals by
    deadline (none last) then creation, closed goals by status change, newest first."""
    groups: list[GoalGroup[T]] = []
    for family in metrics.FAMILIES:
        own = [goal for goal in goals if metrics.get(goal.metric_key).family == family]
        active = sorted(
            (goal for goal in own if goal.status == ACTIVE),
            key=lambda goal: (goal.deadline is None, goal.deadline or "", goal.created_at),
        )
        closed = sorted(
            (goal for goal in own if goal.status != ACTIVE),
            key=lambda goal: goal.status_changed_at or "",
            reverse=True,
        )
        groups.append(GoalGroup(family, tuple(active), tuple(closed)))
    return groups
