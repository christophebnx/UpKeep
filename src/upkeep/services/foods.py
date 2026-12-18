"""Food operations (N1, D-120 to D-124): foods, their aliases and portions, search; one
transaction each, `user_id` and `now` passed in. Foods are archived, never deleted; portions are
soft-deleted; an alias is deleted (invariant 8). An unknown or foreign id raises `NotFoundError`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import catalog
from upkeep.domain import ciqual as ciqual_rules
from upkeep.domain import foods as rules
from upkeep.domain import search as ranking
from upkeep.domain.catalog import CatalogError, Problem
from upkeep.domain.errors import NotFoundError
from upkeep.domain.food_log import Source
from upkeep.domain.foods import MANUAL, Amounts, Nutrients
from upkeep.domain.provenance import Provenance
from upkeep.domain.text import normalise
from upkeep.domain.timestamps import to_text
from upkeep.storage import app_settings, db, provenance
from upkeep.storage import foods as queries
from upkeep.storage import recipes as recipe_queries
from upkeep.storage.errors import NameTakenError


@dataclass(frozen=True)
class FoodForm:
    """A food form as typed: nutrients by key, in display units."""

    name: str | None
    state: str | None
    confidence: str | None = None
    nutrients: dict[str, str | None] = field(default_factory=dict)


@dataclass(frozen=True)
class FoodSummary:
    """One row of the food list or of the search results."""

    id: int
    name: str
    state: str | None
    source: str | None
    energy: int | None
    archived: bool
    is_recipe: bool = False


@dataclass(frozen=True)
class FoodView:
    """A food with its nutrients per 100 g and provenance; `editable` is False for CIQUAL and
    archived foods."""

    id: int
    name: str
    state: str | None
    nutrients: Nutrients
    provenance: Provenance
    ciqual_code: str | None
    archived: bool
    editable: bool
    copied_from_id: int | None = None
    copied_from_name: str | None = None


@dataclass(frozen=True)
class AliasView:
    """An alias of a food."""

    id: int
    alias: str


@dataclass(frozen=True)
class PortionView:
    """A portion and the nutrients it holds."""

    id: int
    label: str
    grams: int
    amounts: Amounts


@dataclass(frozen=True)
class FoodDetail:
    """A food with its aliases and live portions."""

    food: FoodView
    aliases: tuple[AliasView, ...]
    portions: tuple[PortionView, ...]
    ciqual_release: str | None = None
    """The CIQUAL release date (`YYYY-MM-DD`) of a CIQUAL food or a copy of one, else None."""


def _row(connection: sa.Connection, user_id: int, food_id: int) -> sa.Row:
    row = queries.get(connection, user_id, food_id)
    if row is None:
        raise NotFoundError(f"no food {food_id}")
    return row


def _plain_row(connection: sa.Connection, user_id: int, food_id: int) -> sa.Row:
    """A food that is not a recipe: recipes are edited through `services/recipes` (D-140)."""
    row = _row(connection, user_id, food_id)
    if row.is_recipe:
        raise NotFoundError(f"no food {food_id}")
    return row


def _summary(row: sa.Row) -> FoodSummary:
    return FoodSummary(
        row.id,
        row.name,
        row.state,
        row.source,
        row.energy,
        row.archived_at is not None,
        bool(row._mapping.get("is_recipe", False)),
    )


def _view(row: sa.Row) -> FoodView:
    archived = row.archived_at is not None
    return FoodView(
        row.id,
        row.name,
        row.state,
        queries.nutrients_of(row),
        provenance.of(row),
        row.ciqual_code,
        archived,
        row.source != rules.CIQUAL and not archived,
        row.copied_from_id,
    )


def _writable(row: sa.Row) -> None:
    """Aliases and portions are refused on an archived food, accepted on a CIQUAL one (D-121)."""
    rules.check_not_archived(row.archived_at is not None)


def create(engine: Engine, user_id: int, form: FoodForm, now: datetime, *, source: str = MANUAL) -> int:
    """Create a food (`manual`, or `llm_estimate` for A1) and return its id."""
    draft = rules.food_draft(form.name, form.state, form.nutrients, form.confidence, source=source)
    with engine.begin() as connection:
        rules.check_food_name(draft.name, queries.personal_names(connection, user_id))
        return queries.insert(connection, user_id, draft, to_text(now))


def _copy_source(connection: sa.Connection, user_id: int, food_id: int) -> sa.Row:
    """The CIQUAL food to copy; any other food has no copy page (`NotFoundError`)."""
    row = _row(connection, user_id, food_id)
    try:
        rules.check_copyable(row.source, row.archived_at is not None)
    except CatalogError as error:
        raise NotFoundError(f"food {food_id} cannot be copied") from error
    return row


def copy_form(engine: Engine, user_id: int, food_id: int) -> FoodDetail:
    """The data of the copy page of a CIQUAL food (D-134); `NotFoundError` for any other food."""
    with db.read_transaction(engine) as connection:
        _copy_source(connection, user_id, food_id)
    return get_detail(engine, user_id, food_id)


def create_copy(engine: Engine, user_id: int, food_id: int, form: FoodForm, now: datetime) -> int:
    """Create the personal copy of a CIQUAL food from the form and return its id: a `manual` food
    linked to the original, with its live portions and no alias; the original is untouched."""
    with engine.begin() as connection:
        source = _copy_source(connection, user_id, food_id)
        draft = rules.food_draft(form.name, form.state, form.nutrients, form.confidence, source=MANUAL)
        rules.check_food_name(draft.name, queries.personal_names(connection, user_id))
        copy_id = queries.insert(connection, user_id, draft, to_text(now), copied_from_id=source.id)
        for portion in queries.portions_of(connection, source.id):
            queries.insert_portion(
                connection, copy_id, rules.PortionDraft(portion.label, portion.label_key, portion.grams)
            )
        return copy_id


def update(engine: Engine, user_id: int, food_id: int, form: FoodForm) -> None:
    """Edit a personal food. Its source is kept (D-121): the draft is validated as a manual one,
    `storage.foods.update` never writes the source, and a correction may change the confidence."""
    with engine.begin() as connection:
        row = _plain_row(connection, user_id, food_id)
        rules.check_editable(row.source, row.archived_at is not None)
        draft = rules.food_draft(form.name, form.state, form.nutrients, form.confidence, source=MANUAL)
        rules.check_food_name(draft.name, queries.personal_names(connection, user_id, except_id=food_id))
        queries.update(connection, food_id, draft)


def set_archived(engine: Engine, user_id: int, food_id: int, now: datetime | None) -> None:
    """Archive the food at `now`, or restore it when `now` is None; a CIQUAL food may be archived."""
    with engine.begin() as connection:
        _row(connection, user_id, food_id)
        queries.set_archived(connection, food_id, to_text(now) if now is not None else None)


def get_detail(engine: Engine, user_id: int, food_id: int) -> FoodDetail:
    """The food page's data; an archived food is found."""
    with db.read_transaction(engine) as connection:
        row = _plain_row(connection, user_id, food_id)
        view = _view(row)
        if row.copied_from_id is not None:
            origin = queries.get(connection, user_id, row.copied_from_id)
            view = replace(view, copied_from_name=origin.name if origin is not None else None)
        release = None
        if row.source == rules.CIQUAL or row.copied_from_id is not None:
            release = app_settings.get(connection, user_id, ciqual_rules.RELEASE_SETTING)
        aliases = tuple(AliasView(a.id, a.alias) for a in queries.aliases_of(connection, food_id))
        portions = tuple(
            PortionView(p.id, p.label, p.grams, rules.amounts([(view.nutrients, p.grams)]))
            for p in queries.portions_of(connection, food_id)
        )
    return FoodDetail(view, aliases, portions, release)


