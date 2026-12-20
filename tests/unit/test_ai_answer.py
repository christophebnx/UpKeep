"""What every AI-backed input shares (V1, D-211): answer reading, retry request, name match, alias."""

from __future__ import annotations

import json
from fractions import Fraction

import pytest

from upkeep.domain import ai_answer as ai
from upkeep.domain.search import Candidate


class Model(ai.Strict):
    n: int
    name: str


GOOD = json.dumps({"n": 1, "name": "x"})


def test_read_model_accepts_plain_and_fenced_json() -> None:
    assert ai.read_model(Model, GOOD).n == 1
    assert ai.read_model(Model, f"```json\n{GOOD}\n```").name == "x"
    assert ai.read_model(Model, f"  ```\n{GOOD}\n```  ").n == 1


@pytest.mark.parametrize("output", ["", "Here you go: {}", "not json", '{"n": 1', "```json\nnope\n```"])
def test_prose_and_broken_json_are_refused(output: str) -> None:
    with pytest.raises(ai.AnswerError, match="not valid JSON"):
        ai.read_model(Model, output)


def test_a_schema_error_names_the_field_and_the_problem_is_capped() -> None:
    with pytest.raises(ai.AnswerError) as caught:
        ai.read_model(Model, '{"n": "a", "name": 3, "extra": 1}')
    assert "n:" in caught.value.problem and caught.value.problem.count(";") == 2
    with pytest.raises(ai.AnswerError) as caught:
        ai.read_model(Model, json.dumps({"n": 1, "name": "x", "x" * 900: 1}))
    assert len(caught.value.problem) <= ai.PROBLEM_MAX
    with pytest.raises(ai.AnswerError, match="root"):
        ai.read_model(Model, "[1]")


def test_strict_models_are_frozen() -> None:
    with pytest.raises(ValueError, match="frozen"):
        ai.read_model(Model, GOOD).n = 2  # type: ignore[misc]


def test_retry_request_appends_the_bad_output_and_the_problem() -> None:
    first = [(ai.SYSTEM, "s"), (ai.USER, "u")]
    retry = ai.retry_request(first, "bad", "oops")
    assert [role for role, _ in retry] == ["system", "user", "assistant", "user"]
    assert retry[2][1] == "bad" and "oops" in retry[3][1] and first == [(ai.SYSTEM, "s"), (ai.USER, "u")]


def test_retry_request_leaves_out_a_blank_output() -> None:
    assert [r for r, _ in ai.retry_request([(ai.USER, "u")], "  \n", "empty")] == ["user", "user"]


CANDIDATES = [Candidate(1, "Tractions"), Candidate(2, "Pompes", ("push-ups",)), Candidate(3, "Dips")]


@pytest.mark.parametrize(
    ("name", "expected"),
    [("tractions", ai.HIGH), ("push-ups", ai.HIGH), ("tract", ai.MEDIUM), ("zzzz", None)],
)
def test_match_name_confidence_follows_the_tier(name: str, expected: str | None) -> None:
    found = ai.match_name(name, CANDIDATES, [])
    assert (found.confidence if found else None) == expected


def test_two_exact_matches_are_only_medium() -> None:
    found = ai.match_name("dc", [Candidate(1, "A", ("dc",)), Candidate(2, "B", ("dc",))], [])
    assert found is not None and found.confidence == ai.MEDIUM and len(found.alternatives) == 1


def test_alternatives_are_capped_and_recent_breaks_ties() -> None:
    many = [Candidate(i, f"Curl {i}") for i in range(1, 9)]
    found = ai.match_name("curl", many, [5])
    assert found is not None and found.id == 5 and len(found.alternatives) == ai.ALTERNATIVES


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"said_name": "DC", "auto_id": None, "final_id": 4}, "DC"),
        ({"said_name": "DC", "auto_id": 3, "final_id": 4}, "DC"),
        ({"said_name": "DC", "auto_id": 4, "final_id": 4}, None),
        ({"said_name": "DC", "auto_id": None, "final_id": None}, None),
        ({"said_name": " développé  couché ", "auto_id": None, "final_id": 4}, None),
        ({"said_name": "Bench", "auto_id": None, "final_id": 4}, None),
        ({"said_name": "BENCH", "auto_id": 1, "final_id": 4}, None),
    ],
)
def test_alias_to_offer(kwargs: dict[str, object], expected: str | None) -> None:
    assert (
        ai.alias_to_offer(**kwargs, owner_name="Développé couché", owner_aliases=("bench",))  # type: ignore[arg-type]
        == expected
    )


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        (0.1, Fraction(1, 10)),
        (2.0, Fraction(2)),
        (-0.25, Fraction(-1, 4)),
        (0.0, Fraction(0)),
        (1e-07, Fraction(1, 10_000_000)),
    ],
)
def test_exact_decimal_is_the_written_decimal(number: float, expected: Fraction) -> None:
    assert ai.exact_decimal(number) == expected
    assert ai.exact_decimal(0.1) != Fraction(0.1)


def test_schema_text_is_one_line_of_valid_json() -> None:
    text = ai.schema_text(Model)
    assert "\n" not in text
    assert json.loads(text) == Model.model_json_schema()
    assert json.loads(text)["additionalProperties"] is False


# --- the capture text rule shared by meals and session reports (R3 audit)


def test_captured_text_strips_and_renames_the_problems() -> None:
    from upkeep.domain.ai_answer import TEXT_MAX, captured_text
    from upkeep.domain.catalog import Problem

    problems: list[Problem] = []
    assert captured_text(problems, "  deux œufs ") == "deux œufs" and problems == []
    assert captured_text(problems, "x" * TEXT_MAX) == "x" * TEXT_MAX and problems == []
    assert captured_text(problems, " ") is None
    assert [(p.field, p.code) for p in problems] == [("text", "text_required")]
    problems.clear()
    captured_text(problems, "x" * (TEXT_MAX + 1))
    assert [(p.field, p.code) for p in problems] == [("text", "text_too_long")]


def test_captured_text_names_the_field_and_the_codes_of_its_caller() -> None:
    from upkeep.domain.ai_answer import captured_text
    from upkeep.domain.catalog import Problem

    problems: list[Problem] = []
    kwargs = {"field": "audio", "required": "transcript_empty"}
    assert captured_text(problems, " x ", 5, "transcript_too_long", **kwargs) == "x"
    assert captured_text(problems, " ", 5, "transcript_too_long", **kwargs) is None
    assert captured_text(problems, "x" * 6, 5, "transcript_too_long", **kwargs) == "x" * 6
    assert [(p.field, p.code) for p in problems] == [
        ("audio", "transcript_empty"),
        ("audio", "transcript_too_long"),
    ]
