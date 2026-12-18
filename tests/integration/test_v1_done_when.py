"""Roadmap V1 « Done when » criteria through the public entry points (TestClient, paired device,
`FakeLlm`): the dictated example becomes 6 sets on two resolved exercises, an unknown exercise is
never created, the commit writes through the L4 path, an alias correction is reused."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from support.fake_llm import FakeLlm

from upkeep.config import Settings
from upkeep.services import devices
from upkeep.services import session_text as service
from upkeep.storage import schema
from upkeep.web.app import CATALOG, create_app
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
EXAMPLE = "développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10"


@pytest.fixture
def ids(migrated_engine: Engine) -> dict[str, int]:
    return build_catalog(migrated_engine, with_templates=False)


@pytest.fixture
def client(settings: Settings, migrated_engine: Engine, ids: dict[str, int]) -> Iterator[TestClient]:
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False, llm=FakeLlm())
    with TestClient(app) as test_client:
        token = devices.pair(migrated_engine, devices.add_device(migrated_engine, "t", NOW).code, NOW).token
        assert token is not None
        test_client.cookies.set(COOKIE_NAME, token)
        yield test_client


def capture(client: TestClient, text: str, day: str = "2026-11-03") -> int:
    reply = client.post(
        "/seance-texte", json={"text": text, "local_date": day}, headers={"hx-request": "true"}
    )
    assert reply.status_code == 204, reply.text
    return int(reply.headers["HX-Redirect"].rsplit("/", 1)[1])


def form_of(engine: Engine, raw_id: int, **extra: str) -> dict[str, object]:
    """The flat body the draft page would send, from the service's own draft."""
    view = service.draft(engine, USER, raw_id, date(2026, 11, 3))
    body: dict[str, object] = {"target": view.target.default if view.target else "new", **extra}
    body["location"] = "gym"
    body["local_date"] = view.local_date
    include: list[str] = []
    for row in view.rows:
        if row.exercise is not None:
            body[f"exercise_{row.key}"] = str(row.exercise.id)
        for item in row.sets:
            if item.included:
                include.append(item.key)
            body[f"type_{item.key}"] = item.type
            for name, text in item.texts.items():
                body[f"{name}_{item.key}"] = text or ""
    body["include"] = include
    return body


def test_the_example_becomes_six_sets_on_two_exercises(
    client: TestClient, migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = capture(client, EXAMPLE)
    page = client.get(f"/seance-texte/{raw_id}", headers=PAGE)
    assert page.status_code == 200 and "valider" in page.text
    view = service.draft(migrated_engine, USER, raw_id, date(2026, 11, 3))
    assert [len(r.sets) for r in view.rows] == [3, 3] and view.included == 6
    assert view.rows[0].sets[0].texts == {"reps": "8", "weight": "80"}
    assert view.rows[1].sets[0].texts == {"reps": "10"}
    sent = client.post(
        f"/seance-texte/{raw_id}/validation",
        json=form_of(migrated_engine, raw_id),
        headers={"hx-request": "true"},
    )
    assert sent.status_code == 204 and sent.headers["HX-Redirect"].startswith("/seances/")
    with migrated_engine.connect() as connection:
        weights = [
            tuple(r)
            for r in connection.execute(sa.select(schema.set_entry.c.weight_g, schema.set_entry.c.reps))
        ]
        raw = connection.execute(sa.select(schema.raw_input)).one()
        exercises = connection.execute(sa.select(sa.func.count()).select_from(schema.exercise)).scalar()
    assert weights.count((80000, 8)) == 3 and weights.count((None, 10)) == 3
    assert raw.status == "committed" and raw.session_id is not None and exercises == len(ids)


def test_an_unknown_exercise_is_resolved_by_search_never_created(
    client: TestClient, migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = capture(client, "traction pronation 3 fois 10")
    view = service.draft(migrated_engine, USER, raw_id, date(2026, 11, 3))
    assert view.rows[0].state == "unresolved" and not any(s.included for s in view.rows[0].sets)
    found = client.get(
        f"/seance-texte/{raw_id}/exercices/0/recherche?q=tractions", headers={"hx-request": "true"}
    )
    assert "Tractions" in found.text
    row = client.get(
        f"/seance-texte/{raw_id}/exercices/0?exercice={ids['tractions']}", headers={"hx-request": "true"}
    )
    assert row.status_code == 200 and "Tractions" in row.text
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.exercise)).scalar() == len(
            ids
        )


def test_a_past_day_makes_a_closed_session_at_noon(client: TestClient, migrated_engine: Engine) -> None:
    raw_id = capture(client, "tractions 2 fois 8", day="2026-11-01")
    sent = client.post(
        f"/seance-texte/{raw_id}/validation",
        json=form_of(migrated_engine, raw_id),
        headers={"hx-request": "true"},
    )
    assert sent.status_code == 204
    with migrated_engine.connect() as connection:
        session = connection.execute(sa.select(schema.session)).one()
    assert session.status == "closed" and session.local_date == "2026-11-01"
    assert session.started_at == session.ended_at and session.started_at.endswith("T11:00:00Z")


def test_a_correction_is_remembered_by_the_next_report(
    client: TestClient, migrated_engine: Engine, ids: dict[str, int]
) -> None:
    raw_id = capture(client, "zzz 3 fois 5")
    body = form_of(migrated_engine, raw_id)
    body["exercise_0"] = str(ids["tractions"])
    body["remember_0"] = "1"
    for key in list(body):
        if key.endswith(("_0.0", "_0.1", "_0.2")) and key.startswith(("reps", "weight")):
            body.pop(key)
    for n in range(3):
        body[f"reps_0.{n}"] = "5"
    body["include"] = ["0.0", "0.1", "0.2"]
    sent = client.post(f"/seance-texte/{raw_id}/validation", json=body, headers={"hx-request": "true"})
    assert sent.status_code == 204, sent.text
    again = capture(client, "zzz 2 fois 5")
    view = service.draft(migrated_engine, USER, again, date(2026, 11, 3))
    assert view.rows[0].exercise is not None and view.rows[0].exercise.id == ids["tractions"]
    assert view.rows[0].confidence == "high"


def test_without_aiport_the_pages_are_absent(settings: Settings, migrated_engine: Engine) -> None:
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False)
    with TestClient(app) as bare:
        token = devices.pair(migrated_engine, devices.add_device(migrated_engine, "u", NOW).code, NOW).token
        assert token is not None
        bare.cookies.set(COOKIE_NAME, token)
        assert bare.get("/seance-texte", headers=PAGE).status_code == 404
        assert "seance-texte" not in bare.get("/", headers=PAGE).text
