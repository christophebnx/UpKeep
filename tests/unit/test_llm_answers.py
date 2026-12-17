"""The shared reading of an AI answer (A1, A2b, D-163, D-211)."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from upkeep.domain import llm_answers as answers


class Model(answers.Strict):
    name: str
    count: int


def test_a_plain_object_is_read_and_strings_are_stripped() -> None:
    assert answers.read_answer(Model, ' {"name": " a ", "count": 2} ') == Model(name="a", count=2)


@pytest.mark.parametrize("wrap", ["```json\n{body}\n```", "```\n{body}\n```", "```JSON {body}```"])
def test_one_code_fence_is_stripped(wrap: str) -> None:
    body = json.dumps({"name": "a", "count": 1})
    assert answers.read_answer(Model, wrap.replace("{body}", body)).count == 1


@pytest.mark.parametrize(
    "output",
    ["", "no json", '{"name": "a"}', '{"name": "a", "count": 1, "x": 2}', "[1]", "```json\n```"],
)
def test_an_unusable_answer_is_an_answer_error_with_a_short_problem(output: str) -> None:
    with pytest.raises(answers.AnswerError) as caught:
        answers.read_answer(Model, output)
    assert 0 < len(caught.value.problem) <= answers.PROBLEM_MAX


def test_at_most_three_errors_are_reported() -> None:
    class Many(answers.Strict):
        a: int
        b: int
        c: int
        d: int

    with pytest.raises(answers.AnswerError) as caught:
        answers.read_answer(Many, "{}")
    assert caught.value.problem.count(";") == answers.PROBLEM_ERRORS - 1


def test_the_models_are_frozen_and_forbid_extra_keys() -> None:
    with pytest.raises(ValidationError):
        Model(name="a", count=1, extra=1)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Model(name="a", count=1).count = 2  # type: ignore[misc]


def test_the_schema_text_is_stable() -> None:
    assert answers.schema_text(Model) == answers.schema_text(Model)
    assert json.loads(answers.schema_text(Model))["required"] == ["name", "count"]


def test_the_retry_keeps_the_request_the_bad_answer_and_the_fix_request() -> None:
    first = [(answers.SYSTEM, "rules"), (answers.USER, "text")]
    retry = answers.retry_request(first, "bad", "count: missing")
    assert retry[:2] == first and retry[2] == (answers.ASSISTANT, "bad")
    assert retry[3][0] == answers.USER and "count: missing" in retry[3][1]
    assert answers.retry_request(first, "  ", "p")[2][0] == answers.USER  # a blank answer is left out
