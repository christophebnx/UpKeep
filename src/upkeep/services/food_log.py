"""Food log operations (N3, D-142 to D-145): the day view, range totals, entries, recent foods
and day completion; one transaction each, `user_id`, `now` and `today` passed in (never read
here). Totals are computed on read from the stored entries, never stored (invariant 9). An
unknown, foreign or deleted id raises `NotFoundError`; a refusal raises `CatalogError` with
every problem at once.

`day`, `day_totals` and `add_entries` are the API that N4 (targets), E1 (energy balance), G1
(goals) and A1 (commit of a parsed meal) reuse.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import food_log as rules
from upkeep.domain import foods as food_rules
from upkeep.domain import macro_sets as set_rules
from upkeep.domain import recipes as recipe_rules
from upkeep.domain import units
from upkeep.domain.catalog import CatalogError, Problem
from upkeep.domain.errors import NotFoundError
from upkeep.domain.exclusions import Match
from upkeep.domain.food_log import EntryDraft, Source
from upkeep.domain.foods import UNKNOWN, Amounts, Counted, Nutrients, PortionRef
from upkeep.domain.recipes import Composition
from upkeep.domain.text import normalise
from upkeep.domain.timestamps import to_text
from upkeep.domain.vocabulary import MEALS
from upkeep.services import exclusions as exclusion_service
from upkeep.services import foods as food_service
from upkeep.services import macro_sets as set_service
from upkeep.storage import db
from upkeep.storage import food_log as queries
from upkeep.storage import foods as food_queries
from upkeep.storage import macro_sets as set_queries

RECENT_LIMIT = 8
DEFAULT_GRAMS = "100"
DEFAULT_SERVINGS = "1"


@dataclass(frozen=True)
class EntryInput:
    """One entry as typed: raw texts and ids (a recipe chip sends servings text "1",
    read as one serving, 100 hundredths; a portion chip sends its id)."""

    meal: str | None
    food_id: int
    portion_id: int | None = None
    grams: str | None = None
    servings: str | None = None
    precision: str | None = None
    count: str | None = None


@dataclass(frozen=True)
class EntryView:
    """An entry with the nutrients it holds."""

    id: int
    meal: str
    food_id: int
    name: str
    is_recipe: bool
    archived: bool
    grams: int | None
    servings: int | None
    portion_label: str | None
    portion_count: int | None
    precision: str
    amounts: Amounts
    exclusion: Match | None = None


@dataclass(frozen=True)
class QuickInput:
    """A quick entry as typed (N5): raw texts, nutrients by key in display units."""

    meal: str | None
    label: str | None
    nutrients: Mapping[str, str | None]
    save_as_set: bool = False
    """N9: also keep the entry as a saved set named by the label (add only)."""


@dataclass(frozen=True)
class QuickEntryView:
    """A quick entry: its typed totals and the `Amounts` of its single part (D-231)."""

    id: int
    meal: str
    label: str | None
    nutrients: Nutrients
    amounts: Amounts
    macro_set_id: int | None = None
    count: int | None = None
    """Hundredths of the saved set this entry was logged from, while its nutrients are unchanged."""


@dataclass(frozen=True)
class MealView:
    """A meal's entries, its quick entries (listed after them) and total."""

    key: str
    entries: tuple[EntryView, ...]
    amounts: Amounts
    quick_entries: tuple[QuickEntryView, ...] = ()


@dataclass(frozen=True)
class DayView:
    """A day: meals in `MEALS` order, the day total, completion and navigation."""

    date: date
    meals: tuple[MealView, ...]
    totals: Amounts
    complete: bool
    is_today: bool
    can_log: bool
    previous: date | None
    next: date | None


@dataclass(frozen=True)
class DayTotals:
    """What one day holds, for range readers (E1, G1, N4)."""

    amounts: Amounts
    complete: bool
    entry_count: int


@dataclass(frozen=True)
class EntryChange:
    """What an entry write touched: its day, its meals before and after, its food's name."""

    entry_id: int
    date: date
    previous_meal: str
    meal: str
    name: str


@dataclass(frozen=True)
class PortionChip:
    """A portion offered as a one-tap quantity."""

    id: int
    label: str
    grams: int
    removed: bool = False


