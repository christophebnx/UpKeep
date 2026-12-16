"""Resolution of the items of a parsed meal against the user's reference (A1, D-163, D-164), pure:
which food, which quantity, how sure, what to remember, and what a commit may contain. Nothing
here is stored: the resolution is computed again on every read (invariant 9).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

from upkeep.domain import search
from upkeep.domain.catalog import CatalogError, Problem, choice_input, date_input, raise_if
from upkeep.domain.food_log import ENTRY_MAX_G, SERVINGS_MAX
from upkeep.domain.foods import PORTION_MAX_G, portion_key
from upkeep.domain.meal_text import MASS_UNITS, VOLUME_UNITS, ExtractedPart, MealExtraction
from upkeep.domain.text import normalise
from upkeep.domain.vocabulary import MEALS

HIGH, MEDIUM, LOW = "high", "medium", "low"
OK, CHECK, UNRESOLVED = "ok", "check", "unresolved"
ALTERNATIVES = 3
MATCH_LIMIT = ALTERNATIVES + 1
KEY_PATTERN = re.compile(r"^\d{1,2}(\.\d{1,2})?$")
_TIER_CONFIDENCE = {
    search.EXACT: HIGH,
    search.PREFIX: MEDIUM,
    search.TOKENS: MEDIUM,
    search.INITIALS: LOW,
    search.SUBSTRING: LOW,
    search.FUZZY: LOW,
}


@dataclass(frozen=True)
class PortionFact:
    """A live portion of a food."""

    id: int
    label: str
    label_key: str
    grams: int


@dataclass(frozen=True)
class FoodFacts:
    """What resolution needs to know of a matched food."""

    name: str
    is_recipe: bool
    aliases: tuple[str, ...] = ()
    portions: tuple[PortionFact, ...] = ()


@dataclass(frozen=True)
class FoodMatch:
    """The best food for a name, its confidence and the next candidates."""

    food_id: int
    confidence: str
    alternatives: tuple[int, ...]


@dataclass(frozen=True)
class Quantity:
    """A quantity read from the text: grams xor servings (hundredths), maybe a portion."""

    grams: int | None
    servings: int | None
    portion_id: int | None
    confidence: str


@dataclass(frozen=True)
class Row:
    """The resolution of one item or part (`key` "i" or "i.j")."""

    key: str
    item: ExtractedPart
    food: FoodMatch | None
    quantity: Quantity | None
    parts: tuple[Row, ...] = ()

    @property
    def state(self) -> str:
        """`ok`, `check` or `unresolved`."""
        return state_of(self.food, self.quantity)


def half_up(value: Fraction) -> int:
    """`value` rounded half up to an integer."""
    return (2 * value.numerator + value.denominator) // (2 * value.denominator)


def _fraction(number: float) -> Fraction:
    return Fraction(repr(number))


def match_food(
    name: str, candidates: Sequence[search.Candidate | search.Prepared], recent: Sequence[int]
) -> FoodMatch | None:
    """The best candidate for `name` with its confidence (D-163), or None."""
    found = search.ranked(name, candidates, limit=MATCH_LIMIT, recent=recent)
    if not found:
        return None
    best_id, tier = found[0]
    confidence = _TIER_CONFIDENCE[tier]
    if tier == search.EXACT and len(found) > 1 and found[1][1] == search.EXACT:
        confidence = MEDIUM
    return FoodMatch(best_id, confidence, tuple(food_id for food_id, _ in found[1:]))


def _grams(value: Fraction) -> int | None:
    grams = half_up(value)
    return grams if 1 <= grams <= ENTRY_MAX_G else None


def _servings(value: Fraction) -> int | None:
    hundredths = half_up(value * 100)
    return hundredths if 1 <= hundredths <= SERVINGS_MAX else None


def quantity_of(item: ExtractedPart, facts: FoodFacts, *, estimated: bool = False) -> Quantity | None:
    """The quantity of `item` for the resolved food (D-163): mass, volume as grams, a portion of the
    food, a recipe's servings, a count of a single portion; None when it cannot be read.
    `estimated` marks a quantity the AI made up (a part of a dish): never above `low`."""
    unit = (item.unit or "").strip().lower() or None
    count = _fraction(item.quantity) if item.quantity is not None else None
    if unit in MASS_UNITS or unit in VOLUME_UNITS:
        factor = MASS_UNITS.get(unit or "") or VOLUME_UNITS[unit or ""]
        if count is None:
            return None
        grams = _grams(count * factor)
        sure = LOW if estimated or unit in VOLUME_UNITS else HIGH
        return None if grams is None else Quantity(grams, None, None, sure)
    one = count if count is not None else Fraction(1)
    if facts.is_recipe:
        servings = _servings(one)
        return None if servings is None else Quantity(None, servings, None, LOW if estimated else MEDIUM)
    if unit is not None:
        return _portion_quantity(unit, one, facts, estimated)
    if len(facts.portions) == 1:
        grams = _grams(one * facts.portions[0].grams)
        return None if grams is None else Quantity(grams, None, None, LOW if estimated else MEDIUM)
    return None


def _portion_quantity(unit: str, count: Fraction, facts: FoodFacts, estimated: bool) -> Quantity | None:
    key = portion_key(unit)
    portion = next((p for p in facts.portions if p.label_key == key), None)
    if portion is None:
        return None
    grams = _grams(count * portion.grams)
    if grams is None:
        return None
    return Quantity(grams, None, portion.id if count == 1 else None, LOW if estimated else HIGH)


def state_of(food: FoodMatch | None, quantity: Quantity | None) -> str:
    """`unresolved` without food or quantity, `check` when either is low or the food medium."""
    if food is None or quantity is None:
        return UNRESOLVED
    if food.confidence == LOW or quantity.confidence == LOW or food.confidence == MEDIUM:
        return CHECK
    return OK


def resolve_part(
    key: str,
    item: ExtractedPart,
    candidates: Sequence[search.Candidate | search.Prepared],
    facts: Mapping[int, FoodFacts],
    recent: Sequence[int],
    *,
    estimated: bool = False,
) -> Row:
    """One row: the food matched by name, then its quantity."""
    food = match_food(item.name, candidates, recent)
    quantity = None if food is None else quantity_of(item, facts[food.food_id], estimated=estimated)
    return Row(key, item, food, quantity)


def matched_ids(
    extraction: MealExtraction,
    candidates: Sequence[search.Candidate | search.Prepared],
    recent: Sequence[int],
) -> list[int]:
    """Every food id a resolution may need facts of (matches and alternatives, dishes and parts)."""
    ids: list[int] = []
    for item in extraction.items:
        for part in (item, *(item.parts or ())):
            match = match_food(part.name, candidates, recent)
            if match is not None:
                ids += [match.food_id, *match.alternatives]
    return list(dict.fromkeys(ids))


def resolve(
    extraction: MealExtraction,
    candidates: Sequence[search.Candidate | search.Prepared],
    facts: Mapping[int, FoodFacts],
    recent: Sequence[int],
) -> tuple[Row, ...]:
    """The rows of a meal: a dish matched as a whole is one row, an unknown dish keeps its parts."""
    rows: list[Row] = []
    for index, item in enumerate(extraction.items):
        row = resolve_part(str(index), item, candidates, facts, recent)
        if item.parts and (row.food is None or row.food.confidence == LOW):
            parts = tuple(
                resolve_part(f"{index}.{n}", part, candidates, facts, recent, estimated=True)
                for n, part in enumerate(item.parts)
            )
            row = Row(row.key, item, None, None, parts)
        rows.append(row)
    return tuple(rows)


def part_at(extraction: MealExtraction, key: str) -> ExtractedPart | None:
    """The item or part a key designates, or None when the key is unknown."""
    if not KEY_PATTERN.match(key):
        return None
    head, _, tail = key.partition(".")
    index = int(head)
    if index >= len(extraction.items):
        return None
    item = extraction.items[index]
    if not tail:
        return item
    position = int(tail)
    return item.parts[position] if item.parts and position < len(item.parts) else None


def keys_of(extraction: MealExtraction) -> list[str]:
    """Every key of an extraction, items first of each dish."""
    keys: list[str] = []
    for index, item in enumerate(extraction.items):
        keys.append(str(index))
        keys += [f"{index}.{n}" for n in range(len(item.parts or ()))]
    return keys


@dataclass(frozen=True)
class PortionCorrection:
    """A portion to remember: `rewrite_id` is the portion whose grams change, else a new one."""

    label: str
    grams: int
    rewrite_id: int | None
    previous_grams: int | None


@dataclass(frozen=True)
class Corrections:
    """What a commit may remember of a corrected row."""

    alias: str | None = None
    portion: PortionCorrection | None = None

    def __bool__(self) -> bool:
        return self.alias is not None or self.portion is not None


def corrections(
    item: ExtractedPart,
    *,
    auto_food_id: int | None,
    final_food_id: int | None,
    final_grams: int | None,
    food: FoodFacts | None,
) -> Corrections:
    """The alias and the portion a corrected row offers to remember (D-164); `food` is the final one."""
    if food is None or final_food_id is None:
        return Corrections()
    alias = None
    if final_food_id != auto_food_id:
        known = {normalise(food.name), *(normalise(a) for a in food.aliases)}
        if normalise(item.name) not in known:
            alias = item.name
    return Corrections(alias, _portion_correction(item, final_grams, food))


def _portion_correction(item: ExtractedPart, grams: int | None, food: FoodFacts) -> PortionCorrection | None:
    unit = (item.unit or "").strip()
    if not unit or unit.lower() in MASS_UNITS or unit.lower() in VOLUME_UNITS:
        return None
    if grams is None or food.is_recipe or not item.quantity:
        return None
    each = half_up(Fraction(grams) / _fraction(item.quantity))
    if not 1 <= each <= PORTION_MAX_G:
        return None
    existing = next((p for p in food.portions if p.label_key == portion_key(unit)), None)
    if existing is None:
        return PortionCorrection(unit, each, None, None)
    if existing.grams == each:
        return None
    return PortionCorrection(existing.label, each, existing.id, existing.grams)


@dataclass(frozen=True)
class CommitItem:
    """One row of the commit form: raw picks of the page."""

    key: str
    food_id: int | None
    grams: str | None = None
    servings: str | None = None
    portion_id: int | None = None
    remember: bool = False


@dataclass(frozen=True)
class CommitBody:
    """The commit form: the day, the meal and the included rows."""

    local_date: str | None
    meal: str | None
    items: tuple[CommitItem, ...]


def commit_plan(
    extraction: MealExtraction, body: CommitBody, today: str
) -> tuple[str, str, list[CommitItem]]:
    """Validate a commit: known keys once each, never a dish with its parts, at least one row, a
    date and a meal. Returns the date, the meal and the items."""
    problems: list[Problem] = []
    local_date = date_input(problems, "local_date", body.local_date, today)
    meal = choice_input(problems, "meal", body.meal, MEALS)
    known = set(keys_of(extraction))
    seen: set[str] = set()
    for item in body.items:
        if item.key not in known or item.key in seen:
            problems.append(Problem("items", "invalid_choice"))
        seen.add(item.key)
    raise_if(problems)
    if not body.items:
        raise CatalogError([Problem("items", "nothing_to_commit")])
    heads = {key.partition(".")[0] for key in seen if "." in key}
    if heads & {key for key in seen if "." not in key}:
        raise CatalogError([Problem("items", "dish_and_parts")])
    assert local_date is not None and meal is not None
    return local_date, meal, list(body.items)
