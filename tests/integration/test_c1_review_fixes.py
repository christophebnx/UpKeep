"""C1 review fixes seen through the pages: bare pace refused, empty exercise list, height message."""

from __future__ import annotations

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.catalog import build_catalog

from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}


def test_a_bare_pace_is_refused_and_nothing_is_stored(client: TestClient, migrated_engine: Engine) -> None:
    ids = build_catalog(migrated_engine, with_templates=False)
    exercise = str(ids["course_exterieure"])
    body = {"metric_key": "performance.best_pace", "exercise_id": exercise, "min_distance": "10"}
    refused = client.post("/objectifs", json={**body, "target": "6"}, headers=HTMX)
    assert refused.status_code == 200
    assert TEXT("catalog.error.bad_pace") == "Allure attendue, par ex. 6:00."
    assert TEXT("catalog.error.bad_pace") in refused.text
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.goal)).scalar() == 0
    created = client.post("/objectifs", json={**body, "target": "6:00"}, headers=HTMX)
    assert created.status_code == 204


def test_the_form_shows_only_the_explanation_when_no_exercise_allows_the_metric(
    client: TestClient, migrated_engine: Engine
) -> None:
    html = client.get("/objectifs/nouveau?metrique=performance.best_pace", headers=PAGE).text
    assert "/exercices" in html and "/objectifs" in html
    for hidden in ('name="target"', 'name="min_distance"', 'name="deadline"', 'name="name"'):
        assert hidden not in html


def test_a_refused_height_gives_a_centimetre_example(client: TestClient, migrated_engine: Engine) -> None:
    refused = client.patch("/reglages/profil", json={"height": "abc"}, headers=HTMX)
    assert TEXT("catalog.error.not_a_number.height") in refused.text
    assert "175,5" in TEXT("catalog.error.not_a_number.height")