def list_foods(
    engine: Engine, user_id: int, *, archived: bool = False, include_archived: bool = False
) -> list[FoodSummary]:
    """The user's personal foods (never CIQUAL ones), by normalised name: the live ones, only the
    archived ones (`archived`), or both in one order (`include_archived`)."""
    with db.read_transaction(engine) as connection:
        rows = queries.list_personal(connection, user_id, archived=archived, both=include_archived)
    return [_summary(row) for row in rows]


def summary(engine: Engine, user_id: int, food_id: int) -> FoodSummary:
    """One food or recipe as a result row (archived included); `NotFoundError` when unknown."""
    with db.read_transaction(engine) as connection:
        rows = queries.summaries(connection, user_id, [food_id])
    if not rows:
        raise NotFoundError(f"no food {food_id}")
    return _summary(rows[0])


def search(
    engine: Engine,
    user_id: int,
    query: str,
    *,
    include_archived: bool = False,
    limit: int = ranking.LIMIT,
    recent: Sequence[int] = (),
    include_recipes: bool = True,
) -> list[FoodSummary]:
    """Foods and recipes matching `query` by name or alias, best first (D-056, D-123); `recent`
    ids rank first among equals; an empty query finds nothing (the page lists the personal
    foods instead)."""
    if not normalise(query):
        return []
    with db.read_transaction(engine) as connection:
        candidates = queries.search_candidates(
            connection, user_id, include_archived=include_archived, include_recipes=include_recipes
        )
        ids = ranking.rank(query, candidates, limit=limit, recent=recent)
        return [_summary(row) for row in queries.summaries(connection, user_id, ids)]


