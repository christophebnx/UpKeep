"""Text meal parsing operations (A1, D-160 to D-165): capture, parse through the AI port, draft,
estimate, commit and discard. A call to the AI never runs inside a database transaction: each
operation that calls it is a transaction, the call, a transaction. The resolution of a parse is
recomputed on every read from the stored extraction (invariant 9); the user's picks live in the
page until `commit`, which is one transaction.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import foods as food_rules
from upkeep.domain import meal_resolution as resolution
from upkeep.domain import meal_text as rules
from upkeep.domain import units
from upkeep.domain.catalog import CatalogError, Problem
from upkeep.domain.errors import NotFoundError
from upkeep.domain.food_log import Source, entry_parts, readable_quantity, step_texts, total
from upkeep.domain.foods import UNKNOWN, Amounts, amounts
from upkeep.domain.meal_resolution import (
    CommitBody,
    CommitItem,
    Corrections,
    FoodFacts,
    FoodMatch,
    PortionFact,
    Quantity,
    Row,
)
from upkeep.domain.search import Prepared, prepare
from upkeep.domain.timestamps import to_text
from upkeep.services import food_log as log_service
from upkeep.services import foods as food_service
from upkeep.services.llm import LlmError, LlmMessage, LlmPort
from upkeep.storage import db
from upkeep.storage import food_log as log_queries
from upkeep.storage import foods as food_queries
from upkeep.storage import raw_inputs as queries

RECENT_LIMIT = 20
SNIPPET_CHARS = 80
INVALID_ANSWER = "invalid_answer"
DEFAULT_GRAMS = "100"
DEFAULT_SERVINGS = "1"
PRECISION = "estimated"


class MealTextError(Exception):
    """A raw input operation failed; `code` is a key of `catalog.error.*` or `meal_text.error.*`."""

    def __init__(self, code: str, upstream_code: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.upstream_code = upstream_code


@dataclass(frozen=True)
class CaptureForm:
    """The capture form as typed."""

    text: str | None
    local_date: str | None
    meal: str | None


@dataclass(frozen=True)
class RawInputSummary:
    """One line of the recent list."""

    id: int
    created_at: str
    local_date: str
    meal: str
    snippet: str
    status: str
    item_count: int | None


@dataclass(frozen=True)
class ItemChoice:
    """What the page currently holds for a row: a picked food, a quantity (texts), a portion chip,
    a stepper tap. Nothing of it is stored before commit."""

    food_id: int | None = None
    grams: str | None = None
    servings: str | None = None
    portion_id: int | None = None
    step: str | None = None

    @property
    def sets_quantity(self) -> bool:
        """The user typed, stepped or picked a portion."""
        return any(v is not None for v in (self.grams, self.servings, self.portion_id, self.step))


@dataclass(frozen=True)
class FoodRef:
    """A food as a row shows it."""

    id: int
    name: str
    is_recipe: bool
    source: str | None


@dataclass(frozen=True)
class PortionChip:
    """A portion of the row's food offered as a one-tap quantity."""

    id: int
    label: str
    grams: int


@dataclass(frozen=True)
class DraftRow:
    """A row of the draft: what was written, what was understood, how sure, what it holds."""

    key: str
    name: str
    stated_quantity: float | None
    stated_unit: str | None
    food: FoodRef | None
    alternatives: tuple[FoodRef, ...]
    food_confidence: str | None
    quantity_confidence: str | None
    state: str
    grams_text: str | None
    servings_text: str | None
    portion_id: int | None
    chips: tuple[PortionChip, ...]
    amounts: Amounts | None
    corrections: Corrections
    parts: tuple[DraftRow, ...] = ()
    dish_unknown: bool = False


@dataclass(frozen=True)
class DraftView:
    """A raw input and, once parsed, its rows and total."""

    id: int
    text: str
    local_date: str
    meal: str
    status: str
    error_code: str | None
    rows: tuple[DraftRow, ...]
    total: Amounts
    can_commit: bool
    committed_count: int | None = None


@dataclass(frozen=True)
class CommitResult:
    """Where the committed entries went."""

    local_date: date
    meal: str
    entry_ids: tuple[int, ...]


