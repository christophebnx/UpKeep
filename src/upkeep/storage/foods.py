"""Food, alias and portion queries (SQLAlchemy Core) on a caller's `Connection` (N1, D-120 to
D-123). No rule is decided here: `domain/foods` validates, `services/foods` orchestrates.
Foods are archived, portions soft-deleted, aliases deleted; a duplicate alias raises
`NameTakenError`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import sqlalchemy as sa

from upkeep.domain import metrics
from upkeep.domain.catalog import AliasDraft, sort_key
from upkeep.domain.ciqual import CiqualFood
from upkeep.domain.foods import CIQUAL, FoodDraft, Nutrients, PortionDraft
from upkeep.domain.search import Candidate
from upkeep.storage import provenance
from upkeep.storage.db import guarded_write
from upkeep.storage.errors import NameTakenError
from upkeep.storage.schema import food, food_alias, food_portion, recipe

# --- row <-> domain


def nutrients_of(row: Mapping[str, Any] | sa.Row[Any]) -> Nutrients:
    """The nutrients of a food row (a mapping or a result row)."""
    data = row._mapping if isinstance(row, sa.Row) else row
    return Nutrients.from_mapping({key: data[key] for key in metrics.NUTRIENTS})


def nutrient_values(nutrients: Nutrients) -> dict[str, int | None]:
    """The nutrient columns of `nutrients`: the inverse of `nutrients_of`."""
    return dict(nutrients.items())


def _values(draft: FoodDraft) -> dict[str, Any]:
    return {
        "name": draft.name,
        "state": draft.state,
        **nutrient_values(draft.nutrients),
        **provenance.values(draft.provenance, food),
    }


# --- foods


def insert(
    connection: sa.Connection,
    user_id: int,
    draft: FoodDraft,
    created_at: str,
    *,
    copied_from_id: int | None = None,
) -> int:
    """Insert a food and return its id; `copied_from_id` links a personal copy of a CIQUAL food."""
    values = {
        "user_id": user_id,
        "created_at": created_at,
        "copied_from_id": copied_from_id,
        **_values(draft),
    }
    return int(connection.execute(sa.insert(food).values(values)).inserted_primary_key[0])


def update(connection: sa.Connection, food_id: int, draft: FoodDraft) -> None:
    """Rewrite the editable fields (name, state, nutrients, confidence); the source stays."""
    values = {
        "name": draft.name,
        "state": draft.state,
        **nutrient_values(draft.nutrients),
        "confidence": draft.provenance.confidence,
    }
    connection.execute(sa.update(food).where(food.c.id == food_id).values(values))


def _with_recipe() -> sa.FromClause:
    return food.outerjoin(recipe, recipe.c.food_id == food.c.id)


def _is_recipe() -> sa.ColumnElement[bool]:
    return recipe.c.id.is_not(None).label("is_recipe")


def ciqual_foods(connection: sa.Connection, user_id: int) -> dict[str, tuple[int, str, Nutrients]]:
    """The user's CIQUAL foods by code, archived included: `(id, name, nutrients)`, one query."""
    query = sa.select(food).where(food.c.user_id == user_id, food.c.ciqual_code.is_not(None))
    return {row.ciqual_code: (row.id, row.name, nutrients_of(row)) for row in connection.execute(query)}


def insert_ciqual(
    connection: sa.Connection, user_id: int, foods: Sequence[CiqualFood], created_at: str
) -> None:
    """Insert CIQUAL foods (`source = 'ciqual'`, no state, no confidence) in one statement."""
    if not foods:
        return
    rows = [
        {
            "user_id": user_id,
            "created_at": created_at,
            "source": CIQUAL,
            "ciqual_code": item.code,
            "name": item.name,
            **nutrient_values(item.nutrients),
        }
        for item in foods
    ]
    connection.execute(sa.insert(food), rows)


def update_ciqual(connection: sa.Connection, changes: Sequence[tuple[int, CiqualFood]]) -> None:
    """Rewrite the name and nutrients of CIQUAL foods (nothing else), in one statement."""
    if not changes:
        return
    statement = (
        sa.update(food)
        .where(food.c.id == sa.bindparam("food_id"))
        .values(name=sa.bindparam("new_name"), **{k: sa.bindparam(f"new_{k}") for k in metrics.NUTRIENTS})
    )
    rows = [
        {
            "food_id": food_id,
            "new_name": item.name,
            **{f"new_{key}": value for key, value in nutrient_values(item.nutrients).items()},
        }
        for food_id, item in changes
    ]
    connection.execute(statement, rows)


def get(connection: sa.Connection, user_id: int, food_id: int) -> sa.Row | None:
    """The food `food_id` of `user_id`, archived included, or None; `is_recipe` tells whether a
    `recipe` row belongs to it (N3)."""
    query = (
        sa.select(food, _is_recipe())
        .select_from(_with_recipe())
        .where(food.c.id == food_id, food.c.user_id == user_id)
    )
    return connection.execute(query).first()


