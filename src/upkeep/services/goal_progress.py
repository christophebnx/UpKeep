"""Goal progress operations (G1, D-180 to D-185): the goals overview, one goal's progress and the
home summary. Each call reads in one `db.read_transaction` (one snapshot), `today` passed in,
nothing written, nothing stored (invariant 9): every number is computed from stored facts.

Reads are batched and bounded by the 14-day window, never per goal or per day: the body series
once per metric, one history per distinct exercise, and the window's food totals, energy and
plans once for every goal (about 15 to 20 queries whatever the length of history).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, tzinfo

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import body, energy, forecast, metrics
from upkeep.domain import goal_progress as rules
from upkeep.domain import nutrition_plans as plan_rules
from upkeep.domain import sessions as session_rules
from upkeep.domain.energy import DayEnergy
from upkeep.domain.foods import Amounts
from upkeep.domain.forecast import BalanceDay, BalancePoint, CumulativeBalance, Reliability
from upkeep.domain.goal_progress import GoalProgress, NutrientAdherence
from upkeep.domain.goals import ACTIVE, GoalGroup, grouped
from upkeep.domain.indicators import STRENGTH, LoggedSet, best_estimate
from upkeep.domain.timestamps import from_text, parse_day
from upkeep.services import body as body_service
from upkeep.services import energy as energy_service
from upkeep.services import food_log, nutrition_plans, progress
from upkeep.services import goals as goal_service
from upkeep.services.food_log import DayTotals
from upkeep.services.goals import GoalDetail, GoalView
from upkeep.services.nutrition_plans import PlanView
from upkeep.storage import db
from upkeep.storage import exercises as exercise_queries

BODY_WEIGHT = body.WEIGHT


@dataclass(frozen=True)
class GoalsOverview:
    """The Objectifs page: the goal groups, the progress of every active goal by id, the
    reliability of the window, the plan covering today and the adherence over the window."""

    groups: list[GoalGroup[GoalView]]
    progress: Mapping[int, GoalProgress]
    reliability: Reliability
    plan: PlanView | None
    adherence: tuple[NutrientAdherence, ...]
    adherence_days: int


@dataclass(frozen=True)
class TodayView:
    """Today's food and energy: eaten, whether the day is marked complete, the day's energy and the
    kcal remaining to the target (None without a plan)."""

    eaten: Amounts
    complete: bool
    energy: DayEnergy
    remaining: int | None


@dataclass(frozen=True)
class HomeSummary:
    """The home page's answer to the three daily questions."""

    goals: tuple[tuple[GoalView, GoalProgress], ...]
    today: TodayView
    eta_goal: tuple[GoalView, GoalProgress] | None
    reliability: Reliability


@dataclass(frozen=True)
class _Window:
    """The last 14 days read once: food totals, energy, plans, reliability and the rate."""

    today: date
    totals: dict[date, DayTotals]
    energy: dict[date, DayEnergy]
    plans: list[PlanView]
    reliability: Reliability
    rate: forecast.Rate | None

    @property
    def complete_days(self) -> list[date]:
        """The complete days of the window, ascending."""
        return [day for day, found in self.totals.items() if found.complete]


def _balance_day(day: date, total: DayTotals, expenditure: int | None) -> BalanceDay:
    """A day as the counted-day rule (`forecast.day_reason`) reads it; the intake is unknown when the
    day's energy is partial."""
    partial = "energy" in total.amounts.incomplete
    return BalanceDay(day, total.complete, None if partial else total.amounts.values["energy"], expenditure)


def _recent_balances(totals: Mapping[date, DayTotals], days: Mapping[date, DayEnergy]) -> list[int]:
    """The balance of each complete day with a known energy intake and an expenditure."""
    found = (
        forecast.day_balance(_balance_day(day, total, days[day].expenditure)) for day, total in totals.items()
    )
    return [balance for balance in found if balance is not None]


def _window_in(connection: sa.Connection, user_id: int, today: date) -> _Window:
    first, last = forecast.window(today)
    totals = food_log.day_totals_in(connection, user_id, first, last)
    days = energy_service.days_energy(connection, user_id, first, last)
    plans = nutrition_plans.plans_between(connection, user_id, first, last)
    reliable = forecast.reliability([day for day, found in totals.items() if found.complete], today)
    now = days[today]
    planned = energy.balance(now.target, now.expenditure) if now.target is not None else None
    rate = forecast.rate(_recent_balances(totals, days), planned, reliable)
    return _Window(today, totals, days, plans, reliable, rate)


def _adherence(window: _Window) -> tuple[tuple[NutrientAdherence, ...], int]:
    """The adherence of the plan over the complete days of the window, and how many days had a plan."""
    judged = []
    for day in window.complete_days:
        plan = plan_rules.plan_on(window.plans, day)
        if plan is not None:
            judged.append(
                plan_rules.judge(plan.targets, window.totals[day].amounts, energy=window.energy[day].target)
            )
    return rules.adherence(judged), len(judged)


