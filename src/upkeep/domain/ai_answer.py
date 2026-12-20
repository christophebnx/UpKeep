"""What every AI-backed input shares (A1, V1, D-163, D-164, D-211), pure: the strict Pydantic base,
message roles, the reading of an answer, the retry request, the confidence of a name match and the
alias a correction offers. Nothing is called or stored here.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from pydantic import BaseModel, ConfigDict, ValidationError

from upkeep.domain import search
from upkeep.domain.catalog import Problem, text_input
from upkeep.domain.errors import DomainError
from upkeep.domain.text import normalise

TEXT_MAX = 2000
"""The longest text an AI meal capture form takes (session reports have their own, D-256)."""
AUDIO_MAX_BYTES = 25 * 1024 * 1024
"""The largest audio file Upkeep takes, as aiport's default `max_file_bytes` (D-251)."""
PROBLEM_MAX = 500
PROBLEM_ERRORS = 3
SYSTEM, USER, ASSISTANT = "system", "user", "assistant"
HIGH, MEDIUM, LOW = "high", "medium", "low"
OK, CHECK, UNRESOLVED = "ok", "check", "unresolved"
ALTERNATIVES = 3
MATCH_LIMIT = ALTERNATIVES + 1
KEY_PATTERN = re.compile(r"^\d{1,2}(\.\d{1,2})?$")
_FENCE = re.compile(r"^```[A-Za-z]*\s*\n?(.*?)\n?```$", re.DOTALL)
_TIER_CONFIDENCE = {
    search.EXACT: HIGH,
    search.PREFIX: MEDIUM,
    search.TOKENS: MEDIUM,
    search.INITIALS: LOW,
    search.SUBSTRING: LOW,
    search.FUZZY: LOW,
}

Message = tuple[str, str]


def exact_decimal(number: float) -> Fraction:
    """The decimal a model wrote for a float (`0.1` is 1/10, not its binary approximation)."""
    return Fraction(repr(number))


class Strict(BaseModel):
    """Base of every schema the AI answers: no extra key, frozen."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class AnswerError(DomainError):
    """The AI's answer cannot be used; `problem` is a short English summary for the retry."""

    def __init__(self, problem: str) -> None:
        super().__init__(problem)
        self.problem = problem


def schema_text(model: type[BaseModel]) -> str:
    """The JSON Schema of `model` as the one line a prompt carries."""
    return json.dumps(model.model_json_schema(), sort_keys=True, ensure_ascii=False)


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


def _json_of(output: str) -> object:
    body = output.strip()
    fenced = _FENCE.match(body)
    if fenced:
        body = fenced.group(1).strip()
    try:
        return json.loads(body)
    except json.JSONDecodeError as error:
        raise AnswerError(f"not valid JSON ({error.msg})") from None


def read_model[M: BaseModel](model: type[M], output: str) -> M:
    """`output` (one code fence stripped, strict JSON) validated as `model`, else `AnswerError`."""
    data = _json_of(output)
    try:
        return model.model_validate(data)
    except ValidationError as error:
        parts = [
            f"{'.'.join(str(p) for p in e['loc']) or 'root'}: {e['msg']}"
            for e in error.errors()[:PROBLEM_ERRORS]
        ]
        raise AnswerError("; ".join(parts)[:PROBLEM_MAX]) from None


@dataclass(frozen=True)
class NameMatch:
    """The best candidate for a name, its confidence and the next candidates."""

    id: int
    confidence: str
    alternatives: tuple[int, ...]


def match_name(
    name: str, candidates: Sequence[search.Candidate | search.Prepared], recent: Sequence[int]
) -> NameMatch | None:
    """The best candidate for `name` with its confidence (D-163), or None."""
    found = search.ranked(name, candidates, limit=MATCH_LIMIT, recent=recent)
    if not found:
        return None
    best_id, tier = found[0]
    confidence = _TIER_CONFIDENCE[tier]
    if tier == search.EXACT and len(found) > 1 and found[1][1] == search.EXACT:
        confidence = MEDIUM
    return NameMatch(best_id, confidence, tuple(item_id for item_id, _ in found[1:]))


def alias_to_offer(
    said_name: str,
    *,
    auto_id: int | None,
    final_id: int | None,
    owner_name: str,
    owner_aliases: Sequence[str],
) -> str | None:
    """The said name to remember as an alias (D-164): the final pick differs from the automatic one
    (or the row was unresolved) and the name is neither the owner's name nor one of its aliases."""
    if final_id is None or final_id == auto_id:
        return None
    known = {normalise(owner_name), *(normalise(a) for a in owner_aliases)}
    return None if normalise(said_name) in known else said_name


def captured_text(
    problems: list[Problem],
    raw: str | None,
    limit: int = TEXT_MAX,
    too_long: str = "text_too_long",
    *,
    field: str = "text",
    required: str = "text_required",
) -> str | None:
    """The text of an AI capture form: stripped, 1 to `limit` characters, else `required` or
    `too_long` (codes of the caller's catalog messages) on `field` (the one capture text rule:
    typed text, and a transcript on `audio`)."""
    found: list[Problem] = []
    text = text_input(found, field, raw, limit, required=True)
    renamed = {"required": required, "too_long": too_long}
    problems.extend(Problem(p.field, renamed.get(p.code, p.code), p.params) for p in found)
    return text
