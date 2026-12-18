"""Goal operations (D-103), one transaction each, `user_id`, `today` and `now` passed in: the
goals page, the form's choices, create, edit, change of status and soft delete. A goal's metric
is fixed after creation. Exercise eligibility is checked at create and edit only: a field removed
later does not invalidate the goal (G1 reports « no qualifying data »). Unknown, foreign or
deleted goals raise `NotFoundError`; refused input raises `CatalogError`."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import goals, metrics
from upkeep.domain.catalog import CatalogError, Problem
from upkeep.domain.errors import NotFoundError
from upkeep.domain.goals import ACTIVE, GoalDraft, GoalGroup
from upkeep.domain.metrics import MetricDefinition
from upkeep.domain.timestamps import to_text
from upkeep.services.templates import ExerciseGroup, ExerciseRef, exercise_groups
from upkeep.storage import db
from upkeep.storage import exercises as exercise_queries
from upkeep.storage import goals as queries


@dataclass(frozen=True)
class GoalForm:
    """A goal form as typed: target and minimum distance in display units, the chosen exercise
    id (None: none chosen), ISO deadline, optional name."""

    comparator: str | None = None
    target: str | None = None
    exercise_id: int | None = None
    min_distance: str | None = None
    deadline: str | None = None
    name: str | None = None


@dataclass(frozen=True)
class GoalView:
    """A goal as the pages read it (canonical values; `Display` writes them)."""

    id: int
    metric_key: str
    comparator: str
    target_value: int
    exercise_id: int | None
    exercise_name: str | None
    exercise_archived: bool
    min_distance_m: int | None
    deadline: str | None
    name: str | None
    status: str
    created_at: str
    status_changed_at: str | None

    @property
    def metric(self) -> MetricDefinition:
        """The goal's metric definition."""
        return metrics.get(self.metric_key)

    @property
    def is_body(self) -> bool:
        """True for a body metric."""
        return self.metric.family == metrics.BODY


@dataclass(frozen=True)
class GoalFormView:
    """What a goal form offers for a metric: for a performance metric the exercises that record
    what it needs (not archived, plus the goal's current one), grouped by movement pattern, and
    the quantity keys it needs (the message when none qualifies)."""

    metric: MetricDefinition
    groups: list[ExerciseGroup]
    needs: tuple[str, ...]

    @property
    def needs_exercise(self) -> bool:
        """True for a performance metric."""
        return self.metric.family == metrics.PERFORMANCE

    @property
    def no_exercise_allowed(self) -> bool:
        """True when a performance metric has no exercise to offer."""
        return self.needs_exercise and not self.groups


@dataclass(frozen=True)
class GoalDetail:
    """A goal and its form's choices (the edit page)."""

    goal: GoalView
    form: GoalFormView


def _view(row: sa.Row) -> GoalView:
    return GoalView(
        row.id,
        row.metric_key,
        row.comparator,
        row.target_value,
        row.exercise_id,
        getattr(row, "exercise_name", None),
        getattr(row, "exercise_archived_at", None) is not None,
        row.min_distance_m,
        row.deadline,
        row.name,
        row.status,
        row.created_at,
        row.status_changed_at,
    )


def _metric(key: str) -> MetricDefinition:
    try:
        return metrics.get(key)
    except metrics.MetricError as error:
        raise CatalogError([Problem("metric_key", error.code)]) from None


def _row(connection: sa.Connection, user_id: int, goal_id: int) -> sa.Row:
    row = queries.get(connection, user_id, goal_id)
    if row is None:
        raise NotFoundError(f"no goal {goal_id}")
    return row


def goal_in(connection: sa.Connection, user_id: int, goal_id: int) -> GoalView:
    """A live goal of any status with its exercise on the caller's connection (unknown, foreign
    or deleted: `NotFoundError`)."""
    row = queries.get_with_exercise(connection, user_id, goal_id)
    if row is None:
        raise NotFoundError(f"no goal {goal_id}")
    return _view(row)


def _form_view(
    connection: sa.Connection, user_id: int, metric: MetricDefinition, current_id: int | None = None
) -> GoalFormView:
    if metric.family != metrics.PERFORMANCE:
        return GoalFormView(metric, [], metric.needed_quantities)
    quantities = exercise_queries.core_quantities(connection, user_id)
    refs = [
        ExerciseRef(row.id, row.name, row.movement_pattern, row.archived_at is not None)
        for row in exercise_queries.list_all(connection, user_id, include_archived=True)
        if metrics.allows(metric, quantities.get(row.id, frozenset()))
        and (row.archived_at is None or row.id == current_id)
    ]
    return GoalFormView(metric, exercise_groups(refs), metric.needed_quantities)


