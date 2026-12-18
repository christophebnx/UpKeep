"""Extraction schema, prompts and answer reading (A1, D-163, D-165); the capture rules."""

from __future__ import annotations

import json
from datetime import time

import pytest

from upkeep.domain import meal_text as rules
from upkeep.domain.catalog import CatalogError


def reading(payload: object) -> rules.MealExtraction:
    return rules.read_extraction(json.dumps(payload))


def test_the_schema_accepts_an_item_with_parts() -> None:
    found = reading(
        {
            "items": [
                {
                    "name": "pâtes bolognaise",
                    "quantity": 1,
                    "unit": "assiette",
                    "parts": [{"name": "pâtes", "quantity": 200, "unit": "g"}],
                },
                {"name": "yaourt", "quantity": None, "unit": None},
            ]
        }
    )
    assert found.items[0].parts is not None and found.items[1].parts is None


@pytest.mark.parametrize(
    "payload",
    [
        {"items": [{"name": " ", "quantity": 1, "unit": None}]},
        {"items": [{"name": "x", "quantity": 0, "unit": None}]},
        {"items": [{"name": "x", "quantity": 1, "unit": None, "calories": 3}]},
        {"items": [{"name": "x", "quantity": 1, "unit": None}] * 31},
        {
            "items": [
                {
                    "name": "x",
                    "quantity": 1,
                    "unit": None,
                    "parts": [{"name": "y", "quantity": 1, "unit": None, "parts": []}],
                }
            ]
        },
        {"things": []},
    ],
)
def test_the_schema_refuses_bad_answers(payload: object) -> None:
    with pytest.raises(rules.AnswerError) as caught:
        reading(payload)
    assert 0 < len(caught.value.problem) <= rules.PROBLEM_MAX


def test_a_code_fence_is_stripped_but_prose_is_refused() -> None:
    body = '{"items": []}'
    assert rules.read_extraction(f"```json\n{body}\n```").items == []
    assert rules.read_extraction(f"  {body}\n").items == []
    with pytest.raises(rules.AnswerError):
        rules.read_extraction(f"Here you go: {body}")


def test_the_prompt_carries_the_schema_and_no_nutrient() -> None:
    system = rules.extraction_messages("un yaourt")[0][1]
    assert "MealExtraction" in system and "energy" not in system.split("Rules:")[0]
    user = rules.extraction_messages("un yaourt")[1]
    assert user == ("user", "Meal description:\n<<<\nun yaourt\n>>>")


def test_the_retry_repeats_the_conversation_and_ends_with_the_user() -> None:
    messages = rules.retry_messages("un yaourt", "oops", "items: Field required")
    assert [role for role, _ in messages] == ["system", "user", "assistant", "user"]
    assert "items: Field required" in messages[-1][1]
    assert [role for role, _ in rules.retry_messages("x", "  ", "p")] == ["system", "user", "user"]


def test_the_estimate_fills_the_food_form_in_display_units() -> None:
    estimate = rules.read_estimate(
        json.dumps(
            {
                "state": "raw",
                "energy_kcal": 52,
                "protein_g": 0.3,
                "carbohydrate_g": 12,
                "sugars_g": None,
                "fat_g": None,
                "saturated_fat_g": None,
                "fibre_g": 2.4,
                "salt_g": None,
            }
        )
    )
    texts = rules.estimate_form_texts(estimate)
    assert texts["energy"] == "52" and texts["state"] == "raw" and texts["sugars"] is None
    assert texts["protein"] == "0,3" and texts["fibre"] == "2,4"


def test_the_capture_rules() -> None:
    draft = rules.capture_draft(" un yaourt ", "2026-11-03", "lunch", "2026-11-03")
    assert (draft.text, draft.local_date, draft.meal) == ("un yaourt", "2026-11-03", "lunch")
    for raw, code in ((" ", "text_required"), ("x" * 2001, "text_too_long")):
        with pytest.raises(CatalogError) as caught:
            rules.capture_draft(raw, "2026-11-03", "lunch", "2026-11-03")
        assert caught.value.problems[0].code == code
    with pytest.raises(CatalogError) as future:
        rules.capture_draft("x", "2026-11-04", "lunch", "2026-11-03")
    assert future.value.problems[0].code == "date_in_future"
    with pytest.raises(CatalogError):
        rules.capture_draft("x", "2026-11-03", "brunch", "2026-11-03")


@pytest.mark.parametrize(
    ("at", "meal"),
    [
        (time(10, 29), "breakfast"),
        (time(10, 30), "lunch"),
        (time(14, 59), "lunch"),
        (time(15, 0), "snack"),
        (time(17, 59), "snack"),
        (time(18, 0), "dinner"),
    ],
)
def test_the_default_meal(at: time, meal: str) -> None:
    assert rules.default_meal(at) == meal


PINNED = {
    "meal-v1": "39119abb0ea67513c34fe71bbe0a2bbd5c8cdae080a4d1d58f459b64222a2b59",
    "estimate-v1": "cb023a6fa7ed73704b2c11f88f53c2de891efce5cfffeaae5302dd8295d72d6c",
}


def test_the_prompts_are_pinned_to_their_version() -> None:
    """A prompt change must bump its version (and this pin): the version is stored with each text."""
    import hashlib

    assert rules.PROMPT_VERSION == "meal-v1" and rules.ESTIMATE_PROMPT_VERSION == "estimate-v1"
    digest = hashlib.sha256(rules.system_prompt().encode()).hexdigest()
    assert digest == PINNED["meal-v1"], "prompt changed: bump PROMPT_VERSION and re-pin"
    digest = hashlib.sha256(rules.estimate_system_prompt().encode()).hexdigest()
    assert digest == PINNED["estimate-v1"], "estimate prompt changed: bump ESTIMATE_PROMPT_VERSION"


def test_estimate_messages_are_a_system_prompt_and_the_food() -> None:
    messages = rules.estimate_messages("Lentilles corail")
    assert [role for role, _ in messages] == ["system", "user"]
    assert messages[0][1] == rules.estimate_system_prompt()
    assert "Lentilles corail" in messages[1][1]
    assert "Lentilles corail" not in messages[0][1]
    assert messages != rules.estimate_messages("Riz")
