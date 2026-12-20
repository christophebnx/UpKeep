"""`services/nutrition_days.nutrition_days_in` (D-331): every day of a range with totals, energy,
plan and judgements, read once; the numbers equal the day view's one-day composition."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import event
from sqlalchemy.engine import Engine

from upkeep.domain.nutrition_plans import judge
from upkeep.services import energy as energy_service
from upkeep.services import food_log, nutrition_days, nutrition_plans
from upkeep.services.food_log import QuickInput
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import db

USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)


def read(engine: Engine, first: date, last: date) -> dict[date, nutrition_days.NutritionDay]:
    with db.read_transaction(engine) as connection:
        return nutrition_days.nutrition_days_in(connection, USER, first, last)


def quick(engine: Engine, day: date, energy: str, protein: str | None = None) -> None:
    item = QuickInput("lunch", None, {"energy": energy, "protein": protein})
    food_log.add_quick(engine, USER, day, item, NOW, TODAY)


def test_every_day_is_listed_judged_only_under_a_plan(migrated_engine: Engine) -> None:
    start = TODAY - timedelta(days=2)
    form = PlanForm(None, start.isoformat(), None, {"energy": "2200", "protein": "150"})
    nutrition_plans.create(migrated_engine, USER, form, NOW)
    quick(migrated_engine, TODAY, "1800", "120")
    found = read(migrated_engine, TODAY - timedelta(days=4), TODAY)
    assert len(found) == 5
    before = found[TODAY - timedelta(days=3)]
    assert before.plan is None and before.judgements == () and before.totals.entry_count == 0
    empty = found[TODAY - timedelta(days=1)]
    assert empty.plan is not None and empty.totals.entry_count == 0
    assert [j.key for j in empty.judgements] == ["energy", "protein"]
    day = found[TODAY]
    energy_judged = next(j for j in day.judgements if j.key == "energy")
    assert (energy_judged.eaten, energy_judged.target) == (1800, day.energy.target)
    assert day.judgements[1].eaten == 120_000


def test_the_day_equals_the_energy_service_and_the_query_count_is_bounded(migrated_engine: Engine) -> None:
    quick(migrated_engine, TODAY, "900")
    counted: list[str] = []

    def count(*_args: object) -> None:
        counted.append("q")

    event.listen(migrated_engine, "before_cursor_execute", count)
    try:
        week = read(migrated_engine, TODAY - timedelta(days=6), TODAY)
        short = len(counted)
        counted.clear()
        year = read(migrated_engine, TODAY - timedelta(days=364), TODAY)
    finally:
        event.remove(migrated_engine, "before_cursor_execute", count)
    assert len(year) == 365 and short == len(counted) and short < 25
    assert week[TODAY].energy == energy_service.day_energy(migrated_engine, USER, TODAY)


def test_one_day_equals_the_range_and_the_day_plan(migrated_engine: Engine) -> None:
    form = PlanForm(None, TODAY.isoformat(), None, {"energy": "2200", "protein": "150"})
    nutrition_plans.create(migrated_engine, USER, form, NOW)
    quick(migrated_engine, TODAY, "1800", "120")
    one = nutrition_days.nutrition_day(migrated_engine, USER, TODAY)
    assert one == read(migrated_engine, TODAY, TODAY)[TODAY]
    eaten = food_log.day(migrated_engine, USER, TODAY, TODAY).totals
    plan = nutrition_plans.active_on(migrated_engine, USER, TODAY)
    assert one.plan == plan and plan is not None
    assert one.judgements == judge(plan.targets, eaten, energy=one.energy.target)
