"""Roadmap C1 « Done when », through the app (TestClient, paired device): four goals created, one
edited, one deleted; a performance goal only on an exercise whose fields allow it; canonical
integers in storage, display units in the pages (docs/ui-spec.md "C1 — Objectifs list")."""

from __future__ import annotations

import re

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from request_status import triggers_without_slot
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from test_web_pages import assert_secure_page

from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
NBSP = chr(0xA0)


@pytest.fixture
def ids(migrated_engine: Engine) -> dict[str, int]:
    return build_catalog(migrated_engine, with_templates=False)


def stored(engine: Engine) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.goal).order_by(schema.goal.c.id)))


def post(client: TestClient, metric: str, **fields: object) -> int:
    response = client.post("/objectifs", json={"metric_key": metric, **fields}, headers=HTMX)
    assert response.status_code == 204 and response.headers["HX-Redirect"] == "/objectifs", response.text
    return 0


def create_four(client: TestClient, ids: dict[str, int]) -> None:
    post(client, "body.weight", comparator="at_most", target="85")
    post(client, "body.body_fat", comparator="at_most", target="20")
    post(
        client,
        "performance.best_pace",
        target="6:00",
        exercise_id=str(ids["course_exterieure"]),
        min_distance="10",
        name="10 km en 1 h",
    )
    post(client, "performance.e1rm", target="100", exercise_id=str(ids["developpe_couche_barre"]))


def test_four_goals_edit_and_delete(client: TestClient, migrated_engine: Engine, ids: dict[str, int]) -> None:
    assert_secure_page(client.get("/objectifs", headers=PAGE), 200)
    create_four(client, ids)
    assert [(r.metric_key, r.target_value, r.min_distance_m) for r in stored(migrated_engine)] == [
        ("body.weight", 85000, None),
        ("body.body_fat", 200, None),
        ("performance.best_pace", 360, 10000),
        ("performance.e1rm", 100000, None),
    ]
    page = client.get("/objectifs", headers=PAGE)
    audit = assert_secure_page(page, 200)
    assert audit is not None
    html = page.text
    for expected in (
        f"≤ 85{NBSP}kg",
        f"≤ 20{NBSP}%",
        f"≤ 6:00{NBSP}/km sur ≥{NBSP}10{NBSP}km",
        f"≥ 100{NBSP}kg",
        "10 km en 1 h",
        "1RM · Développé couché (barre)",
        TEXT("goals.no_deadline"),
    ):
        assert expected in html, expected
    assert html.count('class="row row--goal"') == 4
    assert [
        TEXT("goals.family.body"),
        TEXT("goals.family.performance"),
        TEXT("goals.family.nutrition"),
    ] == re.findall(r'<h2 id="objectifs-\w+">([^<]+)</h2>', html)
    assert TEXT("goals.nutrition_plan_none") in html  # nutrition targets are plans (D-151)
    assert 'aria-current="page"' in html.split("</nav>")[0] and "/objectifs" in html.split("</nav>")[0]

    weight = stored(migrated_engine)[0].id
    edit = client.patch(
        f"/objectifs/{weight}",
        json={"comparator": "at_most", "target": "84", "deadline": "2027-06-30"},
        headers=HTMX,
    )
    assert edit.status_code == 200 and TEXT("status.saved") in edit.text
    assert (
        stored(migrated_engine)[0].target_value == 84000
        and stored(migrated_engine)[0].deadline == "2027-06-30"
    )
    assert f"{TEXT('goals.deadline', date='30/06/2027')}" in client.get("/objectifs", headers=PAGE).text

    fat = stored(migrated_engine)[1].id
    deleted = client.request("DELETE", f"/objectifs/{fat}", json={}, headers=HTMX)
    assert deleted.status_code == 204 and deleted.headers["HX-Redirect"] == "/objectifs?supprime=1"
    after = client.get("/objectifs?supprime=1", headers=PAGE).text
    assert TEXT("goals.deleted_notice") in after and f"≤ 20{NBSP}%" not in after
    assert after.count('class="row row--goal"') == 3
    assert [r.deleted_at is not None for r in stored(migrated_engine)] == [False, True, False, False]
    assert client.get(f"/objectifs/{fat}", headers=PAGE).status_code == 404
    assert client.request("DELETE", f"/objectifs/{fat}", json={}, headers=HTMX).status_code == 404


