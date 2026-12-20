"""Session report schema, prompt and capture rules (V1, D-212)."""

from __future__ import annotations

import hashlib
import json

import pytest

from upkeep.domain import session_report as rules
from upkeep.domain.ai_answer import AnswerError
from upkeep.domain.catalog import CatalogError

EXAMPLE = {
    "exercises": [
        {"name": "bench press", "sets": [{"count": 3, "reps": 8, "weight_kg": 80}]},
        {"name": "pull-ups", "sets": [{"count": 3, "reps": 10}]},
    ]
}


def reading(payload: object) -> rules.SessionReport:
    return rules.read_report(json.dumps(payload))


def one(**line: object) -> dict[str, object]:
    return {"exercises": [{"name": "x", "sets": [line]}]}


def test_the_examples_are_accepted_with_defaults() -> None:
    found = reading(EXAMPLE)
    assert [e.set_count for e in found.exercises] == [3, 3]
    bare = reading(one(reps=5)).exercises[0].sets[0]
    assert bare.count == 1 and bare.type is None and bare.weight_kg is None
    assert reading({"exercises": []}).exercises == []
    assert reading(one(count=2, type="warmup", duration_s=90, distance_m=5000)).exercises[0].set_count == 2


def test_a_name_is_stripped() -> None:
    assert reading({"exercises": [{"name": "  dips ", "sets": [{"reps": 1}]}]}).exercises[0].name == "dips"


@pytest.mark.parametrize(
    "payload",
    [
        one(count=0),
        one(count=21),
        one(reps=-1),
        one(reps=0),
        one(weight_kg=0),
        one(weight_kg=-5),
        one(weight_kg=1001),
        one(duration_s=0),
        one(distance_m=-1),
        one(type="drop"),
        one(reps=5, rpe=8),
        {"exercises": [{"name": "", "sets": [{"reps": 1}]}]},
        {"exercises": [{"name": "x" * 121, "sets": [{"reps": 1}]}]},
        {"exercises": [{"name": "x", "sets": []}]},
        {"exercises": [{"name": "x", "sets": [{"reps": 1}] * 21}]},
        {"exercises": [{"name": "x", "sets": [{"reps": 1}]}] * 21},
        {"exercises": [], "extra": 1},
        {"things": []},
        {"exercises": [{"name": "x", "sets": [{"count": 20, "reps": 1}] * 5}]},
        {"exercises": [{"name": f"e{i}", "sets": [{"count": 20, "reps": 1}] * 2} for i in range(3)]},
    ],
)
def test_the_schema_refuses_bad_answers(payload: object) -> None:
    with pytest.raises(AnswerError) as caught:
        reading(payload)
    assert 0 < len(caught.value.problem) <= 500


def test_boundaries_are_accepted() -> None:
    assert reading(one(count=20, reps=1000, weight_kg=1000, duration_s=86_400, distance_m=1_000_000))
    twenty = {"exercises": [{"name": f"e{i}", "sets": [{"reps": 1}]} for i in range(20)]}
    assert len(reading(twenty).exercises) == 20
    hundred = {"exercises": [{"name": f"e{i}", "sets": [{"count": 20, "reps": 1}]} for i in range(5)]}
    assert sum(e.set_count for e in reading(hundred).exercises) == 100


def test_the_prompt_is_pinned_and_carries_the_schema() -> None:
    assert rules.PROMPT_VERSION == "session-v1"
    prompt = rules.system_prompt()
    assert json.dumps(rules.SessionReport.model_json_schema(), sort_keys=True, ensure_ascii=False) in prompt
    assert (
        hashlib.sha256(prompt.encode()).hexdigest()
        == "bdc006f49989c8275d7a7d13ed23dc2d236dcc9f9adda9f541ae6fdc15634549"
    )  # change the version with the text


def test_the_user_message_carries_the_text_verbatim() -> None:
    (system, _), (user, content) = rules.report_messages("DC 5x5 <<< >>> à 100")
    assert (system, user) == ("system", "user")
    assert content == "Session report:\n<<<\nDC 5x5 <<< >>> à 100\n>>>"


def test_capture_draft_validates_text_and_day() -> None:
    capture = rules.capture_draft("  tractions  ", "2026-11-03", "2026-11-03")
    assert (capture.text, capture.local_date) == ("tractions", "2026-11-03")
    assert rules.capture_draft("x" * 2000, "2026-11-01", "2026-11-03").local_date == "2026-11-01"


@pytest.mark.parametrize(
    ("text", "day", "field", "code"),
    [
        (None, "2026-11-03", "text", "text_required"),
        ("   ", "2026-11-03", "text", "text_required"),
        ("x" * 6001, "2026-11-03", "text", "report_too_long"),
        ("a", "2026-11-04", "local_date", "date_in_future"),
        ("a", "nope", "local_date", "bad_date"),
        ("a", "", "local_date", "required"),
        ("a", None, "local_date", "required"),
    ],
)
def test_capture_draft_refusals(text: str | None, day: str | None, field: str, code: str) -> None:
    with pytest.raises(CatalogError) as caught:
        rules.capture_draft(text, day, "2026-11-03")
    assert any(p.field == field and p.code == code for p in caught.value.problems)