class _PortionLike(Protocol):
    id: int
    label: str
    grams: int


def portion_chip(portion: _PortionLike) -> PortionChip:
    """The one builder of a `PortionChip` (from a portion row or a `PortionFact`); a row with a
    `deleted_at` stamp is flagged `removed`."""
    removed = getattr(portion, "deleted_at", None) is not None
    return PortionChip(portion.id, portion.label, portion.grams, removed=removed)


def row_chip(row: sa.Row | None) -> PortionChip | None:
    """The chip of a stored portion row, live or removed (None: no row, grams only)."""
    return None if row is None else portion_chip(row)


def counted_of(row: sa.Row) -> Counted:
    """The one reading of a stored quantity (entry or ingredient row) as a `Counted`."""
    return Counted(row.grams, row.portion_id, row.portion_count)


@dataclass(frozen=True)
class LoggableFood:
    """A food or recipe offered by the add panel: energy per 100 g (a food) or per serving
    (a recipe; None when unknown) and its portion chips (a recipe has none: one serving)."""

    id: int
    name: str
    is_recipe: bool
    energy: int | None
    chips: tuple[PortionChip, ...]
    exclusion: Match | None = None


@dataclass(frozen=True)
class EntryFormView:
    """The quantity form of an entry (add, or edit when `entry_id` is set); texts as displayed."""

    food_id: int
    name: str
    is_recipe: bool
    archived: bool
    entry_id: int | None
    portions: tuple[PortionChip, ...]
    portion_id: int | None
    grams: str | None
    servings: str | None
    precision: str
    meal: str | None
    exclusion: Match | None = None
    count: str | None = None
    count_grams: int | None = None


# --- reading


def _ids(rows: Sequence[sa.Row]) -> list[int]:
    return list(dict.fromkeys(row.food_id for row in rows))


def _entry_views(
    connection: sa.Connection, user_id: int, rows: Sequence[sa.Row]
) -> tuple[list[EntryView], dict[int, rules.Parts]]:
    sources = food_service.sources(connection, user_id, _ids(rows))
    labels = food_queries.portion_labels(connection, [r.portion_id for r in rows if r.portion_id])
    excluded = exclusion_service.matches(connection, user_id, _ids(rows))
    views: list[EntryView] = []
    parts: dict[int, rules.Parts] = {}
    for row in rows:
        parts[row.id] = rules.entry_parts(sources.get(row.food_id, UNKNOWN), row.grams, row.servings)
        views.append(
            EntryView(
                row.id,
                row.meal,
                row.food_id,
                row.name,
                row.is_recipe,
                row.archived_at is not None,
                row.grams,
                row.servings,
                labels.get(row.portion_id) if row.portion_id else None,
                row.portion_count,
                row.precision,
                food_rules.amounts(parts[row.id]),
                excluded.get(row.food_id),
            )
        )
    return views, parts


def _quick_view(row: sa.Row) -> QuickEntryView:
    nutrients = food_queries.nutrients_of(row)
    return QuickEntryView(
        row.id,
        row.meal,
        row.label,
        nutrients,
        food_rules.amounts(rules.quick_parts(nutrients)),
        row.macro_set_id,
        row.macro_set_count,
    )


def day(engine: Engine, user_id: int, local_date: date, today: date) -> DayView:
    """The day's meals (all four, in order), totals and completion: one read of the entries,
    `sources` for their foods, the quick entries and the completion."""
    key = local_date.isoformat()
    with db.read_transaction(engine) as connection:
        rows = queries.entries_of_day(connection, user_id, key)
        views, parts = _entry_views(connection, user_id, rows)
        quick = [_quick_view(row) for row in queries.quick_of_day(connection, user_id, key)]
        complete = key in queries.completed_days(connection, user_id, key, key)
    meal_totals, total = rules.day_totals(
        [(view.meal, parts[view.id]) for view in views]
        + [(item.meal, rules.quick_parts(item.nutrients)) for item in quick]
    )
    meals = tuple(
        MealView(
            meal,
            tuple(v for v in views if v.meal == meal),
            meal_totals[meal],
            tuple(q for q in quick if q.meal == meal),
        )
        for meal in MEALS
    )
    return DayView(
        local_date,
        meals,
        total,
        complete,
        local_date == today,
        local_date <= today,
        None if local_date == date.min else local_date - timedelta(days=1),
        None if local_date == date.max else local_date + timedelta(days=1),
    )


