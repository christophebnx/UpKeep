"""Goal queries (SQLAlchemy Core) on a caller's `Connection`, no rule decided here:
`domain/goals` validates, `services/goals` orchestrates. Goals are soft-deleted (`deleted_at`);
every read and write is scoped to the user and to live rows."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from upkeep.domain.goals import GoalDraft
from upkeep.storage.schema import exercise, goal


def _values(draft: GoalDraft) -> dict[str, object]:
    return {
        "metric_key": draft.metric_key,
        "comparator": draft.comparator,
        "target_value": draft.target_value,
        "exercise_id": draft.exercise_id,
        "min_distance_m": draft.min_distance_m,
        "deadline": draft.deadline,
        "name": draft.name,
    }


def insert(connection: sa.Connection, user_id: int, draft: GoalDraft, created_at: str) -> int:
    """Insert an active goal and return its id."""
    values = {"user_id": user_id, "status": "active", "created_at": created_at, **_values(draft)}
    return int(connection.execute(sa.insert(goal).values(values)).inserted_primary_key[0])


def _live(user_id: int, goal_id: int) -> sa.ColumnElement[bool]:
    return sa.and_(goal.c.id == goal_id, goal.c.user_id == user_id, goal.c.deleted_at.is_(None))


def update(connection: sa.Connection, user_id: int, goal_id: int, draft: GoalDraft) -> None:
    """Rewrite the editable fields of a live goal (the metric is fixed, the caller passes it back)."""
    connection.execute(sa.update(goal).where(_live(user_id, goal_id)).values(_values(draft)))


def get(connection: sa.Connection, user_id: int, goal_id: int) -> sa.Row | None:
    """The live goal `goal_id` of `user_id`, or None."""
    return connection.execute(sa.select(goal).where(_live(user_id, goal_id))).first()


def _with_exercise() -> sa.Select:
    return sa.select(
        goal,
        exercise.c.name.label("exercise_name"),
        exercise.c.archived_at.label("exercise_archived_at"),
    ).select_from(goal.outerjoin(exercise, exercise.c.id == goal.c.exercise_id))


def get_with_exercise(connection: sa.Connection, user_id: int, goal_id: int) -> sa.Row | None:
    """Like `get`, with the exercise's `exercise_name` and `exercise_archived_at`."""
    return connection.execute(_with_exercise().where(_live(user_id, goal_id))).first()


def list_live(connection: sa.Connection, user_id: int) -> Sequence[sa.Row]:
    """The user's live goals by id, with the exercise's `exercise_name` and `exercise_archived_at`."""
    query = _with_exercise().where(goal.c.user_id == user_id, goal.c.deleted_at.is_(None)).order_by(goal.c.id)
    return connection.execute(query).all()


def set_status(
    connection: sa.Connection, user_id: int, goal_id: int, status: str, changed_at: str | None
) -> None:
    """Set the status of a live goal; `changed_at` is None exactly for `active`."""
    values = {"status": status, "status_changed_at": changed_at}
    connection.execute(sa.update(goal).where(_live(user_id, goal_id)).values(values))


def soft_delete(connection: sa.Connection, user_id: int, goal_id: int, deleted_at: str) -> None:
    """Soft delete a live goal."""
    connection.execute(sa.update(goal).where(_live(user_id, goal_id)).values(deleted_at=deleted_at))
