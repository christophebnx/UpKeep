"""Nutrition plan operations (N4, D-150 to D-152), one transaction each, `user_id`, `today` and
`now` passed in: the plans page, the form, create (closing an open-ended predecessor), edit, soft
delete, the plan of a day and the day judged against it. Unknown, foreign or deleted plans raise
`NotFoundError`; refused input raises `CatalogError`.

`day_plan`, `active_on` and `plans_between` are the API that G1 (goals) and E1 (energy) reuse.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import nutrition_plans as rules
from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.domain.foods import Amounts, Nutrients
from upkeep.domain.nutrition_plans import Judgement, Period
from upkeep.domain.timestamps import to_text
from upkeep.storage import db
from upkeep.storage import foods as food_queries
from upkeep.storage import nutrition_plans as queries


@dataclass(frozen=True)
class PlanForm:
    """A plan form as typed: raw name, ISO start and end, and the targets by nutrient key
    (display units)."""

    name: str | None = None
    start: str | None = None
    end: str | None = None
    targets: Mapping[str, str | None] = field(default_factory=dict)


@dataclass(frozen=True)
class PlanView:
    """A plan as the pages read it (canonical targets; `Display` writes them)."""

    id: int
    name: str | None
    start: date
    end: date | None
    targets: Nutrients

    @property
    def period(self) -> Period:
        """The plan's id and period."""
        return Period(self.id, self.start, self.end)

    def is_current(self, today: date) -> bool:
        """True when the plan covers `today`."""
        return self.period.covers(today)


@dataclass(frozen=True)
class PlansPage:
    """The live plans split around `today`: current, upcoming (soonest first), past (latest first)."""

    current: tuple[PlanView, ...]
    upcoming: tuple[PlanView, ...]
    past: tuple[PlanView, ...]

    @property
    def is_empty(self) -> bool:
        """True when there is no plan at all."""
        return not (self.current or self.upcoming or self.past)


@dataclass(frozen=True)
class PlanFormView:
    """The creation form's starting point: the start, the targets to prefill, and the open-ended
    plan a new plan starting then would end (`closes`) the day before (`closes_end`)."""

    start: date
    targets: Nutrients
    closes: PlanView | None
    closes_end: date | None


@dataclass(frozen=True)
class DayPlanView:
    """The plan covering a day (None: no plan) and the day judged against it."""

    plan: PlanView | None
    judgements: tuple[Judgement, ...]


def _view(row: sa.Row) -> PlanView:
    return PlanView(
        row.id,
        row.name,
        date.fromisoformat(row.start_date),
        date.fromisoformat(row.end_date) if row.end_date else None,
        food_queries.nutrients_of(row),
    )


def _row(connection: sa.Connection, user_id: int, plan_id: int) -> sa.Row:
    row = queries.get(connection, user_id, plan_id)
    if row is None:
        raise NotFoundError(f"no plan {plan_id}")
    return row


def _draft(form: PlanForm) -> rules.PlanDraft:
    return rules.plan_draft(form.name, form.start, form.end, form.targets)


def plans_page(engine: Engine, user_id: int, today: date) -> PlansPage:
    """The user's live plans: current, upcoming and past."""
    with db.read_transaction(engine) as connection:
        views = [_view(row) for row in queries.list_live(connection, user_id)]
    return PlansPage(
        tuple(view for view in views if view.is_current(today)),
        tuple(sorted((view for view in views if view.start > today), key=lambda view: view.start)),
        tuple(view for view in views if view.end is not None and view.end < today),
    )


def _closing(connection: sa.Connection, user_id: int, start: date) -> tuple[PlanView, date] | None:
    try:
        period = rules.to_close(start, None, queries.periods(connection, user_id))
    except CatalogError:
        return None
    if period is None:
        return None
    return _view(_row(connection, user_id, period.id)), rules.day_before(start)


def new_form(engine: Engine, user_id: int, start: date) -> PlanFormView:
    """The creation form for a plan starting on `start`: targets of the plan active on `start`,
    else of the latest plan, else none; the open-ended plan it would close, if any."""
    with db.read_transaction(engine) as connection:
        views = [_view(row) for row in queries.list_live(connection, user_id)]
        closing = _closing(connection, user_id, start)
    base = rules.plan_on(views, start) or (views[0] if views else None)
    return PlanFormView(
        start,
        base.targets if base is not None else Nutrients.from_mapping({}),
        closing[0] if closing else None,
        closing[1] if closing else None,
    )


def create(engine: Engine, user_id: int, form: PlanForm, now: datetime) -> int:
    """Validate then insert a plan; an open-ended plan it succeeds is ended the day before, in
    the same transaction (`to_close`); any other overlap is refused. Returns the new id."""
    draft = _draft(form)
    with engine.begin() as connection:
        closing = rules.to_close(draft.start, draft.end, queries.periods(connection, user_id))
        if closing is not None:
            queries.set_end(connection, user_id, closing.id, rules.day_before(draft.start))
        return queries.insert(connection, user_id, draft, to_text(now))


def get(engine: Engine, user_id: int, plan_id: int) -> PlanView:
    """A live plan."""
    with db.read_transaction(engine) as connection:
        return _view(_row(connection, user_id, plan_id))


def update(engine: Engine, user_id: int, plan_id: int, form: PlanForm) -> PlanView:
    """Rewrite a plan; the new period may not overlap another plan (no automatic closing). Past
    days are judged against the edited plan (D-150)."""
    draft = _draft(form)
    with engine.begin() as connection:
        _row(connection, user_id, plan_id)
        others = queries.periods(connection, user_id, except_id=plan_id)
        rules.check_no_overlap(draft.start, draft.end, others)
        queries.update(connection, user_id, plan_id, draft)
        return _view(_row(connection, user_id, plan_id))


def delete(engine: Engine, user_id: int, plan_id: int, now: datetime) -> None:
    """Soft delete a plan (invariant 8); its days are no longer judged."""
    with engine.begin() as connection:
        _row(connection, user_id, plan_id)
        queries.soft_delete(connection, user_id, plan_id, to_text(now))


def plans_between(connection: sa.Connection, user_id: int, first: date, last: date) -> list[PlanView]:
    """The live plans sharing a day with `first`..`last`, by start (G1 picks each day's plan
    with `domain.nutrition_plans.plan_on`), read on the caller's connection."""
    return [_view(row) for row in queries.between(connection, user_id, first, last)]


def active_on(engine: Engine, user_id: int, day: date) -> PlanView | None:
    """The plan covering `day`, if any."""
    with db.read_transaction(engine) as connection:
        return rules.plan_on(plans_between(connection, user_id, day, day), day)


def day_plan(
    engine: Engine, user_id: int, local_date: date, eaten: Amounts, *, energy: int | None = None
) -> DayPlanView:
    """The plan covering `local_date` and `eaten` (the day's totals) judged against it. `energy`,
    when given, replaces the plan's kcal target (E1: base plus the day's exercise, D-087)."""
    plan = active_on(engine, user_id, local_date)
    judged = rules.judge(plan.targets, eaten, energy=energy) if plan is not None else ()
    return DayPlanView(plan, judged)