@dataclass(frozen=True)
class _Reference:
    """What one read of the reference gave: candidates, recent ids, facts and sources."""

    candidates: list[Prepared]
    recent: list[int]
    facts: dict[int, FoodFacts]
    refs: dict[int, FoodRef]
    sources: dict[int, Source] = field(default_factory=dict)


# --- capture and parse


def _messages(pairs: Sequence[tuple[str, str]]) -> list[LlmMessage]:
    return [LlmMessage(role, content) for role, content in pairs]


def submit(engine: Engine, llm: LlmPort, user_id: int, form: CaptureForm, now: datetime, today: date) -> int:
    """Validate the form, store the text as `pending`, parse it; returns the id whatever the outcome
    (an AI failure is a stored state). A refused form raises `CatalogError`, nothing stored."""
    draft = rules.capture_draft(form.text, form.local_date, form.meal, today.isoformat())
    with engine.begin() as connection:
        raw_id = queries.insert_meal(
            connection, user_id, draft.text, draft.local_date, draft.meal, rules.PROMPT_VERSION, to_text(now)
        )
    _parse(engine, llm, raw_id, draft.text, now)
    return raw_id


def _ask(llm: LlmPort, text: str) -> tuple[rules.MealExtraction, str, str | None]:
    """The validated extraction with the model and run id; one retry on an invalid answer."""
    answer = llm.run(_messages(rules.extraction_messages(text)))
    try:
        if answer.truncated:
            raise rules.AnswerError("the answer was cut before its end")
        return rules.read_extraction(answer.output), answer.model, answer.run_id
    except rules.AnswerError as error:
        problem = error.problem
    retry = llm.run(_messages(rules.retry_messages(text, answer.output, problem)))
    if retry.truncated:
        raise MealTextError(INVALID_ANSWER)
    try:
        return rules.read_extraction(retry.output), retry.model, retry.run_id
    except rules.AnswerError:
        raise MealTextError(INVALID_ANSWER) from None


@dataclass(frozen=True)
class _Outcome:
    """What one attempt to parse produced, as `storage/raw_inputs.write_outcome` stores it."""

    status: str
    model: str
    run_id: str | None = None
    parse_json: str | None = None
    error_code: str | None = None
    upstream_code: str | None = None


def _parse(engine: Engine, llm: LlmPort, raw_id: int, text: str, now: datetime) -> None:
    """Call the AI, then write the outcome (guarded: not once committed or discarded)."""
    outcome = _Outcome("failed", llm.model)
    try:
        extraction, model, run_id = _ask(llm, text)
        outcome = _Outcome("parsed", model, run_id=run_id, parse_json=extraction.model_dump_json())
    except LlmError as error:
        outcome = _Outcome("failed", llm.model, error_code=error.code, upstream_code=error.upstream_code)
    except MealTextError as error:
        outcome = _Outcome("failed", llm.model, error_code=error.code)
    with engine.begin() as connection:
        queries.write_outcome(
            connection,
            raw_id,
            status=outcome.status,
            processed_at=to_text(now),
            model=outcome.model,
            run_id=outcome.run_id,
            parse_json=outcome.parse_json,
            error_code=outcome.error_code,
            upstream_code=outcome.upstream_code,
        )


def _live(connection: sa.Connection, user_id: int, raw_id: int) -> sa.Row:
    row = queries.get(connection, user_id, raw_id)
    if row is None:
        raise NotFoundError(f"no raw input {raw_id}")
    return row


def reprocess(engine: Engine, llm: LlmPort, user_id: int, raw_id: int, now: datetime) -> None:
    """Parse the text again (not once committed); the previous parse is replaced."""
    with engine.begin() as connection:
        row = _live(connection, user_id, raw_id)
        if row.status == "committed":
            raise MealTextError("raw_input_committed")
        queries.mark_pending(connection, raw_id, rules.PROMPT_VERSION)
    _parse(engine, llm, raw_id, row.text, now)


def discard(engine: Engine, user_id: int, raw_id: int, now: datetime) -> None:
    """Soft delete a raw input (a committed one too: its entries stay)."""
    with engine.begin() as connection:
        _live(connection, user_id, raw_id)
        queries.soft_delete(connection, raw_id, to_text(now))


