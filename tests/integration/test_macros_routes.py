"""N7 routes: pages, chart JSON, refusals and the empty, partial and no-plan cases (N11 balance too)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.services import food_log, foods, nutrition_plans
from upkeep.services.food_log import EntryInput, QuickInput
from upkeep.services.foods import FoodForm
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import schema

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


# --- the week energy balance (N11)


def balance(client: TestClient, monday: str = MONDAY) -> str:
    """The « Bilan de la semaine » section of the week page; empty when absent."""
    page = client.get(f"/macros/semaine/{monday}", headers=PAGE).text
    found = re.search(r'<section[^>]*id="bilan-semaine".*?</section>', page, re.S)
    return "" if found is None else found.group(0).replace("\u202f", "").replace("\u00a0", " ")


@pytest.mark.parametrize("day", ["xx", "2026-13-01", "2026-11-04", "9999-12-27", "0000-01-01"])
def test_balance_json_404(client: TestClient, day: str) -> None:
    assert client.get(f"/api/macros/semaine/{day}/bilan").status_code == 404


def test_balance_json_headers_origin_and_calendar_ends(client: TestClient) -> None:
    path = f"/api/macros/semaine/{MONDAY}/bilan"
    ok = client.get(path, headers={"origin": "http://testserver"})
    assert ok.status_code == 200 and ok.headers["cache-control"] == "no-store"
    assert client.get(path, headers={"origin": "http://evil.example"}).status_code == 403
    assert client.post(path, json={}).status_code == 405
    for monday in ("0001-01-01", "9999-12-20"):
        bars, line = client.get(f"/api/macros/semaine/{monday}/bilan").json()["series"]
        assert bars["values"] == line["values"] == [None] * 7


def test_an_empty_week_has_no_balance_section(client: TestClient) -> None:
    assert balance(client) == ""


@pytest.mark.parametrize("case", ["entries_without_plan", "plan_without_entries"])
def test_a_week_without_counted_day_says_so_and_draws_no_balance(
    client: TestClient, migrated_engine: Engine, case: str
) -> None:
    if case == "entries_without_plan":
        quick(migrated_engine, MONDAY, energy="1800")
        reason = "Sans plan : lun."
    else:
        planned(migrated_engine)
        reason = "Sans saisie : lun., mar., mer., jeu., ven., sam., dim."
    section = balance(client)
    assert "Aucun jour avec saisie et cible d\u2019énergie cette semaine." in section and reason in section
    assert "canvas" not in section and "<table" not in section and 'class="macro-balance"' not in section
    bars = client.get(f"/api/macros/semaine/{MONDAY}/bilan").json()["series"][0]
    assert bars["values"] == [None] * 7 and bars["texts"] == [None] * 7


def test_one_counted_day_draws_the_balance_and_loads_the_scripts(
    client: TestClient, migrated_engine: Engine
) -> None:
    planned(migrated_engine)
    quick(migrated_engine, MONDAY, energy="3400")
    page = client.get(f"/macros/semaine/{MONDAY}", headers=PAGE).text
    assert "progress-chart.js" in page
    section = balance(client)
    assert f'data-chart-src="/api/macros/semaine/{MONDAY}/bilan"' in section
    assert "Semaine : dépassé de 1200 kcal (écart +1200 kcal)" in section
    assert section.count("<tr>") == 8  # header and seven days
    assert "partiel" not in section
    bars = client.get(f"/api/macros/semaine/{MONDAY}/bilan").json()["series"][0]
    assert bars["texts"][0] == "+1\u202f200"


def test_the_open_day_legend_appears_only_with_an_open_counted_day(
    client: TestClient, migrated_engine: Engine
) -> None:
    planned(migrated_engine)
    quick(migrated_engine, MONDAY, energy="1800")
    assert "Écart du jour, journée non terminée" in balance(client)
    food_log.set_complete(migrated_engine, USER, date.fromisoformat(MONDAY), True, NOW, TODAY)
    assert "Écart du jour, journée non terminée" not in balance(client)


def test_a_partial_energy_day_is_marked_in_the_balance_figures_and_table(
    client: TestClient, migrated_engine: Engine
) -> None:
    planned(migrated_engine)
    food = foods.create(migrated_engine, USER, FoodForm("Pain", "cooked", None, {"energy": "250"}), NOW)
    with migrated_engine.begin() as connection:  # a food with unknown energy (as an imported one)
        connection.execute(sa.update(schema.food).where(schema.food.c.id == food).values(energy=None))
    quick(migrated_engine, MONDAY, energy="1800")
    entry = EntryInput("lunch", food, grams="80")
    food_log.add_entries(migrated_engine, USER, date.fromisoformat(MONDAY), [entry], NOW, TODAY)
    section = balance(client)
    assert section.count('<span class="partial">partiel</span>') == 3  # week, average, the day row


def test_week_progress_section_and_chart(client: TestClient, migrated_engine: Engine) -> None:
    url = f"/api/macros/semaine/{MONDAY}/avancement"
    empty = client.get(f"/macros/semaine/{MONDAY}", headers=PAGE).text
    assert "avancement-semaine" not in empty
    planned(migrated_engine)
    quick(migrated_engine, MONDAY, energy="2200")
    page = client.get(f"/macros/semaine/{MONDAY}", headers=PAGE).text
    assert "Cible de la semaine : 7 jours avec plan" in page and url in page
    eaten, target, expected = client.get(url).json()["series"]
    assert eaten["texts"][0].endswith("14 %") and target["values"][0] == 100
    assert eaten["values"][2] is None and expected["kind"] == "points"
    assert client.get("/api/macros/semaine/2026-11-04/avancement").status_code == 404
