"""N7, macro charts (D-330 to D-335): the roadmap's « done when » through the app (TestClient, fixed
clock 2026-11-03, paired device): the day against what the plan allows with the exercise energy,
the equality with the Nutrition day view, and a week with a gap in plan and in entries."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.domain import nutrition_plans as plan_rules
from upkeep.services import (
    body,
    energy,
    exercises,
    food_log,
    foods,
    macros,
    nutrition_plans,
    recipes,
    sessions,
)
from upkeep.services.body import MeasurementForm
from upkeep.services.exercises import ExerciseForm
from upkeep.services.food_log import EntryInput, QuickInput
from upkeep.services.foods import FoodForm
from upkeep.services.nutrition_plans import PlanForm
from upkeep.services.recipes import RecipeForm
from upkeep.storage import db
from upkeep.web.app import CATALOG
from upkeep.web.display import Display
from upkeep.web.locale import load_catalog

USER = 1
PAGE = {"accept": "text/html"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
DAY = date(2026, 11, 2)
START = datetime(2026, 11, 2, 17, 0, 0, tzinfo=UTC)
SEP = "\u202f"
NBSP = "\u00a0"


def flat(html: str) -> str:
    """The main area as text: tags removed, whitespace collapsed, no-break spaces as plain spaces."""
    main = html.split("<main", 1)[-1]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", main)).replace(NBSP, " ").replace(SEP, " ")


def quick(engine: Engine, day: date, energy_text: str, protein: str | None = None) -> None:
    item = QuickInput("lunch", None, {"energy": energy_text, "protein": protein})
    food_log.add_quick(engine, USER, day, item, NOW, TODAY)


def with_session(engine: Engine) -> None:
    """A closed session on DAY whose net exercise energy is 300 kcal (measured 393, D-172)."""
    for metric, value in (("body.weight", "100"), ("body.body_fat", "31")):
        body.create(engine, USER, metric, MeasurementForm(value, "2026-10-30"), "2026-11-03", NOW)
    course = exercises.create(engine, USER, ExerciseForm("Course", "cardio", "gym", energy_method="per_km"))
    session_id = sessions.start(engine, USER, None, "gym", START, UTC)
    row = sessions.pick(engine, USER, session_id, None, course).block
    assert row is not None
    sessions.confirm_set(
        engine, USER, session_id, row.id, "work", {"duration": "60:00", "distance": "8"}, START
    )
    sessions.close(engine, USER, session_id, START + timedelta(hours=1))
    energy.save_measured_energy(engine, USER, session_id, "393", "device")


def plan(engine: Engine, start: str, targets: dict[str, str]) -> None:
    nutrition_plans.create(engine, USER, PlanForm(None, start, None, targets), NOW)


def test_the_acceptance_day_reads_eaten_against_the_raised_target(
    client: TestClient, migrated_engine: Engine
) -> None:
    plan(migrated_engine, "2026-10-25", {"energy": "2200", "protein": "150"})
    with_session(migrated_engine)
    quick(migrated_engine, DAY, "1800", "120")
    assert energy.day_energy(migrated_engine, USER, DAY).exercise_net == 300
    page = client.get(f"/macros/{DAY.isoformat()}", headers=PAGE)
    assert page.status_code == 200
    assert f"1{SEP}800 / 2{SEP}500{NBSP}kcal" in page.text
    text = flat(page.text)
    assert "Restant : 700 kcal" in text and "dont 300 kcal d\u2019exercice" in text
    assert "120 / 150 g" in text and "Restant : 30 g" in text
    chart = client.get(f"/api/macros/jour/{DAY.isoformat()}")
    assert chart.status_code == 200 and chart.headers["cache-control"] == "no-store"
    data = chart.json()
    eaten, target, padding, maintenance = data["series"]
    assert padding["values"] == [None] * 4 and maintenance["kind"] == "points"
    assert data["index_axis"] == "y" and data["labels"][0] == "Énergie"
    assert eaten["values"][0] == 72.0 and eaten["values"][1] == 80.0
    assert target["values"] == [100.0, 100.0, None, None]
    assert eaten["texts"][0].replace(NBSP, " ") == f"1{SEP}800 / 2{SEP}500 kcal (72 %)"
    assert eaten["texts"][2] is None


def log_foods(engine: Engine) -> None:
    """A food entry, a recipe entry and a partial food (protein unknown) on DAY."""
    lentils = foods.create(
        engine, USER, FoodForm("Lentilles", "cooked", None, {"energy": "116", "protein": "8,9"}), NOW
    )
    partial = foods.create(engine, USER, FoodForm("Pain", "cooked", None, {"energy": "250"}), NOW)
    recipe = recipes.create(engine, USER, RecipeForm("Soupe", "2", None), NOW)
    recipes.add_item(engine, USER, recipe, lentils, "300")
    entries = [
        EntryInput("lunch", lentils, grams="200"),
        EntryInput("lunch", recipe, servings="1"),
        EntryInput("dinner", partial, grams="80"),
    ]
    food_log.add_entries(engine, USER, DAY, entries, NOW, TODAY)


def test_the_day_equals_the_nutrition_day_view(client: TestClient, migrated_engine: Engine) -> None:
    plan(migrated_engine, "2026-10-25", {"energy": "2200", "protein": "150", "fat": "70"})
    with_session(migrated_engine)
    quick(migrated_engine, DAY, "1800", "120")
    quick(migrated_engine, DAY, "400")
    log_foods(migrated_engine)
    view = food_log.day(migrated_engine, USER, DAY, TODAY)
    assert view.totals.incomplete
    target = energy.day_energy(migrated_engine, USER, DAY).target
    covering = nutrition_plans.active_on(migrated_engine, USER, DAY)
    assert covering is not None
    expected = plan_rules.judge(covering.targets, view.totals, energy=target)
    mine = macros.day_macros(migrated_engine, USER, DAY).day.judgements
    assert tuple(mine.values()) == expected
    assert {"energy", "protein", "fat"} == set(mine)
    nutrition = flat(client.get(f"/nutrition/{DAY.isoformat()}", headers=PAGE).text)
    page = flat(client.get(f"/macros/{DAY.isoformat()}", headers=PAGE).text)
    show = Display(load_catalog(CATALOG))
    for judged in expected:
        for text in (show.plan_progress(judged), show.judgement(judged)):
            shown = text.replace(NBSP, " ").replace(SEP, " ")
            assert shown in nutrition, ("nutrition", shown)
            assert shown in page, ("macros", shown, page[:1500])


def test_the_tooltip_percent_is_rounded_once(client: TestClient, migrated_engine: Engine) -> None:
    plan(migrated_engine, "2026-10-25", {"energy": "2000"})
    quick(migrated_engine, DAY, "1429")  # 71.45 %: 72 when rounded twice, 71 once
    data = client.get(f"/api/macros/jour/{DAY.isoformat()}").json()
    assert data["series"][0]["texts"][0].endswith("(71 %)")


def test_a_macro_with_nothing_to_draw_has_no_week_chart(client: TestClient, migrated_engine: Engine) -> None:
    monday = date(2026, 10, 26)
    food = foods.create(migrated_engine, USER, FoodForm("Pain", "cooked", None, {"energy": "250"}), NOW)
    entry = EntryInput("lunch", food, grams="80")
    food_log.add_entries(migrated_engine, USER, monday, [entry], NOW, TODAY)
    page = client.get(f"/macros/semaine/{monday.isoformat()}", headers=PAGE).text
    assert page.count("data-chart-src") == 1 and "nutriment=energy" in page
    assert "nutriment=protein" not in page


def test_a_week_with_a_gap_in_the_plan_and_in_the_entries(
    client: TestClient, migrated_engine: Engine
) -> None:
    monday = date(2026, 10, 26)
    plan(migrated_engine, "2026-10-27", {"energy": "2200"})
    for offset, kcal in enumerate(("1000", "1800", "2000", "2100", "1500")):
        quick(migrated_engine, monday + timedelta(days=offset), kcal)
        if offset != 3:
            food_log.set_complete(migrated_engine, USER, monday + timedelta(days=offset), True, NOW, TODAY)
    chart = client.get(f"/api/macros/semaine/{monday.isoformat()}?nutriment=energy").json()
    eaten, target = chart["series"]
    assert len(chart["labels"]) == 7 and chart["labels"][0] == "lun."
    assert eaten["values"] == [1000.0, 1800.0, 2000.0, 2100.0, 1500.0, None, None]
    assert target["values"] == [None, 2200.0, 2200.0, 2200.0, 2200.0, 2200.0, 2200.0]
    assert eaten["open"] == [False, False, False, True, False, False, False]
    assert chart["titles"][3].endswith("non terminée") and chart["titles"][0] == "lun. 26/10"
    page = client.get(f"/macros/semaine/{monday.isoformat()}", headers=PAGE)
    text = flat(page.text.replace(SEP, " "))
    assert "Semaine du 26/10 au 01/11" in text
    assert "7 400 / 8 800 kcal" in text and "Restant : 1 400 kcal" in text
    assert "Sur 4 jours avec saisie et cible · 1 journée non terminée" in text
    assert "Sans saisie : sam., dim." in text and "Sans plan : lun." in text
    assert f"/macros/semaine/{(monday - timedelta(days=7)).isoformat()}" in page.text
    assert f"/macros/semaine/{(monday + timedelta(days=7)).isoformat()}" in page.text
    week = macros.week_macros(migrated_engine, USER, monday)
    assert week.days[0].local_date == monday and len(week.days) == 7
    moved = client.get("/macros/semaine/2026-10-28", headers=PAGE, follow_redirects=False)
    assert moved.status_code == 303 and moved.headers["location"] == f"/macros/semaine/{monday.isoformat()}"
    assert client.get("/macros/semaine", headers=PAGE).status_code == 200


def test_nothing_is_stored_by_reading(migrated_engine: Engine, client: TestClient) -> None:
    client.get("/macros", headers=PAGE)
    client.get("/macros/semaine", headers=PAGE)
    with db.read_transaction(migrated_engine) as connection:
        assert connection.execute(sa.text("SELECT count(*) FROM quick_entry")).scalar_one() == 0
