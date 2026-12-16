"""Milestone B1 edge cases: export of body measurements, JSON-only writes, soft delete effects,
lean-loss flag, first-ever measurement, stepper floor and string audit of the body templates."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.export_loader import read_csv_zip
from support.populated import populate

from upkeep.domain import export as rules
from upkeep.services import body as service
from upkeep.services import export, goals
from upkeep.services.body import MeasurementForm
from upkeep.services.goals import GoalForm
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
TODAY = "2026-11-03"
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
FORM = {"hx-request": "true", "content-type": "application/x-www-form-urlencoded"}


def add(engine: Engine, key: str, value: str, day: str = TODAY, **extra: str) -> int:
    return service.create(engine, 1, key, MeasurementForm(value=value, measured_on=day, **extra), TODAY, NOW)


def test_export_json_and_csv_include_body_measurements(migrated_engine: Engine) -> None:
    populate(migrated_engine)
    tables = rules.read_json(export.export(migrated_engine, "json", NOW, "2.0.0").data)[1]
    _, csv_tables = read_csv_zip(export.export(migrated_engine, "csv", NOW, "2.0.0").data)
    for rows in (tables["body_measurement"], csv_tables["body_measurement"]):
        assert len(rows) == 4
        fat = next(r for r in rows if r["metric_key"] == "body.body_fat")
        assert fat["value"] == 310 and fat["method"] is None and fat["confidence"] is None
        assert any(r["deleted_at"] for r in rows)
        assert any(r["method"] == "scale" and r["confidence"] == "high" for r in rows)


@pytest.mark.parametrize(
    ("method", "path"),
    [("POST", "/corps/mesures"), ("PATCH", "/corps/mesures/1"), ("DELETE", "/corps/mesures/1")],
)
def test_body_writes_are_json_only(
    client: TestClient, migrated_engine: Engine, method: str, path: str
) -> None:
    add(migrated_engine, "body.weight", "99")
    response = client.request(method, path, headers=FORM, content=b"value=1")
    assert response.status_code == 415 and response.json() == {"error": "unsupported_media_type"}
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.text("select value, deleted_at from body_measurement")).one() == (
            99_000,
            None,
        )


def test_soft_delete_leaves_trend_latest_and_coherence(client: TestClient, migrated_engine: Engine) -> None:
    add(migrated_engine, "body.weight", "100", "2026-11-02")
    wrong = add(migrated_engine, "body.weight", "150", TODAY)
    add(migrated_engine, "body.body_fat", "31")
    goals.create(migrated_engine, 1, "body.weight", GoalForm(target="85"), TODAY, NOW)
    goals.create(migrated_engine, 1, "body.body_fat", GoalForm(target="20"), TODAY, NOW)
    assert f"150{chr(0xA0)}kg" in client.get("/corps", headers=PAGE).text
    assert client.request("DELETE", f"/corps/mesures/{wrong}", json={}, headers=HTMX).status_code == 204
    html = client.get("/corps", headers=PAGE).text
    assert "150" not in html.replace("150px", "") or f"150{chr(0xA0)}kg" not in html
    assert f"100{chr(0xA0)}kg" in html and f"69{chr(0xA0)}kg" in html
    assert client.get(f"/corps/mesures/{wrong}", headers=PAGE).status_code == 404
    assert client.patch(f"/corps/mesures/{wrong}", json={"value": "1"}, headers=HTMX).status_code == 404
    assert client.request("DELETE", f"/corps/mesures/{wrong}", json={}, headers=HTMX).status_code == 404
    values = client.get("/api/corps/graphique?metrique=body.weight").json()["series"][0]["values"]
    assert values == [100.0]


def test_lean_loss_flag_is_shown(client: TestClient, migrated_engine: Engine) -> None:
    add(migrated_engine, "body.weight", "100")
    add(migrated_engine, "body.body_fat", "31")
    goals.create(migrated_engine, 1, "body.weight", GoalForm(target="70"), TODAY, NOW)
    goals.create(migrated_engine, 1, "body.body_fat", GoalForm(target="25"), TODAY, NOW)
    html = client.get("/corps", headers=PAGE).text
    assert TEXT("body.coherence.tag.flag") in html


def test_unknown_origin_is_shown_in_the_list(client: TestClient, migrated_engine: Engine) -> None:
    client.post(
        "/corps/mesures",
        json={"metric_key": "body.body_fat", "value": "31", "measured_on": TODAY},
        headers=HTMX,
    )
    with migrated_engine.connect() as connection:
        row = connection.execute(sa.text("select method, confidence from body_measurement")).one()
    assert tuple(row) == (None, None)
    for path in ("/corps", "/corps/mesures"):
        assert TEXT("provenance.unknown") in client.get(path, headers=PAGE).text


def test_first_ever_measurement_prefills_nothing_and_floor(client: TestClient) -> None:
    html = client.get("/corps", headers=PAGE).text
    assert 'id="corps-poids"' not in html or 'id="corps-poids" ' in html
    assert not re.search(r'id="corps-poids"[^>]*value="[^"]', html)
    down = client.get("/corps/saisie?metrique=body.weight&valeur=0,1&pas=down", headers=HTMX)
    assert 'value="0"' in down.text or 'value=""' in down.text
    again = client.get("/corps/saisie?metrique=body.weight&valeur=0&pas=down", headers=HTMX)
    assert 'value="-' not in again.text


@pytest.mark.parametrize("value", ["0", "-1", "100,1x", ""])
def test_refused_weights_store_nothing(client: TestClient, migrated_engine: Engine, value: str) -> None:
    response = client.post(
        "/corps/mesures",
        json={"metric_key": "body.weight", "value": value, "measured_on": TODAY},
        headers=HTMX,
    )
    assert response.status_code == 200
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.text("select count(*) from body_measurement")).scalar_one() == 0


def test_body_templates_hold_no_literal_french_or_inline_code() -> None:
    folder = Path(__file__).resolve().parents[2] / "src/upkeep/web/templates"
    accents = re.compile(r"[àâçéèêëîïôùûœ]", re.IGNORECASE)
    for path in sorted(folder.glob("body*.html")):
        source = path.read_text(encoding="utf-8")
        text = re.sub(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}|<[^>]*>", " ", source, flags=re.S)
        assert not accents.search(text), path.name
        assert "<script" not in source.replace("<script src", "") and " style=" not in source, path.name
        assert not re.search(r"https?://", source), path.name
        assert not re.search(r"\bon[a-z]+=", source), path.name
        for form in re.findall(r"<form\b[^>]*>", source):
            assert 'method="get"' in form or "hx-" in form, (path.name, form)