def _check_exercise(
    connection: sa.Connection,
    user_id: int,
    metric: MetricDefinition,
    draft: GoalDraft,
    current_id: int | None,
) -> None:
    if draft.exercise_id is None:
        return
    row = exercise_queries.get(connection, user_id, draft.exercise_id)
    if row is None:
        raise CatalogError([Problem("exercise", "invalid_choice")])
    quantities = exercise_queries.core_quantities(connection, user_id)
    goals.check_exercise(
        metric,
        quantities.get(row.id, frozenset()),
        row.archived_at is not None,
        exercise_id=row.id,
        current_id=current_id,
    )


def _draft(metric: MetricDefinition, form: GoalForm, today: str, previous: str | None = None) -> GoalDraft:
    return goals.goal_draft(
        metric,
        form.comparator,
        form.target,
        form.exercise_id,
        form.min_distance,
        form.deadline,
        form.name,
        today=today,
        previous_deadline=previous,
    )


def live_goals_in(connection: sa.Connection, user_id: int) -> list[GoalView]:
    """The user's live goals (any status) on the caller's connection: the one read of goals."""
    return [_view(row) for row in queries.list_live(connection, user_id)]


def goals_page(engine: Engine, user_id: int) -> list[GoalGroup[GoalView]]:
    """The user's live goals, one group per family (`domain.goals.grouped`)."""
    with db.read_transaction(engine) as connection:
        return goals.grouped(live_goals_in(connection, user_id))


def active_goals_in(connection: sa.Connection, user_id: int, metric_keys: Collection[str]) -> list[GoalView]:
    """The live, active goals of `metric_keys` in goal order (deadline, none last, then
    creation: `domain.goals.grouped`), read on the caller's connection (one snapshot)."""
    wanted = live_goals_in(connection, user_id)
    groups = goals.grouped(view for view in wanted if view.metric_key in metric_keys)
    return [view for group in groups for view in group.active]


def active_goals(engine: Engine, user_id: int, metric_keys: Collection[str]) -> list[GoalView]:
    """`active_goals_in` in its own read transaction; the one goal query other modules use (B1)."""
    with db.read_transaction(engine) as connection:
        return active_goals_in(connection, user_id, metric_keys)


def new_form(engine: Engine, user_id: int, metric_key: str) -> GoalFormView:
    """The choices of the creation form of `metric_key` (an unknown key, or a nutrition metric,
    which lives in the nutrition plan: `CatalogError`)."""
    metric = _metric(metric_key)
    goals.check_creatable(metric)
    with db.read_transaction(engine) as connection:
        return _form_view(connection, user_id, metric)


def detail_in(connection: sa.Connection, user_id: int, goal_id: int) -> GoalDetail:
    """`get_detail` on the caller's connection (G1: one snapshot with the goal's progress)."""
    view = goal_in(connection, user_id, goal_id)
    return GoalDetail(view, _form_view(connection, user_id, view.metric, view.exercise_id))


def get_detail(engine: Engine, user_id: int, goal_id: int) -> GoalDetail:
    """A goal and its form's choices; the current exercise stays offered even when archived."""
    with db.read_transaction(engine) as connection:
        return detail_in(connection, user_id, goal_id)


def create(engine: Engine, user_id: int, metric_key: str, form: GoalForm, today: str, now: datetime) -> int:
    """Validate then insert an active goal; returns its id."""
    metric = _metric(metric_key)
    goals.check_creatable(metric)
    draft = _draft(metric, form, today)
    with engine.begin() as connection:
        _check_exercise(connection, user_id, metric, draft, None)
        return queries.insert(connection, user_id, draft, to_text(now))


def update(engine: Engine, user_id: int, goal_id: int, form: GoalForm, today: str) -> GoalView:
    """Rewrite a goal (its metric never changes); an unchanged past deadline is accepted, and
    the current exercise may stay even when archived."""
    with engine.begin() as connection:
        row = _row(connection, user_id, goal_id)
        metric = metrics.get(row.metric_key)
        draft = _draft(metric, form, today, row.deadline)
        _check_exercise(connection, user_id, metric, draft, row.exercise_id)
        queries.update(connection, user_id, goal_id, draft)
        return goal_in(connection, user_id, goal_id)


def set_status(engine: Engine, user_id: int, goal_id: int, raw_status: str | None, now: datetime) -> GoalView:
    """Move a goal to any status (`invalid_choice` otherwise); reopening clears the change time."""
    status = goals.check_status(raw_status)
    with engine.begin() as connection:
        _row(connection, user_id, goal_id)
        changed_at = None if status == ACTIVE else to_text(now)
        queries.set_status(connection, user_id, goal_id, status, changed_at)
        return goal_in(connection, user_id, goal_id)


def delete(engine: Engine, user_id: int, goal_id: int, now: datetime) -> None:
    """Soft delete a goal (invariant 8); the row stays in the database."""
    with engine.begin() as connection:
        _row(connection, user_id, goal_id)
        queries.soft_delete(connection, user_id, goal_id, to_text(now))