def _count(row: sa.Row) -> int | None:
    if row.parse_json is None:
        return None
    return len(rules.MealExtraction.model_validate_json(row.parse_json).items)


def recent(engine: Engine, user_id: int, limit: int = RECENT_LIMIT) -> list[RawInputSummary]:
    """The latest live raw inputs, newest first."""
    with db.read_transaction(engine) as connection:
        rows = queries.recent(connection, user_id, limit)
    return [
        RawInputSummary(r.id, r.created_at, r.local_date, r.meal, r.text[:SNIPPET_CHARS], r.status, _count(r))
        for r in rows
    ]


# --- reading the reference


def _facts_of(
    connection: sa.Connection, user_id: int, ids: Sequence[int], aliases: Mapping[int, tuple[str, ...]]
) -> tuple[dict[int, FoodFacts], dict[int, FoodRef]]:
    rows = food_queries.by_ids(connection, user_id, list(ids))
    portions = food_queries.portions_for(connection, list(rows))
    facts = {
        i: FoodFacts(
            r.name,
            r.is_recipe,
            aliases.get(i, ()),
            ()
            if r.is_recipe
            else tuple(PortionFact(p.id, p.label, p.label_key, p.grams) for p in portions.get(i, [])),
        )
        for i, r in rows.items()
    }
    refs = {i: FoodRef(i, r.name, r.is_recipe, r.source) for i, r in rows.items()}
    return facts, refs


def _reference(connection: sa.Connection, user_id: int, row: sa.Row, extra_ids: Sequence[int]) -> _Reference:
    extraction = rules.MealExtraction.model_validate_json(row.parse_json)
    found = food_queries.search_candidates(connection, user_id, include_archived=False)
    candidates = prepare(found)
    recent_ids = log_queries.recent_food_ids(connection, user_id, row.meal, log_queries.RECENT_SCAN)
    ids = [*resolution.matched_ids(extraction, candidates, recent_ids), *extra_ids]
    aliases = {c.id: c.aliases for c in found}
    facts, refs = _facts_of(connection, user_id, list(dict.fromkeys(ids)), aliases)
    sources = food_service.sources(connection, user_id, list(facts))
    return _Reference(candidates, recent_ids, facts, refs, dict(sources))


def _chip(p: PortionFact) -> PortionChip:
    return PortionChip(p.id, p.label, p.grams)


# --- the draft


def _choice_ids(choices: Mapping[str, ItemChoice]) -> list[int]:
    return [c.food_id for c in choices.values() if c.food_id is not None]


def _parse_grams(text: str | None) -> int | None:
    return readable_quantity(text, None)[0]


def _parse_servings(text: str | None) -> int | None:
    return readable_quantity(None, text)[1]


def _initial_texts(quantity: Quantity | None, is_recipe: bool) -> tuple[str | None, str | None]:
    if quantity is None:
        return (None, DEFAULT_SERVINGS) if is_recipe else (DEFAULT_GRAMS, None)
    if quantity.grams is not None:
        return str(quantity.grams), None
    return None, units.decimal_text(quantity.servings or 0, 2)


def _auto_quantity(item_row: Row, food_id: int, facts: FoodFacts) -> Quantity | None:
    """What the text gives for the row's quantity of that food (the resolved one, or read again for
    a food the user picked)."""
    if item_row.food is not None and food_id == item_row.food.food_id:
        return item_row.quantity
    return resolution.quantity_of(item_row.item, facts, estimated="." in item_row.key)


