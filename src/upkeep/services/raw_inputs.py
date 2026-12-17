"""The AI pipeline every raw input shares (A1, A2b, D-160, D-211): ask with one retry, the guarded
outcome write, reprocess and discard. A call to the AI never runs inside a transaction: each
operation that calls it is a transaction, the call, a transaction. `services/meal_text` and
`services/session_dictation` give it their messages and their answer reader.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa
from pydantic import BaseModel
from sqlalchemy.engine import Engine

from upkeep.domain.errors import NotFoundError
from upkeep.domain.llm_answers import AnswerError, Message, retry_request
from upkeep.domain.timestamps import to_text
from upkeep.services.llm import LlmError, LlmMessage, LlmPort
from upkeep.storage import raw_inputs as queries

INVALID_ANSWER = "invalid_answer"
COMMITTED = "raw_input_committed"


class RawInputError(Exception):
    """A raw input operation failed; `code` is a key of `catalog.error.*` or `ai.error.*`."""

    def __init__(self, code: str, upstream_code: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.upstream_code = upstream_code


@dataclass(frozen=True)
class Asked[M: BaseModel]:
    """A validated answer with the model and run that gave it."""

    value: M
    model: str
    run_id: str | None


def to_llm(messages: Sequence[Message]) -> list[LlmMessage]:
    """The prompt's `(role, content)` pairs as port messages."""
    return [LlmMessage(role, content) for role, content in messages]


def ask[M: BaseModel](llm: LlmPort, messages: Sequence[Message], read: Callable[[str], M]) -> Asked[M]:
    """The validated answer to `messages`; one retry on an invalid or truncated answer, then
    `RawInputError("invalid_answer")`."""
    first = list(messages)
    answer = llm.run(to_llm(first))
    try:
        if answer.truncated:
            raise AnswerError("the answer was cut before its end")
        return Asked(read(answer.output), answer.model, answer.run_id)
    except AnswerError as error:
        problem = error.problem
    retry = llm.run(to_llm(retry_request(first, answer.output, problem)))
    if retry.truncated:
        raise RawInputError(INVALID_ANSWER)
    try:
        return Asked(read(retry.output), retry.model, retry.run_id)
    except AnswerError:
        raise RawInputError(INVALID_ANSWER) from None


@dataclass(frozen=True)
class _Outcome:
    """What one attempt produced, as `storage/raw_inputs.write_outcome` stores it."""

    status: str
    model: str
    run_id: str | None = None
    parse_json: str | None = None
    error_code: str | None = None
    upstream_code: str | None = None


def parse[M: BaseModel](
    engine: Engine,
    llm: LlmPort,
    raw_id: int,
    messages: Sequence[Message],
    read: Callable[[str], M],
    now: datetime,
) -> None:
    """Call the AI, then write the outcome (guarded: not once committed or discarded)."""
    outcome = _Outcome("failed", llm.model)
    try:
        asked = ask(llm, messages, read)
        outcome = _Outcome("parsed", asked.model, asked.run_id, asked.value.model_dump_json())
    except LlmError as error:
        outcome = _Outcome("failed", llm.model, error_code=error.code, upstream_code=error.upstream_code)
    except RawInputError as error:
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
    """The live raw input about `subject`, else `NotFoundError`."""
    row = queries.get(connection, user_id, raw_id, subject)
    if row is None:
        raise NotFoundError(f"no raw input {raw_id}")
    return row


def reprocess[M: BaseModel](
    engine: Engine,
    llm: LlmPort,
    user_id: int,
    raw_id: int,
    subject: str,
    messages_of: Callable[[sa.Connection, sa.Row], Sequence[Message]],
    read: Callable[[str], M],
    prompt_version: str,
    now: datetime,
) -> None:
    """Parse the stored text again (not once committed); the previous parse is replaced.
    `messages_of` builds the request from the row, on the transaction that marks it pending."""
    with engine.begin() as connection:
        row = live(connection, user_id, raw_id, subject)
        if row.status == "committed":
            raise RawInputError(COMMITTED)
        queries.mark_pending(connection, raw_id, prompt_version)
        messages = messages_of(connection, row)
    parse(engine, llm, raw_id, messages, read, now)


def discard(engine: Engine, user_id: int, raw_id: int, subject: str, now: datetime) -> None:
    """Soft delete a raw input (a committed one too: what it created stays)."""
    with engine.begin() as connection:
        live(connection, user_id, raw_id, subject)
        queries.soft_delete(connection, raw_id, to_text(now))
