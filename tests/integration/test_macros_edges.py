"""N7 edge cases: the last calendar week, partial and no-plan chart JSON, hollow days, API headers."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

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
MONDAY = date(2026, 11, 2)
EVIL = {"origin": "http://evil.example"}


def plan(engine: Engine, start: str = "2026-10-01") -> None:
    form = PlanForm(None, start, None, {"energy": "2200", "protein": "150"})
    nutrition_plans.create(engine, USER, form, NOW)


def quick(engine: Engine, day: date, **nutrients: str | None) -> None:
    food_log.add_quick(engine, USER, day, QuickInput("lunch", None, nutrients), NOW, TODAY)


def test_the_last_calendar_week_is_a_404_not_an_error(client: TestClient) -> None:
    # 9999-12-27 is a Monday whose Sunday would be past 9999-12-31.
    assert client.get("/macros/semaine/9999-12-27", headers=PAGE).status_code == 404
    assert client.get("/api/macros/semaine/9999-12-27?nutriment=energy").status_code == 404
    moved = client.get("/macros/semaine/9999-12-31", headers=PAGE, follow_redirects=False)
    assert moved.status_code == 303 and moved.headers["location"] == "/macros/semaine/9999-12-27"
    # The week before it still renders, and has a next link to the 404 week at most.
    assert client.get("/macros/semaine/9999-12-20", headers=PAGE).status_code == 200


def test_the_first_week_has_no_previous_link(client: TestClient) -> None:
    page = client.get("/macros/semaine/0001-01-01", headers=PAGE).text
    assert "/macros/semaine/0000" not in page and "/macros/semaine/0001-01-08" in page


def test_week_json_for_a_partial_day_and_hollow_days(client: TestClient, migrated_engine: Engine) -> None:
    plan(migrated_engine)
    quick(migrated_engine, MONDAY, energy="1800")
    quick(migrated_engine, MONDAY + timedelta(days=1), energy="2000", protein="140")
    food_log.set_complete(migrated_engine, USER, MONDAY + timedelta(days=1), True, NOW, TODAY)
    data = client.get(f"/api/macros/semaine/{MONDAY.isoformat()}?nutriment=energy").json()
    eaten, target = data["series"]
    assert len(data["labels"]) == 7
    # Empty days are null (not zero) and not hollow; an entry day not marked complete is hollow.
    assert eaten["values"] == [1800.0, 2000.0, None, None, None, None, None]
    assert eaten["open"] == [True, False, False, False, False, False, False]
    assert target["values"] == [2200.0] * 7
    protein = client.get(f"/api/macros/semaine/{MONDAY.isoformat()}?nutriment=protein").json()
    assert protein["series"][0]["values"][1] == 140.0 and protein["series"][0]["values"][2] is None


def test_day_json_without_plan_has_eaten_but_no_target(client: TestClient, migrated_engine: Engine) -> None:
    quick(migrated_engine, MONDAY, energy="1800")
    series = client.get(f"/api/macros/jour/{MONDAY.isoformat()}").json()["series"]
    assert all(value is None for value in series[1]["values"])
    assert all(value is None for value in series[0]["values"])


def test_day_json_for_a_partial_day_keeps_missing_nutrients_null(
    client: TestClient, migrated_engine: Engine
) -> None:
    plan(migrated_engine)
    quick(migrated_engine, MONDAY, energy="1100")
    eaten, target = client.get(f"/api/macros/jour/{MONDAY.isoformat()}").json()["series"]
    assert eaten["values"][0] == 50.0 and target["values"][:2] == [100.0, 100.0]
    assert eaten["texts"][2] is None and eaten["texts"][3] is None


def test_a_week_goes_to_the_week_plan_boundary_without_zero(
    client: TestClient, migrated_engine: Engine
) -> None:
    plan(migrated_engine, "2026-11-04")
    page = client.get(f"/macros/semaine/{MONDAY.isoformat()}", headers=PAGE).text
    assert "Rien de saisi cette semaine." in page
    data = client.get(f"/api/macros/semaine/{MONDAY.isoformat()}?nutriment=energy").json()
    assert data["series"][0]["values"] == [None] * 7
    assert data["series"][1]["values"] == [None, None, 2200.0, 2200.0, 2200.0, 2200.0, 2200.0]


@pytest.mark.parametrize(
    "path",
    [
        f"/api/macros/jour/{MONDAY.isoformat()}",
        f"/api/macros/semaine/{MONDAY.isoformat()}?nutriment=fat",
    ],
)
def test_api_endpoints_check_origin_and_are_not_cached(client: TestClient, path: str) -> None:
    assert client.get(path, headers=EVIL).status_code == 403
    ok = client.get(path, headers={"origin": "http://testserver"})
    assert ok.status_code == 200 and ok.headers["cache-control"] == "no-store"
