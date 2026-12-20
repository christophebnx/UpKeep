"""N8 basics through the app (TestClient, fixed clock 2026-11-03): the balance section and its
chart JSON of a weight goal, the empty state and the 404 of a goal of another metric."""

from __future__ import annotations

import re

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from test_g1_done_when import HTMX, PAGE, day_n, eat, foods, goal, profile, weigh

from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text


def _text(html: str) -> str:
    main = html.split("<main", 1)[-1]
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", main))
    return text.replace("\u00a0", " ").replace("\u202f", " ")


def _started_ten_days_ago(engine: Engine) -> None:
    started = f"{day_n(10).isoformat()}T10:00:00Z"
    with engine.begin() as connection:
        connection.execute(sa.update(schema.goal).values(created_at=started))


def test_balance_section_and_chart(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    plain, _ = foods(migrated_engine)
    for back in range(1, 6):
        eat(migrated_engine, plain, back, 1500)
    goal(client)
    _started_ten_days_ago(migrated_engine)
    page = _text(client.get("/objectifs/1", headers=PAGE).text)
    assert "Bilan énergétique" in page and "Déficit cumulé" in page
    assert "sur 5 jours comptés" in page and "5 jours non comptés" in page
    data = client.get("/api/objectifs/1/bilan").json()
    assert len(data["labels"]) == 10  # ten days up to yesterday, today not counted
    estimate = data["series"][0]
    assert estimate["gaps"] is True and estimate["values"][-1] < 0 and None in estimate["values"]
    assert "gaps" not in data["series"][1]
    assert 'data-chart-src="/api/objectifs/1/bilan"' in client.get("/objectifs/1", headers=PAGE).text


def test_empty_state_and_other_metrics(client: TestClient, migrated_engine: Engine) -> None:
    profile(migrated_engine)
    weigh(migrated_engine)
    goal(client)
    page = client.get("/objectifs/1", headers=PAGE).text
    assert TEXT("goal.balance.empty") in page and "data-chart-src" not in page
    assert client.get("/api/objectifs/1/bilan").status_code == 200
    goal(client, "body.waist", comparator="at_most", target="80")
    assert client.get("/api/objectifs/2/bilan").status_code == 404
    assert "objectif-bilan" not in client.get("/objectifs/2", headers=PAGE).text
    closed = client.patch("/objectifs/1/statut", json={"status": "reached"}, headers=HTMX)
    assert 'id="objectif-bilan"' in closed.text


def test_a_status_change_swaps_the_balance_section_with_its_chart(
    client: TestClient, migrated_engine: Engine
) -> None:
    """R5: the out-of-band balance section keeps the chart canvas (it was dropped until reload)."""
    profile(migrated_engine)
    weigh(migrated_engine)
    plain, _ = foods(migrated_engine)
    for back in range(1, 6):
        eat(migrated_engine, plain, back, 1500)
    goal(client)
    _started_ten_days_ago(migrated_engine)
    page = client.get("/objectifs/1", headers=PAGE).text
    assert '<script src="/static/js/progress-chart.js" defer></script>' in page
    answer = client.patch("/objectifs/1/statut", json={"status": "reached"}, headers=HTMX).text
    assert 'id="objectif-bilan"' in answer and 'hx-swap-oob="true"' in answer
    assert 'data-chart-src="/api/objectifs/1/bilan"' in answer