def day_totals_in(connection: sa.Connection, user_id: int, first: date, last: date) -> dict[date, DayTotals]:
    """The totals of every day from `first` to `last` (both included; days without an entry are
    empty): one read of the range on the caller's connection (four queries, quick entries
    included), each day rounded once (D-145). G1 reads its window through it."""
    rows = queries.entries_between(connection, user_id, first.isoformat(), last.isoformat())
    sources = food_service.sources(connection, user_id, _ids(rows))
    completed = queries.completed_days(connection, user_id, first.isoformat(), last.isoformat())
    by_day: dict[str, list[rules.Parts]] = {}
    for row in rows:
        source = sources.get(row.food_id, UNKNOWN)
        by_day.setdefault(row.local_date, []).append(rules.entry_parts(source, row.grams, row.servings))
    for quick in queries.quick_between(connection, user_id, first.isoformat(), last.isoformat()):
        parts = rules.quick_parts(food_queries.nutrients_of(quick))
        by_day.setdefault(quick.local_date, []).append(parts)
    found: dict[date, DayTotals] = {}
    for offset in range((last - first).days + 1):
        current = first + timedelta(days=offset)
        key = current.isoformat()
        lists = by_day.get(key, [])
        found[current] = DayTotals(rules.total(lists), key in completed, len(lists))
    return found


def day_totals(engine: Engine, user_id: int, first: date, last: date) -> dict[date, DayTotals]:
    """`day_totals_in` in its own transaction (the one read of nutrition facts per range)."""
    with db.read_transaction(engine) as connection:
        return day_totals_in(connection, user_id, first, last)


# --- writing


def _entry_draft(
    connection: sa.Connection, user_id: int, local_date: date, today: date, item: EntryInput
) -> EntryDraft:
    row = food_queries.get(connection, user_id, item.food_id)
    if row is None:
        raise NotFoundError(f"no food {item.food_id}")
    if row.archived_at is not None:
        raise CatalogError([Problem("food", "food_unavailable")])
    if row.is_recipe:
        source = food_service.sources(connection, user_id, [row.id]).get(row.id)
        if not isinstance(source, Composition) or source.is_empty:
            raise CatalogError([Problem("food", "recipe_empty")])
    portion = portion_ref(connection, item.food_id, item.portion_id, live=True, field="portion")
    return rules.entry_draft(
        item.meal,
        item.food_id,
        item.grams,
        item.servings,
        item.precision,
        is_recipe=row.is_recipe,
        portion=portion,
        local_date=local_date,
        today=today,
        raw_count=item.count,
    )


def portion_ref(
    connection: sa.Connection, food_id: int, portion_id: int | None, *, live: bool, field: str
) -> PortionRef | None:
    """The portion of this food (None when no id); a removed one is refused under `field` when
    `live`, else returned flagged `removed` (the stored one: an unchanged count keeps it, D-313)."""
    if portion_id is None:
        return None
    row = food_queries.get_portion_any(connection, food_id, portion_id)
    if row is None:
        raise NotFoundError(f"no portion {portion_id} on food {food_id}")
    if live and row.deleted_at is not None:
        raise CatalogError([Problem(field, "portion_unavailable")])
    return PortionRef(row.id, row.grams, row.deleted_at is not None)


class EntriesRefusedError(CatalogError):
    """`add_entries_in` refused the input at `index`; `problems` are its problems."""

    def __init__(self, index: int, problems: Sequence[Problem]) -> None:
        super().__init__(list(problems))
        self.index = index


def add_entries_in(
    connection: sa.Connection,
    user_id: int,
    local_date: date,
    inputs: Sequence[EntryInput],
    now: datetime,
    today: date,
) -> list[int]:
    """`add_entries` on the caller's connection (A1 commits a meal with its remembered corrections
    in one transaction); a refused input raises `EntriesRefusedError` carrying its index."""
    drafts: list[EntryDraft] = []
    for index, item in enumerate(inputs):
        try:
            drafts.append(_entry_draft(connection, user_id, local_date, today, item))
        except EntriesRefusedError:
            raise
        except CatalogError as error:
            raise EntriesRefusedError(index, error.problems) from error
    return queries.insert_entries(connection, user_id, local_date.isoformat(), drafts, to_text(now))


