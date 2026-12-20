"""Saved macro set operations (N9, D-350 to D-355): a named set of the nutrients of one whole
item, listed, created, edited, archived and offered to the add panel. One transaction each,
`user_id` and `now` passed in; an unknown or foreign id raises `NotFoundError`. Logging a set is
`food_log.log_set`: a set is a remembered estimate, a logged entry is a fact that never follows
later edits of the set.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import food_log as food_rules
from upkeep.domain import foods
from upkeep.domain import macro_sets as rules
from upkeep.domain.catalog import sort_key
from upkeep.domain.errors import NotFoundError
from upkeep.domain.foods import Amounts, Nutrients
from upkeep.domain.macro_sets import MacroSetDraft
from upkeep.domain.search import rank
from upkeep.domain.text import normalise
from upkeep.domain.timestamps import to_text
from upkeep.storage import db
from upkeep.storage import foods as food_queries
from upkeep.storage import macro_sets as queries

RECENT_SETS = 4
SEARCH_SETS = 5


@dataclass(frozen=True)
class MacroSetForm:
    """A set form as typed: the name and the nutrients of one item by key, in display units."""

    name: str | None
    nutrients: Mapping[str, str | None]


@dataclass(frozen=True)
class MacroSetView:
    """A set: its nutrients for one item and their `Amounts` (what `show.amount` prints)."""

    id: int
    name: str
    nutrients: Nutrients
    amounts: Amounts
    archived: bool


@dataclass(frozen=True)
class LoggableSet:
    """A set offered by the add panel: its name and the energy of one item."""

    id: int
    name: str
    energy: int


def _view(row: sa.Row) -> MacroSetView:
    nutrients = food_queries.nutrients_of(row)
    amounts = foods.amounts(food_rules.quick_parts(nutrients))
    return MacroSetView(row.id, row.name, nutrients, amounts, row.archived_at is not None)


def stored(connection: sa.Connection, user_id: int, set_id: int) -> sa.Row:
    """The set row on the caller's connection, archived included (`NotFoundError`)."""
    row = queries.get(connection, user_id, set_id)
    if row is None:
        raise NotFoundError(f"no macro set {set_id}")
    return row


def list_sets(engine: Engine, user_id: int, *, archived: bool = False) -> list[MacroSetView]:
    """The live (or archived) sets by name."""
    with db.read_transaction(engine) as connection:
        rows = queries.list_sets(connection, user_id, archived=archived)
    return sorted((_view(row) for row in rows), key=lambda view: sort_key(view.name))


def get(engine: Engine, user_id: int, set_id: int) -> MacroSetView:
    """One set, archived included."""
    with db.read_transaction(engine) as connection:
        return _view(stored(connection, user_id, set_id))


def create_in(connection: sa.Connection, user_id: int, draft: MacroSetDraft, now_text: str) -> int:
    """Insert a set on the caller's connection after the live-name check (D-352); returns its id."""
    rules.check_set_name(draft.name, queries.live_names(connection, user_id))
    return queries.insert(connection, user_id, draft, now_text)


def create(engine: Engine, user_id: int, form: MacroSetForm, now: datetime) -> int:
    """Create a set; returns its id."""
    draft = rules.macro_set_draft(form.name, form.nutrients)
    with engine.begin() as connection:
        return create_in(connection, user_id, draft, to_text(now))


def update(engine: Engine, user_id: int, set_id: int, form: MacroSetForm) -> MacroSetView:
    """Rewrite a live set; past days that logged it do not change (D-350)."""
    draft = rules.macro_set_draft(form.name, form.nutrients)
    with engine.begin() as connection:
        row = stored(connection, user_id, set_id)
        rules.check_live(row.archived_at is not None)
        rules.check_set_name(draft.name, queries.live_names(connection, user_id, except_id=set_id))
        queries.update(connection, set_id, draft)
        return _view(stored(connection, user_id, set_id))


def set_archived(engine: Engine, user_id: int, set_id: int, now: datetime | None) -> MacroSetView:
    """Archive the set at `now`, or restore it when `now` is None (its name must be free)."""
    with engine.begin() as connection:
        row = stored(connection, user_id, set_id)
        if now is None:
            rules.check_set_name(row.name, queries.live_names(connection, user_id, except_id=set_id))
        queries.set_archived(connection, set_id, to_text(now) if now is not None else None)
        return _view(stored(connection, user_id, set_id))


def loggable(engine: Engine, user_id: int, query: str) -> list[LoggableSet]:
    """The sets the add panel offers: an empty query gives the `RECENT_SETS` most recently used,
    else the best `SEARCH_SETS` matches by name (archived sets never)."""
    with db.read_transaction(engine) as connection:
        if not normalise(query):
            ids = queries.recent_ids(connection, user_id, RECENT_SETS)
        else:
            recent = queries.recent_ids(connection, user_id, SEARCH_SETS * 4)
            candidates = queries.search_candidates(connection, user_id)
            ids = rank(query, candidates, limit=SEARCH_SETS, recent=recent)
        return [
            LoggableSet(row.id, row.name, row.energy) for row in queries.summaries(connection, user_id, ids)
        ]