def _final_quantity(
    item_row: Row, food_id: int | None, facts: FoodFacts | None, choice: ItemChoice
) -> tuple[Quantity | None, str | None, str | None, bool]:
    """The quantity after the page's choices, with the texts the steppers show, and whether it is
    the default guess (D-168): a food whose quantity the text does not give, auto-matched or picked,
    gets 100 g (1 serving for a recipe) at low confidence until the user sets one."""
    if food_id is None or facts is None:
        return None, None, None, False
    auto = _auto_quantity(item_row, food_id, facts)
    initial = _initial_texts(auto, facts.is_recipe)
    auto_portion = auto.portion_id if auto else None
    untouched = (
        choice.step is None
        and choice.portion_id in (None, auto_portion)
        and (not choice.sets_quantity or (choice.grams, choice.servings) in ((None, None), initial))
    )
    if untouched:
        if auto is not None:
            return auto, initial[0], initial[1], False
        default = _manual(*initial, facts, confidence=resolution.LOW)
        return default, initial[0], initial[1], True
    grams, servings = choice.grams, choice.servings
    portion = next((p for p in facts.portions if p.id == choice.portion_id), None)
    if portion is not None:
        grams, servings = str(portion.grams), None
    if grams is None and servings is None:
        grams, servings = initial
    moved = step_texts(grams, servings, choice.step)
    grams, servings = moved["grams"], moved["servings"]
    if auto is None and portion is None and (grams, servings) == initial:
        return _manual(*initial, facts, confidence=resolution.LOW), grams, servings, True
    quantity = _manual(grams, servings, facts, portion.id if portion else None)
    return quantity, grams, servings, False


def _manual(
    grams: str | None,
    servings: str | None,
    facts: FoodFacts,
    portion_id: int | None = None,
    *,
    confidence: str = resolution.HIGH,
) -> Quantity | None:
    if facts.is_recipe and servings:
        value = _parse_servings(servings)
        return None if value is None else Quantity(None, value, None, confidence)
    value_g = _parse_grams(grams)
    if value_g is None:
        return None
    return Quantity(value_g, None, portion_id, confidence)


def _row_view(
    row: Row, ref: _Reference, choices: Mapping[str, ItemChoice], parts: tuple[DraftRow, ...]
) -> DraftRow:
    choice = choices.get(row.key, ItemChoice())
    auto_id = row.food.food_id if row.food else None
    food_id = choice.food_id if choice.food_id is not None else auto_id
    if food_id is not None and food_id not in ref.facts:
        food_id = None
    facts = ref.facts.get(food_id) if food_id is not None else None
    match = None if food_id is None else _match(row.food, food_id)
    quantity, grams_text, servings_text, guessed = _final_quantity(row, food_id, facts, choice)
    state = resolution.state_of(match, quantity)
    amount = None
    if food_id is not None and quantity is not None and food_id in ref.sources:
        amount = amounts(entry_parts(ref.sources[food_id], quantity.grams, quantity.servings))
    alternatives = tuple(ref.refs[i] for i in (row.food.alternatives if row.food else ()) if i in ref.refs)
    final_grams = quantity.grams if quantity and not guessed else None
    return DraftRow(
        key=row.key,
        name=row.item.name,
        stated_quantity=row.item.quantity,
        stated_unit=row.item.unit,
        food=ref.refs.get(food_id) if food_id is not None else None,
        alternatives=alternatives,
        food_confidence=match.confidence if match else None,
        quantity_confidence=quantity.confidence if quantity else None,
        state=state,
        grams_text=grams_text,
        servings_text=servings_text,
        portion_id=quantity.portion_id if quantity else None,
        chips=tuple(_chip(p) for p in facts.portions) if facts else (),
        amounts=amount,
        corrections=resolution.corrections(
            row.item, auto_food_id=auto_id, final_food_id=food_id, final_grams=final_grams, food=facts
        ),
        parts=parts,
        dish_unknown=bool(row.parts) and choice.food_id is None,
    )


def _match(auto: FoodMatch | None, food_id: int) -> FoodMatch:
    if auto is not None and auto.food_id == food_id:
        return auto
    return FoodMatch(food_id, resolution.HIGH, ())


def _rows(rows: Sequence[Row], ref: _Reference, choices: Mapping[str, ItemChoice]) -> tuple[DraftRow, ...]:
    views: list[DraftRow] = []
    for row in rows:
        dish_picked = (row.key in choices) and choices[row.key].food_id is not None
        parts = () if dish_picked else _rows(row.parts, ref, choices)
        views.append(_row_view(row, ref, choices, parts))
    return tuple(views)


def _flat(rows: Sequence[DraftRow]) -> list[DraftRow]:
    return [leaf for row in rows for leaf in (_flat(row.parts) if row.parts else [row])]


