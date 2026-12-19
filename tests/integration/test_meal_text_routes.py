"""Text meal parsing end to end (A1) through the TestClient and a scripted AI: capture, draft,
estimate, commit, failure and the absence of the feature without an AI adapter."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from request_status import triggers_without_slot
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm

from upkeep.config import Settings
from upkeep.services import devices, foods, recipes
from upkeep.services.foods import FoodForm
from upkeep.services.llm import LlmError
from upkeep.services.recipes import RecipeForm
from upkeep.storage import schema
from upkeep.web.app import CATALOG, create_app
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
HTMX = {"hx-request": "true"}
PAGE = {"accept": "text/html"}
USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
EXTRACTION = {
    "items": [
        {"name": "yaourt", "quantity": 1, "unit": None, "parts": None},
        {"name": "sauce pimentée", "quantity": 120, "unit": "g", "parts": None},
    ]
}
ESTIMATE = {
    "state": "as_sold",
    "energy_kcal": 90,
    "protein_g": 2.5,
    "carbohydrate_g": 12,
    "sugars_g": 8,
    "fat_g": 3,
    "saturated_fat_g": 1,
    "fibre_g": None,
    "salt_g": 1.2,
}


@pytest.fixture
def llm() -> FakeLlm:
    return FakeLlm(json.dumps(EXTRACTION))


@pytest.fixture
def ai_client(settings: Settings, migrated_engine: Engine, llm: FakeLlm) -> Iterator[TestClient]:
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False, llm=llm)
    with TestClient(app) as test_client:
        test_client.cookies.set(COOKIE_NAME, pair(migrated_engine))
        yield test_client


def pair(engine: Engine) -> str:
    token = devices.pair(engine, devices.add_device(engine, "test", NOW).code, NOW).token
    assert token is not None
    return token


def yogurt(engine: Engine) -> int:
    food = foods.create(engine, USER, FoodForm("Yaourt nature", "as_sold", None, {"energy": "60"}), NOW)
    foods.add_portion(engine, USER, food, "pot", "125")
    return food


def capture(client: TestClient, text: str = "un yaourt et 120 g de sauce pimentée") -> str:
    done = client.post(
        "/repas-texte",
        json={"text": text, "local_date": "2026-11-03", "meal": "lunch"},
        headers=HTMX,
    )
    assert done.status_code == 204
    return str(done.headers["HX-Redirect"])


def test_without_an_ai_adapter_the_feature_is_absent(client: TestClient) -> None:
    for path in ("/repas-texte", "/repas-texte/1", "/repas-texte/1/elements/0"):
        assert client.get(path, headers=PAGE).status_code == 404
    assert client.post("/repas-texte", json={}, headers=HTMX).status_code == 404
    day = client.get("/nutrition", headers=PAGE).text
    assert "repas-texte" not in day


def test_with_an_ai_adapter_the_day_view_links_to_the_capture_page(
    ai_client: TestClient, migrated_engine: Engine
) -> None:
    day = ai_client.get("/nutrition", headers=PAGE).text
    assert "/repas-texte?date=2026-11-03" in day
    panel = ai_client.get("/nutrition/2026-11-03/ajout?repas=lunch", headers=HTMX).text
    assert "/repas-texte?date=2026-11-03&amp;repas=lunch" in panel
    page = ai_client.get("/repas-texte", headers=PAGE)
    assert page.status_code == 200 and TEXT("meal_text.submit") in page.text
    assert triggers_without_slot(page.text) == []


def test_a_refused_capture_form_is_rendered_again(ai_client: TestClient, llm: FakeLlm) -> None:
    refused = ai_client.post(
        "/repas-texte", json={"text": " ", "local_date": "2026-11-03", "meal": "lunch"}, headers=HTMX
    )
    assert refused.status_code == 200 and TEXT("catalog.error.text_required") in refused.text
    assert llm.calls == []


def test_capture_draft_estimate_and_commit(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    yogurt_id = yogurt(migrated_engine)
    url = capture(ai_client)
    page = ai_client.get(url, headers=PAGE)
    assert page.status_code == 200
    assert "Yaourt nature" in page.text and TEXT("meal_text.state.unresolved") in page.text
    assert TEXT("meal_text.estimate_button") in page.text
    assert triggers_without_slot(page.text) == []
    assert len(llm.calls) == 1

    llm.push(json.dumps(ESTIMATE))
    estimate = ai_client.post(f"{url}/elements/1/estimation", json={}, headers=HTMX)
    assert estimate.status_code == 200 and "sauce pimentée" in estimate.text
    assert TEXT("meal_text.estimate_warning") in estimate.text
    form = {"name": "Sauce pimentée", "state": "as_sold", "confidence": "low", "energy": "90", "fat": "3"}
    saved = ai_client.post(f"{url}/elements/1/aliment", json=form, headers=HTMX)
    assert saved.status_code == 200 and "Sauce pimentée" in saved.text
    with migrated_engine.connect() as connection:
        row = connection.execute(
            sa.select(schema.food.c.source, schema.food.c.confidence).where(
                schema.food.c.name == "Sauce pimentée"
            )
        ).one()
    assert tuple(row) == ("llm_estimate", "low")

    sauce = foods.search(migrated_engine, USER, "Sauce pimentée")[0].id
    body = {
        "local_date": "2026-11-03",
        "meal": "lunch",
        "include": ["0", "1"],
        "food_0": str(yogurt_id),
        "grams_0": "125",
        "food_1": str(sauce),
        "grams_1": "120",
    }
    done = ai_client.post(f"{url}/validation", json=body, headers=HTMX)
    assert done.status_code == 204 and done.headers["HX-Redirect"] == "/nutrition/2026-11-03#repas-lunch"
    day = ai_client.get("/nutrition/2026-11-03", headers=PAGE).text
    assert "Yaourt nature" in day and "Sauce pimentée" in day
    with migrated_engine.connect() as connection:
        precisions = set(connection.execute(sa.select(schema.food_entry.c.precision)).scalars())
        status = connection.execute(sa.select(schema.raw_input.c.status)).scalar_one()
    assert precisions == {"estimated"} and status == "committed"
    assert TEXT("meal_text.committed_title") in ai_client.get(url, headers=PAGE).text
    again = ai_client.post(f"{url}/validation", json=body, headers=HTMX)
    assert again.status_code == 200 and TEXT("catalog.error.raw_input_committed") in again.text


def test_a_row_re_render_keeps_the_total_out_of_band(ai_client: TestClient, migrated_engine: Engine) -> None:
    yogurt_id = yogurt(migrated_engine)
    url = capture(ai_client)
    row = ai_client.get(f"{url}/elements/0?food_0={yogurt_id}&grams_0=125&pas=grams:up", headers=HTMX)
    assert row.status_code == 200 and 'value="130"' in row.text and 'id="brouillon-total"' in row.text
    assert ai_client.get(f"{url}/elements/9", headers=HTMX).status_code == 404
    found = ai_client.get(f"{url}/elements/1/recherche?q=yaourt", headers=HTMX)
    assert found.status_code == 200 and "Yaourt nature" in found.text


def test_an_unavailable_ai_leaves_a_failed_text_that_can_be_retried(
    ai_client: TestClient, llm: FakeLlm
) -> None:
    llm.script(LlmError("ai_unreachable"), json.dumps(EXTRACTION))  # the first call fails
    url = capture(ai_client)
    failed = ai_client.get(url, headers=PAGE)
    assert TEXT("ai_input.error.ai_unreachable") in failed.text and TEXT("action.retry") in failed.text
    assert triggers_without_slot(failed.text) == []
    assert ai_client.post(f"{url}/analyse", json={}, headers=HTMX).status_code == 204
    assert TEXT("meal_text.state.unresolved") in ai_client.get(url, headers=PAGE).text


def test_a_recipe_matched_by_name_is_one_row_in_servings(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    food = foods.create(migrated_engine, USER, FoodForm("Pâtes", "cooked", None, {"energy": "150"}), NOW)
    recipe = recipes.create(migrated_engine, USER, RecipeForm("Bolognaise maison", "2", None), NOW)
    recipes.add_item(migrated_engine, USER, recipe, food, "300")
    llm.script(json.dumps({"items": [{"name": "bolognaise maison", "quantity": 1, "unit": "assiette"}]}))
    url = capture(ai_client, "une assiette de bolognaise maison")
    page = ai_client.get(url, headers=PAGE).text
    assert ("Bolognaise maison" in page and TEXT("meal_text.state.check") in page) or TEXT(
        "meal_text.state.ok"
    ) in page
    assert 'name="servings_0"' in page


def test_discard_asks_then_removes(ai_client: TestClient) -> None:
    url = capture(ai_client)
    assert TEXT("meal_text.discard_confirm") in ai_client.get(f"{url}/suppression", headers=HTMX).text
    gone = ai_client.request("DELETE", url, json={}, headers=HTMX)
    assert gone.status_code == 204 and gone.headers["HX-Redirect"] == "/repas-texte"
    assert ai_client.get(url, headers=PAGE).status_code == 404


def _indicator_wired(html: str) -> bool:
    """Every `hx-indicator="#id"` points at an element of the page that carries `htmx-indicator`."""
    targets = re.findall(r'hx-indicator="#([^"]+)"', html)
    return bool(targets) and all(
        re.search(rf'id="{t}" class="loading htmx-indicator"', html) for t in targets
    )


def test_the_long_waits_show_their_loading_text(ai_client: TestClient, llm: FakeLlm) -> None:
    llm.script(LlmError("ai_timeout"), json.dumps(EXTRACTION), json.dumps({"items": []}))
    failed = capture(ai_client)
    assert _indicator_wired(ai_client.get(failed, headers=PAGE).text)
    assert ai_client.post(f"{failed}/analyse", json={}, headers=HTMX).status_code == 204
    assert _indicator_wired(ai_client.get(failed, headers=PAGE).text)  # the estimate button of a row
    llm.script(json.dumps({"items": []}))
    empty = capture(ai_client)
    assert _indicator_wired(ai_client.get(empty, headers=PAGE).text)  # the zero-item « Réessayer »


def test_the_committed_page_shows_where_and_how_many_entries_were_written(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    ids = [
        foods.create(migrated_engine, USER, FoodForm(name, "cooked", None, {"energy": "100"}), NOW)
        for name in ("Riz", "Pâtes", "Sauce tomate", "Parmesan", "Pomme")
    ]
    parts = [
        {"name": "pâtes", "quantity": 200, "unit": "g"},
        {"name": "sauce tomate", "quantity": 100, "unit": "g"},
        {"name": "parmesan", "quantity": 10, "unit": "g"},
    ]
    llm.script(
        json.dumps(
            {
                "items": [
                    {"name": "pomme", "quantity": 1, "unit": None},
                    {"name": "riz", "quantity": 150, "unit": "g"},
                    {"name": "pâtes sauce tomate", "quantity": 1, "unit": "assiette", "parts": parts},
                ]
            }
        )
    )
    url = capture(ai_client, "une pomme, du riz et des pâtes sauce tomate")
    body = {"local_date": "2026-11-02", "meal": "dinner", "include": ["1", "2.0", "2.1", "2.2"]}
    for key, food_id, grams in (
        ("1", ids[0], "150"),
        ("2.0", ids[1], "200"),
        ("2.1", ids[2], "100"),
        ("2.2", ids[3], "10"),
    ):
        body[f"food_{key}"], body[f"grams_{key}"] = str(food_id), grams
    done = ai_client.post(f"{url}/validation", json=body, headers=HTMX)
    assert done.status_code == 204
    page = ai_client.get(url, headers=PAGE).text
    expected = TEXT(
        "meal_text.committed_text",
        count=4,
        date=TEXT("date.numeric", day="02", month="11", year="2026"),
        meal=TEXT("meal.dinner"),
    )
    assert "/nutrition/2026-11-02#repas-dinner" in page and expected in page


def test_an_auto_matched_row_without_quantity_can_be_included_and_retyped(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    foods.create(migrated_engine, USER, FoodForm("Pomme", "as_sold", None, {"energy": "50"}), NOW)
    rice = foods.create(migrated_engine, USER, FoodForm("Riz", "cooked", None, {"energy": "130"}), NOW)
    llm.script(
        json.dumps(
            {
                "items": [
                    {"name": "pomme", "quantity": 1, "unit": None},
                    {"name": "riz", "quantity": None, "unit": None},
                ]
            }
        )
    )
    url = capture(ai_client, "une pomme et du riz")
    page = ai_client.get(url, headers=PAGE).text
    box = re.search(r'<input type="checkbox" name="include" value="1"[^>]*>', page)
    assert box is not None and "disabled" not in box.group(0) and "checked" in box.group(0)
    stepper = re.search(r'<input class="input stepper__input" id="quantite-1"[^>]*>', page)
    assert stepper is not None and 'hx-trigger="change"' in stepper.group(0)
    row = ai_client.get(f"{url}/elements/1?food_1={rice}&grams_1=150", headers=HTMX).text
    assert 'value="150"' in row and TEXT("meal_text.state.ok") in row
    body = {
        "local_date": "2026-11-03",
        "meal": "lunch",
        "include": ["1"],
        "food_1": str(rice),
        "grams_1": "150",
    }
    assert ai_client.post(f"{url}/validation", json=body, headers=HTMX).status_code == 204
    with migrated_engine.connect() as connection:
        grams = connection.execute(sa.select(schema.food_entry.c.grams)).scalars().all()
    assert grams == [150]


# --- the on-demand estimate: retry, failures and a refused save (2.0.0 audit, closed in R3)


def _food_count(engine: Engine) -> int:
    with engine.connect() as connection:
        return connection.execute(sa.select(sa.func.count()).select_from(schema.food)).scalar_one()


def test_an_unreadable_estimate_is_retried_once_then_shown_as_an_error(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    url = capture(ai_client)
    llm.script("not json")  # both the estimate call and its retry
    failed = ai_client.post(f"{url}/elements/1/estimation", json={}, headers=HTMX)
    assert failed.status_code == 200
    assert 'id="estimation-1"' in failed.text
    assert TEXT("ai_input.error.invalid_answer") in failed.text
    assert len(llm.calls) == 3  # the extraction, the estimate, its one retry
    assert any("not json" in message.content for message in llm.calls[2])  # the retry quotes it
    assert _food_count(migrated_engine) == 0


def test_an_estimate_read_on_its_retry_prefills_the_form(ai_client: TestClient, llm: FakeLlm) -> None:
    url = capture(ai_client)
    llm.script("not json", json.dumps(ESTIMATE))
    estimate = ai_client.post(f"{url}/elements/1/estimation", json={}, headers=HTMX)
    assert estimate.status_code == 200 and TEXT("meal_text.estimate_warning") in estimate.text
    assert len(llm.calls) == 3


def test_an_unavailable_ai_during_the_estimate_is_shown_as_an_error(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    url = capture(ai_client)
    llm.script(LlmError("ai_timeout", "provider_timeout"))
    failed = ai_client.post(f"{url}/elements/1/estimation", json={}, headers=HTMX)
    assert failed.status_code == 200 and TEXT("ai_input.error.ai_timeout") in failed.text
    assert len(llm.calls) == 2  # no retry after a transport error
    assert _food_count(migrated_engine) == 0


def test_a_refused_estimated_food_re_renders_the_form_with_its_error(
    ai_client: TestClient, migrated_engine: Engine
) -> None:
    url = capture(ai_client)
    form = {"name": " ", "state": "as_sold", "confidence": "low", "energy": "90"}
    refused = ai_client.post(f"{url}/elements/1/aliment", json=form, headers=HTMX)
    assert refused.status_code == 200
    assert TEXT("catalog.error.required") in refused.text
    assert "HX-Retarget" not in refused.headers  # the form stays where it is
    assert f"{url}/elements/1/aliment" in refused.text
    assert _food_count(migrated_engine) == 0


def test_a_nested_items_commit_body_is_accepted(ai_client: TestClient, migrated_engine: Engine) -> None:
    yogurt_id = yogurt(migrated_engine)
    url = capture(ai_client)
    body = {
        "local_date": "2026-11-03",
        "meal": "lunch",
        "items": [{"key": "0", "food_id": yogurt_id, "grams": "125", "remember": False}],
    }
    done = ai_client.post(f"{url}/validation", json=body, headers=HTMX)
    assert done.status_code == 204 and done.headers["HX-Redirect"] == "/nutrition/2026-11-03#repas-lunch"
    with migrated_engine.connect() as connection:
        rows = connection.execute(sa.select(schema.food_entry.c.food_id, schema.food_entry.c.grams)).all()
    assert [tuple(row) for row in rows] == [(yogurt_id, 125)]


def test_reprocessing_a_committed_text_is_refused_before_any_ai_call(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    yogurt_id = yogurt(migrated_engine)
    url = capture(ai_client)
    body = {
        "local_date": "2026-11-03",
        "meal": "lunch",
        "items": [{"key": "0", "food_id": yogurt_id, "grams": "125", "remember": False}],
    }
    assert ai_client.post(f"{url}/validation", json=body, headers=HTMX).status_code == 204
    calls = len(llm.calls)
    again = ai_client.post(f"{url}/analyse", json={}, headers=HTMX)
    assert again.status_code == 200 and "HX-Redirect" not in again.headers
    # The refusal re-renders the committed page (`web/ai.reprocess_response`); that page has no
    # status slot and the button swaps nothing, so the message is not shown: open point of the
    # 2026-12-17 audit outcome.
    assert TEXT("meal_text.committed_title") in again.text
    assert calls == len(llm.calls)  # refused before any AI call
    with migrated_engine.connect() as connection:
        status = connection.execute(sa.select(schema.raw_input.c.status)).scalar_one()
    assert status == "committed"
