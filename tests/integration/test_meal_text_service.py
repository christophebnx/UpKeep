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
from upkeep.services import foods, meal_text
from upkeep.services.foods import FoodForm
from upkeep.services.llm import LlmError
from upkeep.services.meal_text import CaptureForm, MealTextError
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
        with pytest.raises(MealTextError) as caught:
            attempt()
        assert caught.value.code == "raw_input_committed"


def test_a_remembered_correction_is_used_by_the_next_parse(migrated_engine: Engine) -> None:
    lentils = foods.create(
        migrated_engine, USER, FoodForm("Lentilles", "cooked", None, {"energy": "116"}), NOW
    )
    llm = FakeLlm(BOWL)
    raw_id = meal_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    first = meal_text.draft(migrated_engine, USER, raw_id).rows[0]
    assert first.state == "unresolved" and first.food is not None and first.food.id == lentils
    body = CommitBody("2026-11-03", "lunch", (CommitItem("0", lentils, "250", None, None, True),))
    meal_text.commit(migrated_engine, USER, raw_id, body, NOW, TODAY)
    portions = foods.get_detail(migrated_engine, USER, lentils).portions
    assert [(p.label, p.grams) for p in portions] == [("bol", 250)]
    second_id = meal_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    second = meal_text.draft(migrated_engine, USER, second_id).rows[0]
    assert (second.state, second.grams_text, second.portion_id) == ("ok", "250", portions[0].id)
    assert second.amounts is not None and second.amounts.values["energy"] == 290
