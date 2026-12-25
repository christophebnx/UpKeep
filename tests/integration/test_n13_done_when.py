"""N13 (roadmap, design note 2026-12-25): the Macros pages and chart JSON against maintenance.
Through the app (TestClient, fixed clock Tuesday 2026-11-03, paired device)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.services import body, food_log, nutrition_plans, profile
from upkeep.services import macros as service
from upkeep.services.body import MeasurementForm
from upkeep.services.food_log import QuickInput
from upkeep.services.nutrition_plans import PlanForm

USER = 1
PAGE = {"accept": "text/html"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
MONDAY = date(2026, 11, 2)
WEEK = f"/macros/semaine/{MONDAY}"
API = f"/api/macros/semaine/{MONDAY}"


def weighed(engine: Engine, day: date = MONDAY) -> None:
    """A full profile and a weight from `day` on: every later day has a maintenance."""
    form = profile.ProfileForm("180", "1979-06-01", "male", "1,2")
    profile.save_profile(engine, USER, form, TODAY.isoformat())
    body.create(engine, USER, "body.weight", MeasurementForm("90", day.isoformat()), TODAY.isoformat(), NOW)


def plan(engine: Engine) -> None:
    form = PlanForm(None, "2026-10-01", None, {"energy": "2000"})
    nutrition_plans.create(engine, USER, form, NOW)


def quick(engine: Engine, day: date, energy: str) -> None:
    item = QuickInput("lunch", None, {"energy": energy})
    food_log.add_quick(engine, USER, day, item, NOW, TODAY)


def page(client: TestClient, path: str) -> str:
    response = client.get(path, headers=PAGE)
    assert response.status_code == 200
    return response.text.replace("\u202f", "").replace("\u00a0", " ")


def maintenance_of(engine: Engine, day: date) -> int:
    found = service.day_macros(engine, USER, day).day.expenditure
    assert found is not None
    return found


def test_without_weight_nothing_changes_but_the_missing_line(
    client: TestClient, migrated_engine: Engine
) -> None:
    plan(migrated_engine)
    quick(migrated_engine, MONDAY, "1800")
    kinds = {
        f"/api/macros/jour/{MONDAY}": ["bars", "target"],
        f"{API}?nutriment=energy": ["bars", "target"],
        f"{API}/avancement": ["bars", "target", "points"],
    }
    for path, expected in kinds.items():
        assert [item["kind"] for item in client.get(path).json()["series"]] == expected, path
    html = page(client, f"/macros/{MONDAY}")
    assert "Sans maintenance (poids ou profil manquant)" in html and "dépense totale" not in html
    week = page(client, WEEK)
    assert "Sans maintenance (poids ou profil manquant) : lun." in week
    assert "chart-switch" not in week and "donnees-maintenance" not in week


def test_day_chart_and_page(client: TestClient, migrated_engine: Engine) -> None:
    weighed(migrated_engine)
    plan(migrated_engine)
    quick(migrated_engine, MONDAY, "1800")
    kcal = maintenance_of(migrated_engine, MONDAY)
    series = client.get(f"/api/macros/jour/{MONDAY}").json()["series"]
    assert [item["kind"] for item in series] == ["bars", "target", "points", "points"]
    marker = series[3]
    assert marker["values"][0] == int(kcal * 1000 / 2000 + 0.5) / 10
    assert marker["values"][1:] == [None] * 3
    assert marker["texts"][0].replace("\u202f", "").startswith(f"1800 / {kcal}")
    html = page(client, f"/macros/{MONDAY}")
    assert f"Maintenance : {kcal} kcal · déficit de {kcal - 1800} kcal" in html
    assert "Le triangle marque la maintenance." in html
    journal = page(client, f"/nutrition/{MONDAY}")
    assert f"déficit de {kcal - 1800} kcal" in journal


def test_week_balance_chips_json_and_figures(client: TestClient, migrated_engine: Engine) -> None:
    weighed(migrated_engine)
    plan(migrated_engine)
    quick(migrated_engine, MONDAY, "1800")
    gap = 1800 - maintenance_of(migrated_engine, MONDAY)
    target = client.get(f"{API}/bilan")
    assert client.get(f"{API}/bilan?reference=cible").content == target.content
    assert client.get(f"{API}/bilan?reference=autre").status_code == 404
    data = client.get(f"{API}/bilan?reference=maintenance").json()
    assert data["axis"] == "Écart à la maintenance"
    assert data["series"][0]["values"] == [gap] + [None] * 6
    html = page(client, WEEK)
    assert f"Semaine : déficit de {-gap} kcal (bilan \u2212{-gap} kcal)" in html
    assert 'href="/macros/semaine/2026-11-02?reference=cible#bilan-semaine" aria-current="true"' in html
    assert f'data-chart-src="{API}/bilan"' in html and "donnees-maintenance" in html
    shown = page(client, f"{WEEK}?reference=maintenance")
    assert f'data-chart-src="{API}/bilan?reference=maintenance"' in shown


def test_only_maintenance_offered_without_a_plan(client: TestClient, migrated_engine: Engine) -> None:
    weighed(migrated_engine)
    quick(migrated_engine, MONDAY, "1800")
    html = page(client, f"{WEEK}?reference=cible")
    assert f'data-chart-src="{API}/bilan?reference=maintenance"' in html
    assert "chart-switch" not in html


def test_week_energy_and_progress_charts(client: TestClient, migrated_engine: Engine) -> None:
    weighed(migrated_engine)
    plan(migrated_engine)
    quick(migrated_engine, MONDAY, "1800")
    total = sum(maintenance_of(migrated_engine, MONDAY + timedelta(days=n)) for n in range(7))
    energy = client.get(f"{API}?nutriment=energy").json()["series"]
    assert [item["kind"] for item in energy] == ["bars", "target", "points", "points"]
    assert all(value is not None for value in energy[3]["values"])
    assert len(client.get(f"{API}?nutriment=protein").json()["series"]) == 1
    marker = client.get(f"{API}/avancement").json()["series"][3]
    assert marker["values"][0] == int(total * 1000 / 14000 + 0.5) / 10 > 100
    html = page(client, WEEK)
    assert f"Maintenance de la semaine : {total} kcal · mangé {int(1800 * 100 / total + 0.5)} %" in html
    assert "La cible d\u2019énergie et la maintenance incluent" in html


def test_a_planned_day_without_maintenance_removes_the_week_marker(
    client: TestClient, migrated_engine: Engine
) -> None:
    weighed(migrated_engine, TODAY)
    plan(migrated_engine)
    assert len(client.get(f"{API}/avancement").json()["series"]) == 3  # no maintenance slot
    assert "Sans maintenance (poids ou profil manquant) : lun." in page(client, WEEK)


@pytest.mark.parametrize("days", [1, 7, 31])
def test_the_statement_count_does_not_grow_with_the_range(migrated_engine: Engine, days: int) -> None:
    weighed(migrated_engine)
    statements: list[str] = []

    def record(*arguments: object) -> None:
        statements.append(str(arguments[2]))

    def count(last: int) -> int:
        statements.clear()
        with migrated_engine.connect() as connection:
            sa.event.listen(migrated_engine, "before_cursor_execute", record)
            service.nutrition_days_in(connection, USER, MONDAY, MONDAY + timedelta(days=last - 1))
            sa.event.remove(migrated_engine, "before_cursor_execute", record)
        return len(statements)

    assert count(days) == count(1)
