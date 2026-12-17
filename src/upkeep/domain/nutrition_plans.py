"""Nutrition plan rules (N4, N5; D-150 to D-152, D-213 to D-217): a plan's draft, the fixed role of
each nutrient, overlapping periods, the plan judging a day (the default plan when it covers the
day, else the latest start), the successor and next-default rules, the judgement of a day's
amounts against a plan's targets and the progress bar steps. Refusals are `catalog.CatalogError` (codes map to
`catalog.error.*` strings in `web/`).

Targets are canonical integers (whole kcal for energy, mg for the others); a plan's period is
local dates, both bounds included, an open end meaning no end.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from typing import Protocol

from upkeep.domain import foods, indicators, metrics
from upkeep.domain.catalog import Problem, date_input, raise_if, text_input, unit_input
from upkeep.domain.foods import Amounts, Nutrients

NAME_MAX = 60
TARGET = "target"
CAP = "cap"
MINIMUM = "minimum"
ROLES: Mapping[str, str] = {
    "energy": TARGET,
    "protein": TARGET,
    "carbohydrate": TARGET,
    "sugars": CAP,
    "fat": TARGET,
    "saturated_fat": CAP,
    "fibre": MINIMUM,
    "salt": CAP,
}
"""The fixed role of each nutrient in a plan (D-152); the user picks no comparator."""

REMAINING = "remaining"
EXCEEDED = "exceeded"
UNDER_CAP = "under_cap"
OVER_CAP = "over_cap"
BELOW_MINIMUM = "below_minimum"
MINIMUM_MET = "minimum_met"


@dataclass(frozen=True)
class PlanDraft:
    """A valid plan: optional name, local start, optional local end, the targets (None: none)."""

    name: str | None
    start: date
    end: date | None
    targets: Nutrients


def _day(problems: list[Problem], field: str, raw: str | None, *, required: bool) -> date | None:
    text = date_input(problems, field, raw, required=required)
    return date.fromisoformat(text) if text else None


def _target(problems: list[Problem], key: str, raw: str | None) -> int | None:
    value = unit_input(problems, key, foods.nutrient_kind(key), raw, required=key == "energy")
    if value is None:
        return None
    try:
        metrics.check_value(metrics.get(f"{metrics.NUTRITION}.{key}"), value)
    except metrics.MetricError as error:
        problems.append(Problem(key, error.code, error.params))
        return None
    return value


def plan_draft(
    raw_name: str | None,
    raw_start: str | None,
    raw_end: str | None,
    raw_targets: Mapping[str, str | None],
) -> PlanDraft:
    """Validate a plan form: optional name (1 to 60), a required start, an optional end not
    before it (`bad_date`, `end_before_start`), a target per nutrient in display units (energy
    required, a blank other is no target; unit codes and `out_of_range_<kind>`). Every problem
    at once (`CatalogError`)."""
    problems: list[Problem] = []
    name = text_input(problems, "name", raw_name, NAME_MAX, required=False)
    start = _day(problems, "start", raw_start, required=True)
    end = _day(problems, "end", raw_end, required=False)
    if start is not None and end is not None and end < start:
        problems.append(Problem("end", "end_before_start"))
    targets = Nutrients.from_mapping(
        {key: _target(problems, key, raw_targets.get(key)) for key in metrics.NUTRIENTS}
    )
    raise_if(problems)
    assert start is not None
    return PlanDraft(name, start, end, targets)


@dataclass(frozen=True)
class Period:
    """A plan's id and local period (`end` None: open-ended), both bounds included, and whether it
    is the user's default plan."""

    id: int
    start: date
    end: date | None
    is_default: bool = False

    def covers(self, day: date) -> bool:
        """True when `day` is inside the period."""
        return self.start <= day and (self.end is None or day <= self.end)


def overlapping(start: date, end: date | None, others: Iterable[Period]) -> list[Period]:
    """The periods sharing at least one day with `start`..`end` (an open end is infinite)."""
    return [
        other
        for other in others
        if (end is None or other.start <= end) and (other.end is None or start <= other.end)
    ]


def day_before(day: date) -> date:
    """The day before `day`: the end given to a period closed by a successor."""
    return day - timedelta(days=1)


class PeriodLike(Protocol):
    """What `plan_on` reads of a plan."""

    @property
    def period(self) -> Period: ...


def _latest_first(plan: PeriodLike) -> tuple[date, int]:
    return plan.period.start, plan.period.id


