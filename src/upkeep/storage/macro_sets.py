"""Saved macro set queries on a caller's `Connection` (N9, D-350), no rule: the row holds the
nutrients of one item, an archived set stays (invariant 8)."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from upkeep.domain.macro_sets import MacroSetDraft
from upkeep.domain.search import Candidate
from upkeep.storage.foods import nutrient_values
from upkeep.storage.schema import macro_set, quick_entry


def insert(connection: sa.Connection, user_id: int, draft: MacroSetDraft, created_at: str) -> int:
    """Insert a set and return its id."""
    result = connection.execute(
        sa.insert(macro_set).values(
            user_id=user_id, name=draft.name, **nutrient_values(draft.nutrients), created_at=created_at
        )
    )
    return int(result.inserted_primary_key[0])


def update(connection: sa.Connection, set_id: int, draft: MacroSetDraft) -> None:
    """Rewrite a set's name and nutrients."""
    connection.execute(
        sa.update(macro_set)
        .where(macro_set.c.id == set_id)
        .values(name=draft.name, **nutrient_values(draft.nutrients))
    )


def get(connection: sa.Connection, user_id: int, set_id: int) -> sa.Row | None:
    """The set `set_id` of the user, archived included, or None."""
    query = sa.select(macro_set).where(macro_set.c.id == set_id, macro_set.c.user_id == user_id)
    return connection.execute(query).first()


def list_sets(connection: sa.Connection, user_id: int, *, archived: bool) -> list[sa.Row]:
    """The user's archived or live sets, by id."""
    state = macro_set.c.archived_at.is_not(None) if archived else macro_set.c.archived_at.is_(None)
    query = sa.select(macro_set).where(macro_set.c.user_id == user_id, state).order_by(macro_set.c.id)
    return list(connection.execute(query))


def live_names(connection: sa.Connection, user_id: int, *, except_id: int | None = None) -> list[str]:
    """The names of the live sets, leaving out `except_id` (an edit or a restore)."""
    query = sa.select(macro_set.c.name).where(
        macro_set.c.user_id == user_id, macro_set.c.archived_at.is_(None)
    )
    if except_id is not None:
        query = query.where(macro_set.c.id != except_id)
    return list(connection.execute(query).scalars())


def set_archived(connection: sa.Connection, set_id: int, archived_at: str | None) -> None:
    """Archive the set at `archived_at`, or restore it (None)."""
    connection.execute(sa.update(macro_set).where(macro_set.c.id == set_id).values(archived_at=archived_at))


def search_candidates(connection: sa.Connection, user_id: int) -> list[Candidate]:
    """The live sets as search candidates (no aliases)."""
    query = sa.select(macro_set.c.id, macro_set.c.name).where(
        macro_set.c.user_id == user_id, macro_set.c.archived_at.is_(None)
    )
    return [Candidate(row.id, row.name, ()) for row in connection.execute(query)]


def recent_ids(connection: sa.Connection, user_id: int, limit: int) -> list[int]:
    """The live sets by last use (the latest live quick entry logged from it, else its creation),
    newest first, then by id descending."""
    last_used = sa.func.coalesce(sa.func.max(quick_entry.c.created_at), macro_set.c.created_at)
    query = (
        sa.select(macro_set.c.id)
        .select_from(
            macro_set.outerjoin(
                quick_entry,
                sa.and_(quick_entry.c.macro_set_id == macro_set.c.id, quick_entry.c.deleted_at.is_(None)),
            )
        )
        .where(macro_set.c.user_id == user_id, macro_set.c.archived_at.is_(None))
        .group_by(macro_set.c.id, macro_set.c.created_at)
        .order_by(last_used.desc(), macro_set.c.id.desc())
        .limit(limit)
    )
    return list(connection.execute(query).scalars())


def summaries(connection: sa.Connection, user_id: int, ids: Sequence[int]) -> list[sa.Row]:
    """`id`, `name` and `energy` of the given sets, in the given order."""
    if not ids:
        return []
    query = sa.select(macro_set.c.id, macro_set.c.name, macro_set.c.energy).where(
        macro_set.c.user_id == user_id, macro_set.c.id.in_(ids)
    )
    rows = {row.id: row for row in connection.execute(query)}
    return [rows[set_id] for set_id in ids if set_id in rows]
