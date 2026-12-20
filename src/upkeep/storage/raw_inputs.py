"""Raw input queries (SQLAlchemy Core) on a caller's `Connection` (A1, D-160). No rule is decided
here: `domain/meal_text` validates, `services/meal_text` orchestrates. A raw input is soft-deleted;
its outcome is written only while it is neither committed nor deleted.
"""

from __future__ import annotations

import sqlalchemy as sa

from upkeep.storage.schema import raw_input

_OPEN = (raw_input.c.status != "committed", raw_input.c.deleted_at.is_(None))


def insert(
    connection: sa.Connection,
    user_id: int,
    *,
    subject: str,
    text: str,
    local_date: str,
    meal: str | None,
    prompt_version: str,
    created_at: str,
    kind: str = "text",
    stt_profile: str | None = None,
    stt_id: str | None = None,
) -> int:
    """Store a text (typed, or an audio transcript with its STT provenance) as `pending`; its id."""
    result = connection.execute(
        sa.insert(raw_input).values(
            user_id=user_id,
            kind=kind,
            stt_profile=stt_profile,
            stt_id=stt_id,
            subject=subject,
            text=text,
            local_date=local_date,
            meal=meal,
            status="pending",
            prompt_version=prompt_version,
            created_at=created_at,
        )
    )
    return int(result.inserted_primary_key[0])


def get(connection: sa.Connection, user_id: int, raw_id: int, subject: str) -> sa.Row | None:
    """The live raw input `raw_id` of the user and subject, or None."""
    query = sa.select(raw_input).where(
        raw_input.c.id == raw_id,
        raw_input.c.user_id == user_id,
        raw_input.c.subject == subject,
        raw_input.c.deleted_at.is_(None),
    )
    return connection.execute(query).first()


def recent(connection: sa.Connection, user_id: int, limit: int, subject: str) -> list[sa.Row]:
    """The latest live raw inputs of a subject, newest first."""
    query = (
        sa.select(raw_input)
        .where(
            raw_input.c.user_id == user_id, raw_input.c.subject == subject, raw_input.c.deleted_at.is_(None)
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
    connection: sa.Connection,
    raw_id: int,
    local_date: str,
    meal: str | None,
    committed_at: str,
    session_id: int | None = None,
) -> None:
    """Mark the raw input committed on the day (and meal, or session) its facts were written to (D-169)."""
    connection.execute(
        sa.update(raw_input)
        .where(raw_input.c.id == raw_id)
        .values(
            status="committed",
            local_date=local_date,
            meal=meal,
            committed_at=committed_at,
            session_id=session_id,
        )
    )


def soft_delete(connection: sa.Connection, raw_id: int, deleted_at: str) -> None:
    """Discard the raw input from the list (committed ones too)."""
    connection.execute(sa.update(raw_input).where(raw_input.c.id == raw_id).values(deleted_at=deleted_at))
