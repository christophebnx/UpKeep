"""Food log rules (N3, D-142 to D-145): an entry's draft, the nutrients of what was eaten and the
meal and day totals (each rounded once through `foods.amounts`), the steppers of the entry form.
Refusals are `catalog.CatalogError` (codes map to `catalog.error.*` strings in `web/`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from upkeep.domain import foods, recipes, units
from upkeep.domain.catalog import (
    CatalogError,
    FieldKind,
    FieldParams,
    Problem,
    choice_input,
    raise_if,
    text_input,
    unit_input,
)
from upkeep.domain.foods import UNKNOWN, Amounts, Counted, NutrientLimits, Nutrients, PortionRef
from upkeep.domain.sessions import SessionField, step_values
from upkeep.domain.vocabulary import ENTRY_PRECISIONS, MEALS

ENTRY_MAX_G = 5000
SERVINGS_SCALE = 2
SERVINGS_MAX = 2000
GRAMS_STEP = 10
SERVINGS_STEP = 50
DEFAULT_PRECISION = "estimated"
QUICK_LABEL_MAX = 60
SET_LABEL_REQUIRED = Problem("label", "macro_set_label_required")
QUICK_ENERGY_MAX_KCAL = 5_000
QUICK_MASS_MAX_MG = 500_000
"""500 g of a nutrient in one quick entry."""
QUICK_LIMITS = NutrientLimits(
    QUICK_ENERGY_MAX_KCAL, QUICK_MASS_MAX_MG, "quick_energy_too_high", "quick_nutrient_too_large"
)
QUICK_PRECISION = DEFAULT_PRECISION
"""A quick entry is always an estimate (D-230)."""

type Source = Nutrients | recipes.Composition
"""What one food id contains: nutrients per 100 g, or a recipe's composition."""
type Parts = list[tuple[Nutrients, int | Fraction]]


@dataclass(frozen=True)
class EntryDraft:
    """A validated entry: exactly one of `grams` and `servings` (hundredths) is set."""

    meal: str
    food_id: int
    grams: int | None
    servings: int | None
    portion_id: int | None
    precision: str
    count: int | None = None


@dataclass(frozen=True)
class QuickDraft:
    """A validated quick entry (D-230): nutrients are totals of the whole entry, not per 100 g."""

    meal: str
    label: str | None
    nutrients: Nutrients


def _future_problem(local_date: date, today: date) -> Problem | None:
    return Problem("date", "date_in_future") if local_date > today else None


def check_completable(local_date: date, today: date) -> None:
    """Refuse a day after `today` (`date_in_future`): nothing is logged or completed ahead."""
    problem = _future_problem(local_date, today)
    if problem is not None:
        raise CatalogError([problem])


