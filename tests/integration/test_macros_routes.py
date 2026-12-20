"""N7 routes: pages, chart JSON, refusals and the empty, partial and no-plan cases."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.services import food_log, nutrition_plans
from upkeep.services.food_log import QuickInput
from upkeep.services.nutrition_plans import PlanForm

USER = 1
PAGE = {"accept": "text/html"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
MONDAY = "2026-11-02"


def planned(engine: Engine) -> None:
    form = PlanForm(None, "2026-10-01", None, {"energy": "2200", "protein": "150"})
    nutrition_plans.create(engine, USER, form, NOW)


def quick(engine: Engine, day: str, **nutrients: str | None) -> None:
    item = QuickInput("lunch", None, nutrients)
    food_log.add_quick(engine, USER, date.fromisoformat(day), item, NOW, TODAY)


@pytest.mark.parametrize(
    "path", ["/macros", "/macros/semaine", f"/macros/{MONDAY}", f"/macros/semaine/{MONDAY}"]
)
def test_pages_render(client: TestClient, path: str) -> None:
    assert client.get(path, headers=PAGE).status_code == 200


@pytest.mark.parametrize(
    "path", ["/macros/pas-une-date", "/macros/2026-13-01", "/macros/semaine/xx", "/api/macros/jour/zz"]
)
def test_invalid_dates_are_404(client: TestClient, path: str) -> None:
    assert client.get(path, headers=PAGE).status_code == 404


def test_json_refusals_and_headers(client: TestClient) -> None:
    assert client.get(f"/api/macros/semaine/{MONDAY}").status_code == 404
    assert client.get(f"/api/macros/semaine/{MONDAY}?nutriment=sugars").status_code == 404
    assert client.get("/api/macros/semaine/2026-11-04?nutriment=energy").status_code == 404
    ok = client.get(f"/api/macros/semaine/{MONDAY}?nutriment=fat")
    assert ok.status_code == 200 and ok.headers["cache-control"] == "no-store"
    bad = client.get(f"/api/macros/jour/{MONDAY}", headers={"origin": "http://evil.example"})
    assert bad.status_code == 403


def test_an_empty_day_has_no_bars_and_says_so(client: TestClient, migrated_engine: Engine) -> None:
    planned(migrated_engine)
    page = client.get(f"/macros/{MONDAY}", headers=PAGE).text
    assert "Rien de saisi ce jour." in page and "data-chart-src" not in page
    bars = client.get(f"/api/macros/jour/{MONDAY}").json()["series"][0]
    assert bars["values"] == [None] * 4


def test_a_partial_day_is_marked(client: TestClient, migrated_engine: Engine) -> None:
    planned(migrated_engine)
    quick(migrated_engine, MONDAY, energy="1800")
    page = client.get(f"/macros/{MONDAY}", headers=PAGE).text
    assert "partiel" in page and "Journée non marquée terminée" in page and "data-chart-src" in page


def test_a_day_without_plan_shows_eaten_only(client: TestClient, migrated_engine: Engine) -> None:
    quick(migrated_engine, MONDAY, energy="1800")
    page = client.get(f"/macros/{MONDAY}", headers=PAGE).text
    assert "Aucun plan pour ce jour." in page and "Pas de cible" in page
    assert "data-chart-src" not in page and "/plans/nouveau?debut=" in page


def test_a_week_without_plan_has_eaten_only_and_empty_week_no_chart(
    client: TestClient, migrated_engine: Engine
) -> None:
    empty = client.get(f"/macros/semaine/{MONDAY}", headers=PAGE).text
    assert "Rien de saisi cette semaine." in empty and "data-chart-src" not in empty
    quick(migrated_engine, MONDAY, energy="1800")
    page = client.get(f"/macros/semaine/{MONDAY}", headers=PAGE).text
    assert "Pas de cible" in page and "data-chart-src" in page
    series = client.get(f"/api/macros/semaine/{MONDAY}?nutriment=energy").json()["series"]
    assert [item["kind"] for item in series] == ["bars"]


def test_neighbours_stop_at_the_ends_of_the_calendar(client: TestClient) -> None:
    first = client.get("/macros/0001-01-01", headers=PAGE).text
    assert "/macros/0001-01-02" in first and "/macros/0000" not in first
    last = client.get("/macros/9999-12-31", headers=PAGE)
    assert last.status_code == 200
    assert client.get("/macros/semaine/9999-12-31", headers=PAGE, follow_redirects=False).status_code in (
        303,
        404,
    )
    assert client.get("/macros/semaine/0001-01-01", headers=PAGE).status_code == 200


def test_the_plan_panel_links_to_the_page(client: TestClient) -> None:
    page = client.get(f"/nutrition/{MONDAY}", headers=PAGE).text
    assert f'href="/macros/{MONDAY}"' in page