def _body_progress(
    views: Sequence[GoalView], series: Mapping[str, body_service.DailySeries], today: str
) -> dict[int, GoalProgress]:
    found: dict[int, GoalProgress] = {}
    for view in views:
        daily = series[view.metric_key]
        trended = view.metric_key in body.TREND_METRICS
        found[view.id] = rules.body_progress(
            view.id, view.comparator, view.target_value, daily.days, daily.trend, today, trended=trended
        )
    return found


def _e1rm(
    connection: sa.Connection,
    user_id: int,
    view: GoalView,
    history: Sequence[LoggedSet],
    formula: str,
) -> GoalProgress:
    """A strength exercise reads its RM table (measured wins, D-069); another category has no
    measured RM and reads its best estimate."""
    assert view.exercise_id is not None
    exercise = exercise_queries.get(connection, user_id, view.exercise_id)
    if exercise is not None and exercise.category == STRENGTH:
        rows = progress.rm_rows_in(connection, user_id, view.exercise_id, history, formula)
        found = rules.e1rm_progress(view.id, view.target_value, rows, None)
    else:
        found = rules.e1rm_progress(view.id, view.target_value, (), best_estimate(formula, history))
    return replace(found, formula=formula)


def _performance_progress(
    connection: sa.Connection, user_id: int, views: Sequence[GoalView]
) -> dict[int, GoalProgress]:
    if not views:
        return {}
    formula = progress.formula_in(connection, user_id)
    histories: dict[int, tuple[LoggedSet, ...]] = {}
    found: dict[int, GoalProgress] = {}
    for view in views:
        assert view.exercise_id is not None
        if view.exercise_id not in histories:
            histories[view.exercise_id] = progress.history_in(connection, user_id, view.exercise_id)
        history = histories[view.exercise_id]
        if view.metric_key == metrics.BEST_PACE:
            found[view.id] = rules.pace_progress(
                view.id, view.target_value, view.min_distance_m or 0, history
            )
        elif view.metric_key == metrics.BEST_DISTANCE:
            found[view.id] = rules.distance_progress(view.id, view.target_value, history)
        else:
            found[view.id] = _e1rm(connection, user_id, view, history, formula)
    return found


def _nutrition_progress(views: Sequence[GoalView], window: _Window) -> dict[int, GoalProgress]:
    days = [window.totals[day].amounts for day in window.complete_days]
    return {
        view.id: rules.nutrition_goal_progress(
            view.id, view.metric_key.split(".", 1)[1], view.comparator, view.target_value, days
        )
        for view in views
    }


def _with_eta(view: GoalView, current: GoalProgress, window: _Window) -> GoalProgress:
    deadline = parse_day(view.deadline) if view.deadline else None
    result = forecast.eta(
        current.current, view.target_value, view.comparator, window.rate, window.today, deadline
    )
    return replace(current, eta=result)


def _family(views: Sequence[GoalView], family: str) -> list[GoalView]:
    return [view for view in views if metrics.get(view.metric_key).family == family]


def _progress_in(
    connection: sa.Connection,
    user_id: int,
    views: Sequence[GoalView],
    today: date,
    window: _Window | None,
) -> dict[int, GoalProgress]:
    """The one assembly of progress for `views` (batched reads); `window` is required when a weight
    or nutrition goal is among them."""
    body_views = _family(views, metrics.BODY)
    keys = sorted({view.metric_key for view in body_views})
    series = body_service.series_in(connection, user_id, keys) if keys else {}
    found = _body_progress(body_views, series, today.isoformat())
    found.update(_performance_progress(connection, user_id, _family(views, metrics.PERFORMANCE)))
    if window is not None:
        found.update(_nutrition_progress(_family(views, metrics.NUTRITION), window))
        for view in body_views:
            if view.metric_key == BODY_WEIGHT:
                found[view.id] = _with_eta(view, found[view.id], window)
    return found


def _needs_window(views: Sequence[GoalView]) -> bool:
    return any(
        view.metric_key == BODY_WEIGHT or metrics.get(view.metric_key).family == metrics.NUTRITION
        for view in views
    )


def goals_overview(engine: Engine, user_id: int, today: date) -> GoalsOverview:
    """The Objectifs page data: groups, progress of the active goals only (closed goals keep their
    C1 row), the reliability, today's plan and the plan adherence over the window."""
    with db.read_transaction(engine) as connection:
        views = goal_service.live_goals_in(connection, user_id)
        active = [view for view in views if view.status == ACTIVE]
        window = _window_in(connection, user_id, today)
        computed = _progress_in(connection, user_id, active, today, window)
    held, days = _adherence(window)
    return GoalsOverview(
        grouped(views), computed, window.reliability, plan_rules.plan_on(window.plans, today), held, days
    )


def _goal_in(
    connection: sa.Connection, view: GoalView, user_id: int, today: date
) -> tuple[GoalProgress, Reliability]:
    window = _window_in(connection, user_id, today) if _needs_window([view]) else None
    computed = _progress_in(connection, user_id, [view], today, window)
    reliable = window.reliability if window else forecast.reliability([], today)
    return computed[view.id], reliable


