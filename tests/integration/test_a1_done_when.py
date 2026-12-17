"""Roadmap A1 « Done when » criteria, one group each, through the public web entry points
(TestClient, paired device, scripted `FakeLlm`): the pasta plate draft, failures, the absent
feature, the remembered « un bol », the live test's existence and exclusion."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm, StaticGateway

from upkeep.config import Settings
from upkeep.domain.foods import amounts
from upkeep.services import devices, foods, meal_text, recipes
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
PLATE = "une assiette de pâtes bolognaise et un yaourt"
EXTRACTION = {
    "items": [
        {
            "name": "pâtes bolognaise",
            "quantity": 1,
            "unit": "assiette",
            "parts": [
                {"name": "pâtes cuites", "quantity": 200, "unit": "g"},
                {"name": "sauce bolognaise", "quantity": 120, "unit": "g"},
            ],
        },
        {"name": "yaourt", "quantity": 1, "unit": None, "parts": None},
    ]
}
ESTIMATE = {
    "state": "as_sold",
    "energy_kcal": 95,
    "protein_g": 3,
    "carbohydrate_g": 6,
    "sugars_g": 4,
    "fat_g": 6,
    "saturated_fat_g": 1,
    "fibre_g": None,
    "salt_g": 1,
}
RESOLVED = {"ok", "check"}


@pytest.fixture
def llm() -> FakeLlm:
    return FakeLlm(json.dumps(EXTRACTION))


@pytest.fixture
def ai_client(settings: Settings, migrated_engine: Engine, llm: FakeLlm) -> Iterator[TestClient]:
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False, ai=StaticGateway(llm))
    with TestClient(app) as test_client:
        token = devices.pair(migrated_engine, devices.add_device(migrated_engine, "t", NOW).code, NOW).token
        assert token is not None
        test_client.cookies.set(COOKIE_NAME, token)
        yield test_client


def capture(client: TestClient, text: str, meal: str = "lunch") -> tuple[str, int]:
    body = {"text": text, "local_date": "2026-11-03", "meal": meal}
    done = client.post("/repas-texte", json=body, headers=HTMX)
    assert done.status_code == 204
    url = str(done.headers["HX-Redirect"])
    return url, int(url.rsplit("/", 1)[1])


def food(engine: Engine, name: str, energy: str, state: str = "cooked") -> int:
    return foods.create(engine, USER, FoodForm(name, state, None, {"energy": energy}), NOW)


def reference(engine: Engine) -> dict[str, int]:
    """Pasta, tomato sauce and yogurt (a pot of 125 g)."""
    ids = {
        "pasta": food(engine, "Pâtes cuites", "150"),
        "sauce": food(engine, "Sauce tomate", "60"),
        "yogurt": food(engine, "Yaourt nature", "60", "as_sold"),
    }
    foods.add_portion(engine, USER, ids["yogurt"], "pot", "125")
    return ids


def stored_energy(engine: Engine, food_id: int) -> int:
    with engine.connect() as connection:
        return int(
            connection.execute(
                sa.select(schema.food.c.energy).where(schema.food.c.id == food_id)
            ).scalar_one()
        )


# --- 1. the pasta plate


def test_the_plate_with_a_recipe_resolves_to_servings_and_a_pot_from_the_reference(
    ai_client: TestClient, migrated_engine: Engine
) -> None:
    ids = reference(migrated_engine)
    recipe = recipes.create(migrated_engine, USER, RecipeForm("Bolognaise maison", "2", None), NOW)
    recipes.add_item(migrated_engine, USER, recipe, ids["pasta"], "300")
    recipes.add_item(migrated_engine, USER, recipe, ids["sauce"], "200")
    foods.add_alias(migrated_engine, USER, recipe, "pâtes bolognaise")
    _, raw = capture(ai_client, PLATE)
    dish, yogurt = meal_text.draft(migrated_engine, USER, raw).rows
    assert (dish.name, yogurt.name) == ("pâtes bolognaise", "yaourt")
    assert dish.food is not None and dish.food.id == recipe and dish.servings_text == "1"
    assert dish.parts == () and dish.state in RESOLVED
    assert yogurt.food is not None and yogurt.food.id == ids["yogurt"] and yogurt.grams_text == "125"
    assert yogurt.state in RESOLVED
    expected = amounts([({"energy": stored_energy(migrated_engine, ids["yogurt"])}, 125)])
    assert yogurt.amounts is not None and yogurt.amounts.values["energy"] == expected.values["energy"] > 0


def test_without_the_alias_the_parts_are_the_rows_and_an_unknown_one_is_highlighted(
    ai_client: TestClient, migrated_engine: Engine
) -> None:
    ids = reference(migrated_engine)
    url, raw = capture(ai_client, PLATE)
    view = meal_text.draft(migrated_engine, USER, raw)
    dish = view.rows[0]
    assert dish.food is None and len(dish.parts) == 2
    pasta, sauce = dish.parts
    assert pasta.food is not None and pasta.food.id == ids["pasta"] and pasta.grams_text == "200"
    assert sauce.state == "unresolved" and sauce.food is None
    page = ai_client.get(url, headers=PAGE).text
    assert "draft-row--unresolved" in page and TEXT("meal_text.estimate_button") in page
    assert view.can_commit  # the resolved rows can still be added


def test_an_unknown_part_is_resolved_by_search_then_a_pick(
    ai_client: TestClient, migrated_engine: Engine
) -> None:
    ids = reference(migrated_engine)
    url, raw = capture(ai_client, PLATE)
    found = ai_client.get(f"{url}/elements/0.1/recherche?q=sauce", headers=HTMX)
    assert found.status_code == 200 and "Sauce tomate" in found.text
    row = ai_client.get(f"{url}/elements/0.1?aliment={ids['sauce']}", headers=HTMX)
    assert row.status_code == 200 and "Sauce tomate" in row.text
    picked = meal_text.draft(migrated_engine, USER, raw, {"0.1": meal_text.ItemChoice(food_id=ids["sauce"])})
    assert picked.rows[0].parts[1].state in RESOLVED


def test_an_unknown_part_can_be_saved_as_a_low_confidence_estimate(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    reference(migrated_engine)
    url, raw = capture(ai_client, PLATE)
    llm.push(json.dumps(ESTIMATE))
    form = ai_client.post(f"{url}/elements/0.1/estimation", json={}, headers=HTMX)
    assert form.status_code == 200 and TEXT("meal_text.estimate_warning") in form.text
    with migrated_engine.connect() as connection:  # nothing is written before the user saves
        estimated = sa.select(sa.func.count()).where(schema.food.c.source == "llm_estimate")
        assert connection.execute(estimated).scalar_one() == 0
    body = {"name": "Sauce bolognaise", "state": "as_sold", "confidence": "high", "energy": "95", "fat": "6"}
    assert ai_client.post(f"{url}/elements/0.1/aliment", json=body, headers=HTMX).status_code == 200
    with migrated_engine.connect() as connection:
        query = sa.select(schema.food.c.source, schema.food.c.confidence).where(
            schema.food.c.name == "Sauce bolognaise"
        )
        assert tuple(connection.execute(query).one()) == ("llm_estimate", "low")  # D-121 forces low
    assert (
        meal_text.draft(migrated_engine, USER, raw).rows[0].parts[1].food is not None
    )  # found by name next time


def test_a_nutrient_in_the_answer_is_refused_and_amounts_come_from_the_reference(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    ids = reference(migrated_engine)
    llm.script(
        json.dumps({"items": [{"name": "yaourt nature", "quantity": 125, "unit": "g", "calories": 9999}]})
    )
    _, raw = capture(ai_client, "125 g de yaourt nature")
    assert meal_text.draft(migrated_engine, USER, raw).status == "failed"  # the strict schema forbids it
    llm.script(json.dumps({"items": [{"name": "yaourt nature", "quantity": 125, "unit": "g"}]}))
    _, raw = capture(ai_client, "125 g de yaourt nature")
    row = meal_text.draft(migrated_engine, USER, raw).rows[0]
    expected = amounts([({"energy": stored_energy(migrated_engine, ids["yogurt"])}, 125)])
    assert row.amounts is not None and row.amounts.values["energy"] == expected.values["energy"]


# --- 2. failures


def test_invalid_json_is_retried_once_then_a_readable_error(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    llm.script("not json at all")
    url, _ = capture(ai_client, "un yaourt")
    assert len(llm.calls) == 2
    page = ai_client.get(url, headers=PAGE).text
    assert TEXT("ai.error.invalid_answer") in page and TEXT("action.retry") in page
    assert "Traceback" not in page and "ValidationError" not in page


def test_an_aiport_error_or_timeout_keeps_the_raw_input_for_a_reprocess(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    url, raw = "", 0
    for code in ("ai_timeout", "ai_unreachable", "ai_unavailable"):
        llm.script(LlmError(code))
        url, raw = capture(ai_client, f"un yaourt ({code})")
        with migrated_engine.connect() as connection:
            columns = (schema.raw_input.c.text, schema.raw_input.c.status, schema.raw_input.c.error_code)
            stored = connection.execute(sa.select(*columns).where(schema.raw_input.c.id == raw)).one()
        assert tuple(stored) == (f"un yaourt ({code})", "failed", code)
        assert TEXT(f"ai.error.{code}") in ai_client.get(url, headers=PAGE).text
    llm.script(json.dumps({"items": [{"name": "yaourt", "quantity": 1, "unit": None}]}))
    assert ai_client.post(f"{url}/analyse", json={}, headers=HTMX).status_code == 204
    assert meal_text.draft(migrated_engine, USER, raw).status == "parsed"


# --- 3. no aiport settings


def test_without_aiport_settings_the_feature_is_absent_and_nothing_else_changes(
    settings: Settings, client: TestClient
) -> None:
    assert settings.aiport is None
    for path in ("/repas-texte", "/repas-texte/1", "/repas-texte/1/elements/0", "/repas-texte/1/suppression"):
        assert client.get(path, headers=PAGE).status_code == 404
    for method, path in (
        ("POST", "/repas-texte"),
        ("POST", "/repas-texte/1/analyse"),
        ("DELETE", "/repas-texte/1"),
        ("POST", "/repas-texte/1/validation"),
    ):
        assert client.request(method, path, json={}, headers=HTMX).status_code == 404
    day = client.get("/nutrition/2026-11-03", headers=PAGE)
    panel = client.get("/nutrition/2026-11-03/ajout?repas=lunch", headers=HTMX)
    assert day.status_code == 200 and panel.status_code == 200
    assert "repas-texte" not in day.text + panel.text
    for page in ("/aliments", "/recettes", "/corps", "/historique"):
        assert client.get(page, headers=PAGE).status_code == 200


# --- 4. a correction is reused by the next parse


def _portions(engine: Engine, food_id: int) -> list[tuple[str, int]]:
    query = sa.select(schema.food_portion.c.label, schema.food_portion.c.grams).where(
        schema.food_portion.c.food_id == food_id, schema.food_portion.c.deleted_at.is_(None)
    )
    with engine.connect() as connection:
        return [(label, grams) for label, grams in connection.execute(query)]


def test_a_bowl_correction_is_remembered_by_the_next_parse(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    lentils = food(migrated_engine, "Lentilles cuites", "116")
    llm.script(json.dumps({"items": [{"name": "lentilles", "quantity": 1, "unit": "bol"}]}))
    url, raw = capture(ai_client, "un bol de lentilles")
    row = meal_text.draft(migrated_engine, USER, raw).rows[0]
    assert row.food is not None and row.food.id == lentils
    assert (row.state, row.grams_text, row.quantity_confidence) == ("check", "100", "low")  # D-168
    body = {
        "local_date": "2026-11-03",
        "meal": "lunch",
        "include": ["0"],
        "food_0": str(lentils),
        "grams_0": "250",
        "remember_0": "1",
    }
    assert ai_client.post(f"{url}/validation", json=body, headers=HTMX).status_code == 204
    assert [grams for _, grams in _portions(migrated_engine, lentils)] == [250]
    _, again = capture(ai_client, "un bol de lentilles")
    second = meal_text.draft(migrated_engine, USER, again).rows[0]
    assert second.grams_text == "250" and second.portion_id is not None and second.state in RESOLVED


def test_a_correction_rewrites_a_portion_and_past_entries_keep_their_grams(
    ai_client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    lentils = food(migrated_engine, "Lentilles cuites", "116")
    foods.add_portion(migrated_engine, USER, lentils, "bol", "200")
    llm.script(json.dumps({"items": [{"name": "lentilles", "quantity": 1, "unit": "bol"}]}))
    url, raw = capture(ai_client, "un bol de lentilles")
    first = meal_text.draft(migrated_engine, USER, raw).rows[0]
    assert first.grams_text == "200" and first.portion_id is not None
    keep = {
        "local_date": "2026-11-03",
        "meal": "lunch",
        "include": ["0"],
        "food_0": str(lentils),
        "grams_0": "200",
        "portion_0": str(first.portion_id),
    }
    assert ai_client.post(f"{url}/validation", json=keep, headers=HTMX).status_code == 204
    url2, raw2 = capture(ai_client, "un bol de lentilles")
    change = {**keep, "grams_0": "250", "remember_0": "1"}
    del change["portion_0"]
    assert ai_client.post(f"{url2}/validation", json=change, headers=HTMX).status_code == 204
    assert [grams for _, grams in _portions(migrated_engine, lentils)] == [250]
    with migrated_engine.connect() as connection:
        entries = sorted(connection.execute(sa.select(schema.food_entry.c.grams)).scalars())
    assert entries == [200, 250] and raw2 > raw


# --- 5. the live test


def test_the_live_test_exists_and_is_excluded_by_default() -> None:
    root = Path(__file__).parents[2]
    source = (root / "tests" / "live" / "test_aiport_live.py").read_text(encoding="utf-8")
    assert "pytest.mark.live" in source and "UPKEEP_LIVE_AIPORT_URL" in source
    assert re.search(r"-m 'not live'", (root / "pyproject.toml").read_text(encoding="utf-8"))
