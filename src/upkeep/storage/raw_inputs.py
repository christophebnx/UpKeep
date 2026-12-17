"""Raw input queries (SQLAlchemy Core) on a caller's `Connection` (A1, A2b, D-160, D-207). No rule is
decided here: `domain/meal_text` and `domain/session_dictation` validate, `services/raw_inputs`
orchestrates. A raw input is soft-deleted; its outcome is written only while it is neither
committed nor deleted.
"""

from __future__ import annotations

import sqlalchemy as sa

from upkeep.storage.schema import raw_input

_OPEN = (raw_input.c.status != "committed", raw_input.c.deleted_at.is_(None))


def insert_meal(
    connection: sa.Connection,
    user_id: int,
    text: str,
    local_date: str,
    meal: str,
    prompt_version: str,
    created_at: str,
) -> int:
    """Store a typed meal as `pending` and return its id."""
    result = connection.execute(
        sa.insert(raw_input).values(
            user_id=user_id,
            kind="text",
            subject="meal",
            text=text,
            local_date=local_date,
            meal=meal,
            status="pending",
            prompt_version=prompt_version,
            created_at=created_at,
        )
    )
    return int(result.inserted_primary_key[0])


def insert_voice_session(
    connection: sa.Connection,
    user_id: int,
    *,
    transcript: str,
    local_date: str,
    stt_profile: str,
    stt_engine: str,
    stt_id: str | None,
    language: str | None,
    prompt_version: str,
    created_at: str,
) -> int:
    """Store the transcript of a dictated session as `pending` and return its id (A2b, D-207)."""
    result = connection.execute(
        sa.insert(raw_input).values(
            user_id=user_id,
            kind="voice",
            subject="session",
            text=transcript,
            local_date=local_date,
            status="pending",
            prompt_version=prompt_version,
            stt_profile=stt_profile,
            stt_engine=stt_engine,
            stt_id=stt_id,
            language=language,
            created_at=created_at,
        )
    )
    return int(result.inserted_primary_key[0])


def get(connection: sa.Connection, user_id: int, raw_id: int, subject: str) -> sa.Row | None:
    """The live raw input `raw_id` of the user about `subject`, or None."""
    query = sa.select(raw_input).where(
        raw_input.c.id == raw_id,
        raw_input.c.user_id == user_id,
        raw_input.c.subject == subject,
        raw_input.c.deleted_at.is_(None),
    )
    return connection.execute(query).first()


def recent(connection: sa.Connection, user_id: int, subject: str, limit: int) -> list[sa.Row]:
    """The latest live raw inputs about `subject`, newest first."""
    query = (
        sa.select(raw_input)
        .where(
            raw_input.c.user_id == user_id,
            raw_input.c.subject == subject,
            raw_input.c.deleted_at.is_(None),
        )
        .order_by(raw_input.c.id.desc())
        .limit(limit)
    )
    return list(connection.execute(query))


def mark_pending(connection: sa.Connection, raw_id: int, prompt_version: str) -> bool:
    """Put an uncommitted raw input back to `pending`; whether a row changed."""
    result = connection.execute(
        sa.update(raw_input)
        .where(raw_input.c.id == raw_id, *_OPEN)
        .values(status="pending", prompt_version=prompt_version)
    )
    return result.rowcount == 1


def write_outcome(
    connection: sa.Connection,
    raw_id: int,
    *,
    status: str,
    processed_at: str,
    model: str | None,
    run_id: str | None = None,
    parse_json: str | None = None,
    error_code: str | None = None,
    upstream_code: str | None = None,
) -> bool:
    """Write the outcome of an attempt (`parsed` or `failed`); the old parse and errors are replaced.
    Whether a row changed (none when committed or deleted meanwhile)."""
    result = connection.execute(
        sa.update(raw_input)
        .where(raw_input.c.id == raw_id, *_OPEN)
        .values(
            status=status,
            processed_at=processed_at,
            model=model,
            run_id=run_id,
            parse_json=parse_json,
            error_code=error_code,
            upstream_code=upstream_code,
        )
    )
    return result.rowcount == 1


def mark_committed(
    connection: sa.Connection, raw_id: int, local_date: str, meal: str, committed_at: str
) -> None:
    """Mark the raw input committed on the day and meal its entries were written to (D-169)."""
    connection.execute(
        sa.update(raw_input)
        .where(raw_input.c.id == raw_id)
        .values(status="committed", local_date=local_date, meal=meal, committed_at=committed_at)
    )


def mark_committed_session(
    connection: sa.Connection, raw_id: int, session_id: int, committed_at: str
) -> None:
    """Mark a dictation committed to the session it created (A2b, D-207)."""
    connection.execute(
        sa.update(raw_input)
        .where(raw_input.c.id == raw_id)
        .values(status="committed", committed_session_id=session_id, committed_at=committed_at)
    )


def by_session(connection: sa.Connection, user_id: int, session_id: int) -> sa.Row | None:
    """The live dictation a session came from, or None (the provenance reader, D-085)."""
    query = sa.select(raw_input).where(
        raw_input.c.user_id == user_id,
        raw_input.c.committed_session_id == session_id,
        raw_input.c.deleted_at.is_(None),
    )
    return connection.execute(query).first()


def soft_delete(connection: sa.Connection, raw_id: int, deleted_at: str) -> None:
    """Discard the raw input from the list (committed ones too)."""
    connection.execute(sa.update(raw_input).where(raw_input.c.id == raw_id).values(deleted_at=deleted_at))
