"""N1 done-when through the paired TestClient: two lentil foods, a portion, search by a word,
an archived food that stays readable (docs/architecture/2026-12-16-n1-food-reference.md)."""

from __future__ import annotations

import re

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
DRY = {
    "name": "Lentilles vertes, sèches",
    "state": "raw",
    "confidence": "",
    "energy": "353",
    "protein": "24,6",
    "carbohydrate": "48,8",
    "sugars": "1,9",
    "fat": "1,2",
    "saturated_fat": "0,2",
    "fibre": "17",
    "salt": "0,01",
}
COOKED = {
    **DRY,
    "name": "Lentilles vertes, cuites",
    "state": "cooked",
    "energy": "116",
    "protein": "8,9",
    "carbohydrate": "20,1",
    "sugars": "1,8",
    "fat": "0,4",
    "saturated_fat": "0,1",
    "fibre": "7,9",
}


def create(client: TestClient, body: dict[str, str]) -> int:
    response = client.post("/aliments", json=body, headers=HTMX)
    assert response.status_code == 204
    return int(response.headers["hx-redirect"].rsplit("/", 1)[1])


def row(engine: Engine, food_id: int) -> sa.Row:
    with engine.connect() as connection:
        return connection.execute(sa.select(schema.food).where(schema.food.c.id == food_id)).one()


def test_two_lentil_foods_a_portion_and_the_search(client: TestClient, migrated_engine: Engine) -> None:
    dry, cooked = create(client, DRY), create(client, COOKED)
    stored = row(migrated_engine, dry)
    assert (stored.energy, stored.protein, stored.carbohydrate, stored.sugars) == (353, 24600, 48800, 1900)
    assert (stored.fat, stored.saturated_fat, stored.fibre, stored.salt) == (1200, 200, 17000, 10)
    assert (stored.source, stored.state, stored.confidence) == ("manual", "raw", None)

    portion = client.post(
        f"/aliments/{cooked}/portions", json={"label": "un bol", "grams": "200"}, headers=HTMX
    )
    assert portion.status_code == 200
    with migrated_engine.connect() as connection:
        saved = connection.execute(sa.select(schema.food_portion)).one()
    assert (saved.grams, saved.label_key, saved.label) == (200, "bol", "un bol")
    page = client.get(f"/aliments/{cooked}", headers=PAGE).text
    assert "un bol" in page and "200\u00a0g" in page and "232\u00a0kcal" in page

    for query in ("lentille", "LENTILLE", "lentile"):
        found = client.get(f"/aliments/recherche?q={query}", headers=HTMX)
        assert found.headers["hx-replace-url"] == f"/aliments?q={query}"
        assert "Lentilles vertes, sèches" in found.text and "Lentilles vertes, cuites" in found.text


def test_an_archived_food_stays_readable(client: TestClient) -> None:
    dry, cooked = create(client, DRY), create(client, COOKED)
    assert client.post(f"/aliments/{dry}/archive", json={}, headers=HTMX).status_code == 200
    page = client.get(f"/aliments/{dry}", headers=PAGE)
    assert page.status_code == 200 and TEXT("tag.archived_m") in page.text
    assert "353\u00a0kcal" in page.text and "24,6\u00a0g" in page.text
    hidden = client.get("/aliments/recherche?q=lentille", headers=HTMX).text
    assert "sèches" not in hidden and "cuites" in hidden
    assert "sèches" in client.get("/aliments?archives=1", headers=PAGE).text
    assert client.request("DELETE", f"/aliments/{dry}/archive", json={}, headers=HTMX).status_code == 200
    assert "sèches" in client.get("/aliments/recherche?q=lentille", headers=HTMX).text
    assert cooked != dry


def test_refusals_re_render_the_form_with_200(client: TestClient) -> None:
    bad = {**DRY, "energy": "", "sugars": "60", "name": ""}
    response = client.post("/aliments", json=bad, headers=HTMX)
    assert response.status_code == 200
    assert TEXT("catalog.error.required") in response.text
    assert TEXT("catalog.error.part_exceeds_total.sugars") in response.text
    assert 'value="24,6"' in response.text


def test_the_list_pages_and_404s(client: TestClient) -> None:
    assert TEXT("foods.empty_title") in client.get("/aliments", headers=PAGE).text
    assert client.get("/aliments/999", headers=PAGE).status_code == 404
    assert client.get("/aliments/recherche?q=x", headers=PAGE, follow_redirects=False).status_code == 303
    assert re.search(r'aria-current="page"[^>]*>Aliments', client.get("/aliments", headers=PAGE).text)
