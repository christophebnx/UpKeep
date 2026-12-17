"""E1 done-when through the pages: basal formula shown, a run's gross and net, the measured
override with its source, the training day's target above a rest day's by the net exercise."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.services import body, exercises, nutrition_plans, sessions
from upkeep.services.body import MeasurementForm
from upkeep.services.exercises import ExerciseForm
from upkeep.services.nutrition_plans import PlanForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
USER = 1
HTMX = {"hx-request": "true"}
PAGE = {"accept": "text/html"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
RUN_DAY = "2026-11-02"
REST_DAY = "2026-11-01"
START = datetime(2026, 11, 2, 17, 0, 0, tzinfo=UTC)


def _reading(engine: Engine, metric: str, value: str, day: str) -> None:
    body.create(engine, USER, metric, MeasurementForm(value, day), "2026-11-03", NOW)


def _run(engine: Engine) -> int:
    course = exercises.create(engine, USER, ExerciseForm("Course", "cardio", "gym", energy_method="per_km"))
    session_id = sessions.start(engine, USER, None, "gym", START, UTC)
    row = sessions.pick(engine, USER, session_id, None, course).block
    assert row is not None
    sessions.confirm_set(
        engine, USER, session_id, row.id, "work", {"duration": "60:00", "distance": "8"}, START
    )
    sessions.close(engine, USER, session_id, START + timedelta(hours=1))
    return session_id


def _setup(engine: Engine, *, body_fat: bool = True) -> int:
    _reading(engine, "body.weight", "100", "2026-10-30")
    if body_fat:
        _reading(engine, "body.body_fat", "31", "2026-10-30")
    plan = PlanForm(None, "2026-10-25", None, {"energy": "2200"})
    nutrition_plans.create(engine, USER, plan, NOW)
    return _run(engine)


def test_the_run_day_shows_gross_net_formula_and_a_higher_target(
    client: TestClient, migrated_engine: Engine
) -> None:
    _setup(migrated_engine)
    rest = client.get(f"/nutrition/{REST_DAY}", headers=PAGE).text
    run = client.get(f"/nutrition/{RUN_DAY}", headers=PAGE).text
    assert "Katch-McArdle" in run and "69" in run
    assert (
        "707" in run
        and "800" in run
        and "2907" in run.replace("\N{NO-BREAK SPACE}", "").replace("\u202f", "")
    )
    assert "2200" in rest.replace("\N{NO-BREAK SPACE}", "").replace("\u202f", "")
    assert "2907" not in rest.replace("\N{NO-BREAK SPACE}", "").replace("\u202f", "")
    assert "jour-energie" in run


def test_without_body_fat_the_panel_says_mifflin_or_asks_for_the_profile(
    client: TestClient, migrated_engine: Engine
) -> None:
    _setup(migrated_engine, body_fat=False)
    page = client.get(f"/nutrition/{RUN_DAY}", headers=PAGE).text
    assert "Katch-McArdle" not in page
    assert TEXT("energy.complete_profile") in page


def test_the_override_replaces_the_estimate_and_keeps_its_source(
    client: TestClient, migrated_engine: Engine
) -> None:
    session_id = _setup(migrated_engine)
    page = client.get(f"/seances/{session_id}", headers=PAGE)
    assert TEXT("energy.session_heading") in page.text
    saved = client.patch(
        f"/seances/{session_id}/energie", json={"measured_kcal": "650", "source": "device"}, headers=HTMX
    )
    assert saved.status_code == 200
    assert "557" in saved.text and TEXT("energy.source.device") in saved.text
    day = client.get(f"/nutrition/{RUN_DAY}", headers=PAGE).text
    assert "557" in day
    with migrated_engine.connect() as connection:
        row = connection.execute(sa.select(schema.session.c.measured_kcal, schema.session.c.source)).one()
    assert tuple(row) == (650, "device")
    refused = client.patch(
        f"/seances/{session_id}/energie", json={"measured_kcal": "6000", "source": "device"}, headers=HTMX
    )
    assert refused.status_code == 200 and 'aria-invalid="true"' in refused.text
    cleared = client.patch(
        f"/seances/{session_id}/energie", json={"measured_kcal": "", "source": ""}, headers=HTMX
    )
    assert "707" in cleared.text
    foreign = client.patch("/seances/999/energie", json={"measured_kcal": "650"}, headers=HTMX)
    assert foreign.status_code == 404


def test_the_exercise_form_saves_the_energy_fields(client: TestClient, migrated_engine: Engine) -> None:
    created = client.post(
        "/exercices",
        json={"name": "Vélo", "category": "cardio", "location": "gym", "energy_method": "met", "met": "8"},
        headers=HTMX,
    )
    assert created.status_code == 204
    with migrated_engine.connect() as connection:
        row = connection.execute(
            sa.select(schema.exercise.c.energy_method, schema.exercise.c.met_tenths)
        ).one()
    assert tuple(row) == ("met", 80)
    refused = client.post(
        "/exercices",
        json={"name": "Rame", "category": "cardio", "location": "gym", "energy_method": "met", "met": "0,5"},
        headers=HTMX,
    )
    assert refused.status_code == 200 and 'aria-invalid="true"' in refused.text