def _draft_total(rows: Sequence[DraftRow], ref: _Reference, choices: Mapping[str, ItemChoice]) -> Amounts:
    lists = [
        entry_parts(ref.sources[r.food.id], _grams(r), _servings(r))
        for r in _flat(rows)
        if r.food and r.state != resolution.UNRESOLVED and r.food.id in ref.sources
    ]
    return total(lists) if lists else amounts([(UNKNOWN, 0)])


def _grams(row: DraftRow) -> int | None:
    return (
        _parse_grams(row.grams_text) if not (row.food and row.food.is_recipe and row.servings_text) else None
    )


def _servings(row: DraftRow) -> int | None:
    return (
        _parse_servings(row.servings_text) if row.food and row.food.is_recipe and row.servings_text else None
    )


def draft(
    engine: Engine, user_id: int, raw_id: int, choices: Mapping[str, ItemChoice] | None = None
) -> DraftView:
    """The raw input and, when parsed, its resolved rows (one read snapshot); `choices` are the
    page's current picks."""
    picks = choices or {}
    with db.read_transaction(engine) as connection:
        row = _live(connection, user_id, raw_id)
        if row.parse_json is None:
            return DraftView(
                row.id, row.text, row.local_date, row.meal, row.status, row.error_code, (), amounts([]), False
            )
        written = None
        if row.status == "committed":
            written = log_queries.count_written(connection, user_id, row.committed_at, PRECISION)
        ref = _reference(connection, user_id, row, _choice_ids(picks))
    extraction = rules.MealExtraction.model_validate_json(row.parse_json)
    resolved = resolution.resolve(extraction, ref.candidates, ref.facts, ref.recent)
    rows = _rows(resolved, ref, picks)
    included = [r for r in _flat(rows) if r.state != resolution.UNRESOLVED]
    return DraftView(
        row.id,
        row.text,
        row.local_date,
        row.meal,
        row.status,
        row.error_code,
        rows,
        _draft_total(rows, ref, picks),
        bool(included) and row.status == "parsed",
        written,
    )


def _find(rows: Sequence[Row], key: str) -> Row | None:
    for candidate in rows:
        if candidate.key == key:
            return candidate
        inner = _find(candidate.parts, key)
        if inner is not None:
            return inner
    return None


def search(engine: Engine, user_id: int, raw_id: int, key: str, query: str) -> list[log_service.LoggableFood]:
    """Foods for a row's search box: `food_log.search_foods` with the raw input's meal."""
    with db.read_transaction(engine) as connection:
        raw = _live(connection, user_id, raw_id)
    if resolution.KEY_PATTERN.match(key) is None:
        raise NotFoundError(f"no row {key}")
    return log_service.search_foods(engine, user_id, query, raw.meal)


# --- the estimate


def _item_name(engine: Engine, user_id: int, raw_id: int, key: str) -> str:
    with db.read_transaction(engine) as connection:
        raw = _live(connection, user_id, raw_id)
    if raw.parse_json is None:
        raise NotFoundError(f"no parse for raw input {raw_id}")
    part = resolution.part_at(rules.MealExtraction.model_validate_json(raw.parse_json), key)
    if part is None:
        raise NotFoundError(f"no row {key}")
    return part.name


def estimate(engine: Engine, llm: LlmPort, user_id: int, raw_id: int, key: str) -> food_service.FoodForm:
    """The N1 food form prefilled from an AI estimate of the row's item (D-165): a second call,
    nothing written. Failures raise `MealTextError`."""
    name = _item_name(engine, user_id, raw_id, key)
    messages = _messages(rules.estimate_messages(name))
    try:
        answer = llm.run(messages)
        try:
            found = rules.read_estimate(answer.output)
        except rules.AnswerError as error:
            retry = rules.retry_request(rules.estimate_messages(name), answer.output, error.problem)
            found = rules.read_estimate(llm.run(_messages(retry)).output)
    except LlmError as error:
        raise MealTextError(error.code, error.upstream_code) from None
    except rules.AnswerError:
        raise MealTextError(INVALID_ANSWER) from None
    texts = rules.estimate_form_texts(found)
    state = texts.pop("state")
    return food_service.FoodForm(name, state, food_rules.LOW, texts)


