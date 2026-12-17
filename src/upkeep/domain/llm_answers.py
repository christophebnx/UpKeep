"""Reading an AI answer, the part every prompt shares (A1, A2b, D-163, D-211): the strict base model,
the JSON Schema text put into a prompt, the reading of an answer (one code fence stripped, strict
JSON, validated by the model) and the one retry request. Pure: nothing is called here.
"""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, ConfigDict, ValidationError

from upkeep.domain.errors import DomainError

PROBLEM_MAX = 500
PROBLEM_ERRORS = 3
SYSTEM, USER, ASSISTANT = "system", "user", "assistant"

type Message = tuple[str, str]

_FENCE = re.compile(r"^```[A-Za-z]*\s*\n?(.*?)\n?```$", re.DOTALL)


class Strict(BaseModel):
    """Base of every answer model: no unknown key, frozen, strings stripped."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class AnswerError(DomainError):
    """The AI's answer cannot be used; `problem` is a short English summary for the retry."""

    def __init__(self, problem: str) -> None:
        super().__init__(problem)
        self.problem = problem


def schema_text(model: type[BaseModel]) -> str:
    """The JSON Schema of `model` as the prompts embed it (sorted keys: same text every time)."""
    return json.dumps(model.model_json_schema(), sort_keys=True, ensure_ascii=False)


def _json_of(output: str) -> object:
    body = output.strip()
    fenced = _FENCE.match(body)
    if fenced:
        body = fenced.group(1).strip()
    try:
        return json.loads(body)
    except json.JSONDecodeError as error:
        raise AnswerError(f"not valid JSON ({error.msg})") from None


def read_answer[M: BaseModel](model: type[M], output: str) -> M:
    """The `model` read from the AI's `output`, else `AnswerError`."""
    data = _json_of(output)
    try:
        return model.model_validate(data)
    except ValidationError as error:
        parts = [
            f"{'.'.join(str(p) for p in e['loc']) or 'root'}: {e['msg']}"
            for e in error.errors()[:PROBLEM_ERRORS]
        ]
        raise AnswerError("; ".join(parts)[:PROBLEM_MAX]) from None


def retry_request(messages: list[Message], bad_output: str, problem: str) -> list[Message]:
    """`messages` (the first request), the unusable answer (left out when blank: aiport refuses a
    blank message) and the request to fix it: the one retry builder of every prompt."""
    retry = list(messages)
    if bad_output.strip():
        retry.append((ASSISTANT, bad_output))
    retry.append(
        (
            USER,
            f"Your previous answer could not be used: {problem}. "
            "Reply again with only one JSON object that follows the schema.",
        )
    )
    return retry
