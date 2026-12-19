"""The aiport connection settings row (`aiport_setting`, A2, D-271): at most one per user.
Queries on a caller's `Connection`; no rule (the draft is validated in `domain/aiport_settings`)."""

from __future__ import annotations

from collections.abc import Mapping

import sqlalchemy as sa

from upkeep.storage.schema import aiport_setting


def get(connection: sa.Connection, user_id: int) -> sa.Row[tuple[object, ...]] | None:
    """The stored row of `user_id` (including the key column), or None."""
    query = sa.select(aiport_setting).where(aiport_setting.c.user_id == user_id)
    return connection.execute(query).first()


def save(
    connection: sa.Connection, user_id: int, values: Mapping[str, str | int | None], now_text: str
) -> None:
    """Insert or update the user's row with `values` (only the given columns are written)."""
    columns = {**values, "updated_at": now_text}
    updated = connection.execute(
        sa.update(aiport_setting).where(aiport_setting.c.user_id == user_id).values(**columns)
    )
    if updated.rowcount == 0:
        connection.execute(sa.insert(aiport_setting).values(user_id=user_id, **columns))
