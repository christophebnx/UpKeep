"""The day log by week and month (N10, D-370 to D-376): routes, switch, totals equal to the Macros
week, month grid, empty states."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine

from upkeep.services import food_log, nutrition_plans
from upkeep.services.food_log import QuickInput
from upkeep.services.macros import month_macros
from upkeep.services.nutrition_plans import PlanForm

USER = 1
PAGE = {"accept": "text/html"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
SEP = "\u202f"
NBSP = "\u00a0"


def flat(html: str) -> str:
    main = html.split("<main", 1)[-1]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", main)).replace(NBSP, " ").replace(SEP, " ")


def quick(engine: Engine, day: date, energy: str, protein: str | None = "100") -> None:
    item = QuickInput("lunch", None, {"energy": energy, "protein": protein})
    food_log.add_quick(engine, USER, day, item, NOW, TODAY)


def plan(engine: Engine) -> None:
    form = PlanForm(None, "2026-10-01", None, {"energy": "2200", "protein": "150"})
    nutrition_plans.create(engine, USER, form, NOW)


@pytest.mark.parametrize(
    "path",
    ["/nutrition/semaine", "/nutrition/semaine/2026-11-02", "/nutrition/mois", "/nutrition/mois/2026-11"],
)
def test_routes_answer_and_are_not_shadowed(client: TestClient, path: str) -> None:
    response = client.get(path, headers=PAGE)
    assert response.status_code == 200
    assert "view-switch" in response.text


def test_week_and_month_pages_are_the_right_views(client: TestClient) -> None:
    assert "period-days" in client.get("/nutrition/semaine", headers=PAGE).text
    assert "month-grid" in client.get("/nutrition/mois", headers=PAGE).text


def test_non_monday_redirects_and_invalid_dates_are_404(client: TestClient) -> None:
    moved = client.get("/nutrition/semaine/2026-11-04", headers=PAGE, follow_redirects=False)
    assert moved.status_code == 303 and moved.headers["location"] == "/nutrition/semaine/2026-11-02"
    for path in (
        "/nutrition/semaine/nope",
        "/nutrition/mois/2026-13",
        "/nutrition/mois/2026-12-01",
        "/nutrition/semaine/9999-12-27",
    ):
        assert client.get(path, headers=PAGE).status_code == 404, path


def test_the_switch_links_the_three_views(client: TestClient) -> None:
    day = client.get("/nutrition/2026-11-04", headers=PAGE).text
    assert 'href="/nutrition/semaine/2026-11-02"' in day and 'href="/nutrition/mois/2026-11"' in day
    week = client.get("/nutrition/semaine/2026-11-02", headers=PAGE).text
    assert 'href="/nutrition/2026-11-03"' in week and 'href="/nutrition/mois/2026-11"' in week
    month = client.get("/nutrition/mois/2026-12", headers=PAGE).text
    assert 'href="/nutrition/2026-12-01"' in month and 'href="/nutrition/semaine/2026-11-30"' in month


def test_the_week_link_is_hidden_when_the_week_leaves_the_calendar(client: TestClient) -> None:
    response = client.get("/nutrition/mois/9999-12", headers=PAGE)
    assert response.status_code == 200
    assert "/nutrition/semaine/9999-12-27" not in response.text
    assert 'href="/nutrition/mois/9999-12"' not in response.text
    assert "view-switch__link" in response.text


def test_navigation_across_a_year_end(client: TestClient) -> None:
    html = client.get("/nutrition/mois/2026-12", headers=PAGE).text
    assert "/nutrition/mois/2026-11" in html and "/nutrition/mois/2027-01" in html
    html = client.get("/nutrition/semaine/2026-12-28", headers=PAGE).text
    assert "/nutrition/semaine/2026-12-21" in html and "/nutrition/semaine/2027-01-04" in html


def test_empty_week_and_month_show_the_muted_line_only(client: TestClient) -> None:
    week = client.get("/nutrition/semaine/2026-11-02", headers=PAGE).text
    assert "Rien de saisi cette semaine." in week and "Total et moyenne" not in week
    month = client.get("/nutrition/mois/2026-11", headers=PAGE).text
    assert "Rien de saisi ce mois-ci." in month and "Total et moyenne" not in month
    assert month.count('class="month-cell month-cell--empty"') == 30
    assert 'aria-current="date"' in month


def test_week_totals_equal_the_macros_week_and_average(client: TestClient, migrated_engine: Engine) -> None:
    plan(migrated_engine)
    for offset, energy in enumerate(("1800", "2000", "2100", "1500")):
        quick(migrated_engine, date(2026, 10, 26 + offset), energy)
    week = flat(client.get("/nutrition/semaine/2026-10-26", headers=PAGE).text)
    macros = flat(client.get("/macros/semaine/2026-10-26", headers=PAGE).text)
    assert "7 400 / 8 800 kcal" in week and "7 400 / 8 800 kcal" in macros
    assert "Moyenne par jour 1 850 / 2 200 kcal" in week
    assert "Restant : 350 kcal" in week
    assert "lun. 26/10" in week and "1 800 / 2 200 kcal" in week


def test_without_a_plan_totals_are_eaten_only(client: TestClient, migrated_engine: Engine) -> None:
    quick(migrated_engine, date(2026, 10, 26), "900", None)
    quick(migrated_engine, date(2026, 10, 27), "801", None)
    text = flat(client.get("/nutrition/semaine/2026-10-26", headers=PAGE).text)
    assert "Pas de cible" in text and "Sur 2 jours avec saisie" in text


def test_month_cells_and_total_match_the_service(client: TestClient, migrated_engine: Engine) -> None:
    plan(migrated_engine)
    for day in range(1, 6):
        quick(migrated_engine, date(2026, 10, day), str(1500 + day * 100))
    html = client.get("/nutrition/mois/2026-10", headers=PAGE).text
    assert 'href="/nutrition/2026-10-03"' in html
    assert "sam. 03/10 : 1 800 kcal, non terminée" in re.sub(r"\s+", " ", html).replace(NBSP, " ").replace(
        SEP, " "
    )
    month = month_macros(migrated_engine, USER, date(2026, 10, 1))
    total = month.totals["energy"].judgement
    assert total is not None and total.eaten == 9000
    assert "9 000 / 11 000 kcal" in flat(html)
    assert len(month.weeks) == 5 and month.previous_month == date(2026, 9, 1)


@pytest.mark.parametrize("path", ["/nutrition/mois/2026-10", "/nutrition/semaine/2026-10-26"])
def test_statement_count_does_not_grow_with_the_days(
    client: TestClient, migrated_engine: Engine, path: str
) -> None:
    plan(migrated_engine)

    def count() -> int:
        statements: list[str] = []

        def _count(*args: object) -> None:
            statements.append(str(args[2]))

        event.listen(migrated_engine, "before_cursor_execute", _count)
        try:
            assert client.get(path, headers=PAGE).status_code == 200
        finally:
            event.remove(migrated_engine, "before_cursor_execute", _count)
        return len(statements)

    empty = count()
    for day in range(1, 29):
        quick(migrated_engine, date(2026, 10, day), "1800")
    full = count()
    assert full <= empty + 2 and full < 40, (empty, full)


def test_a_write_to_the_period_paths_is_refused(client: TestClient) -> None:
    assert client.post("/nutrition/semaine/2026-11-02", json={}).status_code in (404, 405)
