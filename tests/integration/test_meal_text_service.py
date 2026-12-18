"""Text meal parsing operations (A1): the retry rule, stored failures, reprocessing and the
corrections remembered by a commit."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm

from upkeep.domain.meal_resolution import CommitBody, CommitItem
from upkeep.services import food_log, foods, meal_text, recipes
from upkeep.services.ai_inputs import AiInputError
from upkeep.services.food_log import EntryInput
from upkeep.services.foods import FoodForm
from upkeep.services.llm import LlmError
from upkeep.services.meal_text import CaptureForm
from upkeep.services.recipes import RecipeForm
from upkeep.storage import schema

USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
FORM = CaptureForm("un bol de lentilles", "2026-11-03", "lunch")
BOWL = json.dumps({"items": [{"name": "lentilles", "quantity": 1, "unit": "bol"}]})


def stored(engine: Engine) -> sa.Row:
    with engine.connect() as connection:
        return connection.execute(sa.select(schema.raw_input)).one()


def test_an_invalid_answer_is_retried_once_with_the_problem(migrated_engine: Engine) -> None:
    llm = FakeLlm("not json", BOWL)
    raw_id = meal_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    assert len(llm.calls) == 2 and stored(migrated_engine).status == "parsed"
    assert [m.role for m in llm.calls[1]] == ["system", "user", "assistant", "user"]
    assert llm.calls[1][2].content == "not json" and "not valid JSON" in llm.calls[1][3].content
    assert meal_text.draft(migrated_engine, USER, raw_id).status == "parsed"


def test_two_invalid_answers_fail_with_the_text_kept(migrated_engine: Engine) -> None:
    llm = FakeLlm("nope")
    meal_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    row = stored(migrated_engine)
    assert len(llm.calls) == 2
    assert (row.status, row.error_code, row.text) == ("failed", "invalid_answer", FORM.text)


def test_a_truncated_answer_counts_as_invalid(migrated_engine: Engine) -> None:
    llm = FakeLlm(BOWL, truncated=True)
    meal_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    assert len(llm.calls) == 2 and stored(migrated_engine).error_code == "invalid_answer"


def test_a_gateway_error_is_stored_and_reprocessable(migrated_engine: Engine) -> None:
    llm = FakeLlm(LlmError("ai_busy", "provider_rate_limited"), BOWL)
    raw_id = meal_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    row = stored(migrated_engine)
    assert (row.status, row.error_code, row.upstream_code) == ("failed", "ai_busy", "provider_rate_limited")
    meal_text.reprocess(migrated_engine, llm, USER, raw_id, NOW)
    row = stored(migrated_engine)
    assert (row.status, row.error_code, row.run_id) == ("parsed", None, "run-2")


def test_a_committed_text_is_final(migrated_engine: Engine) -> None:
    lentils = foods.create(
        migrated_engine, USER, FoodForm("Lentilles", "cooked", None, {"energy": "116"}), NOW
    )
    llm = FakeLlm(BOWL)
    raw_id = meal_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    body = CommitBody("2026-11-03", "lunch", (CommitItem("0", lentils, "250"),))
    meal_text.commit(migrated_engine, USER, raw_id, body, NOW, TODAY)
    for attempt in (
        lambda: meal_text.reprocess(migrated_engine, llm, USER, raw_id, NOW),
        lambda: meal_text.commit(migrated_engine, USER, raw_id, body, NOW, TODAY),
    ):
        with pytest.raises(AiInputError) as caught:
            attempt()
        assert caught.value.code == "raw_input_committed"


def test_a_remembered_correction_is_used_by_the_next_parse(migrated_engine: Engine) -> None:
    lentils = foods.create(
        migrated_engine, USER, FoodForm("Lentilles", "cooked", None, {"energy": "116"}), NOW
    )
    llm = FakeLlm(BOWL)
    raw_id = meal_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    first = meal_text.draft(migrated_engine, USER, raw_id).rows[0]
    assert first.state == "check" and first.food is not None and first.food.id == lentils  # D-168
    body = CommitBody("2026-11-03", "lunch", (CommitItem("0", lentils, "250", None, None, True),))
    meal_text.commit(migrated_engine, USER, raw_id, body, NOW, TODAY)
    portions = foods.get_detail(migrated_engine, USER, lentils).portions
    assert [(p.label, p.grams) for p in portions] == [("bol", 250)]
    second_id = meal_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    second = meal_text.draft(migrated_engine, USER, second_id).rows[0]
    assert (second.state, second.grams_text, second.portion_id) == ("ok", "250", portions[0].id)
    assert second.amounts is not None and second.amounts.values["energy"] == 290


def _food(engine: Engine, name: str, energy: str = "100") -> int:
    return foods.create(engine, USER, FoodForm(name, "cooked", None, {"energy": energy}), NOW)


def test_the_committed_view_shows_the_day_meal_and_count_actually_written(migrated_engine: Engine) -> None:
    rice, pasta, sauce, cheese = (
        _food(migrated_engine, name) for name in ("Riz", "Pâtes", "Sauce tomate", "Parmesan")
    )
    _food(migrated_engine, "Pomme")
    extraction = {
        "items": [
            {"name": "pomme", "quantity": 1, "unit": None},
            {"name": "riz", "quantity": 150, "unit": "g"},
            {
                "name": "pâtes sauce tomate",
                "quantity": 1,
                "unit": "assiette",
                "parts": [
                    {"name": "pâtes", "quantity": 200, "unit": "g"},
                    {"name": "sauce tomate", "quantity": 100, "unit": "g"},
                    {"name": "parmesan", "quantity": 10, "unit": "g"},
                ],
            },
        ]
    }
    form = CaptureForm("une pomme, du riz et des pâtes", "2026-11-03", "dinner")
    raw_id = meal_text.submit(migrated_engine, FakeLlm(json.dumps(extraction)), USER, form, NOW, TODAY)
    items = (
        CommitItem("1", rice, "150"),
        CommitItem("2.0", pasta, "200"),
        CommitItem("2.1", sauce, "100"),
        CommitItem("2.2", cheese, "10"),
    )
    result = meal_text.commit(
        migrated_engine, USER, raw_id, CommitBody("2026-11-02", "lunch", items), NOW, TODAY
    )
    assert (result.local_date, result.meal, len(result.entry_ids)) == (date(2026, 11, 2), "lunch", 4)
    view = meal_text.draft(migrated_engine, USER, raw_id)
    assert (view.status, view.local_date, view.meal, view.committed_count) == (
        "committed",
        "2026-11-02",
        "lunch",
        4,
    )
    summary = meal_text.recent(migrated_engine, USER)[0]
    assert (summary.local_date, summary.meal) == ("2026-11-02", "lunch")


def test_an_auto_matched_food_without_a_readable_quantity_gets_the_low_default(
    migrated_engine: Engine,
) -> None:
    rice = _food(migrated_engine, "Riz", "130")
    extraction = {"items": [{"name": "riz", "quantity": None, "unit": None}]}
    form = CaptureForm("du riz", "2026-11-03", "lunch")
    raw_id = meal_text.submit(migrated_engine, FakeLlm(json.dumps(extraction)), USER, form, NOW, TODAY)
    row = meal_text.draft(migrated_engine, USER, raw_id).rows[0]
    assert row.food is not None and row.food.id == rice
    assert (row.state, row.grams_text, row.quantity_confidence) == ("check", "100", "low")
    assert row.amounts is not None and row.amounts.values["energy"] == 130
    assert meal_text.draft(migrated_engine, USER, raw_id).can_commit
    typed = meal_text.draft(migrated_engine, USER, raw_id, {"0": meal_text.ItemChoice(grams="150")}).rows[0]
    assert (typed.state, typed.grams_text, typed.quantity_confidence) == ("ok", "150", "high")
    body = CommitBody("2026-11-03", "lunch", (CommitItem("0", rice, "150"),))
    assert len(meal_text.commit(migrated_engine, USER, raw_id, body, NOW, TODAY).entry_ids) == 1


def test_a_default_quantity_is_never_offered_or_remembered_as_a_portion(migrated_engine: Engine) -> None:
    lentils = _food(migrated_engine, "Lentilles", "116")
    raw_id = meal_text.submit(migrated_engine, FakeLlm(BOWL), USER, FORM, NOW, TODAY)
    row = meal_text.draft(migrated_engine, USER, raw_id).rows[0]
    assert (row.state, row.grams_text, row.corrections.portion) == ("check", "100", None)
    body = CommitBody("2026-11-03", "lunch", (CommitItem("0", lentils, "100", None, None, True),))
    meal_text.commit(migrated_engine, USER, raw_id, body, NOW, TODAY)
    assert foods.get_detail(migrated_engine, USER, lentils).portions == ()


def test_a_quantity_stepped_back_to_the_default_is_still_the_default(migrated_engine: Engine) -> None:
    _food(migrated_engine, "Lentilles", "116")
    raw_id = meal_text.submit(migrated_engine, FakeLlm(BOWL), USER, FORM, NOW, TODAY)
    up = meal_text.draft(migrated_engine, USER, raw_id, {"0": meal_text.ItemChoice(step="grams:up")}).rows[0]
    assert (up.grams_text, up.quantity_confidence) == ("110", "high") and up.corrections.portion is not None
    back = meal_text.ItemChoice(grams="110", step="grams:down")
    row = meal_text.draft(migrated_engine, USER, raw_id, {"0": back}).rows[0]
    assert (row.grams_text, row.quantity_confidence, row.corrections.portion) == ("100", "low", None)


def test_the_committed_count_keeps_an_entry_moved_or_deleted_afterwards(migrated_engine: Engine) -> None:
    lentils = _food(migrated_engine, "Lentilles", "116")
    raw_id = meal_text.submit(migrated_engine, FakeLlm(BOWL), USER, FORM, NOW, TODAY)
    body = CommitBody("2026-11-03", "lunch", (CommitItem("0", lentils, "250"),))
    (entry,) = meal_text.commit(migrated_engine, USER, raw_id, body, NOW, TODAY).entry_ids
    food_log.update_entry(
        migrated_engine, USER, entry, EntryInput("dinner", lentils, None, "250", None, "estimated"), TODAY
    )
    assert meal_text.draft(migrated_engine, USER, raw_id).committed_count == 1
    food_log.delete_entry(migrated_engine, USER, entry, NOW)
    assert meal_text.draft(migrated_engine, USER, raw_id).committed_count == 1


def test_a_recipe_without_a_readable_quantity_defaults_to_one_serving(migrated_engine: Engine) -> None:
    lentils = _food(migrated_engine, "Lentilles", "116")
    soup = recipes.create(migrated_engine, USER, RecipeForm("Soupe maison", "4", None), NOW)
    recipes.add_item(migrated_engine, USER, soup, lentils, "400")
    extraction = {"items": [{"name": "soupe maison", "quantity": None, "unit": "bol"}]}
    raw_id = meal_text.submit(migrated_engine, FakeLlm(json.dumps(extraction)), USER, FORM, NOW, TODAY)
    row = meal_text.draft(migrated_engine, USER, raw_id).rows[0]
    assert row.food is not None and row.food.id == soup
    assert row.state in ("check", "ok") and row.servings_text == "1" and row.corrections.portion is None


def test_a_dish_part_without_a_readable_quantity_starts_at_the_default(migrated_engine: Engine) -> None:
    _food(migrated_engine, "Pâtes", "150")
    _food(migrated_engine, "Sauce tomate", "50")
    parts = [
        {"name": "pâtes", "quantity": 200, "unit": "g"},
        {"name": "sauce tomate", "quantity": None, "unit": None},
    ]
    extraction = {"items": [{"name": "pâtes à la sauce", "quantity": 1, "unit": "assiette", "parts": parts}]}
    raw_id = meal_text.submit(migrated_engine, FakeLlm(json.dumps(extraction)), USER, FORM, NOW, TODAY)
    sauce = meal_text.draft(migrated_engine, USER, raw_id).rows[0].parts[1]
    assert (sauce.state, sauce.grams_text, sauce.quantity_confidence) == ("check", "100", "low")