def add_entries(
    engine: Engine,
    user_id: int,
    local_date: date,
    inputs: Sequence[EntryInput],
    now: datetime,
    today: date,
) -> list[int]:
    """Log `inputs` on `local_date`, all or nothing; returns the new entry ids in order. A food
    must be the user's, live and, for a recipe, not empty; a portion live and of this food."""
    with engine.begin() as connection:
        return add_entries_in(connection, user_id, local_date, inputs, now, today)


def _stored(connection: sa.Connection, user_id: int, entry_id: int) -> sa.Row:
    row = queries.get_entry(connection, user_id, entry_id)
    if row is None:
        raise NotFoundError(f"no entry {entry_id}")
    return row


def _change(row: sa.Row, meal: str, name: str) -> EntryChange:
    return EntryChange(row.id, date.fromisoformat(row.local_date), row.meal, meal, name)


def update_entry(engine: Engine, user_id: int, entry_id: int, item: EntryInput, today: date) -> EntryChange:
    """Change an entry's meal, quantity and precision (its food is fixed, even archived)."""
    with engine.begin() as connection:
        row = _stored(connection, user_id, entry_id)
        food_row = food_queries.get(connection, user_id, row.food_id)
        assert food_row is not None
        picked = item.portion_id if item.portion_id is not None else row.portion_id
        portion = portion_ref(connection, row.food_id, picked, live=picked != row.portion_id, field="portion")
        stored = counted_of(row) if row.grams is not None else None
        if item.portion_id is not None and portion is None:
            raise NotFoundError(f"no portion {item.portion_id}")
        draft = rules.edit_draft(
            item.meal,
            row.food_id,
            item.grams,
            item.servings,
            item.precision,
            is_recipe=food_row.is_recipe,
            portion=portion,
            today=today,
            raw_count=item.count,
            stored=stored,
        )
        queries.update_entry(connection, entry_id, draft)
    return _change(row, draft.meal, food_row.name)


def entry_date(engine: Engine, user_id: int, entry_id: int) -> date:
    """The local day of a live entry (the web layer re-renders its day after a refusal)."""
    with db.read_transaction(engine) as connection:
        return date.fromisoformat(_stored(connection, user_id, entry_id).local_date)


def delete_entry(engine: Engine, user_id: int, entry_id: int, now: datetime) -> EntryChange:
    """Soft delete an entry."""
    with engine.begin() as connection:
        row = _stored(connection, user_id, entry_id)
        food_row = food_queries.get(connection, user_id, row.food_id)
        assert food_row is not None
        queries.soft_delete_entry(connection, entry_id, to_text(now))
    return _change(row, row.meal, food_row.name)


# --- quick entries (N5)


def _quick_stored(connection: sa.Connection, user_id: int, entry_id: int) -> sa.Row:
    row = queries.get_quick(connection, user_id, entry_id)
    if row is None:
        raise NotFoundError(f"no quick entry {entry_id}")
    return row


def _quick_change(row: sa.Row, meal: str, label: str | None) -> EntryChange:
    return EntryChange(row.id, date.fromisoformat(row.local_date), row.meal, meal, label or "")


def add_quick(
    engine: Engine, user_id: int, local_date: date, item: QuickInput, now: datetime, today: date
) -> int:
    """Log a meal by its overall nutrients (energy required, D-232); returns the new id."""
    draft = rules.quick_draft(
        item.meal,
        item.label,
        item.nutrients,
        local_date=local_date,
        today=today,
        save_as_set=item.save_as_set,
    )
    with engine.begin() as connection:
        key, stamp = local_date.isoformat(), to_text(now)
        if not item.save_as_set:
            return queries.insert_quick(connection, user_id, key, draft, stamp)
        assert draft.label is not None
        set_rules.check_set_name(draft.label, set_queries.live_names(connection, user_id), field="label")
        set_id = set_service.create_in(
            connection, user_id, set_rules.MacroSetDraft(draft.label, draft.nutrients), stamp
        )
        return queries.insert_quick(
            connection, user_id, key, draft, stamp, macro_set_id=set_id, count=set_rules.COUNT_ONE
        )


