"""The shared raw input life cycle (V1, D-211): one retry, stored failures, reprocessing, subject
isolation, guarded outcome writes."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm

from upkeep.domain import session_report as rules
from upkeep.domain.errors import NotFoundError
from upkeep.services import ai_inputs, meal_text, session_text
from upkeep.services.ai_inputs import AiInputError
from upkeep.services.llm import LLM_ERROR_CODES, LlmError
from upkeep.services.meal_text import CaptureForm
from upkeep.services.session_text import ReportForm
from upkeep.storage import raw_inputs
from upkeep.storage import schema as s

USER = 1
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
GOOD = json.dumps({"exercises": [{"name": "tractions", "sets": [{"count": 3, "reps": 10}]}]})
FORM = ReportForm("tractions 3 fois 10", "2026-11-03")


def stored(engine: Engine) -> sa.Row:
    with engine.connect() as connection:
        return connection.execute(sa.select(s.raw_input).order_by(s.raw_input.c.id.desc())).first()


def test_invalid_then_valid_is_parsed_after_two_calls_carrying_the_problem(migrated_engine: Engine) -> None:
    llm = FakeLlm("{nope", GOOD)
    session_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    row = stored(migrated_engine)
    assert (row.status, row.error_code, row.prompt_version, row.run_id) == (
        "parsed",
        None,
        "session-v1",
        "run-2",
    )
    assert [m.role for m in llm.calls[1]] == ["system", "user", "assistant", "user"]
    assert llm.calls[1][2].content == "{nope" and "not valid JSON" in llm.calls[1][3].content


def test_schema_violation_is_retried_with_the_field_named(migrated_engine: Engine) -> None:
    llm = FakeLlm(json.dumps({"exercises": [{"name": "x", "sets": [{"count": 0}]}]}), GOOD)
    session_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    assert "count" in llm.calls[1][3].content and stored(migrated_engine).status == "parsed"


def test_invalid_twice_fails_with_invalid_answer_and_keeps_the_text(migrated_engine: Engine) -> None:
    llm = FakeLlm("prose")
    session_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    row = stored(migrated_engine)
    assert len(llm.calls) == 2
    assert (row.status, row.error_code, row.text, row.parse_json) == (
        "failed",
        "invalid_answer",
        FORM.text,
        None,
    )


def test_truncated_answers_retry_then_fail(migrated_engine: Engine) -> None:
    llm = FakeLlm(GOOD, truncated=True)
    session_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    assert len(llm.calls) == 2 and stored(migrated_engine).error_code == "invalid_answer"


def test_a_blank_first_answer_retries_without_a_blank_message(migrated_engine: Engine) -> None:
    llm = FakeLlm("", GOOD)
    session_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    assert [m.role for m in llm.calls[1]] == ["system", "user", "user"] and stored(
        migrated_engine
    ).status == "parsed"


def test_a_fenced_answer_is_accepted_without_retry(migrated_engine: Engine) -> None:
    llm = FakeLlm(f"```json\n{GOOD}\n```")
    session_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    assert len(llm.calls) == 1 and stored(migrated_engine).status == "parsed"


def test_an_llm_error_is_stored_with_the_text_kept_not_retried_and_reprocessable(
    migrated_engine: Engine,
) -> None:
    llm = FakeLlm(LlmError("ai_busy", "up_x"), GOOD)
    raw_id = session_text.submit(migrated_engine, llm, USER, FORM, NOW, TODAY)
    row = stored(migrated_engine)
    assert (row.status, row.error_code, row.upstream_code, row.text) == (
        "failed",
        "ai_busy",
        "up_x",
        FORM.text,
    )
    assert len(llm.calls) == 1
    session_text.reprocess(migrated_engine, llm, USER, raw_id, NOW)
    row = stored(migrated_engine)
    assert (row.status, row.error_code, row.upstream_code) == ("parsed", None, None)


def test_every_declared_llm_error_code_is_stored(migrated_engine: Engine) -> None:
    for code in LLM_ERROR_CODES:
        session_text.submit(migrated_engine, FakeLlm(LlmError(code)), USER, FORM, NOW, TODAY)
        assert stored(migrated_engine).error_code == code


def test_a_timeout_during_reprocess_is_stored_again(migrated_engine: Engine) -> None:
    raw_id = session_text.submit(migrated_engine, FakeLlm(GOOD), USER, FORM, NOW, TODAY)
    session_text.reprocess(migrated_engine, FakeLlm(LlmError("ai_timeout")), USER, raw_id, NOW)
    row = stored(migrated_engine)
    assert (row.status, row.error_code, row.parse_json) == ("failed", "ai_timeout", None)


def test_a_committed_input_is_not_reprocessed(migrated_engine: Engine) -> None:
    raw_id = session_text.submit(migrated_engine, FakeLlm(GOOD), USER, FORM, NOW, TODAY)
    with migrated_engine.begin() as connection:
        raw_inputs.mark_committed(connection, raw_id, "2026-11-03", None, "2026-11-03T18:00:00Z")
    with pytest.raises(AiInputError) as caught:
        session_text.reprocess(migrated_engine, FakeLlm(GOOD), USER, raw_id, NOW)
    assert caught.value.code == "raw_input_committed"


def test_the_other_subject_and_the_other_user_are_not_found(migrated_engine: Engine) -> None:
    session_id = session_text.submit(migrated_engine, FakeLlm(GOOD), USER, FORM, NOW, TODAY)
    meal_id = meal_text.submit(
        migrated_engine,
        FakeLlm('{"items": []}'),
        USER,
        CaptureForm("rien", "2026-11-03", "lunch"),
        NOW,
        TODAY,
    )
    with pytest.raises(NotFoundError):
        meal_text.reprocess(migrated_engine, FakeLlm(), USER, session_id, NOW)
    with pytest.raises(NotFoundError):
        session_text.reprocess(migrated_engine, FakeLlm(), USER, meal_id, NOW)
    with pytest.raises(NotFoundError):
        session_text.discard(migrated_engine, USER, meal_id, NOW)
    with pytest.raises(NotFoundError):
        session_text.draft(migrated_engine, USER, meal_id, TODAY)
    with pytest.raises(NotFoundError):
        session_text.reprocess(migrated_engine, FakeLlm(GOOD), 2, session_id, NOW)
    with pytest.raises(NotFoundError):
        session_text.discard(migrated_engine, USER, 9999, NOW)


def test_recent_lists_are_filtered_by_subject(migrated_engine: Engine) -> None:
    session_text.submit(migrated_engine, FakeLlm(GOOD), USER, FORM, NOW, TODAY)
    meal_text.submit(
        migrated_engine,
        FakeLlm('{"items": []}'),
        USER,
        CaptureForm("rien", "2026-11-03", "lunch"),
        NOW,
        TODAY,
    )
    assert [r.text for r in ai_inputs.recent_rows(migrated_engine, USER, "session", 10)] == [FORM.text]
    assert [r.text for r in ai_inputs.recent_rows(migrated_engine, USER, "meal", 10)] == ["rien"]
    assert [r.snippet for r in session_text.recent(migrated_engine, USER)] == [FORM.text]
    assert [r.snippet for r in meal_text.recent(migrated_engine, USER)] == ["rien"]
    assert ai_inputs.recent_rows(migrated_engine, 2, "session", 10) == []
    with migrated_engine.connect() as connection:
        assert raw_inputs.get(connection, USER, 1, "meal") is None
        assert raw_inputs.get(connection, USER, 1, "session") is not None
        assert raw_inputs.get(connection, 2, 1, "session") is None


def test_the_outcome_is_not_written_once_discarded_or_committed(migrated_engine: Engine) -> None:
    raw_id = ai_inputs.store(
        migrated_engine, USER, "session", "t", "2026-11-03", None, rules.PROMPT_VERSION, NOW
    )
    session_text.discard(migrated_engine, USER, raw_id, NOW)
    ai_inputs.parse_stored(
        migrated_engine, FakeLlm(GOOD), raw_id, rules.report_messages("t"), rules.read_report, NOW
    )
    row = stored(migrated_engine)
    assert row.status == "pending" and row.parse_json is None


def test_ask_returns_the_model_and_run_of_the_good_answer() -> None:
    llm = FakeLlm("bad", GOOD, model="m1")
    parsed = ai_inputs.ask(llm, rules.report_messages("t"), rules.read_report)
    assert (parsed.model, parsed.run_id) == ("m1", "run-2") and parsed.value.exercises[0].name == "tractions"
    with pytest.raises(LlmError):
        ai_inputs.ask(FakeLlm(LlmError("ai_timeout")), rules.report_messages("t"), rules.read_report)
