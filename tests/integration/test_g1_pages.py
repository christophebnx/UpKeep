"""G1 smoke through the app (TestClient, paired device): weight goal with readings shows the trend,
the gap, an ETA state, the goal page section and the home summary."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}


def _weigh(client: TestClient, value: str, day: str) -> None:
    body = {"metric_key": "body.weight", "value": value, "measured_on": day}
    response = client.post("/corps/mesures", json=body, headers=HTMX)
    assert response.status_code == 204, response.text


def test_weight_goal_progress_everywhere(client: TestClient, migrated_engine: Engine) -> None:
    body = {"metric_key": "body.weight", "comparator": "at_most", "target": "85"}
    assert client.post("/objectifs", json=body, headers=HTMX).status_code == 204
    home = client.get("/", headers=PAGE)
    assert TEXT("home.summary.eta") in home.text and TEXT("home.summary.no_plan") in home.text
    assert TEXT("goal.progress.no_value") in client.get("/objectifs", headers=PAGE).text
    _weigh(client, "100", "2026-01-01")
    page = client.get("/objectifs", headers=PAGE)
    assert page.status_code == 200
    assert TEXT("goal.basis.raw", value="100\u00a0kg") in page.text
    assert TEXT("goal.progress.remaining", amount="15\u00a0kg") in page.text
    assert TEXT("forecast.state.no_rate") in page.text
    detail = client.get("/objectifs/1", headers=PAGE)
    assert TEXT("goal.progress.title") in detail.text
    assert "100\u00a0kg" in client.get("/", headers=PAGE).text


def test_goal_writes_refresh_the_progression_section_out_of_band(
    client: TestClient, migrated_engine: Engine
) -> None:
    body = {"metric_key": "body.weight", "comparator": "at_most", "target": "85"}
    assert client.post("/objectifs", json=body, headers=HTMX).status_code == 204
    _weigh(client, "100", "2026-01-01")
    marker = 'id="objectif-progression"'
    assert marker in client.get("/objectifs/1", headers=PAGE).text
    saved = client.patch("/objectifs/1", json={"comparator": "at_most", "target": "99"}, headers=HTMX)
    assert saved.status_code == 200 and marker in saved.text and 'hx-swap-oob="true"' in saved.text
    section = saved.text.split(marker)[1]
    assert "99\u00a0kg" in section and "85\u00a0kg" not in section
    status = client.patch("/objectifs/1/statut", json={"status": "reached"}, headers=HTMX)
    assert marker in status.text and 'hx-swap-oob="true"' in status.text
    refused = client.patch("/objectifs/1", json={"comparator": "at_most", "target": ""}, headers=HTMX)
    assert marker not in refused.text
