"""Nutrition plan queries (SQLAlchemy Core) on a caller's `Connection` (N4, D-150). No rule is
decided here: `domain/nutrition_plans` validates, `services/nutrition_plans` orchestrates. Plans
are soft-deleted (`deleted_at`); every read and write is scoped to the user and to live rows.
Dates are local `YYYY-MM-DD` text, which compares as dates.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import sqlalchemy as sa

from upkeep.domain.nutrition_plans import Period, PlanDraft
from upkeep.storage import foods
from upkeep.storage.schema import nutrition_plan


def _values(draft: PlanDraft) -> dict[str, object]:
    return {
        "name": draft.name,
        "start_date": draft.start.isoformat(),
        "end_date": draft.end.isoformat() if draft.end else None,
        **foods.nutrient_values(draft.targets),
    }


def _live(user_id: int, plan_id: int) -> sa.ColumnElement[bool]:
    return sa.and_(
        nutrition_plan.c.id == plan_id,
        nutrition_plan.c.user_id == user_id,
        nutrition_plan.c.deleted_at.is_(None),
    )


def insert(connection: sa.Connection, user_id: int, draft: PlanDraft, created_at: str) -> int:
    """Insert a plan and return its id. A default plan goes through `set_default` after the insert
    (the partial unique index allows one live default)."""
    values = {"user_id": user_id, "created_at": created_at, **_values(draft)}
    return int(connection.execute(sa.insert(nutrition_plan).values(values)).inserted_primary_key[0])


def set_default(connection: sa.Connection, user_id: int, plan_id: int) -> None:
    """Make `plan_id` the user's one default plan: the flag of the other live plans is cleared
    first, so the partial unique index never sees two."""
    live = sa.and_(nutrition_plan.c.user_id == user_id, nutrition_plan.c.deleted_at.is_(None))
    connection.execute(
        sa.update(nutrition_plan).where(live, nutrition_plan.c.is_default).values(is_default=False)
    )
    connection.execute(sa.update(nutrition_plan).where(_live(user_id, plan_id)).values(is_default=True))


def update(connection: sa.Connection, user_id: int, plan_id: int, draft: PlanDraft) -> None:
    """Rewrite a live plan's name, period and targets."""
    connection.execute(sa.update(nutrition_plan).where(_live(user_id, plan_id)).values(_values(draft)))


def set_end(connection: sa.Connection, user_id: int, plan_id: int, end: date) -> None:
    """Set the end date of a live plan (closing it before its successor)."""
    query = sa.update(nutrition_plan).where(_live(user_id, plan_id)).values(end_date=end.isoformat())
    connection.execute(query)


def get(connection: sa.Connection, user_id: int, plan_id: int) -> sa.Row | None:
    """The live plan `plan_id` of `user_id`, or None."""
    return connection.execute(sa.select(nutrition_plan).where(_live(user_id, plan_id))).first()


def _live_plans(user_id: int) -> sa.Select[tuple[object, ...]]:
    return sa.select(nutrition_plan).where(
        nutrition_plan.c.user_id == user_id, nutrition_plan.c.deleted_at.is_(None)
    )


def list_live(connection: sa.Connection, user_id: int) -> Sequence[sa.Row]:
    """The user's live plans, latest start first."""
    query = _live_plans(user_id).order_by(nutrition_plan.c.start_date.desc(), nutrition_plan.c.id.desc())
    return connection.execute(query).all()


def periods(connection: sa.Connection, user_id: int) -> list[Period]:
    """The periods of the user's live plans, with their default flag."""
    query = sa.select(
        nutrition_plan.c.id,
        nutrition_plan.c.start_date,
        nutrition_plan.c.end_date,
        nutrition_plan.c.is_default,
    ).where(nutrition_plan.c.user_id == user_id, nutrition_plan.c.deleted_at.is_(None))
    return [
        Period(
            row.id,
            date.fromisoformat(row.start_date),
            date.fromisoformat(row.end_date) if row.end_date else None,
            row.is_default,
        )
        for row in connection.execute(query.order_by(nutrition_plan.c.start_date))
    ]


def between(connection: sa.Connection, user_id: int, first: date, last: date) -> Sequence[sa.Row]:
    """The live plans sharing at least one day with `first`..`last`, by start date."""
    query = (
        _live_plans(user_id)
        .where(
            nutrition_plan.c.start_date <= last.isoformat(),
            sa.or_(nutrition_plan.c.end_date.is_(None), nutrition_plan.c.end_date >= first.isoformat()),
        )
        .order_by(nutrition_plan.c.start_date)
    )
    return connection.execute(query).all()


def soft_delete(connection: sa.Connection, user_id: int, plan_id: int, deleted_at: str) -> None:
    """Soft delete a live plan."""
    query = sa.update(nutrition_plan).where(_live(user_id, plan_id)).values(deleted_at=deleted_at)
    connection.execute(query)
