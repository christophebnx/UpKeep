"""The current value of a goal and its distance to the target (G1, D-180, D-183), pure: nothing is
read and nothing stored (invariant 9). The caller passes the facts (daily body values, the RM
table rows, the logged sets, the days' amounts and judgements) and gets a `GoalProgress` that
carries how the number was obtained, so the page can explain it."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from upkeep.domain import body, metrics
from upkeep.domain import nutrition_plans as plans
from upkeep.domain.foods import Amounts
from upkeep.domain.indicators import (
    Estimate,
    LoggedSet,
    Point,
    RmRow,
    best_pace_set,
    longest_set,
    pace_s_per_km,
    rounded_ratio,
)
from upkeep.domain.metrics import AT_MOST
from upkeep.domain.nutrition_plans import Judgement

if TYPE_CHECKING:
    from upkeep.domain.forecast import Eta

TREND = "trend"
RAW = "raw"
MEASURED = "measured"
ESTIMATED = "estimated"
BEST_SET = "best_set"
DAYS_AVERAGE = "days_average"
NONE = "none"

TARGET_TOLERANCE_PERCENT = 10
"""An energy or macro target is « held » within this percentage of the day's target (D-183)."""


@dataclass(frozen=True)
class Gap:
    """What remains to the target (`amount` in the metric's canonical unit, 0 when met)."""

    amount: int
    met: bool


def gap(comparator: str, current: int, target: int) -> Gap:
    """The distance to the target: `at_most` → current - target, `at_least` → target - current,
    never below 0; `met` iff 0. One rule for every metric (a pace in s/km is `at_most`)."""
    amount = max(0, current - target) if comparator == AT_MOST else max(0, target - current)
    return Gap(amount, amount == 0)


@dataclass(frozen=True)
class NutritionDays:
    """A legacy nutrition goal over complete days: days meeting the comparator, days judged and
    the average eaten (None without a judged day)."""

    met: int
    judged: int
    average: int | None


@dataclass(frozen=True)
class GoalProgress:
    """A goal's current value (canonical unit, None without a value), the date it stands for, how
    it was obtained (`basis`), the gap, and the facts behind it. `eta` is filled by the service
    from `domain/forecast` (weight goals only)."""

    goal_id: int
    current: int | None
    as_of: str | None
    basis: str
    gap: Gap | None
    rm: RmRow | None = None
    estimate: Estimate | None = None
    best_set: LoggedSet | None = None
    eta: Eta | None = None
    days: NutritionDays | None = None
    latest: Point | None = None
    formula: str | None = None


def _none(goal_id: int) -> GoalProgress:
    return GoalProgress(goal_id, None, None, NONE, None)


def _valued(
    goal_id: int,
    comparator: str,
    target: int,
    current: int,
    as_of: str | None,
    basis: str,
    *,
    rm: RmRow | None = None,
    estimate: Estimate | None = None,
    best_set: LoggedSet | None = None,
    days: NutritionDays | None = None,
) -> GoalProgress:
    found = gap(comparator, current, target)
    return GoalProgress(goal_id, current, as_of, basis, found, rm, estimate, best_set, None, days)


def body_progress(
    goal_id: int,
    comparator: str,
    target: int,
    days: Sequence[Point],
    trend: Sequence[Point],
    today: str,
    *,
    trended: bool,
) -> GoalProgress:
    """A body goal: weight and body fat (`trended`) read `body.value_on` (the trend once two days
    exist, else the raw day); a girth reads its last daily value (basis `RAW`)."""
    point = body.value_on(days, trend, today) if trended else (days[-1] if days else None)
    if point is None:
        return _none(goal_id)
    from_trend = any(point is item for item in trend)
    found = _valued(goal_id, comparator, target, point.value, point.local_date, TREND if from_trend else RAW)
    return replace(found, latest=days[-1])