def test_a_performance_goal_needs_an_exercise_that_allows_it(
    client: TestClient, migrated_engine: Engine, ids: dict[str, int]
) -> None:
    refused = client.post(
        "/objectifs",
        json={
            "metric_key": "performance.best_pace",
            "target": "6:00",
            "exercise_id": str(ids["developpe_couche_barre"]),
            "min_distance": "10",
        },
        headers=HTMX,
    )
    assert refused.status_code == 200
    assert "enregistre pas les mesures nécessaires" in refused.text
    assert "durée, distance." in refused.text
    assert 'id="objectif-exercice-erreur"' in refused.text and "autofocus" in refused.text
    assert stored(migrated_engine) == []
    missing = client.post(
        "/objectifs", json={"metric_key": "performance.e1rm", "target": "100"}, headers=HTMX
    )
    assert TEXT("catalog.error.exercise_required") in missing.text
    chooser = client.get("/objectifs/nouveau?metrique=performance.e1rm", headers=PAGE).text
    assert "Développé couché (barre)" in chooser and "Course extérieure" not in chooser
    pace = client.get("/objectifs/nouveau?metrique=performance.best_pace", headers=PAGE).text
    assert "Course extérieure" in pace and "Développé couché (barre)" not in pace
    assert 'name="min_distance"' in pace and 'name="comparator"' not in pace


def test_chooser_and_form_pages(client: TestClient, ids: dict[str, int]) -> None:
    chooser = assert_secure_page(client.get("/objectifs/nouveau", headers=PAGE), 200)
    assert chooser is not None
    html = client.get("/objectifs/nouveau", headers=PAGE).text
    assert html.count("/objectifs/nouveau?metrique=") == 11
    unknown = client.get("/objectifs/nouveau?metrique=body.height", headers=PAGE).text
    assert unknown.count("/objectifs/nouveau?metrique=") == 11
    body = client.get("/objectifs/nouveau?metrique=body.weight", headers=PAGE)
    assert_secure_page(body, 200)
    assert 'name="exercise_id"' not in body.text and 'id="objectif-sens-at_least"' in body.text
    assert 'type="date"' in body.text and triggers_without_slot(body.text) == []
    percent = client.get("/objectifs/nouveau?metrique=body.body_fat", headers=PAGE).text
    assert TEXT("unit.hint.percent") in percent


def test_refused_form_keeps_the_typed_values(client: TestClient, migrated_engine: Engine) -> None:
    refused = client.post(
        "/objectifs",
        json={
            "metric_key": "body.body_fat",
            "comparator": "at_least",
            "target": "120",
            "deadline": "2020-01-01",
            "name": "Mon but",
        },
        headers=HTMX,
    )
    assert refused.status_code == 200
    assert (
        TEXT("catalog.error.out_of_range_percent", min="2", max="75") in refused.text
        and TEXT("catalog.error.deadline_past") in refused.text
    )
    assert (
        'value="120"' in refused.text
        and 'value="Mon but"' in refused.text
        and 'id="objectif-sens-at_least" name="comparator" value="at_least" checked' in refused.text
    )
    assert stored(migrated_engine) == []
    assert (
        client.post("/objectifs", json={"metric_key": "nope", "target": "1"}, headers=HTMX).status_code == 422
    )


def test_status_and_delete_confirmation(client: TestClient, migrated_engine: Engine) -> None:
    post(client, "body.weight", target="85")
    goal_id = stored(migrated_engine)[0].id
    page = client.get(f"/objectifs/{goal_id}", headers=PAGE)
    assert_secure_page(page, 200)
    assert 'id="objectif-atteint"' in page.text and 'id="objectif-abandonne"' in page.text
    assert TEXT("goal.metric_fixed") in page.text and 'name="metric_key"' not in page.text
    assert triggers_without_slot(page.text) == []
    reached = client.patch(f"/objectifs/{goal_id}/statut", json={"status": "reached"}, headers=HTMX)
    assert 'id="objectif-rouvrir"' in reached.text and "autofocus" in reached.text
    assert TEXT("goal.status_saved", status="Atteint") in reached.text
    assert stored(migrated_engine)[0].status == "reached"
    closed = client.get("/objectifs", headers=PAGE).text
    assert (
        TEXT("goals.closed_heading") in closed
        and f'<span class="tag">{TEXT("goals.status.reached")}</span>' in closed
    )
    client.patch(f"/objectifs/{goal_id}/statut", json={"status": "active"}, headers=HTMX)
    assert stored(migrated_engine)[0].status_changed_at is None
    bad = client.patch(f"/objectifs/{goal_id}/statut", json={"status": "x"}, headers=HTMX)
    assert bad.status_code == 200 and stored(migrated_engine)[0].status == "active"
    confirm = client.get(f"/objectifs/{goal_id}/suppression", headers=HTMX)
    assert 'id="objectif-suppression-annuler"' in confirm.text and "autofocus" in confirm.text
    back = client.get(f"/objectifs/{goal_id}/suppression?annuler=1", headers=HTMX)
    assert 'id="objectif-supprimer"' in back.text


def test_goal_urls_refuse_form_bodies_and_unknown_ids(client: TestClient) -> None:
    assert client.post("/objectifs", data={"target": "1"}, headers=HTMX).status_code == 415
    for path in ("/objectifs/999", "/objectifs/999/suppression"):
        assert client.get(path, headers=PAGE).status_code == 404
    assert client.patch("/objectifs/999/statut", json={"status": "reached"}, headers=HTMX).status_code == 404
    assert client.get(f"/objectifs/{2**70}", headers=PAGE).status_code == 404
