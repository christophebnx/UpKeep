"""Nutrition plan operations (N4, D-150 to D-152), one transaction each, `user_id`, `today` and
`now` passed in: the plans page, the form, create (overlaps allowed, optional close of the
predecessor, the default plan), edit, set default, soft delete, the plans of a day and the day
judged against the shown one (N5, D-213 to D-216). Unknown, foreign or deleted plans raise
`NotFoundError`; refused input raises `CatalogError`.

`day_plan`, `active_on` and `plans_between` are the API that G1 (goals) and E1 (energy) reuse.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import energy as energy_rules
from upkeep.domain import nutrition_plans as rules
from upkeep.domain.energy import DayEnergy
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
    (display units); on creation, whether to make it the default plan and to end the plan it
    succeeds the day before."""

    name: str | None = None
    start: str | None = None
    end: str | None = None
    targets: Mapping[str, str | None] = field(default_factory=dict)
    make_default: bool = False
    close_previous: bool = False


@dataclass(frozen=True)
class PlanView:
    """A plan as the pages read it (canonical targets; `Display` writes them)."""

    id: int
    name: str | None
    start: date
    end: date | None
    targets: Nutrients
    is_default: bool = False

    @property
    def period(self) -> Period:
        """The plan's id, period and default flag."""
        return Period(self.id, self.start, self.end, self.is_default)

    def is_current(self, today: date) -> bool:
        """True when the plan covers `today`."""
        return self.period.covers(today)


@dataclass(frozen=True)
class PlansPage:
    """The live plans split around `today`: current, upcoming (soonest first), past (latest first);
    the plan judging today when several are current; for each plan, the live plans sharing a day
    with it."""

    current: tuple[PlanView, ...]
    upcoming: tuple[PlanView, ...]
    past: tuple[PlanView, ...]
    judging_today: PlanView | None = None
    overlaps: Mapping[int, tuple[PlanView, ...]] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        """True when there is no plan at all."""
        return not (self.current or self.upcoming or self.past)


@dataclass(frozen=True)
class PlanFormView:
    """The creation form's starting point: the start, the targets to prefill, the plan a new plan
    starting then may end (`closes`) the day before (`closes_end`), and whether no live plan
    exists yet (`first_plan`: the new plan becomes the default)."""

    start: date
    targets: Nutrients
    closes: PlanView | None
    closes_end: date | None
    first_plan: bool = False


@dataclass(frozen=True)
class DayPlanView:
    """A day's plans: the shown plan (None: no plan covers the day), the day judged against it,
    the plan judging the day and the covering plans to choose from (judging first)."""

    plan: PlanView | None
    judgements: tuple[Judgement, ...]
    judging: PlanView | None = None
    choices: tuple[PlanView, ...] = ()

    @property
    def is_judging(self) -> bool:
        """True when the shown plan is the one judging the day."""
        return (self.plan.id if self.plan else None) == (self.judging.id if self.judging else None)


def _view(row: sa.Row) -> PlanView:
    return PlanView(
        row.id,
        row.name,
        date.fromisoformat(row.start_date),
        date.fromisoformat(row.end_date) if row.end_date else None,
        food_queries.nutrients_of(row),
        bool(row.is_default),
    )


def _row(connection: sa.Connection, user_id: int, plan_id: int) -> sa.Row:
    row = queries.get(connection, user_id, plan_id)
    if row is None:
        raise NotFoundError(f"no plan {plan_id}")
    return row


def _draft(form: PlanForm) -> rules.PlanDraft:
    return rules.plan_draft(form.name, form.start, form.end, form.targets)


def plans_page(engine: Engine, user_id: int, today: date) -> PlansPage:
    """The user's live plans: current, upcoming and past, the plan judging today and the overlaps."""
    with db.read_transaction(engine) as connection:
        views = [_view(row) for row in queries.list_live(connection, user_id)]
    current = tuple(view for view in views if view.is_current(today))
    return PlansPage(
        current,
        tuple(sorted((view for view in views if view.start > today), key=lambda view: view.start)),
        tuple(view for view in views if view.end is not None and view.end < today),
        rules.plan_on(current, today) if len(current) > 1 else None,
        _overlaps(views),
    )


def _overlaps(views: list[PlanView]) -> dict[int, tuple[PlanView, ...]]:
    """For each plan sharing a day with another, the live plans it shares a day with."""
    found: dict[int, tuple[PlanView, ...]] = {}
    for view in views:
        shared = rules.overlapping(view.start, view.end, (o.period for o in views if o.id != view.id))
        if shared:
            ids = {period.id for period in shared}
            found[view.id] = tuple(other for other in views if other.id in ids)
    return found


def new_form(engine: Engine, user_id: int, start: date) -> PlanFormView:
    """The creation form for a plan starting on `start`: targets of the plan judging `start`,
    else of the latest plan, else none; the plan it may end the day before, if any."""
    with db.read_transaction(engine) as connection:
        views = [_view(row) for row in queries.list_live(connection, user_id)]
    base = rules.plan_on(views, start) or (views[0] if views else None)
    successor = rules.successor_of(start, (view.period for view in views))
    closes = next((view for view in views if successor and view.id == successor.id), None)
    return PlanFormView(
        start,
        base.targets if base is not None else Nutrients.from_mapping({}),
        closes,
        rules.day_before(start) if closes else None,
        not views,
    )