def _personal(user_id: int) -> sa.ColumnElement[bool]:
    return sa.and_(food.c.user_id == user_id, sa.or_(food.c.source.is_(None), food.c.source != CIQUAL))


def personal_names(connection: sa.Connection, user_id: int, *, except_id: int | None = None) -> list[str]:
    """Names of the user's personal foods (every source but CIQUAL, archived included)."""
    query = sa.select(food.c.name).where(_personal(user_id))
    if except_id is not None:
        query = query.where(food.c.id != except_id)
    return list(connection.execute(query).scalars())


def list_personal(
    connection: sa.Connection, user_id: int, *, archived: bool, both: bool = False
) -> list[sa.Row]:
    """The user's personal foods, recipes left out, by normalised name then id: the live ones,
    the archived ones (`archived`) or both (`both`)."""
    query = sa.select(food).select_from(_with_recipe()).where(_personal(user_id), recipe.c.id.is_(None))
    if not both:
        query = query.where(food.c.archived_at.is_not(None) if archived else food.c.archived_at.is_(None))
    return sorted(connection.execute(query), key=lambda row: (sort_key(row.name), row.id))


def summaries(connection: sa.Connection, user_id: int, ids: Sequence[int]) -> list[sa.Row]:
    """Name, state, source, energy, archive date and `is_recipe` of the given foods, in the given
    order."""
    if not ids:
        return []
    query = (
        sa.select(
            food.c.id,
            food.c.name,
            food.c.state,
            food.c.source,
            food.c.energy,
            food.c.archived_at,
            _is_recipe(),
        )
        .select_from(_with_recipe())
        .where(food.c.user_id == user_id, food.c.id.in_(ids))
    )
    rows = {row.id: row for row in connection.execute(query)}
    return [rows[food_id] for food_id in ids if food_id in rows]


def set_archived(connection: sa.Connection, food_id: int, archived_at: str | None) -> None:
    """Archive (`archived_at` set) or restore (None) the food; nothing else changes."""
    connection.execute(sa.update(food).where(food.c.id == food_id).values(archived_at=archived_at))


def _labelled_foods(
    connection: sa.Connection, query: sa.Select[tuple[object, ...]]
) -> dict[int, tuple[str, list[str]]]:
    """Run `query` (food id, name, alias) and group each food's name and aliases, in id order."""
    found: dict[int, tuple[str, list[str]]] = {}
    for row in connection.execute(query.order_by(food.c.id, food_alias.c.id)):
        _, aliases = found.setdefault(row.id, (row.name, []))
        if row.alias is not None:
            aliases.append(row.alias)
    return found


def _names_and_aliases() -> sa.Select[tuple[object, ...]]:
    return sa.select(food.c.id, food.c.name, food_alias.c.alias).select_from(
        _with_recipe().outerjoin(food_alias, food_alias.c.food_id == food.c.id)
    )


def search_candidates(
    connection: sa.Connection, user_id: int, *, include_archived: bool, include_recipes: bool = True
) -> list[Candidate]:
    """Every food of the user with its aliases (one query), for `domain.search.rank`; recipes
    are foods too, left out with `include_recipes=False` (ingredient search)."""
    query = _names_and_aliases().where(food.c.user_id == user_id)
    if not include_recipes:
        query = query.where(recipe.c.id.is_(None))
    if not include_archived:
        query = query.where(food.c.archived_at.is_(None))
    found = _labelled_foods(connection, query)
    return [Candidate(key, name, tuple(aliases)) for key, (name, aliases) in found.items()]


def labels_of(connection: sa.Connection, user_id: int, food_ids: Sequence[int]) -> dict[int, tuple[str, ...]]:
    """The name then the aliases of each food among `food_ids` (of the user, archived included),
    in one query: what an exclusion term is matched against (D-153)."""
    if not food_ids:
        return {}
    query = _names_and_aliases().where(food.c.user_id == user_id, food.c.id.in_(food_ids))
    return {key: (name, *aliases) for key, (name, aliases) in _labelled_foods(connection, query).items()}


def insert_recipe_food(connection: sa.Connection, user_id: int, name: str, created_at: str) -> int:
    """Insert the `food` row of a recipe (source `manual`; state, confidence and nutrients
    `NULL`: they are computed from the ingredients, D-140) and return its id."""
    values = {"user_id": user_id, "name": name, "source": "manual", "created_at": created_at}
    return int(connection.execute(sa.insert(food).values(values)).inserted_primary_key[0])


def rename(connection: sa.Connection, food_id: int, name: str) -> None:
    """Rewrite a food's name only (a recipe's food row)."""
    connection.execute(sa.update(food).where(food.c.id == food_id).values(name=name))