def _quantity(
    problems: list[Problem], raw_grams: str | None, raw_servings: str | None, *, is_recipe: bool
) -> tuple[int | None, int | None]:
    grams = unit_input(problems, "grams", units.GRAMS, raw_grams, required=False)
    servings = unit_input(
        problems, "servings", units.DECIMAL, raw_servings, required=False, scale=SERVINGS_SCALE
    )
    if grams is not None and grams <= 0:
        problems.append(Problem("grams", "must_be_positive"))
    elif grams is not None and grams > ENTRY_MAX_G:
        problems.append(Problem("grams", "entry_too_large", {"max": ENTRY_MAX_G}))
    if servings is not None and servings <= 0:
        problems.append(Problem("servings", "must_be_positive"))
    elif servings is not None and servings > SERVINGS_MAX:
        problems.append(Problem("servings", "servings_too_large", {"max": SERVINGS_MAX // 100}))
    if servings is not None and not is_recipe:
        problems.append(Problem("servings", "servings_not_recipe"))
    if grams is not None and servings is not None:
        problems.append(Problem("quantity", "quantity_both"))
    return grams, servings


def readable_quantity(raw_grams: str | None, raw_servings: str | None) -> tuple[int | None, int | None]:
    """The grams and the hundredths of servings a draft page can show: each None when absent or
    refused by the entry rules (`_quantity`), so the page never shows what a commit refuses."""
    grams_problems: list[Problem] = []
    grams = _quantity(grams_problems, raw_grams, None, is_recipe=False)[0]
    servings_problems: list[Problem] = []
    servings = _quantity(servings_problems, None, raw_servings, is_recipe=True)[1]
    return (None if grams_problems else grams), (None if servings_problems else servings)


def _entry_quantity(
    problems: list[Problem],
    raw: tuple[str | None, str | None, str | None],
    *,
    is_recipe: bool,
    portion: PortionRef | None,
    stored: Counted | None,
) -> tuple[int | None, int | None, Counted | None]:
    """The quantity modes of an entry (D-311): `raw` is the typed grams, servings and count. Returns
    the grams, the servings and the resolved `Counted` of a portion or a count (None otherwise)."""
    raw_grams, raw_servings, raw_count = raw
    grams, servings = _quantity(problems, raw_grams, raw_servings, is_recipe=is_recipe)
    counted = foods.resolve_quantity(
        problems,
        raw_count,
        typed=any((text or "").strip() for text in (raw_grams, raw_servings)),
        grams=grams,
        portion=portion,
        max_grams=ENTRY_MAX_G,
        too_large_code="entry_too_large",
        stored=stored,
    )
    if counted is not None:
        return None, None, counted
    return grams, servings, None


def entry_draft(
    raw_meal: str | None,
    food_id: int,
    raw_grams: str | None,
    raw_servings: str | None,
    raw_precision: str | None,
    *,
    is_recipe: bool,
    portion: PortionRef | None,
    local_date: date,
    today: date,
    raw_count: str | None = None,
    stored: Counted | None = None,
) -> EntryDraft:
    """Validate an entry form. A `portion` (live, of this food) alone gives one portion; with a
    count it gives `count` portions (D-311); with typed grams it is kept only while they equal its
    grams (« au poids » otherwise). `stored` is the edited entry's quantity (D-313)."""
    problems: list[Problem] = []
    meal = choice_input(problems, "meal", raw_meal, MEALS)
    precision = choice_input(problems, "precision", raw_precision or DEFAULT_PRECISION, ENTRY_PRECISIONS)
    grams, servings, counted = _entry_quantity(
        problems, (raw_grams, raw_servings, raw_count), is_recipe=is_recipe, portion=portion, stored=stored
    )
    if counted is not None:
        grams = counted.grams
    if grams is None and servings is None and not problems:
        problems.append(Problem("quantity", "quantity_required"))
    if (future := _future_problem(local_date, today)) is not None:
        problems.append(future)
    raise_if(problems)
    assert meal is not None and precision is not None
    kept = counted if counted is not None else Counted(grams or 0)
    return EntryDraft(meal, food_id, grams, servings, kept.portion_id, precision, kept.count)


def edit_draft(
    raw_meal: str | None,
    food_id: int,
    raw_grams: str | None,
    raw_servings: str | None,
    raw_precision: str | None,
    *,
    is_recipe: bool,
    portion: PortionRef | None,
    today: date,
    raw_count: str | None = None,
    stored: Counted | None = None,
) -> EntryDraft:
    """Validate the edit of a stored entry (the food is fixed). The same rules as `entry_draft`
    without a date check; `portion` is the one it was logged with (even if soft-deleted) or the
    one picked in the form: kept only while the grams equal its grams, else cleared."""
    return entry_draft(
        raw_meal,
        food_id,
        raw_grams,
        raw_servings,
        raw_precision,
        is_recipe=is_recipe,
        portion=portion,
        local_date=today,
        today=today,
        raw_count=raw_count,
        stored=stored,
    )


def whole_nutrients(problems: list[Problem], raw_nutrients: Mapping[str, str | None]) -> Nutrients:
    """The nutrients of one whole item (a quick entry or a saved set, D-232): energy required and
    above zero, the ranges of `QUICK_LIMITS`. The one reader of such a form."""
    nutrients = foods.nutrients_draft(problems, raw_nutrients, energy_required=True, limits=QUICK_LIMITS)
    if nutrients.of("energy") == 0:
        problems.append(Problem("energy", "must_be_positive"))
    return nutrients


def keeps_set_link(stored: Nutrients, edited: Nutrients) -> bool:
    """A logged entry keeps its link to a saved set only while its nutrients are unchanged (D-353)."""
    return stored == edited


def quick_draft(
    raw_meal: str | None,
    raw_label: str | None,
    raw_nutrients: Mapping[str, str | None],
    *,
    local_date: date,
    today: date,
    save_as_set: bool = False,
) -> QuickDraft:
    """Validate a quick entry form (D-232): energy required and above zero, ranges of one entry,
    every problem at once. `save_as_set` makes the label required (`macro_set_label_required`): it
    becomes the set's name."""
    problems: list[Problem] = []
    meal = choice_input(problems, "meal", raw_meal, MEALS)
    label = text_input(problems, "label", raw_label, QUICK_LABEL_MAX, required=save_as_set)
    if save_as_set:  # the missing label is the set's name: say why it is needed (N9)
        problems = [SET_LABEL_REQUIRED if (p.field, p.code) == ("label", "required") else p for p in problems]
    nutrients = whole_nutrients(problems, raw_nutrients)
    if (future := _future_problem(local_date, today)) is not None:
        problems.append(future)
    raise_if(problems)
    assert meal is not None
    return QuickDraft(meal, label, nutrients)


def quick_edit_draft(
    raw_meal: str | None, raw_label: str | None, raw_nutrients: Mapping[str, str | None], *, today: date
) -> QuickDraft:
    """The edit of a quick entry: the rules of `quick_draft` without a date check."""
    return quick_draft(raw_meal, raw_label, raw_nutrients, local_date=today, today=today)


def quick_parts(nutrients: Nutrients) -> Parts:
    """A quick entry as one part of 100 g: `foods.amounts` returns the typed totals exactly (D-231)."""
    return [(nutrients, 100)]


def entry_parts(source: Source, grams: int | None, servings: int | None) -> Parts:
    """The `foods.amounts` parts of a quantity of `source`: a food gives its grams, a recipe the
    fraction of its ingredients (zero, every key unknown, when it is empty)."""
    if isinstance(source, recipes.Composition):
        return recipes.parts(source, recipes.fraction_of(source, grams=grams, servings=servings))
    if grams is None:
        return [(UNKNOWN, 0)]
    return [(source, grams)]


def total(parts_lists: Iterable[Parts]) -> Amounts:
    """One total over several entries: every part together, rounded once (D-145)."""
    return foods.amounts(part for parts in parts_lists for part in parts)


def day_totals(entries: Iterable[tuple[str, Parts]]) -> tuple[dict[str, Amounts], Amounts]:
    """The total of each meal (every meal of `MEALS`, empty ones included) and of the day; each
    rounds once, so the day may differ by 1 from the sum of the meals (D-145)."""
    by_meal: dict[str, list[Parts]] = {meal: [] for meal in MEALS}
    for meal, parts in entries:
        by_meal[meal].append(parts)
    meals = {meal: total(lists) for meal, lists in by_meal.items()}
    return meals, total(parts for lists in by_meal.values() for parts in lists)


def step_texts(
    raw_grams: str | None, raw_servings: str | None, step: str | None, raw_count: str | None = None
) -> dict[str, str | None]:
    """The texts of the quantity fields after one stepper tap `<grams|servings|count>:<up|down>`,
    through `sessions.step_values` (the one stepper rule, D-063)."""
    # INT, not units.GRAMS: GRAMS is not in units.NUMERIC_KINDS, so the stepper would not apply.
    fields = (
        SessionField("grams", FieldKind(units.INT), FieldParams(increment=GRAMS_STEP)),
        SessionField(
            "servings", FieldKind(units.DECIMAL, SERVINGS_SCALE), FieldParams(increment=SERVINGS_STEP)
        ),
        SessionField(
            "count", FieldKind(units.DECIMAL, foods.COUNT_SCALE), FieldParams(increment=foods.COUNT_STEP)
        ),
    )
    texts: dict[str, str | None] = {"grams": raw_grams, "servings": raw_servings}
    if raw_count is not None:
        texts["count"] = raw_count
    moved = step_values(fields, texts, step)
    if (step or "").startswith("count:") and moved.get("count") is not None:
        # the count reads « 1,5 » / « 2 » like a row (no padded decimals); servings keep theirs
        moved["count"] = units.decimal_text(
            units.parse(units.DECIMAL, moved["count"] or "", scale=foods.COUNT_SCALE), foods.COUNT_SCALE
        )
    return moved