def goal_progress(
    engine: Engine, user_id: int, goal_id: int, today: date
) -> tuple[GoalView, GoalProgress, Reliability]:
    """The progress of one goal of any status and the window's reliability (unknown, foreign or
    deleted: `NotFoundError`)."""
    with db.read_transaction(engine) as connection:
        view = goal_service.goal_in(connection, user_id, goal_id)
        found, reliable = _goal_in(connection, view, user_id, today)
    return view, found, reliable


def goal_page(
    engine: Engine, user_id: int, goal_id: int, today: date
) -> tuple[GoalDetail, GoalProgress, Reliability]:
    """The goal page's data in one snapshot: the goal with its form's choices, its progress and
    the window's reliability (`NotFoundError` as `goal_progress`)."""
    with db.read_transaction(engine) as connection:
        detail = goal_service.detail_in(connection, user_id, goal_id)
        found, reliable = _goal_in(connection, detail.goal, user_id, today)
    return detail, found, reliable


def _today_view(window: _Window) -> TodayView:
    today = window.today
    day, found = window.energy[today], window.totals[today]
    eaten = found.amounts.values["energy"]
    remaining = None if day.target is None else day.target - eaten
    return TodayView(found.amounts, found.complete, day, remaining)


def home_summary(engine: Engine, user_id: int, today: date) -> HomeSummary:
    """The home summary: the active body and performance goals in goal order with their progress,
    today's food and energy, and the first active weight goal carrying the ETA."""
    with db.read_transaction(engine) as connection:
        views = goal_service.live_goals_in(connection, user_id)
        active = [v for group in grouped(views) if group.family != metrics.NUTRITION for v in group.active]
        window = _window_in(connection, user_id, today)
        computed = _progress_in(connection, user_id, active, today, window)
    pairs = tuple((view, computed[view.id]) for view in active)
    eta_goal = next((pair for pair in pairs if pair[0].metric_key == BODY_WEIGHT), None)
    return HomeSummary(pairs, _today_view(window), eta_goal, window.reliability)


# --- the logged energy balance of a body goal (N8, D-340 to D-346)


@dataclass(frozen=True)
class BalanceRow:
    """One day of the balance table: its reason (`forecast.COUNTED` or why not), the energy eaten
    and spent and, when counted, its cumulative point."""

    local_date: date
    reason: str
    eaten_kcal: int | None
    expenditure: int | None
    point: BalancePoint | None


@dataclass(frozen=True)
class GoalBalance:
    """The balance since the goal started: the range (`last` None when empty), the cumulative
    balance, the measured weight and fat-mass changes and every day of the range, newest first."""

    first: date
    last: date | None
    balance: CumulativeBalance
    weight: body.Change | None
    fat: body.Change | None
    rows: tuple[BalanceRow, ...]


def _local_day(text: str, tz: tzinfo) -> date:
    return date.fromisoformat(session_rules.local_start(from_text(text), tz)[0])


def _range_end(view: GoalView, today: date, tz: tzinfo) -> date:
    """Today, or the local date of the status change of a closed goal (never after today)."""
    if view.status == ACTIVE or view.status_changed_at is None:
        return today
    return min(today, _local_day(view.status_changed_at, tz))


def _balance_days(
    first: date, end: date, today: date, connection: sa.Connection, user_id: int
) -> list[BalanceDay]:
    totals = food_log.day_totals_in(connection, user_id, first, end)
    spent = energy_service.days_energy(connection, user_id, first, end)
    days = [_balance_day(day, totals[day], spent[day].expenditure) for day in sorted(totals)]
    if days and days[-1].local_date == today and forecast.day_reason(days[-1]) != forecast.COUNTED:
        days.pop()
    return days


def _rows(days: Sequence[BalanceDay], found: CumulativeBalance) -> tuple[BalanceRow, ...]:
    points = {point.local_date: point for point in found.points}
    rows = [
        BalanceRow(
            day.local_date,
            forecast.day_reason(day),
            day.eaten_kcal,
            day.expenditure,
            points.get(day.local_date),
        )
        for day in days
    ]
    return tuple(reversed(rows))


def goal_balance(engine: Engine, user_id: int, goal_id: int, today: date, tz: tzinfo) -> GoalBalance | None:
    """The logged energy balance of a weight or body-fat goal since it started, read in one
    snapshot (`NotFoundError` as `goal_progress`); None for any other metric. Nothing is stored."""
    with db.read_transaction(engine) as connection:
        view = goal_service.goal_in(connection, user_id, goal_id)
        if view.metric_key not in body.TREND_METRICS:
            return None
        first = _local_day(view.created_at, tz)
        end = _range_end(view, today, tz)
        days = _balance_days(first, end, today, connection, user_id) if first <= end else []
        series = body_service.series_in(connection, user_id)
    found = forecast.cumulative_balance(days)
    last = days[-1].local_date if days else None
    since, until = first.isoformat(), (last or first).isoformat()
    weight, fat = series[body.WEIGHT], series[body.BODY_FAT]
    return GoalBalance(
        first,
        last,
        found,
        body.weight_changes(weight.days, weight.trend, since, until),
        body.fat_mass_changes(weight.days, weight.trend, fat.days, fat.trend, since, until),
        _rows(days, found),
    )
