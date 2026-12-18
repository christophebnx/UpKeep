"""Recipe operations (N3, D-140, D-141): a recipe is a food row with a `recipe` row and
ingredients; its nutrients are computed on every read from the ingredients through
`domain/recipes`. One transaction each, `user_id` and `now` passed in. Recipes are archived,
ingredients soft-deleted; an unknown or foreign id raises `NotFoundError`; an archived recipe
refuses changes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import foods as food_rules
from upkeep.domain import recipes as rules
from upkeep.domain.catalog import sort_key
from upkeep.domain.errors import NotFoundError
from upkeep.domain.foods import Amounts
from upkeep.domain.timestamps import to_text
from upkeep.services import foods as food_service
from upkeep.services.foods import AliasView, FoodSummary
from upkeep.storage import db
from upkeep.storage import foods as food_queries
from upkeep.storage import recipes as queries

ORIGIN_COOKED = "cooked"
ORIGIN_SUM = "sum"


@dataclass(frozen=True)
class RecipeForm:
    """A recipe form as typed: name, number of servings, cooked weight (grams)."""

    name: str | None
    servings: str | None
    cooked_grams: str | None = None


@dataclass(frozen=True)
class ItemView:
    """An ingredient and the nutrients it holds."""

    id: int
    food_id: int
    name: str
    archived: bool
    grams: int
    amounts: Amounts


@dataclass(frozen=True)
class RecipeView:
    """A recipe with its computed yield and nutrients: whole, per serving and per 100 g."""

    id: int
    name: str
    archived: bool
    servings: int
    cooked_grams: int | None
    total_grams: int
    origin: str
    serving_grams: int
    whole: Amounts
    per_serving: Amounts
    per_100g: Amounts
    items: tuple[ItemView, ...]
    aliases: tuple[AliasView, ...]


@dataclass(frozen=True)
class RecipeSummary:
    """One row of the recipe list."""

    id: int
    name: str
    archived: bool
    servings: int
    per_serving: Amounts
    has_items: bool


def _recipe(connection: sa.Connection, user_id: int, food_id: int) -> sa.Row:
    row = queries.get(connection, user_id, food_id)
    if row is None:
        raise NotFoundError(f"no recipe {food_id}")
    return row


def _editable(connection: sa.Connection, user_id: int, food_id: int) -> sa.Row:
    row = _recipe(connection, user_id, food_id)
    food_rules.check_not_archived(row.archived_at is not None)
    return row


def create(engine: Engine, user_id: int, form: RecipeForm, now: datetime) -> int:
    """Create a recipe (its food row, then the recipe row) and return the food id."""
    draft = rules.recipe_draft(form.name, form.servings, form.cooked_grams)
    with engine.begin() as connection:
        rules.check_recipe_name(draft.name, food_queries.personal_names(connection, user_id))
        food_id = food_queries.insert_recipe_food(connection, user_id, draft.name, to_text(now))
        queries.insert(connection, food_id, draft)
    return food_id


def update(engine: Engine, user_id: int, food_id: int, form: RecipeForm) -> None:
    """Edit a recipe's name, servings and cooked weight; past days follow (D-141)."""
    draft = rules.recipe_draft(form.name, form.servings, form.cooked_grams)
    with engine.begin() as connection:
        _editable(connection, user_id, food_id)
        names = food_queries.personal_names(connection, user_id, except_id=food_id)
        rules.check_recipe_name(draft.name, names)
        queries.update(connection, food_id, draft)


def set_archived(engine: Engine, user_id: int, food_id: int, now: datetime | None) -> None:
    """Archive the recipe at `now`, or restore it when `now` is None."""
    with engine.begin() as connection:
        _recipe(connection, user_id, food_id)
        food_queries.set_archived(connection, food_id, to_text(now) if now is not None else None)


def get(engine: Engine, user_id: int, food_id: int) -> RecipeView:
    """The recipe page's data; an archived recipe is found."""
    with db.read_transaction(engine) as connection:
        row = _recipe(connection, user_id, food_id)
        composition = queries.compositions(connection, [food_id])[food_id]
        items = tuple(
            ItemView(
                item.item_id,
                item.id,
                item.name,
                item.archived_at is not None,
                item.grams,
                food_rules.amounts([(food_queries.nutrients_of(item), item.grams)]),
            )
            for item in queries.items_of(connection, row.recipe_id)
        )
        aliases = tuple(AliasView(a.id, a.alias) for a in food_queries.aliases_of(connection, food_id))
    return RecipeView(
        food_id,
        row.name,
        row.archived_at is not None,
        row.servings,
        row.cooked_grams,
        composition.total_grams,
        ORIGIN_COOKED if row.cooked_grams else ORIGIN_SUM,
        composition.serving_grams,
        rules.whole(composition),
        rules.per_serving(composition),
        rules.per_100g(composition),
        items,
        aliases,
    )


def list_recipes(engine: Engine, user_id: int, *, archived: bool = False) -> list[RecipeSummary]:
    """The user's recipes (live, or archived) by normalised name, with the energy of a serving."""
    with db.read_transaction(engine) as connection:
        rows = queries.list_recipes(connection, user_id, archived=archived)
        compositions = queries.compositions(connection, [row.food_id for row in rows])
    found = [
        RecipeSummary(
            row.food_id,
            row.name,
            row.archived_at is not None,
            row.servings,
            rules.per_serving(compositions[row.food_id]),
            bool(compositions[row.food_id].items),
        )
        for row in rows
    ]
    return sorted(found, key=lambda summary: (sort_key(summary.name), summary.id))


# --- ingredients


def add_item(engine: Engine, user_id: int, recipe_food_id: int, food_id: int, raw_grams: str | None) -> int:
    """Add an ingredient (a non-recipe, live food) and return its id."""
    grams = rules.item_grams(raw_grams)
    with engine.begin() as connection:
        row = _editable(connection, user_id, recipe_food_id)
        ingredient = food_queries.get(connection, user_id, food_id)
        if ingredient is None:
            raise NotFoundError(f"no food {food_id}")
        live = [item.id for item in queries.items_of(connection, row.recipe_id)]
        rules.check_ingredient(ingredient.is_recipe, ingredient.archived_at is not None, food_id, live)
        return queries.insert_item(connection, row.recipe_id, food_id, grams)


def _item(connection: sa.Connection, recipe_id: int, item_id: int) -> sa.Row:
    row = queries.get_item(connection, recipe_id, item_id)
    if row is None:
        raise NotFoundError(f"no ingredient {item_id} in recipe {recipe_id}")
    return row


def update_item(
    engine: Engine, user_id: int, recipe_food_id: int, item_id: int, raw_grams: str | None
) -> None:
    """Change an ingredient's grams."""
    grams = rules.item_grams(raw_grams)
    with engine.begin() as connection:
        row = _editable(connection, user_id, recipe_food_id)
        _item(connection, row.recipe_id, item_id)
        queries.update_item(connection, item_id, grams)


def remove_item(engine: Engine, user_id: int, recipe_food_id: int, item_id: int, now: datetime) -> None:
    """Soft delete an ingredient: its row stays as a trace."""
    with engine.begin() as connection:
        row = _editable(connection, user_id, recipe_food_id)
        _item(connection, row.recipe_id, item_id)
        queries.soft_delete_item(connection, item_id, to_text(now))


def search_ingredients(engine: Engine, user_id: int, query: str) -> list[FoodSummary]:
    """Foods that can be ingredients matching `query`: no recipe, no archived food."""
    return food_service.search(engine, user_id, query, include_recipes=False)
