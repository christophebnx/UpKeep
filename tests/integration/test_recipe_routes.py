"""The recipe pages through the TestClient (docs/ui-spec.md "N3 — Recipes"; D-050, D-140, D-141):
every route's success and refusal fragments, forged ids, archived recipes."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from request_status import triggers_without_slot
from sqlalchemy.engine import Engine
from test_web_pages import assert_secure_page

from upkeep.services import foods, recipes
from upkeep.services.foods import FoodForm
from upkeep.services.recipes import RecipeForm
from upkeep.web.app import CATALOG
from upkeep.web.forms import MAX_ID
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
USER = 1
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
KCAL = "\N{NO-BREAK SPACE}kcal"


def food(engine: Engine, name: str = "Boeuf haché", energy: str = "250") -> int:
    return foods.create(engine, USER, FoodForm(name, "raw", None, {"energy": energy}), NOW)


def recipe(engine: Engine) -> int:
    return recipes.create(engine, USER, RecipeForm("Bolognaise maison", "4", "800"), NOW)


def send(client: TestClient, method: str, path: str, body: dict[str, object] | None = None) -> object:
    return client.request(method, path, json=body or {}, headers=HTMX)


def test_list_and_new_pages(client: TestClient, migrated_engine: Engine) -> None:
    empty = client.get("/recettes", headers=PAGE)
    assert_secure_page(empty, 200)
    assert TEXT("recipes.empty_text") in empty.text
    made = recipe(migrated_engine)
    recipes.add_item(migrated_engine, USER, made, food(migrated_engine), "400")
    listed = client.get("/recettes", headers=PAGE)
    assert "Bolognaise maison" in listed.text and "4 portions" in listed.text
    assert f"250{KCAL} par portion" in listed.text  # 400 g of beef at 250 kcal / 100 g, over 4 servings
    form = client.get("/recettes/nouvelle", headers=PAGE)
    assert_secure_page(form, 200)
    assert 'value="4"' in form.text and 'name="cooked_grams"' in form.text
    assert_secure_page(client.get("/recettes?archives=1", headers=PAGE), 200)


def test_the_cooked_weight_prefill_is_grouped(client: TestClient, migrated_engine: Engine) -> None:
    made = recipes.create(migrated_engine, USER, RecipeForm("Bolo", "2", "1250"), NOW)
    page = client.get(f"/recettes/{made}", headers=PAGE)
    assert re.search(
        r'name="cooked_grams"[^>]*value="1\u202f250"|value="1\u202f250"[^>]*name="cooked_grams"', page.text
    )


def test_create_redirects_to_the_new_recipe(client: TestClient) -> None:
    created = send(client, "POST", "/recettes", {"name": "Chili", "servings": "6", "cooked_grams": ""})
    assert created.status_code == 204
    path = created.headers["hx-redirect"]
    assert path.startswith("/recettes/")
    page = client.get(path, headers=PAGE)
    assert_secure_page(page, 200)
    assert "Chili" in page.text and "6" in page.text


def test_create_refusals_keep_the_typed_texts(client: TestClient, migrated_engine: Engine) -> None:
    made = send(client, "POST", "/recettes", {"name": "", "servings": "101", "cooked_grams": "60000"})
    assert made.status_code == 200
    for key in ("required", "servings_range", "cooked_weight_too_large"):
        assert TEXT(f"catalog.error.{key}") in made.text
    assert 'value="101"' in made.text and 'value="60000"' in made.text and 'aria-invalid="true"' in made.text
    food(migrated_engine, "Pâtes")
    taken = send(client, "POST", "/recettes", {"name": "pâtes", "servings": "2"})
    assert taken.status_code == 200 and TEXT("catalog.error.recipe_name_taken") in taken.text


def test_recipe_page_shows_every_nutrition_view(client: TestClient, migrated_engine: Engine) -> None:
    made = recipe(migrated_engine)
    recipes.add_item(migrated_engine, USER, made, food(migrated_engine), "400")
    page = client.get(f"/recettes/{made}", headers=PAGE)
    assert_secure_page(page, 200)
    assert triggers_without_slot(page.text) == []
    assert "Boeuf haché" in page.text and "1000" in page.text  # the whole recipe, kcal
    assert f"250{KCAL}" in page.text  # per serving: 1000 / 4
    assert f"125{KCAL}" in page.text  # per 100 g: 1000 kcal over the 800 g cooked
    assert TEXT("food_log.partial") in page.text  # the beef has only an energy value


def test_update_refreshes_the_nutrients_out_of_band(client: TestClient, migrated_engine: Engine) -> None:
    made = recipe(migrated_engine)
    recipes.add_item(migrated_engine, USER, made, food(migrated_engine), "400")
    saved = send(client, "PATCH", f"/recettes/{made}", {"name": "Bolo", "servings": "2", "cooked_grams": ""})
    assert saved.status_code == 200 and TEXT("status.saved") in saved.text
    assert f"500{KCAL}" in saved.text and 'hx-swap-oob="true"' in saved.text
    refused = send(
        client, "PATCH", f"/recettes/{made}", {"name": "Bolo", "servings": "0", "cooked_grams": ""}
    )
    assert TEXT("catalog.error.servings_range") in refused.text
    assert recipes.get(migrated_engine, USER, made).servings == 2


def test_ingredient_search_add_edit_remove(client: TestClient, migrated_engine: Engine) -> None:
    made = recipe(migrated_engine)
    beef = food(migrated_engine)
    other = recipes.create(migrated_engine, USER, RecipeForm("Boeuf bourguignon", "2", None), NOW)
    results = client.get(f"/recettes/{made}/ingredients/recherche?q=boeuf", headers=HTMX)
    assert (
        "Boeuf haché" in results.text and "Boeuf bourguignon" not in results.text
    )  # no recipe as ingredient
    assert client.get(f"/recettes/{made}/ingredients/recherche?q=", headers=HTMX).status_code == 200
    added = send(client, "POST", f"/recettes/{made}/ingredients", {"food_id": beef, "grams": "500"})
    assert added.status_code == 200 and TEXT("status.saved") not in added.text and "500" in added.text
    (item,) = recipes.get(migrated_engine, USER, made).items
    again = send(client, "POST", f"/recettes/{made}/ingredients", {"food_id": beef, "grams": "10"})
    assert TEXT("catalog.error.ingredient_taken") in again.text
    nested = send(client, "POST", f"/recettes/{made}/ingredients", {"food_id": other, "grams": "10"})
    assert TEXT("catalog.error.ingredient_is_recipe") in nested.text
    bad = send(
        client,
        "POST",
        f"/recettes/{made}/ingredients",
        {"food_id": food(migrated_engine, "Sel"), "grams": "0"},
    )
    assert TEXT("catalog.error.must_be_positive") in bad.text
    changed = send(client, "PATCH", f"/recettes/{made}/ingredients/{item.id}", {"grams": "600"})
    assert changed.status_code == 200 and "1\u202f500" in changed.text  # 600 g at 250 kcal / 100 g
    too_big = send(client, "PATCH", f"/recettes/{made}/ingredients/{item.id}", {"grams": "20001"})
    assert TEXT("catalog.error.ingredient_too_large") in too_big.text
    removed = send(client, "DELETE", f"/recettes/{made}/ingredients/{item.id}")
    assert removed.status_code == 200
    assert recipes.get(migrated_engine, USER, made).items == ()


def test_archive_and_restore(client: TestClient, migrated_engine: Engine) -> None:
    made = recipe(migrated_engine)
    archived = send(client, "POST", f"/recettes/{made}/archive")
    assert archived.status_code == 200 and TEXT("recipe.archived_announce") in archived.text
    assert recipes.get(migrated_engine, USER, made).archived
    page = client.get(f"/recettes/{made}", headers=PAGE)
    assert page.status_code == 200 and TEXT("tag.archived_f") in page.text
    assert "Bolognaise" in client.get("/recettes?archives=1", headers=PAGE).text
    assert "Bolognaise" not in client.get("/recettes", headers=PAGE).text
    refused = send(client, "PATCH", f"/recettes/{made}", {"name": "X", "servings": "2"})
    assert refused.status_code == 200 and recipes.get(migrated_engine, USER, made).name == "Bolognaise maison"
    restored = send(client, "DELETE", f"/recettes/{made}/archive")
    assert restored.status_code == 200 and TEXT("recipe.restored_announce") in restored.text
    assert not recipes.get(migrated_engine, USER, made).archived


def test_aliases_use_the_food_routes(client: TestClient, migrated_engine: Engine) -> None:
    made = recipe(migrated_engine)
    assert send(client, "POST", f"/aliments/{made}/alias", {"alias": "bolo"}).status_code == 200
    assert "bolo" in client.get(f"/recettes/{made}", headers=PAGE).text
    assert [f.id for f in foods.search(migrated_engine, USER, "bolo")] == [made]


def test_a_recipe_is_redirected_from_the_food_page_and_a_food_is_not_a_recipe(
    client: TestClient, migrated_engine: Engine
) -> None:
    made, plain = recipe(migrated_engine), food(migrated_engine)
    redirect = client.get(f"/aliments/{made}", headers=PAGE, follow_redirects=False)
    assert (redirect.status_code, redirect.headers["location"]) == (303, f"/recettes/{made}")
    assert client.get(f"/recettes/{plain}", headers=PAGE).status_code == 404
    listed = client.get("/aliments", headers=PAGE).text
    assert "Boeuf haché" in listed and "Bolognaise" not in listed
    hits = client.get("/aliments?q=bolognaise", headers=HTMX)
    assert hits.status_code == 200


def test_forged_and_unknown_ids_are_404(client: TestClient, migrated_engine: Engine) -> None:
    made, plain = recipe(migrated_engine), food(migrated_engine)
    for path in (
        "/recettes/9999",
        "/recettes/0",
        "/recettes/-1",
        f"/recettes/{MAX_ID + 1}",
        f"/recettes/{plain}",
    ):
        assert client.get(path, headers=PAGE).status_code == 404, path
    for method, path, body in (
        ("PATCH", "/recettes/9999", {"name": "x", "servings": "1"}),
        ("POST", "/recettes/9999/archive", {}),
        ("POST", "/recettes/9999/ingredients", {"food_id": plain, "grams": "1"}),
        ("POST", f"/recettes/{made}/ingredients", {"food_id": 9999, "grams": "1"}),
        ("POST", f"/recettes/{made}/ingredients", {"grams": "1"}),
        ("PATCH", f"/recettes/{made}/ingredients/9999", {"grams": "1"}),
        ("DELETE", f"/recettes/{made}/ingredients/9999", {}),
    ):
        assert send(client, method, path, body).status_code == 404, (method, path)
    assert client.get("/recettes/9999/ingredients/recherche?q=a", headers=HTMX).status_code == 404


def test_non_get_requests_are_json_only(client: TestClient, migrated_engine: Engine) -> None:
    made = recipe(migrated_engine)
    for method, path in (
        ("POST", "/recettes"),
        ("PATCH", f"/recettes/{made}"),
        ("POST", f"/recettes/{made}/ingredients"),
        ("POST", f"/recettes/{made}/archive"),
    ):
        assert client.request(method, path, data={"name": "x"}, headers=HTMX).status_code == 415


@pytest.mark.parametrize("path", ["/recettes", "/recettes/nouvelle"])
def test_pages_hold_no_inline_script_or_external_resource(client: TestClient, path: str) -> None:
    assert_secure_page(client.get(path, headers=PAGE), 200)