def update_quick(engine: Engine, user_id: int, entry_id: int, item: QuickInput, today: date) -> EntryChange:
    """Change a quick entry's meal, label and nutrients (its day is fixed). `name` is the label,
    empty when none."""
    draft = rules.quick_edit_draft(item.meal, item.label, item.nutrients, today=today)
    with engine.begin() as connection:
        row = _quick_stored(connection, user_id, entry_id)
        keep = rules.keeps_set_link(food_queries.nutrients_of(row), draft.nutrients)
        queries.update_quick(connection, entry_id, draft, keep_set=keep)
    return _quick_change(row, draft.meal, draft.label)


def log_set(
    engine: Engine,
    user_id: int,
    local_date: date,
    set_id: int,
    raw_meal: str | None,
    raw_count: str | None,
    now: datetime,
    today: date,
) -> EntryChange:
    """Log a saved set `raw_count` times as one quick entry whose nutrients are the set's scaled
    once and stored as facts (D-351); the set is linked for display and the recent order."""
    with engine.begin() as connection:
        row = set_service.stored(connection, user_id, set_id)
        set_rules.check_live(row.archived_at is not None)
        log = set_rules.set_log(
            raw_meal,
            raw_count,
            name=row.name,
            nutrients=food_queries.nutrients_of(row),
            local_date=local_date,
            today=today,
        )
        draft = rules.QuickDraft(log.meal, log.label, log.nutrients)
        entry_id = queries.insert_quick(
            connection,
            user_id,
            local_date.isoformat(),
            draft,
            to_text(now),
            macro_set_id=set_id,
            count=log.count,
        )
    return EntryChange(entry_id, local_date, log.meal, log.meal, log.label)


@dataclass(frozen=True)
class SetFormView:
    """The count form of a saved set: its nutrients for one item, the count text and what it
    gives (None when the count is unreadable)."""

    set_id: int
    name: str
    nutrients: Nutrients
    count: str
    result: Nutrients | None
    meal: str | None


def set_form(
    engine: Engine, user_id: int, set_id: int, raw_count: str | None, step: str | None, meal: str | None
) -> SetFormView:
    """The count form after a stepper tap (no write); an archived set is never offered."""
    with db.read_transaction(engine) as connection:
        row = set_service.stored(connection, user_id, set_id)
    if row.archived_at is not None:
        raise NotFoundError(f"no macro set {set_id}")
    count = rules.step_texts(None, None, step, raw_count or "1")["count"] or ""
    nutrients = food_queries.nutrients_of(row)
    parsed = food_rules.count_input([], count)
    result = None if parsed is None else set_rules.scaled(nutrients, parsed)
    return SetFormView(set_id, row.name, nutrients, count, result, meal)


def delete_quick(engine: Engine, user_id: int, entry_id: int, now: datetime) -> EntryChange:
    """Soft delete a quick entry."""
    with engine.begin() as connection:
        row = _quick_stored(connection, user_id, entry_id)
        queries.soft_delete_quick(connection, entry_id, to_text(now))
    return _quick_change(row, row.meal, row.label)


def quick_date(engine: Engine, user_id: int, entry_id: int) -> date:
    """The local day of a live quick entry (the web layer re-renders its day after a refusal)."""
    with db.read_transaction(engine) as connection:
        return date.fromisoformat(_quick_stored(connection, user_id, entry_id).local_date)


def quick_entry(engine: Engine, user_id: int, entry_id: int) -> QuickEntryView:
    """A live quick entry as stored (prefills the edit form)."""
    with db.read_transaction(engine) as connection:
        return _quick_view(_quick_stored(connection, user_id, entry_id))


def set_complete(
    engine: Engine, user_id: int, local_date: date, complete: bool, now: datetime, today: date
) -> None:
    """Mark the day complete, or unmark it (the `food_day` row stays); a future day is refused."""
    rules.check_completable(local_date, today)
    with engine.begin() as connection:
        queries.set_completed(connection, user_id, local_date.isoformat(), to_text(now) if complete else None)


