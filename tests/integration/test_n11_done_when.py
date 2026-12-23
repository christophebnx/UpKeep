"""N11 « Done when » (docs/roadmap.md): a week with one day in surplus and others in deficit shows the
bars and a cumulative line ending at the week's net balance, and the figures match the day pages.
Through the app (TestClient, fixed clock 2026-11-03, paired device)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.services import body, energy, exercises, food_log, nutrition_plans, sessions
from upkeep.services.body import MeasurementForm
from upkeep.services.exercises import ExerciseForm
from upkeep.services.food_log import QuickInput
from upkeep.services.nutrition_plans import PlanForm

USER = 1
PAGE = {"accept": "text/html"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
MONDAY = date(2026, 10, 26)
MINUS = "\u2212"
CHART = f"/api/macros/semaine/{MONDAY.isoformat()}/bilan"


def flat(html: str) -> str:
    main = html.split("<main", 1)[-1]
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", main))
    return text.replace("\u00a0", " ").replace("\u202f", "")


def section(html: str) -> str:
    """The « Bilan de la semaine » section, as text."""
    found = re.search(r'<section[^>]*id="bilan-semaine".*?</section>', html, re.S)
    assert found is not None
    return flat("<main" + found.group(0))


def plain(texts: list[str | None]) -> list[str | None]:
    return [None if item is None else item.replace("\u202f", "") for item in texts]


def quick(engine: Engine, offset: int, kcal: int) -> None:
    item = QuickInput("lunch", None, {"energy": str(kcal)})
    food_log.add_quick(engine, USER, MONDAY + timedelta(days=offset), item, NOW, TODAY)


def complete(engine: Engine, *offsets: int) -> None:
    for offset in offsets:
        food_log.set_complete(engine, USER, MONDAY + timedelta(days=offset), True, NOW, TODAY)


def run_of_300_kcal(engine: Engine, day: date) -> None:
    """A closed session on `day` whose net exercise energy is 300 kcal (measured 393, D-172)."""
    for metric, value in (("body.weight", "100"), ("body.body_fat", "31")):
        form = MeasurementForm(value, "2026-10-20")
        body.create(engine, USER, metric, form, TODAY.isoformat(), NOW)
    course = exercises.create(engine, USER, ExerciseForm("Course", "cardio", "gym", energy_method="per_km"))
    start = datetime(day.year, day.month, day.day, 17, tzinfo=UTC)
    session_id = sessions.start(engine, USER, None, "gym", start, UTC)
    row = sessions.pick(engine, USER, session_id, None, course).block
    assert row is not None
    values = {"duration": "60:00", "distance": "8"}
    sessions.confirm_set(engine, USER, session_id, row.id, "work", values, start)
    sessions.close(engine, USER, session_id, start + timedelta(hours=1))
    energy.save_measured_energy(engine, USER, session_id, "393", "device")


@pytest.fixture
def week(migrated_engine: Engine) -> Engine:
    """Plan 2000 kcal. Mon 2600, Tue 1700 (not complete), Wed nothing, Thu 1800, Fri 1900."""
    form = PlanForm(None, "2026-10-01", None, {"energy": "2000"})
    nutrition_plans.create(migrated_engine, USER, form, NOW)
    for offset, kcal in ((0, 2600), (1, 1700), (3, 1800), (4, 1900)):
        quick(migrated_engine, offset, kcal)
    complete(migrated_engine, 0, 3, 4)
    return migrated_engine


def test_the_chart_shows_the_bars_and_a_line_ending_at_the_net_balance(
    client: TestClient, week: Engine
) -> None:
    response = client.get(CHART)
    assert response.status_code == 200
    data = response.json()
    bars, line = data["series"]
    assert (bars["kind"], line["kind"]) == ("bars", "line")
    assert bars["values"] == [600.0, -300.0, None, -200.0, -100.0, None, None]
    assert bars["open"] == [False, True, False, False, False, False, False]
    assert line["values"] == [600.0, 300.0, None, 100.0, 0.0, None, None]
    assert line["gaps"] is True and "gaps" not in bars
    assert plain(bars["texts"]) == ["+600", f"{MINUS}300", None, f"{MINUS}200", f"{MINUS}100", None, None]
    assert plain(line["texts"]) == ["+600", "+300", None, "+100", "0", None, None]
    assert data["zero"] is True and data["index_axis"] == "x" and data["axis"] == "Écart à la cible"
    assert data["labels"] == ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
    assert data["titles"][1] == "mar. 27/10 · non terminée" and data["titles"][0] == "lun. 26/10"
    text = section(client.get(f"/macros/semaine/{MONDAY}", headers=PAGE).text)
    assert "Semaine : restant 0 kcal (écart 0 kcal)" in text
    assert "Par jour compté : restant 0 kcal (écart 0 kcal)" in text
    assert "Sur 4 jours avec saisie et cible · 1 journée non terminée" in text
    assert "Sans saisie : mer., sam., dim." in text
    assert "Écart du jour, journée non terminée" in text and "Cumul depuis lundi" in text


def test_a_week_ending_below_the_target_reads_as_remaining(client: TestClient, week: Engine) -> None:
    quick(week, 2, 1600)  # Wednesday: -400
    line = client.get(CHART).json()["series"][1]
    assert line["values"] == [600.0, 300.0, -100.0, -300.0, -400.0, None, None]
    page = client.get(f"/macros/semaine/{MONDAY}", headers=PAGE).text
    assert page.index('id="bilan-semaine"') < page.index('id="macro-energy"')
    text = section(page)
    assert f"Semaine : restant 400 kcal (écart {MINUS}400 kcal)" in text
    assert f"Par jour compté : restant 80 kcal (écart {MINUS}80 kcal)" in text
    # The energy total below ends on the same difference.
    assert "Restant : 400 kcal" in flat(page)


def test_the_figures_match_the_day_pages_with_a_raised_target(client: TestClient, week: Engine) -> None:
    run_of_300_kcal(week, MONDAY + timedelta(days=4))  # Friday: target 2300, eaten 1900
    bars, line = client.get(CHART).json()["series"]
    assert bars["values"] == [600.0, -300.0, None, -200.0, -400.0, None, None]
    assert line["values"][4] == -300.0
    for offset, gap in enumerate(bars["values"]):
        day = flat(client.get(f"/macros/{MONDAY + timedelta(days=offset)}", headers=PAGE).text)
        if gap is None:
            assert "Rien de saisi ce jour." in day
        elif gap > 0:
            assert f"Dépassé de {int(gap)} kcal" in day
        else:
            assert f"Restant : {int(-gap)} kcal" in day
    text = section(client.get(f"/macros/semaine/{MONDAY}", headers=PAGE).text)
    assert f"Semaine : restant 300 kcal (écart {MINUS}300 kcal)" in text
    assert f"ven. 30/10 {MINUS}400 {MINUS}300 terminée" in text
    assert "mer. 28/10 — — sans saisie" in text
    assert f"mar. 27/10 {MINUS}300 +300 non terminée" in text
