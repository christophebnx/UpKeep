"""The judged nutrition days of a range (D-331): each day with its food totals, its energy, the plan
covering it and the judgement of its nutrients, read once on the caller's connection. The one
composition G1 (goal adherence), N7 (macro charts) and the day view panels share; nothing is
written or stored (invariant 9)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import nutrition_plans as plan_rules
from upkeep.domain.energy import DayEnergy
from upkeep.domain.nutrition_plans import Judgement
from upkeep.services import energy as energy_service
from upkeep.services import food_log, nutrition_plans
from upkeep.services.food_log import DayTotals
from upkeep.services.nutrition_plans import PlanView
from upkeep.storage import db


@dataclass(frozen=True)
class NutritionDay:
    """One day: totals, energy, the covering plan (None without) and the judgements (empty
    without a plan; the energy target is the plan's base raised by the exercise, D-087)."""

    local_date: date
    totals: DayTotals
    energy: DayEnergy
    plan: PlanView | None
    judgements: tuple[Judgement, ...]


def nutrition_days_in(
    connection: sa.Connection, user_id: int, first: date, last: date
) -> dict[date, NutritionDay]:
    """Every day of `first`..`last` (empty days included): the totals, the energy and the plans
    are read once each (about ten queries whatever the range), then each day is judged."""
    totals = food_log.day_totals_in(connection, user_id, first, last)
    days = energy_service.days_energy(connection, user_id, first, last)
    plans = nutrition_plans.plans_between(connection, user_id, first, last)
    found: dict[date, NutritionDay] = {}
    for day, total in totals.items():
        plan = plan_rules.plan_on(plans, day)
        judged = (
            () if plan is None else plan_rules.judge(plan.targets, total.amounts, energy=days[day].target)
        )
        found[day] = NutritionDay(day, total, days[day], plan, judged)
    return found


def nutrition_day(engine: Engine, user_id: int, local_date: date) -> NutritionDay:
    """One judged day in its own read transaction (the day view panels and the macros day page)."""
    with db.read_transaction(engine) as connection:
        return nutrition_days_in(connection, user_id, local_date, local_date)[local_date]