# --- aliases


def add_alias_in(connection: sa.Connection, user_id: int, food_id: int, raw: str | None) -> str:
    """`add_alias` on the caller's connection (A1 commits it with the entries)."""
    row = _row(connection, user_id, food_id)
    _writable(row)
    existing = [alias.alias for alias in queries.aliases_of(connection, food_id)]
    draft = catalog.alias_draft(raw, row.name, existing)
    try:
        queries.insert_alias(connection, food_id, draft)
    except NameTakenError as error:
        raise CatalogError([Problem("alias", "alias_taken")]) from error
    return draft.alias


def add_alias(engine: Engine, user_id: int, food_id: int, raw: str | None) -> str:
    """Add an alias to the food; returns it as stored."""
    with engine.begin() as connection:
        return add_alias_in(connection, user_id, food_id, raw)


def remove_alias(engine: Engine, user_id: int, food_id: int, alias_id: int) -> str:
    """Remove an alias of the food; returns its text."""
    with engine.begin() as connection:
        _writable(_row(connection, user_id, food_id))
        removed = queries.delete_alias(connection, food_id, alias_id)
    if removed is None:
        raise NotFoundError(f"no alias {alias_id} on food {food_id}")
    return removed


# --- portions


def _other_keys(connection: sa.Connection, food_id: int, except_id: int | None = None) -> list[str]:
    return [p.label_key for p in queries.portions_of(connection, food_id) if p.id != except_id]


def add_portion_in(
    connection: sa.Connection, user_id: int, food_id: int, raw_label: str | None, raw_grams: str | None
) -> int:
    """`add_portion` on the caller's connection."""
    _writable(_plain_row(connection, user_id, food_id))
    draft = rules.portion_draft(raw_label, raw_grams, _other_keys(connection, food_id))
    return queries.insert_portion(connection, food_id, draft)


def add_portion(
    engine: Engine, user_id: int, food_id: int, raw_label: str | None, raw_grams: str | None
) -> int:
    """Add a portion (« un bol » = 200 g) and return its id."""
    with engine.begin() as connection:
        return add_portion_in(connection, user_id, food_id, raw_label, raw_grams)


def _portion(connection: sa.Connection, food_id: int, portion_id: int) -> sa.Row:
    row = queries.get_portion(connection, food_id, portion_id)
    if row is None:
        raise NotFoundError(f"no portion {portion_id} on food {food_id}")
    return row


def update_portion_in(
    connection: sa.Connection,
    user_id: int,
    food_id: int,
    portion_id: int,
    raw_label: str | None,
    raw_grams: str | None,
) -> None:
    """`update_portion` on the caller's connection."""
    _writable(_plain_row(connection, user_id, food_id))
    _portion(connection, food_id, portion_id)
    draft = rules.portion_draft(raw_label, raw_grams, _other_keys(connection, food_id, portion_id))
    queries.update_portion(connection, portion_id, draft)


def update_portion(
    engine: Engine,
    user_id: int,
    food_id: int,
    portion_id: int,
    raw_label: str | None,
    raw_grams: str | None,
) -> None:
    """Edit a portion; past entries keep the grams they stored (D-122)."""
    with engine.begin() as connection:
        update_portion_in(connection, user_id, food_id, portion_id, raw_label, raw_grams)


def remove_portion(engine: Engine, user_id: int, food_id: int, portion_id: int, now: datetime) -> None:
    """Soft delete a portion: its label becomes reusable."""
    with engine.begin() as connection:
        _writable(_plain_row(connection, user_id, food_id))
        _portion(connection, food_id, portion_id)
        queries.soft_delete_portion(connection, portion_id, to_text(now))


# --- what a food id contains


def sources(connection: sa.Connection, user_id: int, food_ids: Sequence[int]) -> dict[int, Source]:
    """What each food id of the user contains, archived included, in two queries: the nutrients
    per 100 g of a food, the composition of a recipe (the one place that tells, D-140). An
    unknown or foreign id is left out."""
    rows = queries.by_ids(connection, user_id, list(dict.fromkeys(food_ids)))
    compositions = recipe_queries.compositions(connection, [i for i, row in rows.items() if row.is_recipe])
    return {
        food_id: compositions[food_id] if row.is_recipe else queries.nutrients_of(row)
        for food_id, row in rows.items()
        if not row.is_recipe or food_id in compositions
    }
