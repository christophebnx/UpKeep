"""Per-user key / value settings (`app_setting`): the RM formula (D-069), the profile (D-102).
Queries on a caller's `Connection`."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from upkeep.storage.schema import app_setting


def get(connection: sa.Connection, user_id: int, key: str) -> str | None:
    """The value of `key` for `user_id`, or None."""
    query = sa.select(app_setting.c.value).where(app_setting.c.user_id == user_id, app_setting.c.key == key)
    return connection.execute(query).scalar_one_or_none()


def put(connection: sa.Connection, user_id: int, key: str, value: str) -> None:
    """Set `key` to `value` for `user_id` (insert or update)."""
    updated = connection.execute(
        sa.update(app_setting)
        .where(app_setting.c.user_id == user_id, app_setting.c.key == key)
        .values(value=value)
    )
    if updated.rowcount == 0:
        connection.execute(sa.insert(app_setting).values(user_id=user_id, key=key, value=value))


def get_many(connection: sa.Connection, user_id: int, keys: Sequence[str]) -> dict[str, str]:
    """The stored values among `keys` for `user_id` (absent keys are left out), in one query."""
    query = sa.select(app_setting.c.key, app_setting.c.value).where(
        app_setting.c.user_id == user_id, app_setting.c.key.in_(keys)
    )
    return {row.key: row.value for row in connection.execute(query)}


def delete(connection: sa.Connection, user_id: int, key: str) -> None:
    """Remove `key` for `user_id` (a cleared value; nothing when absent)."""
    connection.execute(
        sa.delete(app_setting).where(app_setting.c.user_id == user_id, app_setting.c.key == key)
    )