def create(engine: Engine, user_id: int, form: PlanForm, now: datetime) -> int:
    """Validate then insert a plan (overlaps are allowed, D-213), in one transaction. With
    `close_previous`, the plan judging its start, when open-ended and earlier, ends the day
    before. The new plan becomes the default when it is the first, when asked, or when the plan it
    closes was the default (D-214). Returns the new id."""
    draft = _draft(form)
    with engine.begin() as connection:
        periods = queries.periods(connection, user_id)
        closing = rules.successor_of(draft.start, periods) if form.close_previous else None
        if closing is not None:
            queries.set_end(connection, user_id, closing.id, rules.day_before(draft.start))
        make_default = not periods or form.make_default or (closing is not None and closing.is_default)
        plan_id = queries.insert(connection, user_id, draft, to_text(now))
        if make_default:
            queries.set_default(connection, user_id, plan_id)
        return plan_id


def get(engine: Engine, user_id: int, plan_id: int) -> PlanView:
    """A live plan."""
    with db.read_transaction(engine) as connection:
        return _view(_row(connection, user_id, plan_id))


def update(engine: Engine, user_id: int, plan_id: int, form: PlanForm) -> PlanView:
    """Rewrite a plan (any period: overlaps are allowed, the default flag is untouched). Past days
    are judged against the edited plan (D-150)."""
    draft = _draft(form)
    with engine.begin() as connection:
        _row(connection, user_id, plan_id)
        queries.update(connection, user_id, plan_id, draft)
        return _view(_row(connection, user_id, plan_id))


def set_default(engine: Engine, user_id: int, plan_id: int) -> PlanView:
    """Make a live plan the default plan (idempotent; unknown, foreign or deleted: `NotFoundError`)."""
    with engine.begin() as connection:
        _row(connection, user_id, plan_id)
        queries.set_default(connection, user_id, plan_id)
        return _view(_row(connection, user_id, plan_id))


def _next_default(connection: sa.Connection, user_id: int, plan_id: int, today: date) -> PlanView | None:
    """The plan that becomes the default when the default plan `plan_id` is removed, else None."""
    if not _row(connection, user_id, plan_id).is_default:
        return None
    chosen = rules.next_default(queries.periods(connection, user_id), today, plan_id)
    return _view(_row(connection, user_id, chosen.id)) if chosen is not None else None


def delete_preview(engine: Engine, user_id: int, plan_id: int, today: date) -> PlanView | None:
    """The plan that would become the default if the default plan `plan_id` were deleted."""
    with db.read_transaction(engine) as connection:
        return _next_default(connection, user_id, plan_id, today)


def delete(engine: Engine, user_id: int, plan_id: int, now: datetime, today: date) -> None:
    """Soft delete a plan (invariant 8); its days are no longer judged. Deleting the default plan
    hands the flag to `next_default` in the same transaction (D-214)."""
    with engine.begin() as connection:
        successor = _next_default(connection, user_id, plan_id, today)
        queries.soft_delete(connection, user_id, plan_id, to_text(now))
        if successor is not None:
            queries.set_default(connection, user_id, successor.id)


def plans_between(connection: sa.Connection, user_id: int, first: date, last: date) -> list[PlanView]:
    """The live plans sharing a day with `first`..`last`, by start (G1 picks each day's plan
    with `domain.nutrition_plans.plan_on`), read on the caller's connection."""
    return [_view(row) for row in queries.between(connection, user_id, first, last)]


def active_on(engine: Engine, user_id: int, day: date) -> PlanView | None:
    """The plan covering `day`, if any."""
    with db.read_transaction(engine) as connection:
        return rules.plan_on(plans_between(connection, user_id, day, day), day)


def day_plan(
    engine: Engine,
    user_id: int,
    local_date: date,
    eaten: Amounts,
    *,
    energy: DayEnergy | None = None,
    shown_id: int | None = None,
) -> DayPlanView:
    """The plans covering `local_date` and `eaten` (the day's totals) judged against the shown one:
    the plan `shown_id` when it covers the day (a view choice, anything else is ignored), else the
    judging plan. `energy` (E1) replaces the plan's kcal target by its base plus the day's exercise
    net (D-087, D-175)."""
    with db.read_transaction(engine) as connection:
        plans = plans_between(connection, user_id, local_date, local_date)
    choices = tuple(rules.plans_on(plans, local_date))
    judging = choices[0] if choices else None
    plan = next((choice for choice in choices if choice.id == shown_id), judging)
    if plan is None:
        return DayPlanView(None, (), None, ())
    target = energy_rules.target_of(plan.targets.of("energy"), energy.exercise_net) if energy else None
    return DayPlanView(plan, rules.judge(plan.targets, eaten, energy=target), judging, choices)
