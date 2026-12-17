"""Session dictation schema, prompt and answer reading (A2b, D-208, D-209)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from importlib import resources

import pytest

from upkeep.domain import llm_answers as answers
from upkeep.domain import session_dictation as rules

GOOD = {
    "date": None,
    "start_time": None,
    "duration_s": None,
    "location": None,
    "notes": None,
    "exercises": [],
    "unmatched": [],
}


def prompt() -> str:
    return resources.files("upkeep").joinpath("prompts/session-v1.txt").read_text(encoding="utf-8")


def read(**changes: object) -> rules.SessionDictation:
    return rules.read_dictation(json.dumps({**GOOD, **changes}))


def test_the_prompt_is_pinned() -> None:
    system = rules.system_prompt(prompt())
    assert (
        hashlib.sha256(system.encode()).hexdigest()
        == "e8ed3035f8a1b867688acb6c68dd3b1c97bf6f4698ada12265bc9f454c382358"
    )
    assert "{schema}" not in system and rules.PROMPT_VERSION == "session-v1"


def test_an_empty_dictation_is_accepted() -> None:
    assert read().exercises == []


@pytest.mark.parametrize(
    "changes",
    [
        {"extra": 1},
        {"date": "2026-13-40"},
        {"date": "17/12/2026"},
        {"start_time": "25:00"},
        {"duration_s": True},
        {"unmatched": [{"said": "x"}] * (rules.ITEMS_MAX + 1)},
    ],
)
def test_bad_dictations_are_refused(changes: dict[str, object]) -> None:
    with pytest.raises(answers.AnswerError):
        read(**changes)


def test_the_user_message_carries_the_catalog_the_transcript_and_the_recording_time() -> None:
    recorded = datetime(2026, 12, 17, 9, 30, tzinfo=UTC)
    text = rules.user_message("[CATALOG]", "j'ai fait des tractions", recorded)
    assert "[CATALOG]" in text and "j'ai fait des tractions" in text and "2026-12-17" in text


def test_the_extraction_messages_are_system_then_user_and_the_retry_appends() -> None:
    messages = rules.extraction_messages(prompt(), [], "texte", datetime(2026, 12, 17, tzinfo=UTC))
    assert [role for role, _ in messages] == [answers.SYSTEM, answers.USER]
    retry = rules.retry_messages(messages, "bad", "problem")
    assert len(retry) > len(messages) and retry[: len(messages)] == messages


def test_an_empty_catalog_is_valid_json() -> None:
    assert json.loads(rules.catalog_json([])) in ([], {}) or isinstance(
        json.loads(rules.catalog_json([])), (list, dict)
    )
