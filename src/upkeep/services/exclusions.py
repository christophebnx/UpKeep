"""Food exclusion operations (N4, D-153), one transaction each, `now` passed in: the list, add,
change of kind and soft delete, the search of foods to exclude and `matches`, the one reader
that tells whether foods are excluded (the day view, the add panel; A1 reuses it for drafts).
An exclusion never blocks a write. Unknown, foreign or deleted ids raise `NotFoundError`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import exclusions as rules
from upkeep.domain.errors import NotFoundError
from upkeep.domain.exclusions import Exclusion, Labelled, Match
from upkeep.domain.timestamps import to_text
from upkeep.services import foods as food_service
from upkeep.services.foods import FoodSummary
from upkeep.storage import db
from upkeep.storage import exclusions as queries
from upkeep.storage import foods as food_queries
from upkeep.storage import recipes as recipe_queries


@dataclass(frozen=True)
class ExclusionForm:
    """An exclusion form as typed: a food id or a term, and the kind."""

    food_id: int | None = None
    term: str | None = None
    kind: str | None = None


@dataclass(frozen=True)
class ExclusionView:
    """A live exclusion with its food (`food_name` None for a term)."""

    id: int
    food_id: int | None
    food_name: str | None
    archived: bool
    is_recipe: bool
    term: str | None
    kind: str

    @property
    def target(self) -> str:
        """The excluded food's name or the term, as announced."""
        return self.food_name or self.term or ""


def _view(row: sa.Row) -> ExclusionView:
    return ExclusionView(
        row.id,
        row.food_id,
        row.food_name,
        row.archived_at is not None,
        bool(row.is_recipe),
        row.term,
        row.kind,
    )


def _view_of(connection: sa.Connection, user_id: int, exclusion_id: int) -> ExclusionView:
    for row in queries.live(connection, user_id):
        if row.id == exclusion_id:
            return _view(row)
    raise NotFoundError(f"no exclusion {exclusion_id}")


def list_exclusions(engine: Engine, user_id: int) -> list[ExclusionView]:
    """The live exclusions, refused first then limited."""
    with db.read_transaction(engine) as connection:
        return [_view(row) for row in queries.live(connection, user_id)]


def search_foods(engine: Engine, user_id: int, query: str) -> list[FoodSummary]:
    """Foods and recipes matching `query` (archived ones too: they may still be excluded)."""
    return food_service.search(engine, user_id, query, include_archived=True)


def create(engine: Engine, user_id: int, form: ExclusionForm, now: datetime) -> ExclusionView:
    """Validate then insert an exclusion by food (the user's, archived allowed) or by term; a
    duplicate is refused (`exclusion_taken`)."""
    with engine.begin() as connection:
        if form.food_id is not None and food_queries.get(connection, user_id, form.food_id) is None:
            raise NotFoundError(f"no food {form.food_id}")
        live = queries.live(connection, user_id)
        draft = rules.exclusion_draft(
            form.food_id,
            form.term,
            form.kind,
            taken_food_ids={row.food_id for row in live if row.food_id is not None},
            taken_terms=[row.term for row in live if row.term is not None],
        )
        new_id = queries.insert(connection, user_id, draft, to_text(now))
        return _view_of(connection, user_id, new_id)


def set_kind(engine: Engine, user_id: int, exclusion_id: int, raw_kind: str | None) -> ExclusionView:
    """Change the kind of an exclusion (what it targets is fixed)."""
    kind = rules.exclusion_kind(raw_kind)
    with engine.begin() as connection:
        _view_of(connection, user_id, exclusion_id)
        queries.set_kind(connection, user_id, exclusion_id, kind)
        return _view_of(connection, user_id, exclusion_id)


def delete(engine: Engine, user_id: int, exclusion_id: int, now: datetime) -> ExclusionView:
    """Soft delete an exclusion; returns it as it was (for the announcement)."""
    with engine.begin() as connection:
        view = _view_of(connection, user_id, exclusion_id)
        queries.soft_delete(connection, user_id, exclusion_id, to_text(now))
        return view


def matches(connection: sa.Connection, user_id: int, food_ids: Sequence[int]) -> dict[int, Match]:
    """The exclusion hitting each food among `food_ids` (a food or a recipe's live ingredient;
    foods with none are left out), in at most three queries whatever the number of ids: the live
    exclusions, the ingredients of the recipes, the labels of foods and ingredients."""
    wanted = list(dict.fromkeys(food_ids))
    exclusions = [
        Exclusion(row.id, row.food_id, row.term, row.kind) for row in queries.live(connection, user_id)
    ]
    if not exclusions or not wanted:
        return {}
    ingredients = recipe_queries.ingredient_ids(connection, wanted)
    every = list(dict.fromkeys([*wanted, *(i for ids in ingredients.values() for i in ids)]))
    labels = food_queries.labels_of(connection, user_id, every)

    def labelled(food_id: int) -> Labelled:
        return Labelled(food_id, labels.get(food_id, ()))

    found: dict[int, Match] = {}
    for food_id in wanted:
        hit = rules.match(exclusions, labelled(food_id), [labelled(i) for i in ingredients.get(food_id, [])])
        if hit is not None:
            found[food_id] = hit
    return found
