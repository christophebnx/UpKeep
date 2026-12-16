"""Food pages through the TestClient (docs/ui-spec.md "N1 — "; D-050, D-053): every route's
success and refusal fragments, forged ids, the CIQUAL and archived variants."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from test_web_pages import assert_secure_page

from upkeep.domain.foods import PORTION_MAX_G
from upkeep.services import foods
from upkeep.services.foods import FoodForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
USER = 1
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
FORM = FoodForm("Lentilles vertes, cuites", "cooked", "medium", {"energy": "116", "protein": "8,9"})
BODY = {"name": "Riz", "state": "raw", "energy": "350", "confidence": ""}


def make(engine: Engine, form: FoodForm = FORM) -> int:
    return foods.create(engine, USER, form, NOW)


def send(client: TestClient, method: str, path: str, body: dict[str, str] | None = None) -> object:
    return client.request(method, path, json=body or {}, headers=HTMX)


def test_new_page_and_form_fields(client: TestClient) -> None:
    response = client.get("/aliments/nouveau", headers=PAGE)
    assert_secure_page(response, 200)
    for key in ("energy", "protein", "carbohydrate", "sugars", "fat", "saturated_fat", "fibre", "salt"):
        assert f'name="{key}"' in response.text
    assert 'name="state" value="cooked"' in response.text and "autofocus" in response.text


def test_create_refusal_keeps_the_typed_texts(client: TestClient) -> None:
    response = client.post("/aliments", json={**BODY, "fat": "1,2345", "name": ""}, headers=HTMX)
    assert response.status_code == 200
    assert TEXT("catalog.error.required") in response.text
    assert TEXT("catalog.error.too_many_decimals") in response.text
    assert 'value="1,2345"' in response.text and 'aria-invalid="true"' in response.text


def test_a_duplicate_name_is_refused(client: TestClient, migrated_engine: Engine) -> None:
    make(migrated_engine)
    response = client.post("/aliments", json={**BODY, "name": "lentilles VERTES cuites"}, headers=HTMX)
    assert response.status_code == 200 and TEXT("catalog.error.food_name_taken") in response.text


def test_detail_page_shows_unknown_never_zero(client: TestClient, migrated_engine: Engine) -> None:
    food_id = make(migrated_engine)
    page = client.get(f"/aliments/{food_id}", headers=PAGE)
    assert_secure_page(page, 200)
    assert "116\u00a0kcal" in page.text and "8,9\u00a0g" in page.text
    assert page.text.count("food-unknown") == 6
    assert TEXT("provenance.confidence.medium") in page.text
    assert f'hx-patch="/aliments/{food_id}"' in page.text


def test_update_saves_and_refreshes_the_page_parts(client: TestClient, migrated_engine: Engine) -> None:
    food_id = make(migrated_engine)
    body = {**BODY, "name": "Lentilles", "state": "cooked", "energy": "120", "fibre": "7,9"}
    response = send(client, "PATCH", f"/aliments/{food_id}", body)
    assert response.status_code == 200
    assert TEXT("status.saved") in response.text
    assert 'id="aliment-titre" hx-swap-oob="true">Lentilles<' in response.text
    assert "120\u00a0kcal" in response.text and "7,9\u00a0g" in response.text
    refused = send(client, "PATCH", f"/aliments/{food_id}", {**body, "sugars": "9", "carbohydrate": "1"})
    assert TEXT("catalog.error.part_exceeds_total.sugars") in refused.text
    assert foods.get_detail(migrated_engine, USER, food_id).food.name == "Lentilles"


def test_a_ciqual_food_has_no_edit_form_and_refuses_a_forged_edit(
    client: TestClient, migrated_engine: Engine
) -> None:
    row = {"user_id": USER, "name": "Pain", "state": "as_sold", "energy": 265, "source": "ciqual",
           "ciqual_code": "7001", "created_at": "2026-12-16T00:00:00Z"}  # fmt: skip
    with migrated_engine.begin() as connection:
        food_id = int(connection.execute(sa.insert(schema.food).values(row)).inserted_primary_key[0])
    page = client.get(f"/aliments/{food_id}", headers=PAGE).text
    assert TEXT("food.ciqual_note") in page and "aliment-formulaire" not in page
    assert TEXT("food.ciqual_code", code="7001") in page and 'id="portion-formulaire"' in page
    forged = send(client, "PATCH", f"/aliments/{food_id}", BODY)
    assert forged.status_code == 200 and TEXT("catalog.error.food_read_only") in forged.text
    assert send(client, "POST", f"/aliments/{food_id}/archive").status_code == 200


def test_archive_response_refreshes_the_controls(client: TestClient, migrated_engine: Engine) -> None:
    food_id = make(migrated_engine)
    archived = send(client, "POST", f"/aliments/{food_id}/archive")
    assert TEXT("food.archived_announce") in archived.text and 'id="aliment-restaurer"' in archived.text
    assert TEXT("food.archived_notice") in archived.text and 'id="portion-formulaire"' not in archived.text
    page = client.get(f"/aliments/{food_id}", headers=PAGE).text
    assert "aliment-formulaire" not in page and 'id="alias-formulaire"' not in page
    forged = send(client, "PATCH", f"/aliments/{food_id}", BODY)
    assert TEXT("catalog.error.food_archived") in forged.text
    restored = send(client, "DELETE", f"/aliments/{food_id}/archive")
    assert TEXT("food.restored_announce") in restored.text and 'id="portion-formulaire"' in restored.text


def test_alias_routes(client: TestClient, migrated_engine: Engine) -> None:
    food_id = make(migrated_engine)
    added = send(client, "POST", f"/aliments/{food_id}/alias", {"alias": "lentilles"})
    assert TEXT("food.alias_added", alias="lentilles") in added.text and "autofocus" in added.text
    again = send(client, "POST", f"/aliments/{food_id}/alias", {"alias": "Lentilles"})
    assert TEXT("catalog.error.alias_taken") in again.text and 'value="Lentilles"' in again.text
    alias_id = foods.get_detail(migrated_engine, USER, food_id).aliases[0].id
    removed = send(client, "DELETE", f"/aliments/{food_id}/alias/{alias_id}")
    assert TEXT("food.alias_removed", alias="lentilles") in removed.text
    assert send(client, "DELETE", f"/aliments/{food_id}/alias/{alias_id}").status_code == 404


def test_portion_too_large_text_matches_the_rule() -> None:
    """The message hardcodes the cap in French (« 5 000 », raw int params lose the separator)."""
    assert f"{PORTION_MAX_G:,}".replace(",", " ") + " g" in TEXT("catalog.error.portion_too_large")


def test_portion_routes(client: TestClient, migrated_engine: Engine) -> None:
    food_id = make(migrated_engine)
    base = f"/aliments/{food_id}/portions"
    added = send(client, "POST", base, {"label": "un bol", "grams": "200"})
    assert TEXT("food.portion_added", label="un bol", grams="200\u00a0g") in added.text
    assert "232\u00a0kcal" in added.text and 'id="portion-nouvelle"' in added.text
    for body, message in (
        ({"label": "le bol", "grams": "100"}, "catalog.error.portion_taken"),
        ({"label": "une tasse", "grams": "5001"}, "catalog.error.portion_too_large"),
        ({"label": "une tasse", "grams": "1,5"}, "catalog.error.too_many_decimals.grams"),
        ({"label": "", "grams": ""}, "catalog.error.required"),
    ):
        assert TEXT(message) in send(client, "POST", base, body).text
    portion_id = foods.get_detail(migrated_engine, USER, food_id).portions[0].id
    edited = send(client, "PATCH", f"{base}/{portion_id}", {"label": "un bol", "grams": "250"})
    assert TEXT("food.portion_saved", label="un bol") in edited.text and "290\u00a0kcal" in edited.text
    refused = send(client, "PATCH", f"{base}/{portion_id}", {"label": "un bol", "grams": "0"})
    assert (
        TEXT("catalog.error.must_be_positive") in refused.text
        and '<details class="field-row__edit" open>' in refused.text
    )
    removed = send(client, "DELETE", f"{base}/{portion_id}")
    assert TEXT("food.portion_removed", label="un bol") in removed.text
    assert send(client, "DELETE", f"{base}/{portion_id}").status_code == 404


@pytest.mark.parametrize("path", ["/aliments/0", "/aliments/99999", f"/aliments/{2**64}"])
def test_forged_ids_are_404(client: TestClient, path: str) -> None:
    assert client.get(path, headers=PAGE).status_code == 404
    assert send(client, "PATCH", path, BODY).status_code == 404
    assert send(client, "POST", path + "/archive").status_code == 404
    assert send(client, "POST", path + "/portions", {"label": "a", "grams": "1"}).status_code == 404


def test_list_search_states(client: TestClient, migrated_engine: Engine) -> None:
    make(migrated_engine)
    page = client.get("/aliments", headers=PAGE).text
    assert "Lentilles vertes, cuites" in page and "116\u00a0kcal pour 100 g" in page
    none = client.get("/aliments/recherche?q=zzzz", headers=HTMX)
    assert TEXT("foods.no_match", query="zzzz") in none.text
    hit = client.get("/aliments/recherche?q=lentille", headers=HTMX)
    assert TEXT("foods.results", count=1) in hit.text
    assert client.get("/aliments?q=lentille", headers=PAGE).text.count("row--food") == 1
