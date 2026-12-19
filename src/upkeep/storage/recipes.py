"""Recipe and ingredient queries (SQLAlchemy Core) on a caller's `Connection` (N3, D-140). No
rule is decided here: `domain/recipes` validates, `services/recipes` orchestrates. A recipe is a
`food` row (written through `storage/foods`) plus one `recipe` row; ingredients are soft-deleted.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from upkeep.domain.foods import Counted, Nutrients
from upkeep.domain.recipes import Composition, RecipeDraft
from upkeep.storage import foods, positions
from upkeep.storage.schema import food, recipe, recipe_item

# --- recipes


def insert(connection: sa.Connection, food_id: int, draft: RecipeDraft) -> int:
    """Insert the `recipe` row of a food row and return its id."""
    values = {"food_id": food_id, "servings": draft.servings, "cooked_grams": draft.cooked_grams}
    return int(connection.execute(sa.insert(recipe).values(values)).inserted_primary_key[0])


def update(connection: sa.Connection, food_id: int, draft: RecipeDraft) -> None:
    """Rewrite the recipe's servings and cooked weight and its food's name."""
    connection.execute(
        sa.update(recipe)
        .where(recipe.c.food_id == food_id)
        .values(servings=draft.servings, cooked_grams=draft.cooked_grams)
    )
    foods.rename(connection, food_id, draft.name)


def _recipes() -> sa.Select[tuple[object, ...]]:
    return sa.select(
        recipe.c.id.label("recipe_id"),
        recipe.c.food_id,
        food.c.name,
        food.c.archived_at,
        recipe.c.servings,
        recipe.c.cooked_grams,
    ).select_from(recipe.join(food, food.c.id == recipe.c.food_id))


def get(connection: sa.Connection, user_id: int, food_id: int) -> sa.Row | None:
    """The recipe whose food row is `food_id` (of the user, archived included), or None."""
    return connection.execute(_recipes().where(food.c.user_id == user_id, food.c.id == food_id)).first()


def list_recipes(connection: sa.Connection, user_id: int, *, archived: bool) -> list[sa.Row]:
    """The user's live (or archived) recipes, by id."""
    query = _recipes().where(
        food.c.user_id == user_id,
        food.c.archived_at.is_not(None) if archived else food.c.archived_at.is_(None),
    )
    return list(connection.execute(query.order_by(recipe.c.id)))


# --- items


def items_of(connection: sa.Connection, recipe_id: int) -> list[sa.Row]:
    """The recipe's live ingredients by position, with the ingredient's name, archive date and
    nutrient columns."""
    query = (
        sa.select(
            recipe_item.c.id.label("item_id"),
            recipe_item.c.grams,
            recipe_item.c.portion_id,
            recipe_item.c.portion_count,
            recipe_item.c.position,
            food,
        )
        .select_from(recipe_item.join(food, food.c.id == recipe_item.c.food_id))
        .where(recipe_item.c.recipe_id == recipe_id, recipe_item.c.deleted_at.is_(None))
        .order_by(recipe_item.c.position, recipe_item.c.id)
    )
    return list(connection.execute(query))


def get_item(connection: sa.Connection, recipe_id: int, item_id: int) -> sa.Row | None:
    """The live ingredient `item_id` of this recipe, or None."""
    query = sa.select(recipe_item).where(
        recipe_item.c.id == item_id, recipe_item.c.recipe_id == recipe_id, recipe_item.c.deleted_at.is_(None)
    )
    return connection.execute(query).first()


def insert_item(connection: sa.Connection, recipe_id: int, food_id: int, quantity: Counted) -> int:
    """Append an ingredient (position through `positions.next_position`) and return its id."""
    position = positions.next_position(
        connection, recipe_item.c.position, recipe_item.c.recipe_id == recipe_id
    )
    values = {
        "recipe_id": recipe_id,
        "food_id": food_id,
        "grams": quantity.grams,
        "portion_id": quantity.portion_id,
        "portion_count": quantity.count,
        "position": position,
    }
    return int(connection.execute(sa.insert(recipe_item).values(values)).inserted_primary_key[0])


def update_item(connection: sa.Connection, item_id: int, quantity: Counted) -> None:
    """Rewrite an ingredient's grams, portion and count."""
    connection.execute(
        sa.update(recipe_item)
        .where(recipe_item.c.id == item_id)
        .values(grams=quantity.grams, portion_id=quantity.portion_id, portion_count=quantity.count)
    )


def soft_delete_item(connection: sa.Connection, item_id: int, deleted_at: str) -> None:
    """Soft delete an ingredient: its row stays as a trace."""
    connection.execute(
        sa.update(recipe_item).where(recipe_item.c.id == item_id).values(deleted_at=deleted_at)
    )


def ingredient_ids(connection: sa.Connection, recipe_food_ids: Sequence[int]) -> dict[int, list[int]]:
    """The live ingredient food ids of each recipe among `recipe_food_ids` (a recipe with none
    maps to `[]`, a non-recipe id is left out), in one query."""
    if not recipe_food_ids:
        return {}
    query = (
        sa.select(recipe.c.food_id.label("recipe_food_id"), recipe_item.c.food_id)
        .select_from(
            recipe.outerjoin(
                recipe_item,
                sa.and_(recipe_item.c.recipe_id == recipe.c.id, recipe_item.c.deleted_at.is_(None)),
            )
        )
        .where(recipe.c.food_id.in_(recipe_food_ids))
        .order_by(recipe.c.id, recipe_item.c.position, recipe_item.c.id)
    )
    found: dict[int, list[int]] = {}
    for row in connection.execute(query):
        ids = found.setdefault(row.recipe_food_id, [])
        if row.food_id is not None:
            ids.append(row.food_id)
    return found


# --- composition


def compositions(connection: sa.Connection, food_ids: Sequence[int]) -> dict[int, Composition]:
    """What each recipe among `food_ids` contains (non-recipe ids are left out): one query over
    `recipe`, its live items and the ingredient foods. The one reader of a recipe's content."""
    if not food_ids:
        return {}
    ingredient = food.alias("ingredient")
    query = (
        sa.select(
            recipe.c.food_id.label("recipe_food_id"),
            recipe.c.servings,
            recipe.c.cooked_grams,
            recipe_item.c.grams,
            ingredient,
        )
        .select_from(
            recipe.outerjoin(
                recipe_item,
                sa.and_(recipe_item.c.recipe_id == recipe.c.id, recipe_item.c.deleted_at.is_(None)),
            ).outerjoin(ingredient, ingredient.c.id == recipe_item.c.food_id)
        )
        .where(recipe.c.food_id.in_(food_ids))
        .order_by(recipe.c.id, recipe_item.c.position, recipe_item.c.id)
    )
    heads: dict[int, tuple[int, int | None]] = {}
    items: dict[int, list[tuple[Nutrients, int]]] = {}
    for row in connection.execute(query):
        heads[row.recipe_food_id] = (row.servings, row.cooked_grams)
        found = items.setdefault(row.recipe_food_id, [])
        if row.grams is not None:
            found.append((foods.nutrients_of(row), row.grams))
    return {
        food_id: Composition(servings, cooked, tuple(items[food_id]))
        for food_id, (servings, cooked) in heads.items()
    }
