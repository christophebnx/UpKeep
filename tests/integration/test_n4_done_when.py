"""Roadmap N4 « Done when » through the TestClient on a paired device (D-150 to D-154): a plan
judges the day (remaining, over cap), plans never overlap and a past day uses its own plan, a
refused food warns but is never blocked."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import httpx
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.services import foods
from upkeep.services.foods import FoodForm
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
NBSP = "\N{NO-BREAK SPACE}"


def day(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


def plan(client: TestClient, start: str, **targets: str) -> httpx.Response:
    body = {"start": start, "energy": "2200", **targets}
    return client.post("/plans", json=body, headers=HTMX)


def test_a_plan_judges_the_day_and_flags_a_cap(client: TestClient, migrated_engine: Engine) -> None:
    assert plan(client, DAY, sugars="50").status_code == 204
    food = foods.create(
        migrated_engine, USER, FoodForm("Sirop", "as_sold", None, {"energy": "400", "sugars": "25"}), NOW
    )
    first = client.post(
        f"/nutrition/{DAY}/entrees",
        json={"meal": "lunch", "food_id": food, "grams": "100", "precision": "weighed"},
        headers=HTMX,
    )
    assert first.status_code == 200
    assert f"400 / 2{NBSP}200{NBSP}kcal" in first.text or "400 / 2" in first.text
    assert TEXT("judgement.remaining", amount="x").split(":")[0] in first.text
    assert TEXT("judgement.over_cap", amount="x").split(":")[0] not in first.text
    second = client.post(
        f"/nutrition/{DAY}/entrees",
        json={"meal": "lunch", "food_id": food, "grams": "200", "precision": "weighed"},
        headers=HTMX,
    )
    assert TEXT("judgement.over_cap", amount="x").split(":")[0] in second.text
    assert 'data-state="over_cap"' in client.get(f"/nutrition/{DAY}", headers=PAGE).text


def test_plans_never_overlap_and_past_days_use_their_plan(
    client: TestClient, migrated_engine: Engine
) -> None:
    assert plan(client, day(-30), name="A").status_code == 204
    assert plan(client, day(-10), name="B").status_code == 204
    with migrated_engine.begin() as connection:
        rows = connection.execute(sa.select(schema.nutrition_plan).order_by(schema.nutrition_plan.c.id)).all()
    assert rows[0].end_date == day(-11) and rows[1].end_date is None
    refused = plan(client, day(-20))
    assert refused.status_code == 200 and TEXT("catalog.error.plan_overlap") in refused.text
    assert client.get(f"/nutrition/{day(-20)}", headers=PAGE).text.count("jour-plan") >= 1
    assert TEXT("plan.none_day") in client.get(f"/nutrition/{day(-40)}", headers=PAGE).text
    assert TEXT("plan.none_day") not in client.get(f"/nutrition/{day(-5)}", headers=PAGE).text
    deleted = client.request("DELETE", f"/plans/{rows[1].id}", json={}, headers=HTMX)
    assert deleted.status_code == 204
    assert TEXT("plan.none_day") in client.get(f"/nutrition/{day(-5)}", headers=PAGE).text


def test_a_refused_food_warns_and_is_still_logged(client: TestClient, migrated_engine: Engine) -> None:
    food = foods.create(
        migrated_engine, USER, FoodForm("Lentilles vertes", "cooked", None, {"energy": "116"}), NOW
    )
    added = client.post("/exclusions", json={"food_id": str(food), "kind": "refused"}, headers=HTMX)
    assert added.status_code == 200
    results = client.get(f"/nutrition/{DAY}/recherche?repas=lunch&q=lent", headers=HTMX).text
    assert TEXT("exclusion_kind.refused") in results
    logged = client.post(
        f"/nutrition/{DAY}/entrees",
        json={"meal": "lunch", "food_id": food, "grams": "100", "precision": "weighed"},
        headers=HTMX,
    )
    assert logged.status_code == 200
    assert TEXT("food_log.added_excluded.refused") in logged.text
    assert TEXT("exclusion_kind.refused") in logged.text
    with migrated_engine.begin() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.food_entry)).scalar_one() == 1
    form = client.get(f"/nutrition/{DAY}/saisie?repas=lunch&aliment={food}", headers=HTMX).text
    assert TEXT("exclusion.warning.refused") in form


def test_new_pages_render(client: TestClient) -> None:
    for path in (
        "/plans",
        f"/plans/nouveau?debut={DAY}",
        "/exclusions",
        "/exclusions/recherche?q=a",
        "/objectifs",
    ):
        assert client.get(path, headers=PAGE).status_code == 200, path
    assert plan(client, DAY).status_code == 204
    page = client.get("/plans/1", headers=PAGE)
    assert page.status_code == 200
    assert client.get("/plans/1/suppression", headers=HTMX).status_code == 200
    assert client.get("/plans/1/suppression?annuler=1", headers=HTMX).status_code == 200
    assert client.patch("/plans/1", json={"start": DAY, "energy": "2300"}, headers=HTMX).status_code == 200
    assert client.get("/plans/99", headers=PAGE).status_code == 404
    added = client.post("/exclusions", json={"term": "porc", "kind": "limited"}, headers=HTMX)
    assert added.status_code == 200 and "porc" in added.text
    taken = client.post("/exclusions", json={"term": "Porc", "kind": "limited"}, headers=HTMX)
    assert TEXT("catalog.error.exclusion_taken") in taken.text
    assert client.patch("/exclusions/1", json={"kind": "refused"}, headers=HTMX).status_code == 200
    assert client.request("DELETE", "/exclusions/1", json={}, headers=HTMX).status_code == 200
    assert client.get("/objectifs/nouveau?metrique=nutrition.energy", headers=PAGE).status_code == 200
