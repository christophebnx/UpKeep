"""Roadmap B1 « Done when », through the app (TestClient, paired device): unknown provenance,
trend next to the raw reading over 30 days with a gap, the brief's 100 kg / 31 % example, a
flagged goal pair, and the quick log with the last value prefilled."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from test_web_pages import assert_secure_page

from upkeep.domain import body
from upkeep.domain.indicators import Point
from upkeep.services import body as service
from upkeep.services import goals
from upkeep.services.body import MeasurementForm
from upkeep.services.goals import GoalForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
NBSP = chr(0xA0)
TODAY = "2026-11-03"
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)


def add(engine: Engine, key: str, value: str, day: str = TODAY) -> int:
    return service.create(engine, 1, key, MeasurementForm(value=value, measured_on=day), TODAY, NOW)


def test_unknown_provenance_is_accepted_and_shown(client: TestClient, migrated_engine: Engine) -> None:
    posted = client.post(
        "/corps/mesures",
        json={"metric_key": "body.body_fat", "value": "31", "measured_on": TODAY},
        headers=HTMX,
    )
    assert posted.status_code == 204
    with migrated_engine.connect() as connection:
        row = connection.execute(sa.select(schema.body_measurement)).one()
    assert (row.value, row.method, row.confidence) == (310, None, None)
    for path in ("/corps", "/corps/mesures"):
        html = assert_secure_page(client.get(path, headers=PAGE), 200) and client.get(path, headers=PAGE).text
        assert f"31{NBSP}%" in html and TEXT("provenance.unknown") in html
    refused = client.post(
        "/corps/mesures",
        json={
            "metric_key": "body.body_fat",
            "value": "31",
            "measured_on": TODAY,
            "method": "tape",
            "retour": "/corps",
        },
        headers=HTMX,
    )
    assert refused.status_code == 200 and "mesure-methode-inconnue-erreur" in refused.text
    with migrated_engine.connect() as connection:
        assert (
            connection.execute(sa.select(sa.func.count()).select_from(schema.body_measurement)).scalar_one()
            == 1
        )


def test_thirty_days_trend_beside_the_reading_with_a_gap(client: TestClient, migrated_engine: Engine) -> None:
    start = date.fromisoformat(TODAY) - timedelta(days=30)
    days = [start + timedelta(days=offset) for offset in range(31) if offset != 12]
    values = [100_000 - 100 * index for index in range(len(days))]
    for day, value in zip(days, values, strict=True):
        add(migrated_engine, "body.weight", f"{value / 1000:.1f}".replace(".", ","), day.isoformat())
    exact = body.trend([Point(day.isoformat(), value) for day, value in zip(days, values, strict=True)])[-1]
    expected = Point(exact.local_date, body.rounded_to_step(exact.value, 100))
    html = client.get("/corps", headers=PAGE).text
    shown = TEXT("body.trend", value=f"{expected.value / 1000:g}".replace(".", ",") + f"{NBSP}kg")
    assert f"{values[-1] / 1000:g}".replace(".", ",") + f"{NBSP}kg" in html
    assert shown in html
    chart = client.get("/api/corps/graphique?metrique=body.weight").json()
    assert len(chart["labels"]) == 30
    assert [item["kind"] for item in chart["series"]] == ["points", "line"]
    assert None not in chart["series"][1]["values"] and None not in chart["series"][0]["values"]


def test_brief_example_is_coherent(client: TestClient, migrated_engine: Engine) -> None:
    add(migrated_engine, "body.weight", "100")
    add(migrated_engine, "body.body_fat", "31")
    goals.create(migrated_engine, 1, "body.weight", GoalForm(target="85"), TODAY, NOW)
    goals.create(migrated_engine, 1, "body.body_fat", GoalForm(target="20"), TODAY, NOW)
    html = client.get("/corps", headers=PAGE).text
    for expected in (
        f"69{NBSP}kg",
        f"68{NBSP}kg",
        TEXT("body.coherence.change_loss", weight=f"15{NBSP}kg", fat=f"14{NBSP}kg"),
        TEXT("body.coherence.tag.coherent"),
        TEXT("body.coherence.coherent"),
    ):
        assert expected in html, expected


def test_too_fast_lean_gain_is_flagged_with_its_reason(client: TestClient, migrated_engine: Engine) -> None:
    add(migrated_engine, "body.weight", "100")
    add(migrated_engine, "body.body_fat", "31")
    goals.create(migrated_engine, 1, "body.weight", GoalForm(target="85", deadline="2027-02-03"), TODAY, NOW)
    goals.create(migrated_engine, 1, "body.body_fat", GoalForm(target="12"), TODAY, NOW)
    html = client.get("/corps", headers=PAGE).text
    assert TEXT("body.coherence.tag.flag") in html
    assert f"0,5{NBSP}kg par mois" in html and "au-delà du rythme plausible" in html


def test_quick_log_prefilled_with_steppers(client: TestClient, migrated_engine: Engine) -> None:
    add(migrated_engine, "body.weight", "99,4", "2026-11-02")
    page = client.get("/corps", headers=PAGE).text
    assert 'id="corps-poids"' in page and 'value="99,4"' in page
    stepped = client.get("/corps/saisie?metrique=body.weight&value=99,4&pas=down", headers=HTMX)
    assert 'value="99,3"' in stepped.text
    saved = client.post(
        "/corps/mesures",
        json={"metric_key": "body.weight", "value": "99,3", "measured_on": TODAY},
        headers=HTMX,
    )
    assert saved.status_code == 204
    with migrated_engine.connect() as connection:
        values = connection.execute(sa.select(schema.body_measurement.c.value).order_by("id")).scalars().all()
    assert values == [99_400, 99_300]