def create_estimated_food(
    engine: Engine, user_id: int, raw_id: int, key: str, form: food_service.FoodForm, now: datetime
) -> int:
    """Save the estimate as a food with source `llm_estimate` (low confidence, D-121)."""
    _item_name(engine, user_id, raw_id, key)
    return food_service.create(engine, user_id, form, now, source=food_rules.LLM_ESTIMATE)


# --- commit


def _remember(connection: sa.Connection, user_id: int, food_id: int, corrections: Corrections) -> None:
    """Save a row's corrections; one refused by its own rule is skipped, never blocking."""
    if corrections.alias is not None:
        _skippable(
            lambda: food_service.add_alias_in(connection, user_id, food_id, corrections.alias), connection
        )
    portion = corrections.portion
    if portion is None:
        return
    grams = str(portion.grams)
    if portion.rewrite_id is None:
        _skippable(
            lambda: food_service.add_portion_in(connection, user_id, food_id, portion.label, grams),
            connection,
        )
    else:
        rewrite_id = portion.rewrite_id
        _skippable(
            lambda: food_service.update_portion_in(
                connection, user_id, food_id, rewrite_id, portion.label, grams
            ),
            connection,
        )


def _skippable(write: Callable[[], object], connection: sa.Connection) -> None:
    savepoint = connection.begin_nested()
    try:
        write()
    except (CatalogError, NotFoundError):
        savepoint.rollback()
        return
    savepoint.commit()


def commit(
    engine: Engine,
    user_id: int,
    raw_id: int,
    body: CommitBody,
    now: datetime,
    today: date,
) -> CommitResult:
    """Add the included rows to the day log with their remembered corrections, in one transaction;
    the raw input becomes `committed`. A refusal raises `EntryRefusedError` (the row's key and problems)."""
    with engine.begin() as connection:
        raw = _live(connection, user_id, raw_id)
        if raw.status == "committed":
            raise MealTextError("raw_input_committed")
        if raw.status != "parsed":
            raise MealTextError("raw_input_not_parsed")
        extraction = rules.MealExtraction.model_validate_json(raw.parse_json)
        local_date, meal, items = resolution.commit_plan(extraction, body, today.isoformat())
        ref = _reference(connection, user_id, raw, [i.food_id for i in items if i.food_id is not None])
        resolved = resolution.resolve(extraction, ref.candidates, ref.facts, ref.recent)
        inputs = [_entry_input(meal, item) for item in items]
        for item in items:
            if item.remember and item.food_id is not None:
                _remember(connection, user_id, item.food_id, _corrections_of(resolved, ref, item))
        try:
            ids = log_service.add_entries_in(
                connection, user_id, date.fromisoformat(local_date), inputs, now, today
            )
        except log_service.EntriesRefusedError as error:
            raise EntryRefusedError(items[error.index].key, error.problems) from error
        queries.mark_committed(connection, raw_id, local_date, meal, to_text(now))
    return CommitResult(date.fromisoformat(local_date), meal, tuple(ids))


class EntryRefusedError(CatalogError):
    """A committed row was refused; `key` is its row."""

    def __init__(self, key: str, problems: Sequence[Problem]) -> None:
        super().__init__(list(problems))
        self.key = key


def _entry_input(meal: str, item: CommitItem) -> log_service.EntryInput:
    if item.food_id is None:
        raise CatalogError([Problem("items", "invalid_choice")])
    return log_service.EntryInput(meal, item.food_id, item.portion_id, item.grams, item.servings, PRECISION)


def _corrections_of(resolved: Sequence[Row], ref: _Reference, item: CommitItem) -> Corrections:
    found = _find(resolved, item.key)
    if found is None or item.food_id is None:
        raise NotFoundError(f"no row {item.key}")
    facts = ref.facts.get(item.food_id)
    grams = _parse_grams(item.grams)
    if facts is not None and item.portion_id is not None:
        portion = next((p for p in facts.portions if p.id == item.portion_id), None)
        grams = portion.grams if portion else grams
    elif (
        facts is not None
        and _auto_quantity(found, item.food_id, facts) is None
        and item.grams == DEFAULT_GRAMS
    ):
        grams = None  # the default guess is never remembered as a portion (D-168)
    return resolution.corrections(
        found.item,
        auto_food_id=found.food.food_id if found.food else None,
        final_food_id=item.food_id,
        final_grams=grams,
        food=facts,
    )