# --- the add panel


def _energy_of(source: Source | None, summary_energy: int | None) -> int | None:
    if isinstance(source, Composition):
        serving = recipe_rules.per_serving(source)
        return None if "energy" in serving.incomplete or source.is_empty else serving.values["energy"]
    return summary_energy


def _loggable(connection: sa.Connection, user_id: int, summaries: Sequence[sa.Row]) -> list[LoggableFood]:
    ids = [row.id for row in summaries]
    portions = food_queries.portions_for(connection, ids)
    recipe_ids = [row.id for row in summaries if row.is_recipe]
    sources = food_service.sources(connection, user_id, recipe_ids) if recipe_ids else {}
    excluded = exclusion_service.matches(connection, user_id, ids)
    return [
        LoggableFood(
            row.id,
            row.name,
            row.is_recipe,
            _energy_of(sources.get(row.id), row.energy),
            tuple(portion_chip(p) for p in portions.get(row.id, [])),
            excluded.get(row.id),
        )
        for row in summaries
    ]


def recent_foods(engine: Engine, user_id: int, meal: str, limit: int = RECENT_LIMIT) -> list[LoggableFood]:
    """The foods most recently logged: that meal's own first, then the others (archived left out)."""
    with db.read_transaction(engine) as connection:
        ids = queries.recent_food_ids(connection, user_id, meal, limit)
        return _loggable(connection, user_id, food_queries.summaries(connection, user_id, ids))


def search_foods(engine: Engine, user_id: int, query: str, meal: str) -> list[LoggableFood]:
    """Foods and recipes matching `query`, recent ones first among equals; an empty query gives
    the recent foods. Archived foods are never offered."""
    if not normalise(query):
        return recent_foods(engine, user_id, meal)
    with db.read_transaction(engine) as connection:
        recent = queries.recent_food_ids(connection, user_id, meal, queries.RECENT_SCAN)
    found = food_service.search(engine, user_id, query, recent=recent)
    with db.read_transaction(engine) as connection:
        ids = [item.id for item in found]
        return _loggable(connection, user_id, food_queries.summaries(connection, user_id, ids))


# --- the quantity form


def _initial(row: sa.Row | None) -> tuple[str | None, str | None]:
    if row is None:
        return None, None
    grams = None if row.grams is None else units.input_text(units.GRAMS, row.grams)
    servings = None
    if row.servings is not None:
        servings = units.input_text(units.DECIMAL, row.servings, scale=rules.SERVINGS_SCALE)
    return grams, servings


@dataclass(frozen=True)
class QuantityTexts:
    """The grams / count part of a quantity form, texts as displayed (shared by the day log and
    the recipe ingredient form): the portions offered (a removed stored one included), the chosen
    portion, the grams or count text and the grams a count gives (None when unreadable)."""

    portions: tuple[PortionChip, ...]
    portion_id: int | None
    grams: str | None
    count: str | None
    count_grams: int | None


def stored_chip(connection: sa.Connection, food_id: int, portion_id: int | None) -> PortionChip | None:
    """The portion an entry or ingredient was stored with, live or removed (None: grams only)."""
    if portion_id is None:
        return None
    return row_chip(food_queries.get_portion_any(connection, food_id, portion_id))


def _count_grams(
    chosen: PortionChip | None, count: str | None, stored: Counted | None, max_grams: int, code: str
) -> int | None:
    if chosen is None or count is None:
        return None
    counted = food_rules.by_portion(
        [],
        count,
        PortionRef(chosen.id, chosen.grams, chosen.removed),
        max_grams=max_grams,
        too_large_code=code,
        stored=stored,
    )
    return None if counted is None else counted.grams