def e1rm_progress(
    goal_id: int, target: int, rows: Sequence[RmRow], estimate: Estimate | None
) -> GoalProgress:
    """A 1RM goal (D-069, measured wins): with RM table `rows` (strength) the row `n == 1`, its
    measured value or its estimate; without rows (another category) the best estimate."""
    comparator = metrics.AT_LEAST
    row = next((item for item in rows if item.n == 1), None)
    if row is not None:
        source = row.estimate.source.local_date if row.estimate else None
        measured = row.measured
        return _valued(
            goal_id,
            comparator,
            target,
            row.shown_g,
            measured.local_date if measured else source,
            MEASURED if measured else ESTIMATED,
            rm=row,
            estimate=row.estimate,
        )
    if estimate is None:
        return _none(goal_id)
    return _valued(
        goal_id,
        comparator,
        target,
        estimate.value_g,
        estimate.source.local_date,
        ESTIMATED,
        estimate=estimate,
    )


def pace_progress(goal_id: int, target: int, min_distance_m: int, sets: Iterable[LoggedSet]) -> GoalProgress:
    """A best-pace goal: the fastest counted set of at least `min_distance_m` (a shorter set never
    counts); none → basis `NONE`."""
    best = best_pace_set(sets, min_distance_m)
    pace = pace_s_per_km(best.distance_m, best.duration_s) if best else None
    if best is None or pace is None:
        return _none(goal_id)
    return _valued(goal_id, AT_MOST, target, pace, best.local_date, BEST_SET, best_set=best)


def distance_progress(goal_id: int, target: int, sets: Iterable[LoggedSet]) -> GoalProgress:
    """A best-distance goal: the longest counted set; none → basis `NONE`."""
    best = longest_set(sets)
    if best is None or not best.distance_m:
        return _none(goal_id)
    return _valued(
        goal_id, metrics.AT_LEAST, target, best.distance_m, best.local_date, BEST_SET, best_set=best
    )


def nutrition_goal_progress(
    goal_id: int, key: str, comparator: str, target: int, days: Sequence[Amounts]
) -> GoalProgress:
    """A legacy nutrition goal (D-151) over complete `days` whose `key` is known: the average eaten
    (half up) as the current value and the days meeting the comparator."""
    values = [item.values.get(key, 0) for item in days if key not in item.incomplete]
    if not values:
        return _none(goal_id)
    average = rounded_ratio(sum(values), len(values))
    met = sum(1 for value in values if gap(comparator, value, target).met)
    return _valued(
        goal_id,
        comparator,
        target,
        average,
        None,
        DAYS_AVERAGE,
        days=NutritionDays(met, len(values), average),
    )


# --- adherence (D-183)


@dataclass(frozen=True)
class NutrientAdherence:
    """A nutrient of the plan over the window: days held out of days judged."""

    key: str
    role: str
    met: int
    judged: int


def on_target(judgement: Judgement) -> bool | None:
    """Whether a day held a nutrient: `target` within ±10 % of it, `cap` under it, `minimum` reached.
    A partial amount can only rise, so it answers only when the outcome is already certain
    (`exceeded` beyond the tolerance, `over_cap`, `minimum_met`); else None (left out)."""
    role, target, eaten = judgement.role, judgement.target, judgement.eaten
    if role == plans.TARGET:
        held = abs(eaten - target) * 100 <= target * TARGET_TOLERANCE_PERCENT
        if not judgement.partial:
            return held
        return False if eaten > target and not held else None
    if role == plans.CAP:
        if judgement.partial:
            return False if judgement.state == plans.OVER_CAP else None
        return judgement.state == plans.UNDER_CAP
    if judgement.state == plans.MINIMUM_MET:
        return True
    return None if judgement.partial else False


def adherence(days: Sequence[Sequence[Judgement]]) -> tuple[NutrientAdherence, ...]:
    """Per nutrient (`metrics.NUTRIENTS` order), the days held out of the days judged; a nutrient
    judged on no day is left out."""
    met: dict[str, int] = {}
    judged: dict[str, int] = {}
    roles: dict[str, str] = {}
    for day in days:
        for item in day:
            outcome = on_target(item)
            if outcome is None:
                continue
            roles[item.key] = item.role
            judged[item.key] = judged.get(item.key, 0) + 1
            met[item.key] = met.get(item.key, 0) + (1 if outcome else 0)
    return tuple(
        NutrientAdherence(key, roles[key], met[key], judged[key])
        for key in metrics.NUTRIENTS
        if key in judged
    )
