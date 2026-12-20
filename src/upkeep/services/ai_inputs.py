"""The life cycle of a raw input of any subject (A1, V1, D-160, D-162, D-211): store the text as
`pending`, ask the AI outside any transaction with one retry, write the outcome, reprocess, discard.
Subject-specific operations (draft, commit) stay in `services/meal_text` and `services/session_text`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa
from pydantic import BaseModel
from sqlalchemy.engine import Engine

from upkeep.domain.ai_answer import AnswerError, Message, retry_request
from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.domain.timestamps import to_text
from upkeep.services.llm import LlmError, LlmMessage, LlmPort
from upkeep.storage import db
from upkeep.storage import raw_inputs as queries

INVALID_ANSWER = "invalid_answer"
SNIPPET_CHARS = 80


class AiInputError(Exception):
    """A raw input operation failed; `code` is a key of `catalog.error.*` or `ai_input.error.*`."""

    def __init__(self, code: str, upstream_code: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.upstream_code = upstream_code


@dataclass(frozen=True)
class Parsed[T]:
    """A validated answer with the model and run that gave it."""

    value: T
    model: str
    run_id: str | None


def to_llm(pairs: Sequence[Message]) -> list[LlmMessage]:
    """Prompt messages as the port's messages."""
    return [LlmMessage(role, content) for role, content in pairs]


def ask[T](llm: LlmPort, messages: list[Message], read: Callable[[str], T]) -> Parsed[T]:
    """One call; on an invalid or truncated answer one retry built by `retry_request`; a second
    failure is `AiInputError(INVALID_ANSWER)`. `LlmError` propagates."""
    answer = llm.run(to_llm(messages))
    try:
        if answer.truncated:
            raise AnswerError("the answer was cut before its end")
        return Parsed(read(answer.output), answer.model, answer.run_id)
    except AnswerError as error:
        problem = error.problem
    retry = llm.run(to_llm(retry_request(messages, answer.output, problem)))
    if retry.truncated:
        raise AiInputError(INVALID_ANSWER)
    try:
        return Parsed(read(retry.output), retry.model, retry.run_id)
    except AnswerError:
        raise AiInputError(INVALID_ANSWER) from None


def store(
    engine: Engine,
    user_id: int,
    subject: str,
    text: str,
    local_date: str,
    meal: str | None,
    prompt_version: str,
    now: datetime,
    *,
    kind: str = "text",
    stt_profile: str | None = None,
    stt_id: str | None = None,
) -> int:
    """Transaction 1: the text as `pending`; returns the raw input id."""
    with engine.begin() as connection:
        return queries.insert(
            connection,
            user_id,
            subject=subject,
            text=text,
            local_date=local_date,
            meal=meal,
            prompt_version=prompt_version,
            created_at=to_text(now),
            kind=kind,
            stt_profile=stt_profile,
            stt_id=stt_id,
        )


@dataclass(frozen=True)
class _Outcome:
    status: str
    model: str
    run_id: str | None = None
    parse_json: str | None = None
    error_code: str | None = None
    upstream_code: str | None = None


def parse_stored(
    engine: Engine,
    llm: LlmPort,
    raw_id: int,
    messages: list[Message],
    read: Callable[[str], BaseModel],
    now: datetime,
) -> None:
    """Call the AI, then write the outcome (guarded: not once committed or discarded). The value
    read must be a Pydantic model: it is stored through `model_dump_json()`."""
    outcome = _Outcome("failed", llm.model)
    try:
        parsed = ask(llm, messages, read)
        dump = parsed.value.model_dump_json()
        outcome = _Outcome("parsed", parsed.model, parsed.run_id, dump)
    except LlmError as error:
        outcome = _Outcome("failed", llm.model, error_code=error.code, upstream_code=error.upstream_code)
    except AiInputError as error:
        outcome = _Outcome("failed", llm.model, error_code=error.code)
    with engine.begin() as connection:
        queries.write_outcome(
            connection,
            raw_id,
            status=outcome.status,
            processed_at=to_text(now),
            model=outcome.model,
            run_id=outcome.run_id,
            parse_json=outcome.parse_json,
            error_code=outcome.error_code,
            upstream_code=outcome.upstream_code,
        )


def live(connection: sa.Connection, user_id: int, raw_id: int, subject: str) -> sa.Row:
    """The live raw input of that subject; another subject's id is `NotFoundError`."""
    row = queries.get(connection, user_id, raw_id, subject)
    if row is None:
        raise NotFoundError(f"no raw input {raw_id}")
    return row


def check_committable(raw: sa.Row) -> None:
    """A raw input can be committed only once, and only when parsed: `raw_input_committed`, else
    `raw_input_not_parsed` (`AiInputError`; the one rule of meals and session reports)."""
    if raw.status == "committed":
        raise AiInputError("raw_input_committed")
    if raw.status != "parsed":
        raise AiInputError("raw_input_not_parsed")


def reprocess(
    engine: Engine,
    llm: LlmPort,
    user_id: int,
    raw_id: int,
    subject: str,
    prompt_version: str,
    messages_of: Callable[[str], list[Message]],
    read: Callable[[str], BaseModel],
    now: datetime,
) -> None:
    """Parse the text again (not once committed); the previous parse is replaced."""
    with engine.begin() as connection:
        row = live(connection, user_id, raw_id, subject)
        if row.status == "committed":
            raise AiInputError("raw_input_committed")
        queries.mark_pending(connection, raw_id, prompt_version)
    parse_stored(engine, llm, raw_id, messages_of(row.text), read, now)


def discard(engine: Engine, user_id: int, raw_id: int, subject: str, now: datetime) -> None:
    """Soft delete a raw input (a committed one too: what it wrote stays)."""
    with engine.begin() as connection:
        live(connection, user_id, raw_id, subject)
        queries.soft_delete(connection, raw_id, to_text(now))


def recent_rows(engine: Engine, user_id: int, subject: str, limit: int) -> list[sa.Row]:
    """The latest live raw inputs of a subject, newest first."""
    with db.read_transaction(engine) as connection:
        return queries.recent(connection, user_id, limit, subject)


def skippable(connection: sa.Connection, write: Callable[[], object]) -> None:
    """Run a correction write in a savepoint; one refused by its own rule is rolled back and ignored."""
    savepoint = connection.begin_nested()
    try:
        write()
    except (CatalogError, NotFoundError):
        savepoint.rollback()
        return
    savepoint.commit()
