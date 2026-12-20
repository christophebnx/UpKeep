"""Food entry and completed-day queries (SQLAlchemy Core) on a caller's `Connection` (N3,
D-142, D-144). No rule is decided here: `domain/food_log` validates, `services/food_log`
orchestrates. Entries are soft-deleted (invariant 8); no total is stored (invariant 9).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from upkeep.domain import metrics
from upkeep.domain.food_log import EntryDraft, QuickDraft
from upkeep.domain.vocabulary import MEALS
from upkeep.storage.foods import nutrient_values
from upkeep.storage.schema import food, food_day, food_entry, quick_entry, recipe

RECENT_SCAN = 1000
"""How many of the latest entries `recent_food_ids` reads at most."""

# --- entries


def insert_entries(
    connection: sa.Connection, user_id: int, local_date: str, drafts: Sequence[EntryDraft], created_at: str
) -> list[int]:
    """Insert the entries in one statement and return their ids, in order."""
    if not drafts:
        return []
    rows = [
        {
            "user_id": user_id,
            "local_date": local_date,
            "meal": draft.meal,
            "food_id": draft.food_id,
            "grams": draft.grams,
            "servings": draft.servings,
            "portion_id": draft.portion_id,
            "portion_count": draft.count,
            "precision": draft.precision,
            "created_at": created_at,
        }
        for draft in drafts
    ]
    result = connection.execute(sa.insert(food_entry).returning(food_entry.c.id), rows)
    return [int(row.id) for row in result]


def get_entry(connection: sa.Connection, user_id: int, entry_id: int) -> sa.Row | None:
    """The live entry `entry_id` of the user, or None."""
    query = sa.select(food_entry).where(
        food_entry.c.id == entry_id, food_entry.c.user_id == user_id, food_entry.c.deleted_at.is_(None)
    )
    return connection.execute(query).first()


def update_entry(connection: sa.Connection, entry_id: int, draft: EntryDraft) -> None:
    """Rewrite an entry's meal, quantity, portion, count and precision; its food and date stay."""
    connection.execute(
        sa.update(food_entry)
        .where(food_entry.c.id == entry_id)
        .values(
            meal=draft.meal,
            grams=draft.grams,
            servings=draft.servings,
            portion_id=draft.portion_id,
            portion_count=draft.count,
            precision=draft.precision,
        )
    )


def soft_delete_entry(connection: sa.Connection, entry_id: int, deleted_at: str) -> None:
    """Soft delete an entry: the row stays, the totals no longer count it."""
    connection.execute(sa.update(food_entry).where(food_entry.c.id == entry_id).values(deleted_at=deleted_at))


def entries_of_day(connection: sa.Connection, user_id: int, local_date: str) -> list[sa.Row]:
    """The day's live entries, in meal order then id, with the food's name, archive date and
    `is_recipe`."""
    query = (
        sa.select(food_entry, food.c.name, food.c.archived_at, recipe.c.id.is_not(None).label("is_recipe"))
        .select_from(
            food_entry.join(food, food.c.id == food_entry.c.food_id).outerjoin(
                recipe, recipe.c.food_id == food.c.id
            )
        )
        .where(
            food_entry.c.user_id == user_id,
            food_entry.c.local_date == local_date,
            food_entry.c.deleted_at.is_(None),
        )
    )
    return sorted(connection.execute(query), key=lambda row: (MEALS.index(row.meal), row.id))


def entries_between(connection: sa.Connection, user_id: int, first: str, last: str) -> list[sa.Row]:
    """The live entries from `first` to `last` (local dates, both included), oldest first, for
    range totals: `food_id`, `meal`, `grams`, `servings`, `local_date`."""
    query = (
        sa.select(
            food_entry.c.id,
            food_entry.c.local_date,
            food_entry.c.meal,
            food_entry.c.food_id,
            food_entry.c.grams,
            food_entry.c.servings,
        )
        .where(
            food_entry.c.user_id == user_id,
            food_entry.c.local_date >= first,
            food_entry.c.local_date <= last,
            food_entry.c.deleted_at.is_(None),
        )
        .order_by(food_entry.c.local_date, food_entry.c.id)
    )
    return list(connection.execute(query))


def count_written(connection: sa.Connection, user_id: int, created_at: str, precision: str) -> int:
    """How many entries of that precision were written at `created_at`, deleted or moved ones
    included: the entries of one A1 commit, written in one statement with its timestamp (D-169)."""
    query = sa.select(sa.func.count()).where(
        food_entry.c.user_id == user_id,
        food_entry.c.created_at == created_at,
        food_entry.c.precision == precision,
    )
    return int(connection.execute(query).scalar_one())