def by_ids(connection: sa.Connection, user_id: int, ids: Sequence[int]) -> dict[int, sa.Row]:
    """The foods of the user with their nutrient columns, archived included, and `is_recipe`,
    by id (the day view's reader)."""
    if not ids:
        return {}
    query = (
        sa.select(food, _is_recipe())
        .select_from(_with_recipe())
        .where(food.c.user_id == user_id, food.c.id.in_(ids))
    )
    return {row.id: row for row in connection.execute(query)}


# --- aliases


def aliases_of(connection: sa.Connection, food_id: int) -> Sequence[sa.Row]:
    """The food's aliases, oldest first."""
    query = sa.select(food_alias).where(food_alias.c.food_id == food_id).order_by(food_alias.c.id)
    return connection.execute(query).all()


def insert_alias(connection: sa.Connection, food_id: int, draft: AliasDraft) -> int:
    """Insert an alias and return its id; the same normalised alias twice → `NameTakenError`."""
    statement = sa.insert(food_alias).values(
        food_id=food_id, alias=draft.alias, alias_normalised=draft.normalised
    )
    result = guarded_write(
        connection, lambda: connection.execute(statement), NameTakenError(f'alias "{draft.alias}" exists')
    )
    return int(result.inserted_primary_key[0])


def delete_alias(connection: sa.Connection, food_id: int, alias_id: int) -> str | None:
    """Delete the alias of this food; its text, or None when there was none."""
    row = connection.execute(
        sa.select(food_alias.c.alias).where(food_alias.c.id == alias_id, food_alias.c.food_id == food_id)
    ).first()
    if row is None:
        return None
    connection.execute(sa.delete(food_alias).where(food_alias.c.id == alias_id))
    return str(row.alias)


# --- portions


def portions_of(connection: sa.Connection, food_id: int) -> Sequence[sa.Row]:
    """The food's live portions, by grams then id."""
    query = (
        sa.select(food_portion)
        .where(food_portion.c.food_id == food_id, food_portion.c.deleted_at.is_(None))
        .order_by(food_portion.c.grams, food_portion.c.id)
    )
    return connection.execute(query).all()


def get_portion(connection: sa.Connection, food_id: int, portion_id: int) -> sa.Row | None:
    """The live portion `portion_id` of this food, or None."""
    query = sa.select(food_portion).where(
        food_portion.c.id == portion_id,
        food_portion.c.food_id == food_id,
        food_portion.c.deleted_at.is_(None),
    )
    return connection.execute(query).first()


def insert_portion(connection: sa.Connection, food_id: int, draft: PortionDraft) -> int:
    """Insert a portion and return its id."""
    values = {"food_id": food_id, "label": draft.label, "label_key": draft.key, "grams": draft.grams}
    return int(connection.execute(sa.insert(food_portion).values(values)).inserted_primary_key[0])


def update_portion(connection: sa.Connection, portion_id: int, draft: PortionDraft) -> None:
    """Rewrite a portion's label and grams."""
    connection.execute(
        sa.update(food_portion)
        .where(food_portion.c.id == portion_id)
        .values(label=draft.label, label_key=draft.key, grams=draft.grams)
    )


def soft_delete_portion(connection: sa.Connection, portion_id: int, deleted_at: str) -> None:
    """Soft delete a portion: its row stays for past entries (D-122)."""
    connection.execute(
        sa.update(food_portion).where(food_portion.c.id == portion_id).values(deleted_at=deleted_at)
    )


def portions_for(connection: sa.Connection, food_ids: Sequence[int]) -> dict[int, list[sa.Row]]:
    """The live portions of many foods in one query, by grams then id, by food id."""
    found: dict[int, list[sa.Row]] = {}
    if not food_ids:
        return found
    query = (
        sa.select(food_portion)
        .where(food_portion.c.food_id.in_(food_ids), food_portion.c.deleted_at.is_(None))
        .order_by(food_portion.c.grams, food_portion.c.id)
    )
    for row in connection.execute(query):
        found.setdefault(row.food_id, []).append(row)
    return found


def portion_labels(connection: sa.Connection, portion_ids: Sequence[int]) -> dict[int, str]:
    """The labels of portions, soft-deleted included (an entry shows the portion it used)."""
    if not portion_ids:
        return {}
    query = sa.select(food_portion.c.id, food_portion.c.label).where(food_portion.c.id.in_(portion_ids))
    return {row.id: row.label for row in connection.execute(query)}


def portions_any(connection: sa.Connection, portion_ids: Sequence[int]) -> dict[int, sa.Row]:
    """Portions by id in one query, soft-deleted included (what stored quantities were typed as)."""
    if not portion_ids:
        return {}
    query = sa.select(food_portion).where(food_portion.c.id.in_(portion_ids))
    return {row.id: row for row in connection.execute(query)}


def get_portion_any(connection: sa.Connection, food_id: int, portion_id: int) -> sa.Row | None:
    """The portion of this food, soft-deleted included, or None (an entry's stored portion)."""
    query = sa.select(food_portion).where(food_portion.c.id == portion_id, food_portion.c.food_id == food_id)
    return connection.execute(query).first()