def plans_on[T: PeriodLike](plans: Iterable[T], day: date) -> list[T]:
    """Every plan covering `day`, the judging plan first (the default when it covers the day),
    then the others by start descending, then id descending (D-215)."""
    covering = sorted((plan for plan in plans if plan.period.covers(day)), key=_latest_first, reverse=True)
    covering.sort(key=lambda plan: not plan.period.is_default)
    return covering


def plan_on[T: PeriodLike](plans: Iterable[T], day: date) -> T | None:
    """The plan judging `day` (D-215): the default plan when it covers it, else the covering plan
    with the latest start, then the highest id; None when no plan covers it."""
    choices = plans_on(plans, day)
    return choices[0] if choices else None


def successor_of(start: date, plans: Iterable[Period]) -> Period | None:
    """The plan a new plan starting on `start` may end the day before (D-213): the plan judging
    `start` when it is open-ended and starts strictly before `start`; else None."""
    judging = plan_on([_Bare(plan) for plan in plans], start)
    if judging is None:
        return None
    found = judging.period
    return found if found.end is None and found.start < start else None


def next_default(plans: Iterable[Period], today: date, removed_id: int) -> Period | None:
    """The default plan once `removed_id` is gone (D-214): the plan judging `today` among the
    rest (default flags ignored), else the latest start then highest id; None when none remains."""
    rest = [plan for plan in plans if plan.id != removed_id]
    judging = plan_on([_Bare(replace(plan, is_default=False)) for plan in rest], today)
    if judging is not None:
        return next(plan for plan in rest if plan.id == judging.period.id)
    return max(rest, key=lambda plan: (plan.start, plan.id)) if rest else None


@dataclass(frozen=True)
class _Bare:
    """A `Period` as a `PeriodLike`."""

    period: Period


BAR_SCALE_PERCENT = 150
BAR_STEP_PERCENT = 5
BAR_STEPS = BAR_SCALE_PERCENT // BAR_STEP_PERCENT
TARGET_STEP = 100 // BAR_STEP_PERCENT


@dataclass(frozen=True)
class Bar:
    """A progress bar: `step` of `BAR_STEPS` (the target is at `TARGET_STEP`) and whether the
    amount is beyond the scale."""

    step: int
    beyond: bool


@dataclass(frozen=True)
class Judgement:
    """One nutrient of a day against its target: the role, the target and the known amount eaten,
    the state, the remaining / missing / excess `amount` (always >= 0) and whether the eaten
    amount is partial (a part of the day is unknown for this nutrient)."""

    key: str
    role: str
    target: int
    eaten: int
    state: str
    amount: int
    partial: bool


def _state(role: str, target: int, eaten: int) -> tuple[str, int]:
    if role == MINIMUM:
        return (BELOW_MINIMUM, target - eaten) if eaten < target else (MINIMUM_MET, eaten - target)
    over, within = (EXCEEDED, REMAINING) if role == TARGET else (OVER_CAP, UNDER_CAP)
    return (within, target - eaten) if eaten <= target else (over, eaten - target)


def judge(targets: Nutrients, eaten: Amounts, *, energy: int | None = None) -> tuple[Judgement, ...]:
    """One judgement per nutrient with a target, in `metrics.NUTRIENTS` order. `energy`, when
    given, replaces the plan's base kcal (E1 passes base plus exercise energy, D-087). A partial
    amount can only rise: `exceeded` and `over_cap` stay certain, the others carry `partial`."""
    judgements: list[Judgement] = []
    for key, planned in targets.items():
        target = energy if key == "energy" and energy is not None else planned
        if target is None:
            continue
        role = ROLES[key]
        known = eaten.values.get(key, 0)
        state, amount = _state(role, target, known)
        judgements.append(Judgement(key, role, target, known, state, amount, key in eaten.incomplete))
    return tuple(judgements)


def bar(judged: Judgement) -> Bar:
    """The bar of a judgement (D-217), consistent with its state: 0 only when nothing is eaten,
    never the target step below the target, always past it above, `beyond` over 150 %."""
    eaten, target = judged.eaten, judged.target
    raw = indicators.rounded_ratio(eaten * TARGET_STEP, target)
    if eaten == 0:
        step = 0
    elif eaten < target:
        step = min(max(raw, 1), TARGET_STEP - 1)
    elif eaten == target:
        step = TARGET_STEP
    else:
        step = min(max(raw, TARGET_STEP + 1), BAR_STEPS)
    return Bar(step, eaten * 100 > target * BAR_SCALE_PERCENT)
