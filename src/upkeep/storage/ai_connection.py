"""The stored aiport connection (`aiport_connection`, A2a, D-201): one row per user. Queries on a
caller's `Connection`, no rule decided here. The key is read only by `get`, for the live gateway."""

from __future__ import annotations

import sqlalchemy as sa

from upkeep.domain.ai_connection import StoredConnection
from upkeep.storage.schema import aiport_connection as table


def get(connection: sa.Connection, user_id: int) -> StoredConnection | None:
    """The user's stored connection (key included), or None."""
    row = connection.execute(sa.select(table).where(table.c.user_id == user_id)).one_or_none()
    if row is None:
        return None
    return StoredConnection(
        enabled=bool(row.enabled),
        base_url=row.base_url,
        model=row.model,
        timeout_seconds=row.timeout_seconds,
        stt_profile=row.stt_profile,
        stt_language=row.stt_language,
        stt_timeout_seconds=row.stt_timeout_seconds,
        api_key=row.api_key,
        api_key_set_at=row.api_key_set_at,
    )


def put(connection: sa.Connection, user_id: int, stored: StoredConnection, updated_at: str) -> None:
    """Insert or replace the user's connection with `stored`."""
    values = {
        "enabled": stored.enabled,
        "base_url": stored.base_url,
        "model": stored.model,
        "timeout_seconds": stored.timeout_seconds,
        "stt_profile": stored.stt_profile,
        "stt_language": stored.stt_language,
        "stt_timeout_seconds": stored.stt_timeout_seconds,
        "api_key": stored.api_key,
        "api_key_set_at": stored.api_key_set_at,
        "updated_at": updated_at,
    }
    updated = connection.execute(sa.update(table).where(table.c.user_id == user_id).values(**values))
    if updated.rowcount == 0:
        connection.execute(sa.insert(table).values(user_id=user_id, **values))


def delete(connection: sa.Connection, user_id: int) -> None:
    """Remove the user's stored connection (back to the settings file); nothing when absent."""
    connection.execute(sa.delete(table).where(table.c.user_id == user_id))
