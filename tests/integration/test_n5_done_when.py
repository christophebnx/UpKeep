"""Roadmap N5 « Done when » through the TestClient on a paired device (D-213 to D-218): overlapping
plans with one default that judges the day, the day view's select that only changes what is shown,
a progress bar for every nutrient with a target, and the shown plan kept after a food write."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

import upkeep.web
from upkeep.domain.foods import Amounts
from upkeep.domain.nutrition_plans import Judgement, bar
from upkeep.services import energy as energy_service
from upkeep.services import foods, goal_progress
from upkeep.services import nutrition_plans as plans
from upkeep.services.foods import FoodForm
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
DAY = TODAY.isoformat()
EVERY = {
    "energy": "2200", "protein": "120", "carbohydrate": "250", "sugars": "50", "fat": "70",
    "saturated_fat": "20", "fibre": "30", "salt": "6",
}  # fmt: skip


def day(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


def plan(client: TestClient, start: str, **body: str) -> int:
    response = client.post("/plans", json={"start": start, "energy": "2200", **body}, headers=HTMX)
    assert response.status_code == 204, response.text
    return int(response.headers["hx-redirect"].rsplit("/", 1)[1])


def plan_panel(page: str) -> str:
    return page.split('id="jour-plan"', 1)[1].split("</section>", 1)[0]


def energy_panel(page: str) -> str:
    return page.split('id="jour-energie"', 1)[1].split("</section>", 1)[0]


def two_plans(client: TestClient) -> tuple[int, int]:
    a = plan(client, day(-30), name="Maintien")
    b = plan(client, day(-10), name="Sèche", energy="1800", end=day(10))
    return a, b


def test_the_default_judges_the_day_and_follows_the_flag(client: TestClient, migrated_engine: Engine) -> None:
    a, b = two_plans(client)
    page = client.get(f"/nutrition/{DAY}", headers=PAGE).text
    panel = plan_panel(page)
    assert f'<option value="{a}" selected>' in panel and f'<option value="{b}">' in panel
    assert panel.index(f'value="{a}"') < panel.index(f'value="{b}"')
    assert TEXT("plan.choice_default", title="Maintien") in panel
    assert TEXT("plan.shown_notice", title="Maintien").split("«")[0] not in panel
    moved = client.post(f"/plans/{b}/defaut", json={}, headers=HTMX)
    assert moved.status_code == 200
    page = client.get(f"/nutrition/{DAY}", headers=PAGE).text
    assert f'<option value="{b}" selected>' in plan_panel(page)
    outside = client.get(f"/nutrition/{day(20)}", headers=PAGE).text  # b does not cover: a judges
    assert "Maintien" in plan_panel(outside) and "<select" not in plan_panel(outside)
    judging = goal_progress.goals_overview(migrated_engine, USER, TODAY)
    assert judging.plan is not None and judging.plan.id == b and judging.other_plans == 1
    assert energy_service.day_energy(migrated_engine, USER, TODAY).plan_base == 1800
    objectifs = client.get("/objectifs", headers=PAGE).text
    assert "Sèche" in objectifs and TEXT("goals.nutrition_other_plans_one") in objectifs
    assert TEXT("plan.default_tag") in objectifs


def test_the_select_changes_only_what_is_shown(client: TestClient, migrated_engine: Engine) -> None:
    a, b = two_plans(client)
    page = client.get(f"/nutrition/{DAY}?plan={b}", headers=PAGE).text
    panel = plan_panel(page)
    assert f'<option value="{b}" selected>' in panel and "1800" in panel.replace("\N{NO-BREAK SPACE}", "")
    assert TEXT("plan.shown_notice", title="Maintien") in panel
    assert "2200" in energy_panel(page).replace("\N{NO-BREAK SPACE}", "")  # the judging target
    before = {t.name: _count(migrated_engine, t) for t in schema.metadata.sorted_tables}
    fragment = client.get(f"/nutrition/{DAY}/plan?plan={b}", headers=HTMX)
    assert fragment.status_code == 200 and fragment.headers["hx-replace-url"] == f"/nutrition/{DAY}?plan={b}"
    assert fragment.text.lstrip().startswith("<section") and " autofocus" in fragment.text
    assert TEXT("plan.shown_announced", title="Sèche") in fragment.text
    back = client.get(f"/nutrition/{DAY}/plan?plan={a}", headers=HTMX)
    assert back.headers["hx-replace-url"] == f"/nutrition/{DAY}"
    assert {t.name: _count(migrated_engine, t) for t in schema.metadata.sorted_tables} == before
    navigation = client.get(f"/nutrition/{DAY}/plan?plan={b}", headers=PAGE, follow_redirects=False)
    assert navigation.status_code == 303 and navigation.headers["location"] == f"/nutrition/{DAY}?plan={b}"


def test_an_unusable_plan_id_shows_the_judging_plan(client: TestClient, migrated_engine: Engine) -> None:
    a, _ = two_plans(client)
    gone = plan(client, day(-5), name="Gone")
    assert client.request("DELETE", f"/plans/{gone}", json={}, headers=HTMX).status_code == 204
    future = plan(client, day(30), name="Futur")
    with migrated_engine.begin() as connection:  # a plan of another user
        connection.execute(
            sa.insert(schema.nutrition_plan).values(
                user_id=2, start_date=day(-30), created_at="x", energy=2000
            )
        )
    foreign = _count(migrated_engine, schema.nutrition_plan)
    for value in (str(gone), str(future), str(foreign), "abc", "0", "-3", "99999999999999999999999", ""):
        response = client.get(f"/nutrition/{DAY}?plan={value}", headers=PAGE)
        assert response.status_code == 200, value
        assert f'<option value="{a}" selected>' in plan_panel(response.text), value
        fragment = client.get(f"/nutrition/{DAY}/plan?plan={value}", headers=HTMX)
        assert fragment.status_code == 200 and fragment.headers["hx-replace-url"] == f"/nutrition/{DAY}", (
            value
        )


def test_a_food_write_keeps_the_plan_chosen_in_the_current_url(
    client: TestClient, migrated_engine: Engine
) -> None:
    a, b = two_plans(client)
    food = foods.create(migrated_engine, USER, FoodForm("Riz", "cooked", None, {"energy": "130"}), NOW)
    entry = {"meal": "lunch", "food_id": food, "grams": "100", "precision": "weighed"}
    url = f"http://testserver/nutrition/{DAY}?plan={b}"
    chosen = client.post(f"/nutrition/{DAY}/entrees", json=entry, headers={**HTMX, "hx-current-url": url})
    assert chosen.status_code == 200
    panel = plan_panel(chosen.text)
    assert f'<option value="{b}" selected>' in panel and "130 / 1" in panel.replace("\N{NO-BREAK SPACE}", "")
    for header in (
        {"hx-current-url": f"http://testserver/nutrition/{day(-1)}?plan={b}"},  # another day
        {"hx-current-url": "http://testserver/nutrition/pas-un-jour?plan=x"},
        {"hx-current-url": f"http://testserver/nutrition/{DAY}?plan=abc"},
        {},
    ):
        other = client.post(f"/nutrition/{DAY}/entrees", json=entry, headers={**HTMX, **header})
        assert other.status_code == 200
        assert f'<option value="{a}" selected>' in plan_panel(other.text), header


def test_every_nutrient_with_a_target_has_a_bar_that_matches_its_state(
    client: TestClient, migrated_engine: Engine
) -> None:
    plan(client, day(-5), name="Complet", **EVERY)
    food = foods.create(
        migrated_engine, USER, FoodForm("Sirop", "as_sold", None, {"energy": "400", "sugars": "29"}), NOW
    )
    body = {"meal": "lunch", "food_id": food, "grams": "200", "precision": "weighed"}
    assert client.post(f"/nutrition/{DAY}/entrees", json=body, headers=HTMX).status_code == 200
    page = client.get(f"/nutrition/{DAY}", headers=PAGE).text
    panel = plan_panel(page)
    rows = re.findall(
        r'<li class="plan-row" data-state="(\w+)"( data-partial="true")?>(.*?)</li>', panel, re.S
    )
    assert len(rows) == 8
    steps = [int(m) for m in re.findall(r"plan-bar__fill--(\d+)", panel)]
    assert (
        len(steps) == 8
        and steps[0] == bar(Judgement("energy", "target", 2200, 800, "remaining", 1400, False)).step
    )
    sugars = next(row for row in rows if row[0] == "over_cap")
    assert "⚠" in sugars[2] and TEXT("judgement.over_cap", amount="8 g").split(":")[0] in sugars[2]
    assert "plan-bar__fill--23" in sugars[2] and 'aria-hidden="true"' in sugars[2]
    assert any(row[1] for row in rows)  # the nutrients the syrup does not document are partial
    assert TEXT("food_log.partial") in panel
    assert " style=" not in page and "<style" not in page


def test_the_shown_plan_gets_the_same_exercise_energy(migrated_engine: Engine) -> None:
    a = plans.create(migrated_engine, USER, PlanForm(None, day(-30), None, {"energy": "2200"}), NOW)
    b = plans.create(migrated_engine, USER, PlanForm(None, day(-10), None, {"energy": "1800"}), NOW)
    day_energy = energy_service.day_energy(migrated_engine, USER, TODAY)
    net = day_energy.exercise_net
    eaten = Amounts({"energy": 1000}, frozenset())
    judging = plans.day_plan(migrated_engine, USER, TODAY, eaten, energy=day_energy)
    shown = plans.day_plan(migrated_engine, USER, TODAY, eaten, energy=day_energy, shown_id=b)
    assert judging.plan.id == a and judging.judgements[0].target == 2200 + net  # type: ignore[union-attr]
    assert shown.plan.id == b and shown.judgements[0].target == 1800 + net  # type: ignore[union-attr]


def test_the_style_sheet_draws_every_bar_step_without_inline_style() -> None:
    css = (Path(upkeep.web.__file__).parent / "static/css/pages/food_log.css").read_text()
    for step in range(31):
        assert f".plan-bar__fill--{step} " in css or f".plan-bar__fill--{step}\n" in css
    assert ".plan-bar__fill--beyond" in css and "forced-colors" in css


def _count(engine: Engine, table: sa.Table) -> int:
    with engine.connect() as connection:
        return connection.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()