def recent_food_ids(connection: sa.Connection, user_id: int, meal: str, limit: int) -> list[int]:
    """Distinct foods of the user's latest live entries, that meal's first then any meal's, most
    recent first in each; archived foods are left out."""
    query = (
        sa.select(food_entry.c.food_id, food_entry.c.meal)
        .select_from(food_entry.join(food, food.c.id == food_entry.c.food_id))
        .where(
            food_entry.c.user_id == user_id,
            food_entry.c.deleted_at.is_(None),
            food.c.archived_at.is_(None),
        )
        .order_by(food_entry.c.id.desc())
        .limit(RECENT_SCAN)
    )
    rows = list(connection.execute(query))
    ordered = [row.food_id for row in rows if row.meal == meal] + [
        row.food_id for row in rows if row.meal != meal
    ]
    return list(dict.fromkeys(ordered))[:limit]


# --- quick entries (N5, D-230)


def insert_quick(
    connection: sa.Connection,
    user_id: int,
    local_date: str,
    draft: QuickDraft,
    created_at: str,
    *,
    macro_set_id: int | None = None,
    count: int | None = None,
) -> int:
    """Insert a quick entry and return its id; `macro_set_id` and `count` (hundredths) are the
    provenance of an entry logged from a saved set (N9)."""
    result = connection.execute(
        sa.insert(quick_entry).values(
            user_id=user_id,
            local_date=local_date,
            meal=draft.meal,
            label=draft.label,
            **nutrient_values(draft.nutrients),
            created_at=created_at,
            macro_set_id=macro_set_id,
            macro_set_count=count,
        )
    )
    return int(result.inserted_primary_key[0])


def get_quick(connection: sa.Connection, user_id: int, entry_id: int) -> sa.Row | None:
    """The live quick entry `entry_id` of the user, or None."""
    query = sa.select(quick_entry).where(
        quick_entry.c.id == entry_id, quick_entry.c.user_id == user_id, quick_entry.c.deleted_at.is_(None)
    )
    return connection.execute(query).first()


def update_quick(connection: sa.Connection, entry_id: int, draft: QuickDraft, *, keep_set: bool) -> None:
    """Rewrite a quick entry's meal, label and nutrients; its date stays. The link to a saved
    set is cleared (both columns) unless `keep_set` (D-353)."""
    values: dict[str, object] = {
        "meal": draft.meal,
        "label": draft.label,
        **nutrient_values(draft.nutrients),
    }
    if not keep_set:
        values |= {"macro_set_id": None, "macro_set_count": None}
    connection.execute(sa.update(quick_entry).where(quick_entry.c.id == entry_id).values(**values))


def soft_delete_quick(connection: sa.Connection, entry_id: int, deleted_at: str) -> None:
    """Soft delete a quick entry: the row stays, the totals no longer count it."""
    connection.execute(
        sa.update(quick_entry).where(quick_entry.c.id == entry_id).values(deleted_at=deleted_at)
    )


def quick_of_day(connection: sa.Connection, user_id: int, local_date: str) -> list[sa.Row]:
    """The day's live quick entries, in meal order then id."""
    query = sa.select(quick_entry).where(
        quick_entry.c.user_id == user_id,
        quick_entry.c.local_date == local_date,
        quick_entry.c.deleted_at.is_(None),
    )
    return sorted(connection.execute(query), key=lambda row: (MEALS.index(row.meal), row.id))


def quick_between(connection: sa.Connection, user_id: int, first: str, last: str) -> list[sa.Row]:
    """The live quick entries from `first` to `last` (local dates, both included), by date then
    id, for range totals: `id`, `local_date`, `meal` and the nutrient columns."""
    query = (
        sa.select(
            quick_entry.c.id,
            quick_entry.c.local_date,
            quick_entry.c.meal,
            *[quick_entry.c[key] for key in metrics.NUTRIENTS],
        )
        .where(
            quick_entry.c.user_id == user_id,
            quick_entry.c.local_date >= first,
            quick_entry.c.local_date <= last,
            quick_entry.c.deleted_at.is_(None),
        )
        .order_by(quick_entry.c.local_date, quick_entry.c.id)
    )
    return list(connection.execute(query))


# --- days


def completed_days(connection: sa.Connection, user_id: int, first: str, last: str) -> set[str]:
    """The local dates from `first` to `last` marked complete."""
    query = sa.select(food_day.c.local_date).where(
        food_day.c.user_id == user_id,
        food_day.c.local_date >= first,
        food_day.c.local_date <= last,
        food_day.c.completed_at.is_not(None),
    )
    return set(connection.execute(query).scalars())


def set_completed(connection: sa.Connection, user_id: int, local_date: str, completed_at: str | None) -> None:
    """Mark the day complete at `completed_at`, or unmark it (None): the row is kept."""
    where = (food_day.c.user_id == user_id, food_day.c.local_date == local_date)
    updated = connection.execute(sa.update(food_day).where(*where).values(completed_at=completed_at))
    if updated.rowcount == 0:
        connection.execute(
            sa.insert(food_day).values(user_id=user_id, local_date=local_date, completed_at=completed_at)
        )