def quantity_texts(
    live: Sequence[PortionChip],
    stored_portion: PortionChip | None,
    stored: Counted | None,
    texts: Mapping[str, str | None],
    portion_id: int | None,
    step: str | None,
    *,
    first: bool,
    default_grams: str | None,
    max_grams: int,
    too_large_code: str,
    previous: int | None = None,
) -> QuantityTexts:
    """The one assembly of a portion / grams quantity form after a re-render (D-314, D-315). `first`
    is true when nothing was typed yet (the stored quantity is shown); a chosen portion shows its
    count (typed, else the stored one for the same portion, else 1), « au poids » the grams
    (typed, else the grams of the `previous` portion's count just left, else `default_grams`);
    `step` (`count:up`) moves a stepper."""
    portions = tuple(live)
    if stored_portion is not None and all(p.id != stored_portion.id for p in portions):
        portions += (stored_portion,)
    chosen = next((p for p in portions if p.id == portion_id), None)
    if chosen is None and first and stored is not None:
        chosen = next((p for p in portions if p.id == stored.portion_id), None)
    grams, count = texts.get("grams"), texts.get("count")
    if first and stored is not None:
        grams = units.input_text(units.GRAMS, stored.grams)
        count = _count_text(stored.count)
    if chosen is None:
        left = next((p for p in portions if p.id == previous), None)
        carried = _count_grams(left, count, stored, max_grams, too_large_code)
        carried_text = None if carried is None else units.input_text(units.GRAMS, carried)
        grams, count = grams or carried_text or default_grams, None
    else:
        same = stored is not None and stored.portion_id == chosen.id
        grams, count = (
            None,
            count if count is not None else (_count_text(stored.count) if same else None) or "1",
        )
    moved = rules.step_texts(grams, None, step, count)
    count = moved.get("count")
    shown = _count_grams(chosen, count, stored, max_grams, too_large_code)
    return QuantityTexts(portions, chosen.id if chosen is not None else None, moved["grams"], count, shown)


def _count_text(count: int | None) -> str | None:
    return None if count is None else units.decimal_text(count, food_rules.COUNT_SCALE)


def entry_form(
    engine: Engine,
    user_id: int,
    food_id: int,
    entry_id: int | None,
    texts: Mapping[str, str | None],
    step: str | None,
    portion_id: int | None = None,
    previous: int | None = None,
) -> EntryFormView:
    """The quantity form after a re-render (no write): a picked portion shows its count (1, or the
    stored one), « au poids » the grams, `step` (`count:up`) moves a stepper
    (`domain/food_log.step_texts`), nothing typed starts at 100 g or 1 serving (an edit at the
    stored quantity)."""
    with db.read_transaction(engine) as connection:
        row = food_queries.get(connection, user_id, food_id)
        if row is None:
            raise NotFoundError(f"no food {food_id}")
        stored = _stored(connection, user_id, entry_id) if entry_id is not None else None
        if stored is not None and stored.food_id != food_id:
            raise NotFoundError(f"no entry {entry_id} of food {food_id}")
        live = tuple(
            portion_chip(p) for p in food_queries.portions_for(connection, [food_id]).get(food_id, [])
        )
        chip = stored_chip(connection, food_id, stored.portion_id) if stored is not None else None
        excluded = exclusion_service.matches(connection, user_id, [food_id]).get(food_id)
    precision = texts.get("precision") or (
        stored.precision if stored is not None else rules.DEFAULT_PRECISION
    )
    meal = texts.get("meal") or (stored.meal if stored is not None else None)
    typed = (texts.get("grams"), texts.get("servings"), texts.get("count"))
    first = all(text is None for text in typed)
    common = (food_id, row.name, row.is_recipe, row.archived_at is not None, entry_id)
    if row.is_recipe:
        grams, servings = _initial(stored) if first else (typed[0], typed[1])
        if not (grams or servings):
            grams, servings = None, DEFAULT_SERVINGS
        moved = rules.step_texts(grams, servings, step)
        return EntryFormView(
            *common, live, None, moved["grams"], moved["servings"], precision, meal, excluded
        )
    counted = None
    if stored is not None and stored.grams is not None:
        counted = counted_of(stored)
    quantity = quantity_texts(
        live,
        chip,
        counted,
        texts,
        portion_id,
        step,
        first=first,
        default_grams=DEFAULT_GRAMS,
        max_grams=rules.ENTRY_MAX_G,
        too_large_code="entry_too_large",
        previous=previous,
    )
    return EntryFormView(
        *common,
        quantity.portions,
        quantity.portion_id,
        quantity.grams,
        None,
        precision,
        meal,
        excluded,
        quantity.count,
        quantity.count_grams,
    )
