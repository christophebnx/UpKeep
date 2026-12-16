"""The L3 "Done when" of docs/roadmap.md as an end-to-end scenario through the pages (TestClient,
migrated database holding the test catalog of `support.catalog`)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.catalog import build_catalog

from upkeep.services import templates
from upkeep.storage import schema as s

USER = 1
HTMX = {"hx-request": "true"}
PAGE = {"accept": "text/html"}


def test_roadmap_scenario_on_a_migrated_database(client: TestClient, migrated_engine: Engine) -> None:
    """Create « Salle 1 » with a « Tirage » menu offering three exercises, reorder slots, archive."""
    build_catalog(migrated_engine)
    names = {e.name: e.id for e in _exercises(migrated_engine)}
    created = client.post("/seances-types", json={"name": "Salle 1", "location": "gym"}, headers=HTMX)
    assert created.status_code == 204
    path = created.headers["hx-redirect"]
    salle = int(path.rsplit("/", 1)[1])
    squat = client.post(
        f"{path}/blocs",
        json={"kind": "exercise", "exercise_id": str(names["Squat au rack (barre)"])},
        headers=HTMX,
    )
    assert squat.status_code == 200
    menu_body = {"kind": "menu", "label": "Tirage", "exercise_id": str(names["Rowing barre au rack"])}
    assert client.post(f"{path}/blocs", json=menu_body, headers=HTMX).status_code == 200
    detail = templates.get_detail(migrated_engine, USER, salle)
    menu = detail.slots[1].id
    for name in ("Rowing assis machine", "Tirage horizontal poulie"):
        added = client.post(
            f"{path}/blocs/{menu}/options", json={"exercise_id": str(names[name])}, headers=HTMX
        )
        assert added.status_code == 200
    moved = client.post(f"{path}/blocs/{menu}/deplacement", json={"direction": "up"}, headers=HTMX)
    assert moved.status_code == 200
    detail = templates.get_detail(migrated_engine, USER, salle)
    assert [x.name for x in detail.slots] == ["Tirage", "Squat au rack (barre)"]
    assert [o.exercise.name for o in detail.slots[0].options] == [
        "Rowing barre au rack",
        "Rowing assis machine",
        "Tirage horizontal poulie",
    ]
    assert client.post(f"{path}/archive", json={}, headers=HTMX).status_code == 200
    listed = client.get("/seances-types", headers=PAGE).text
    assert f'href="{path}"' not in listed
    assert f'href="{path}"' in client.get("/seances-types?archivees=1", headers=PAGE).text
    assert client.get(path, headers=PAGE).status_code == 200  # still viewable
    with migrated_engine.begin() as connection:
        archived = connection.execute(
            sa.select(s.template.c.archived_at).where(s.template.c.id == salle)
        ).scalar_one()
    assert archived is not None and datetime.fromisoformat(archived.replace("Z", "+00:00")).tzinfo == UTC


def _exercises(engine: Engine) -> list[Any]:
    with engine.begin() as connection:
        return list(connection.execute(sa.select(s.exercise.c.id, s.exercise.c.name)))
