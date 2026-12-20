"""N10 « Done when » (docs/roadmap.md): the switch reaches the three views in one tap, week and month
navigate and open a day, and their totals and averages equal the day view and the Macros week."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.services import food_log, nutrition_plans
from upkeep.services.food_log import QuickInput
from upkeep.services.nutrition_days import nutrition_days_in
from upkeep.services.nutrition_plans import PlanForm

USER = 1
PAGE = {"accept": "text/html"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
MONDAY = date(2026, 10, 26)
PLAN_START = "2026-10-27"  # the Monday has no plan


def flat(html: str) -> str:
    main = html.split("<main", 1)[-1]
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", main))
    return text.replace("\u00a0", " ").replace("\u202f", " ")


def hrefs(html: str) -> set[str]:
    return set(re.findall(r'href="([^"]+)"', html))


def quick(engine: Engine, day: date, **nutrients: str | None) -> None:
    food_log.add_quick(engine, USER, day, QuickInput("lunch", None, nutrients), NOW, TODAY)


@pytest.fixture
def filled(migrated_engine: Engine) -> Engine:
    """Mon: 1800 no plan; Tue 2000, Wed 2100 (+protein), Thu 1500 not complete, Fri 1700 energy only
    (protein unknown: partial); Sat, Sun empty. Plan from Tuesday."""
    form = PlanForm(None, PLAN_START, None, {"energy": "2200", "protein": "150"})
    nutrition_plans.create(migrated_engine, USER, form, NOW)
    quick(migrated_engine, MONDAY, energy="1800", protein="90")
    quick(migrated_engine, MONDAY + timedelta(days=1), energy="2000", protein="100")
    quick(migrated_engine, MONDAY + timedelta(days=2), energy="2100", protein="110")
    quick(migrated_engine, MONDAY + timedelta(days=3), energy="1500", protein="80")
    quick(migrated_engine, MONDAY + timedelta(days=4), energy="1700")
    for offset in (0, 1, 2, 4):
        food_log.set_complete(migrated_engine, USER, MONDAY + timedelta(days=offset), True, NOW, TODAY)
    return migrated_engine


def test_the_switch_reaches_the_three_views_in_one_tap(client: TestClient) -> None:
    day = hrefs(client.get("/nutrition/2026-12-16", headers=PAGE).text)
    assert {"/nutrition/semaine/2026-12-14", "/nutrition/mois/2026-12"} <= day
    week = hrefs(client.get("/nutrition/semaine/2026-12-14", headers=PAGE).text)
    assert "/nutrition/2026-12-14" in week and "/nutrition/mois/2026-12" in week
    month = hrefs(client.get("/nutrition/mois/2026-12", headers=PAGE).text)
    assert "/nutrition/2026-12-01" in month and "/nutrition/semaine/2026-12-28" not in month
    assert "/nutrition/semaine/2026-11-30" in month
    # Today's month and week anchor on today.
    this_week = client.get("/nutrition/semaine", headers=PAGE).text
    assert 'href="/nutrition/2026-11-03"' in this_week and 'href="/nutrition/mois/2026-11"' in this_week


def test_week_and_month_navigate_and_open_every_day(client: TestClient) -> None:
    week = client.get("/nutrition/semaine/2026-12-28", headers=PAGE).text
    for offset in range(7):
        assert f'href="/nutrition/{date(2026, 12, 28) + timedelta(days=offset)}"' in week
    assert "/nutrition/semaine/2026-12-21" in week and "/nutrition/semaine/2027-01-04" in week
    month = client.get("/nutrition/mois/2026-02", headers=PAGE).text
    assert len(set(re.findall(r'href="/nutrition/2026-02-\d\d"', month))) == 28
    assert "/nutrition/2026-01-31" not in month and "/nutrition/2026-03-01" not in month
    assert "/nutrition/mois/2026-01" in month and "/nutrition/mois/2026-03" in month
    for path in re.findall(r'href="(/nutrition/2026-02-\d\d)"', month)[:3]:
        assert client.get(path, headers=PAGE).status_code == 200


def test_week_totals_and_average_equal_the_macros_week(client: TestClient, filled: Engine) -> None:
    week = flat(client.get(f"/nutrition/semaine/{MONDAY}", headers=PAGE).text)
    macros = flat(client.get(f"/macros/semaine/{MONDAY}", headers=PAGE).text)
    # Counted energy days: Tue to Fri (Monday has no plan): 7 300 / 8 800 over 4 days.
    assert "7 300 / 8 800 kcal" in week and "7 300 / 8 800 kcal" in macros
    assert "Moyenne par jour 1 825 / 2 200 kcal" in week
    assert "Restant : 375 kcal" in week
    for line in re.findall(r"Total (\d[\d ]* / \d[\d ]* \w+)", week):
        assert line in macros
    assert "partiel" in week
    assert "Sans saisie" in week and "sam." in week


def test_each_day_row_equals_the_day_view(client: TestClient, filled: Engine) -> None:
    week = flat(client.get(f"/nutrition/semaine/{MONDAY}", headers=PAGE).text)
    for offset, planned in ((0, False), (1, True), (2, True), (3, True)):
        day = MONDAY + timedelta(days=offset)
        view = flat(client.get(f"/nutrition/{day}", headers=PAGE).text)
        eaten = {0: "1 800", 1: "2 000", 2: "2 100", 3: "1 500"}[offset]
        assert eaten in view
        if planned:
            assert f"{eaten} / 2 200 kcal" in view and f"{eaten} / 2 200 kcal" in week
        else:
            assert "/ 2 200" not in view and f"{eaten} kcal" in week
    assert "non terminée" in week and "sans saisie" in week and "terminée" in week


def test_month_total_equals_an_independent_sum(client: TestClient, filled: Engine) -> None:
    quick(filled, date(2026, 10, 30), energy="900", protein="20")  # a second entry on Friday
    quick(filled, date(2026, 11, 2), energy="5000")  # next month: outside October
    first, last = date(2026, 10, 1), date(2026, 10, 31)
    with filled.connect() as connection:
        found = nutrition_days_in(connection, USER, first, last)
    counted = [day for day in found.values() if day.totals.entry_count and day.plan is not None]
    eaten = sum(day.totals.amounts.values["energy"] for day in counted)
    target = sum(next(j.target for j in day.judgements if j.key == "energy") for day in counted)
    assert len(counted) == 4 and eaten == 7300 + 900
    html = flat(client.get("/nutrition/mois/2026-10", headers=PAGE).text)
    assert f"{eaten:,}".replace(",", " ") + " / " + f"{target:,}".replace(",", " ") + " kcal" in html
    average = f"{round(eaten / 4):,}".replace(",", " ")
    assert f"Moyenne par jour {average} / 2 200 kcal" in html
    macros = flat(client.get(f"/macros/semaine/{MONDAY}", headers=PAGE).text)
    assert "8 200 / 8 800 kcal" in macros


def test_month_boundaries_belong_to_their_month(client: TestClient, filled: Engine) -> None:
    quick(filled, date(2026, 10, 31), energy="1000", protein="10")
    quick(filled, date(2026, 11, 1), energy="1200", protein="10")
    october = flat(client.get("/nutrition/mois/2026-10", headers=PAGE).text)
    november = flat(client.get("/nutrition/mois/2026-11", headers=PAGE).text)
    assert "sam. 31/10 : 1 000 kcal" in october and "dim. 01/11" not in october
    assert "dim. 01/11 : 1 200 kcal" in november and "sam. 31/10" not in november
    html = client.get("/nutrition/mois/2026-11", headers=PAGE).text
    assert (
        html.count('class="month-grid__blank"') == 12
    )  # Nov 2026 starts a Sunday, 30 days: 6 leading + 6 trailing


def test_a_month_without_a_plan_or_entries_and_calendar_edges(client: TestClient) -> None:
    assert client.get("/nutrition/mois/0001-01", headers=PAGE).status_code == 200
    first = client.get("/nutrition/mois/0001-01", headers=PAGE).text
    assert "/nutrition/mois/0000" not in first and "/nutrition/mois/0001-02" in first
    last = client.get("/nutrition/mois/9999-12", headers=PAGE).text
    assert "/nutrition/mois/9999-11" in last and "/nutrition/mois/10000" not in last
    assert client.get("/nutrition/mois/0000-12", headers=PAGE).status_code == 404
    assert client.get("/nutrition/semaine/9999-12-27", headers=PAGE).status_code == 404
    assert client.get("/nutrition/semaine/0001-01-01", headers=PAGE).status_code == 200
    assert (
        client.get("/nutrition/semaine/0001-01-03", headers=PAGE, follow_redirects=False).status_code == 303
    )
