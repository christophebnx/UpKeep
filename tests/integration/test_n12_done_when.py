"""N12 « Done when » (docs/roadmap.md): on a partly eaten week each bar shows the eaten amount, the
planned amount and the percentage matching the sums of the day pages, and a nutrient past its target
shows above 100 %. Through the app (TestClient, fixed clock Tuesday 2026-11-03, paired device)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from test_n11_done_when import run_of_300_kcal

from upkeep.services import food_log, nutrition_plans
from upkeep.services.food_log import QuickInput
from upkeep.services.nutrition_days import nutrition_days_in
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import db

USER = 1
PAGE = {"accept": "text/html"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
MONDAY = date(2026, 11, 2)
MACROS = ("Énergie", "Protéines", "Glucides", "Lipides")


def flat(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html).replace("\u202f", "")
    return re.sub(r"\s+", " ", text)


def plain(texts: list[str | None]) -> list[str | None]:
    return [None if item is None else item.replace("\u202f", "").replace("\u00a0", " ") for item in texts]


def plan(engine: Engine, start: str = "2026-10-01", end: str | None = None, **targets: str) -> None:
    nutrition_plans.create(engine, USER, PlanForm(None, start, end, targets), NOW)


def quick(engine: Engine, day: date, energy: str, **others: str) -> None:
    item = QuickInput("lunch", None, {"energy": energy, **others})
    food_log.add_quick(engine, USER, day, item, NOW, TODAY)


def url(monday: date = MONDAY) -> str:
    return f"/api/macros/semaine/{monday.isoformat()}/avancement"


def section(client: TestClient, monday: date = MONDAY) -> str:
    """The « Avancement de la semaine » markup; empty when absent."""
    page = client.get(f"/macros/semaine/{monday.isoformat()}", headers=PAGE)
    assert page.status_code == 200
    found = re.search(r'<section[^>]*id="avancement-semaine".*?</section>', page.text, re.S)
    return "" if found is None else found.group(0)


def rows(html: str) -> dict[str, str]:
    """The text rows of the section by macro label."""
    items = [flat(item) for item in re.findall(r'<li class="plan-row">.*?</li>', html, re.S)]
    return {label: item.strip() for item in items for label in MACROS if item.strip().startswith(label)}


def table(html: str) -> list[list[str]]:
    """The header and macro rows; the « Maintenance » row (N13) is left out."""
    lines = [
        [flat(cell).strip() for cell in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", line, re.S)]
        for line in re.findall(r"<tr>(.*?)</tr>", html, re.S)
    ]
    return [line for line in lines if line[0] != "Maintenance"]


def day_page_sums(client: TestClient) -> dict[str, tuple[int, int]]:
    """Per macro, the eaten and target sums read on the seven « Macros » day pages."""
    sums = {label: [0, 0] for label in MACROS}
    for offset in range(7):
        page = client.get(f"/macros/{(MONDAY + timedelta(days=offset)).isoformat()}", headers=PAGE).text
        for item in re.findall(r'<li class="plan-row" data-state.*?</li>', page, re.S):
            label = next(name for name in MACROS if flat(item).strip().startswith(name))
            found = re.search(r"(\d+|—) / [≤≥]? ?(\d+)", flat(item))
            assert found is not None, item
            sums[label][0] += 0 if found.group(1) == "—" else int(found.group(1))
            sums[label][1] += int(found.group(2))
    return {label: (eaten, target) for label, (eaten, target) in sums.items()}


@pytest.fixture
def partly_eaten(migrated_engine: Engine) -> Engine:
    """Plan of four targets all week. Monday 2400 kcal with a 300 kcal session, Tuesday 1800."""
    plan(migrated_engine, energy="2000", protein="150", carbohydrate="200", fat="70")
    run_of_300_kcal(migrated_engine, MONDAY)
    quick(migrated_engine, MONDAY, "2400", protein="120", carbohydrate="250", fat="90")
    quick(migrated_engine, TODAY, "1800", protein="100", carbohydrate="150", fat="60")
    return migrated_engine


def test_bars_texts_rows_and_table_equal_the_sums_of_the_day_pages(
    client: TestClient, partly_eaten: Engine
) -> None:
    sums = day_page_sums(client)
    assert sums["Énergie"] == (4200, 14300) and sums["Protéines"] == (220, 1050)
    eaten, marks, _, _ = client.get(url()).json()["series"]
    html = section(client)
    shown_rows, shown_table = rows(html), table(html)
    for index, label in enumerate(MACROS):
        eaten_sum, target_sum = sums[label]
        unit = "kcal" if index == 0 else "g"
        whole = int(eaten_sum * 100 / target_sum + 0.5)
        text = f"{eaten_sum} / {target_sum} {unit} · {whole} %"
        assert plain(eaten["texts"])[index] == text
        assert eaten["values"][index] == int(eaten_sum * 1000 / target_sum + 0.5) / 10
        assert text in shown_rows[label]
        assert shown_table[index + 1][:4] == [
            label,
            f"{eaten_sum} {unit}",
            f"{target_sum} {unit}",
            f"{whole} %",
        ]
    assert marks["values"] == [100.0] * 4


def test_the_json_shape_and_the_ended_days_marker(client: TestClient, partly_eaten: Engine) -> None:
    response = client.get(url())
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["index_axis"] == "y" and data["zero"] is True and data["axis"] == "% de la cible"
    assert data["labels"] == list(MACROS)
    eaten, target, expected, maintenance = data["series"]
    assert [item["kind"] for item in data["series"]] == ["bars", "target", "points", "points"]
    labels = [item["label"] for item in data["series"]]
    assert labels == ["Mangé", "Cible de la semaine", "Prévu à ce jour", "Maintenance"]
    assert maintenance["values"][0] is not None and maintenance["values"][1:] == [None] * 3
    assert eaten["values"] == [29.4, 21.0, 28.6, 30.6] and target["values"] == [100.0] * 4
    # Today is open: only Monday (2300 of 14300) has ended.
    assert expected["values"] == [16.1, 14.3, 14.3, 14.3]
    assert plain(expected["texts"])[0] == "2300 kcal · 16 %"
    html = flat(section(client))
    assert "Prévu à ce jour : 2300 kcal · 16 %" in html and "À ce jour" in html
    assert "Le petit carré" in html and "les jours à venir sont comptés sans exercice" in html

    food_log.set_complete(partly_eaten, USER, TODAY, True, NOW, TODAY)
    moved = client.get(url()).json()["series"][2]
    assert moved["values"] == [30.1, 28.6, 28.6, 28.6]
    assert plain(moved["texts"])[0] == "4300 kcal · 30 %"
    assert [line[4] for line in table(section(client))[1:]] == ["30 %", "29 %", "29 %", "29 %"]


def test_a_nutrient_past_its_target_shows_above_100_percent(
    client: TestClient, migrated_engine: Engine
) -> None:
    plan(migrated_engine, energy="2000", protein="30")
    quick(migrated_engine, MONDAY, "1000", protein="200")
    quick(migrated_engine, TODAY, "1000", protein="100")
    eaten = client.get(url()).json()["series"][0]
    assert eaten["values"][1] == 142.9 and plain(eaten["texts"])[1] == "300 / 210 g · 143 %"
    assert "300 / 210 g · 143 %" in rows(section(client))["Protéines"]
    assert table(section(client))[2][3] == "143 %"


def test_macros_without_target_have_no_bar_marker_or_figures(
    client: TestClient, migrated_engine: Engine
) -> None:
    plan(migrated_engine, energy="2000")
    quick(migrated_engine, MONDAY, "1000", fat="40")
    for series in client.get(url()).json()["series"]:
        assert series["values"][1:] == [None] * 3
    html = section(client)
    assert rows(html)["Lipides"] == "Lipides Pas de cible"
    assert table(html)[4] == ["Lipides", "—", "—", "—", "—"]


def test_no_marker_when_no_planned_day_has_ended(client: TestClient, migrated_engine: Engine) -> None:
    plan(migrated_engine, start=TODAY.isoformat(), energy="2000")
    quick(migrated_engine, TODAY, "500")
    assert [item["kind"] for item in client.get(url()).json()["series"]] == ["bars", "target"]
    html = flat(section(client))
    assert "Prévu à ce jour" not in html and "À ce jour" not in html and "petit carré" not in html
    assert "Cible de la semaine : 6 jours avec plan" in html and "Sans plan, non comptés : lun." in html


@pytest.mark.parametrize("monday", [MONDAY - timedelta(days=7), MONDAY + timedelta(days=7)])
def test_past_and_future_weeks_have_no_marker(
    client: TestClient, migrated_engine: Engine, monday: date
) -> None:
    plan(migrated_engine, energy="2000")
    assert [item["kind"] for item in client.get(url(monday)).json()["series"]] == ["bars", "target"]
    html = flat(section(client, monday))
    # A plan and nothing eaten is a full section of 0 % bars (D-415).
    assert "0 / 14000 kcal · 0 %" in html and "data-chart-src" in section(client, monday)
    assert "Prévu à ce jour" not in html and "À ce jour" not in html
    assert "les jours à venir" not in html
    assert client.get(url(monday)).json()["series"][0]["values"][0] == 0.0


def test_a_day_without_plan_is_left_out_of_both_sums_and_named(
    client: TestClient, migrated_engine: Engine
) -> None:
    plan(migrated_engine, start=TODAY.isoformat(), end="2026-11-03", energy="2000", protein="100")
    quick(migrated_engine, MONDAY, "3000", protein="200")
    quick(migrated_engine, TODAY, "500", protein="20")
    eaten = client.get(url()).json()["series"][0]
    assert plain(eaten["texts"])[:2] == ["500 / 2000 kcal · 25 %", "20 / 100 g · 20 %"]
    html = flat(section(client))
    assert "Cible de la semaine : 1 jour avec plan" in html
    assert "Sans plan, non comptés : lun., mer., jeu., ven., sam., dim." in html


def test_a_macro_planned_on_fewer_days_says_how_many(client: TestClient, migrated_engine: Engine) -> None:
    plan(migrated_engine, start="2026-10-01", end="2026-11-02", energy="2000", protein="100")
    plan(migrated_engine, start="2026-11-03", energy="2000")
    quick(migrated_engine, MONDAY, "1000", protein="50")
    shown = rows(section(client))
    assert "Cible sur 1 jour" in shown["Protéines"] and "50 / 100 g · 50 %" in shown["Protéines"]
    assert "Cible sur" not in shown["Énergie"]


def test_states_without_plan_and_without_data(client: TestClient, migrated_engine: Engine) -> None:
    assert section(client) == ""
    assert all(value is None for value in client.get(url()).json()["series"][0]["values"])
    quick(migrated_engine, MONDAY, "1800")
    html = section(client)
    assert "Aucun plan ne couvre cette semaine." in html
    assert "canvas" not in html and "<table" not in html and "plan-row" not in html


@pytest.mark.parametrize("day", ["xx", "2026-13-01", "2026-11-03", "9999-12-27", "0000-01-01", "20261102x"])
def test_progress_json_404(client: TestClient, day: str) -> None:
    assert client.get(f"/api/macros/semaine/{day}/avancement").status_code == 404


def test_progress_json_origin_method_and_calendar_ends(client: TestClient) -> None:
    assert client.get(url(), headers={"origin": "http://evil.example"}).status_code == 403
    assert client.post(url(), json={}).status_code == 405
    for monday in ("0001-01-01", "9999-12-20"):
        assert client.get(f"/api/macros/semaine/{monday}/avancement").status_code == 200
        assert client.get(f"/macros/semaine/{monday}", headers=PAGE).status_code == 200


def test_the_section_sits_between_the_balance_and_the_energy_total(
    client: TestClient, partly_eaten: Engine
) -> None:
    page = client.get(f"/macros/semaine/{MONDAY}", headers=PAGE).text
    order = [page.index(f'id="{name}"') for name in ("bilan-semaine", "avancement-semaine", "macro-energy")]
    assert order == sorted(order)


def test_an_empty_day_of_a_planned_week_is_not_partial(client: TestClient, migrated_engine: Engine) -> None:
    plan(migrated_engine, energy="2000", protein="150", carbohydrate="200", fat="70")
    with db.read_transaction(migrated_engine) as connection:
        found = nutrition_days_in(connection, USER, MONDAY, MONDAY + timedelta(days=6))
    for day in found.values():
        assert day.totals.entry_count == 0 and len(day.judgements) == 4
        assert not any(judged.partial for judged in day.judgements)
    assert "partiel" not in section(client)
