"""Rules of the food reference (D-120 to D-124): foods, their nutrients per 100 g, portions, and
the nutrients of a quantity. Refusals are `catalog.CatalogError` (codes map to `catalog.error.*`
strings in `web/`); form fields go through the shared validators of `domain/catalog`.

Nutrients are canonical integers per 100 g (whole kcal for energy, mg for the others);
`None` means unknown, never zero.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction

from upkeep.domain import metrics, units
from upkeep.domain.catalog import (
    CatalogError,
    Problem,
    check_name,
    choice_input,
    raise_if,
    text_input,
    unit_input,
)
from upkeep.domain.indicators import half_up
from upkeep.domain.provenance import Provenance, provenance_draft
from upkeep.domain.search import STOP_WORDS
from upkeep.domain.text import normalise
from upkeep.domain.vocabulary import FOOD_STATES, PROVENANCE_CONFIDENCES

NAME_MAX = 160
PORTION_LABEL_MAX = 40
PORTION_MAX_G = 5000
ENERGY_MAX_KCAL = 900
"""Pure fat: nothing holds more energy per 100 g."""
MASS_MAX_MG = 100_000
"""100 g of a nutrient in 100 g of food."""
PART_OF: dict[str, str] = {"sugars": "carbohydrate", "saturated_fat": "fat"}
"""A nutrient that is a part of another: it cannot exceed it."""
MANUAL = "manual"
CIQUAL = "ciqual"
LLM_ESTIMATE = "llm_estimate"
FORM_SOURCES: tuple[str, ...] = (MANUAL, LLM_ESTIMATE)
"""The sources a food can be created with by a form or the service: never `ciqual` (N2 imports)."""
LOW = "low"
COUNT_SCALE = 2
"""A portion count is typed in portions and stored in hundredths (« 1,5 » → 150), as servings."""
COUNT_MAX = 5000
"""50 portions, in hundredths."""
COUNT_STEP = 50
"""One stepper tap: half a portion, in hundredths."""
COUNT_START = 100
"""One portion, in hundredths."""


def nutrient_kind(key: str) -> str:
    """The unit kind of a nutrient per 100 g: the kind of the metric `nutrition.<key>`, the one
    mapping from a nutrient to its unit."""
    return metrics.get(f"{metrics.NUTRITION}.{key}").kind


@dataclass(frozen=True)
class Nutrients:
    """The nutrients per 100 g, in `metrics.NUTRIENTS` order; each `int | None` (None: unknown)."""

    values: tuple[int | None, ...]

    def __post_init__(self) -> None:
        if len(self.values) != len(metrics.NUTRIENTS):
            raise ValueError("one value per nutrient")

    @classmethod
    def from_mapping(cls, data: Mapping[str, int | None]) -> Nutrients:
        """The nutrients of `data` (a missing key is unknown)."""
        return cls(tuple(data.get(key) for key in metrics.NUTRIENTS))

    def of(self, key: str) -> int | None:
        """The value of nutrient `key`."""
        return self.values[metrics.NUTRIENTS.index(key)]

    def items(self) -> tuple[tuple[str, int | None], ...]:
        """`(key, value)` for every nutrient, in order."""
        return tuple(zip(metrics.NUTRIENTS, self.values, strict=True))

    @property
    def is_complete(self) -> bool:
        """True when no nutrient is unknown."""
        return all(value is not None for value in self.values)


UNKNOWN = Nutrients((None,) * len(metrics.NUTRIENTS))


@dataclass(frozen=True)
class NutrientLimits:
    """The plausible maxima of typed nutrients and the problem codes that report them."""

    energy_max_kcal: int
    mass_max_mg: int
    energy_code: str
    mass_code: str
    mass_param: bool = True


PER_100G = NutrientLimits(
    ENERGY_MAX_KCAL, MASS_MAX_MG, "energy_too_high", "nutrient_above_100g", mass_param=False
)
"""The limits of nutrients per 100 g (foods, meal text estimates): the default."""


def within(limits: NutrientLimits, key: str, value: int) -> bool:
    """Whether `value` is inside the maximum of nutrient `key` (energy in kcal, others in mg)."""
    return value <= (limits.energy_max_kcal if key == "energy" else limits.mass_max_mg)


def _range_problem(key: str, value: int, limits: NutrientLimits) -> Problem | None:
    if within(limits, key, value):
        return None
    if key == "energy":
        return Problem(key, limits.energy_code, {"max": limits.energy_max_kcal})
    params = {"max": limits.mass_max_mg // 1000} if limits.mass_param else {}
    return Problem(key, limits.mass_code, params)


def nutrients_draft(
    problems: list[Problem],
    raw: Mapping[str, str | None],
    *,
    energy_required: bool,
    limits: NutrientLimits = PER_100G,
) -> Nutrients:
    """The nutrients typed in a form (`raw` by key, display units): empty is unknown, never zero.
    Problems are collected on the nutrient's key; a part above its total is refused."""
    values: dict[str, int | None] = {}
    for key in metrics.NUTRIENTS:
        value = unit_input(
            problems, key, nutrient_kind(key), raw.get(key), required=energy_required and key == "energy"
        )
        problem = _range_problem(key, value, limits) if value is not None else None
        if problem is not None:
            problems.append(problem)
        values[key] = value
    for part, total in PART_OF.items():
        part_value, total_value = values[part], values[total]
        if part_value is not None and total_value is not None and part_value > total_value:
            problems.append(Problem(part, "part_exceeds_total", {"part": part, "total": total}))
    return Nutrients.from_mapping(values)


@dataclass(frozen=True)
class FoodDraft:
    """A food's validated attributes and provenance."""

    name: str
    state: str
    nutrients: Nutrients
    provenance: Provenance


def food_draft(
    raw_name: str | None,
    raw_state: str | None,
    raw_nutrients: Mapping[str, str | None],
    raw_confidence: str | None,
    *,
    source: str,
) -> FoodDraft:
    """Validate a food form. `source` comes from the caller (`manual` or `llm_estimate`); an
    `llm_estimate` food always has `low` confidence (brief section 6)."""
    problems: list[Problem] = []
    if source not in FORM_SOURCES:
        problems.append(Problem("source", "invalid_choice"))
    name = text_input(problems, "name", raw_name, NAME_MAX, required=True)
    state = choice_input(problems, "state", raw_state, FOOD_STATES)
    nutrients = nutrients_draft(problems, raw_nutrients, energy_required=True)
    typed = provenance_draft(
        problems, None, None, raw_confidence, sources=(), methods=(), confidences=PROVENANCE_CONFIDENCES
    )
    raise_if(problems)
    assert name is not None and state is not None
    confidence = LOW if source == LLM_ESTIMATE else typed.confidence
    return FoodDraft(name, state, nutrients, Provenance(source, None, confidence))


def check_food_name(name: str, personal_names: Iterable[str]) -> None:
    """Refuse `name` (`food_name_taken`) when a personal food has it after `normalise`, archived
    included; CIQUAL names are not the user's and are never passed (D-121)."""
    check_name(name, personal_names, code="food_name_taken")


def check_editable(source: str | None, archived: bool) -> None:
    """A CIQUAL food is read-only (`food_read_only`, D-088) and an archived one cannot change
    (`food_archived`)."""
    if source == CIQUAL:
        raise CatalogError([Problem("name", "food_read_only")])
    check_not_archived(archived)


def check_copyable(source: str | None, archived: bool) -> None:
    """Only a live CIQUAL food can be copied (`food_not_ciqual`, `food_archived`; D-134)."""
    if source != CIQUAL:
        raise CatalogError([Problem("name", "food_not_ciqual")])
    check_not_archived(archived)


def check_not_archived(archived: bool) -> None:
    """An archived food cannot change (`food_archived`); used alone for aliases and portions,
    which a CIQUAL food accepts (D-121)."""
    if archived:
        raise CatalogError([Problem("name", "food_archived")])


def portion_key(label: str) -> str:
    """The key of a portion label, for uniqueness and matching (A1): normalised, stop-words
    dropped (« un bol » → « bol »); a label of stop-words only keeps its normalised text."""
    folded = normalise(label)
    kept = [token for token in folded.split() if token not in STOP_WORDS]
    return " ".join(kept) or folded


@dataclass(frozen=True)
class PortionDraft:
    """A validated portion: its label as typed, its key and its whole grams."""

    label: str
    key: str
    grams: int


def portion_draft(raw_label: str | None, raw_grams: str | None, other_keys: Iterable[str]) -> PortionDraft:
    """Validate a portion form; `other_keys` are the keys of the food's other live portions."""
    problems: list[Problem] = []
    label = text_input(problems, "label", raw_label, PORTION_LABEL_MAX, required=True)
    grams = unit_input(problems, "grams", units.GRAMS, raw_grams, required=True)
    if grams is not None and grams <= 0:
        problems.append(Problem("grams", "must_be_positive"))
    elif grams is not None and grams > PORTION_MAX_G:
        problems.append(Problem("grams", "portion_too_large", {"max": PORTION_MAX_G}))
    key = portion_key(label) if label is not None else ""
    if label is not None and not problems and key in set(other_keys):
        problems.append(Problem("label", "portion_taken"))
    raise_if(problems)
    assert label is not None and grams is not None
    return PortionDraft(label, key, grams)


@dataclass(frozen=True)
class Amounts:
    """The nutrients of a quantity: canonical values by key, and the keys unknown in some part."""

    values: Mapping[str, int]
    incomplete: frozenset[str]


def amounts(parts: Iterable[tuple[Nutrients, int | Fraction]]) -> Amounts:
    """The nutrients of `parts` (per-100 g nutrients and grams), the one computation of a
    quantity's nutrients (D-124): Σ value * grams / 100, rounded half up once at the end. `grams` may
    be an exact `Fraction` (a fraction of a recipe's ingredient, D-140). A key
    unknown in a part is `incomplete`; its value sums the known parts."""
    sums: dict[str, int | Fraction] = dict.fromkeys(metrics.NUTRIENTS, 0)
    unknown: set[str] = set()
    for nutrients, grams in parts:
        for key, value in nutrients.items():
            if value is None:
                unknown.add(key)
            else:
                sums[key] += value * grams
    return Amounts({key: half_up(Fraction(total, 100)) for key, total in sums.items()}, frozenset(unknown))


@dataclass(frozen=True)
class PortionRef:
    """A portion of a food: its id and whole grams; `removed` when it is soft-deleted (only the
    portion an entry or ingredient was stored with is ever offered so)."""

    id: int
    grams: int
    removed: bool = False


@dataclass(frozen=True)
class Counted:
    """A resolved quantity: whole grams, and the portion and count (hundredths) they were typed as.
    `portion_id` and `count` are both set, or both None (grams only)."""

    grams: int
    portion_id: int | None = None
    count: int | None = None


def one_portion(portion: PortionRef) -> Counted:
    """A portion alone: one portion, its own grams (the chip's two taps)."""
    return Counted(portion.grams, portion.id, COUNT_START)


def typed_grams(grams: int, portion: PortionRef | None) -> Counted:
    """Typed grams (D-142): the `portion` is kept, at one portion, only while they equal its
    grams; « au poids » otherwise."""
    if portion is not None and portion.grams == grams:
        return Counted(grams, portion.id, COUNT_START)
    return Counted(grams)


def counted_grams(portion_grams: int, count: int) -> int:
    """The whole grams of `count` hundredths of a portion, rounded half up once (D-311): the one
    conversion of a count to grams."""
    return counted(portion_grams, count)


def counted(amount: int, count: int) -> int:
    """`amount` times `count` hundredths, rounded half up once: the one count scaling rule."""
    return half_up(Fraction(amount * count, COUNT_START))


def count_input(problems: list[Problem], raw_count: str | None) -> int | None:
    """A count typed in a form, in hundredths (D-311): the one reader of the count of portions
    and of saved sets. Problems go on the field `count`; None when it is refused."""
    before = len(problems)
    count = unit_input(problems, "count", units.DECIMAL, raw_count, required=True, scale=COUNT_SCALE)
    if count is None or len(problems) > before:
        return None
    if not 0 < count <= COUNT_MAX:
        problems.append(Problem("count", "portion_count_range", {"max": COUNT_MAX // 100}))
        return None
    return count


def by_portion(
    problems: list[Problem],
    raw_count: str | None,
    portion: PortionRef,
    *,
    max_grams: int,
    too_large_code: str,
    stored: Counted | None = None,
) -> Counted | None:
    """A count of `portion` typed in a form (D-311). Problems go on the field `count`; None when
    the quantity is refused. An unchanged edit (same portion and count as `stored`) keeps the
    stored grams even if the portion's weight changed since (D-313)."""
    count = count_input(problems, raw_count)
    if count is None:
        return None
    if stored is not None and stored.portion_id == portion.id and stored.count == count:
        return stored
    if portion.removed:
        problems.append(Problem("count", "portion_unavailable"))
        return None
    grams = counted_grams(portion.grams, count)
    if grams < 1:
        problems.append(Problem("count", "must_be_positive"))
        return None
    if grams > max_grams:
        problems.append(Problem("count", too_large_code, {"max": max_grams}))
        return None
    return Counted(grams, portion.id, count)


def _portion_alone(problems: list[Problem], portion: PortionRef, stored: Counted | None) -> Counted | None:
    """A portion chosen with no count: the stored quantity when it is the stored portion (D-313: an
    unchanged edit keeps its grams), else one portion of a live portion (`portion_unavailable`)."""
    if stored is not None and stored.portion_id == portion.id:
        return stored
    if portion.removed:
        problems.append(Problem("portion", "portion_unavailable"))
        return None
    return one_portion(portion)


def resolve_quantity(
    problems: list[Problem],
    raw_count: str | None,
    *,
    typed: bool,
    grams: int | None,
    portion: PortionRef | None,
    max_grams: int,
    too_large_code: str,
    stored: Counted | None = None,
) -> Counted | None:
    """The one branch order of a quantity with a portion (D-312), shared by entries and ingredients.
    `typed` tells that grams (or servings) were typed, `grams` their value when readable. A count
    needs a portion and excludes typed grams; a portion alone is one portion; typed grams keep the
    portion only while equal to its grams. None: the caller's own rule applies (grams, servings)."""
    if (raw_count or "").strip():
        if typed:
            problems.append(Problem("quantity", "quantity_both"))
        elif portion is None:
            problems.append(Problem("count", "portion_required"))
        else:
            return by_portion(
                problems,
                raw_count,
                portion,
                max_grams=max_grams,
                too_large_code=too_large_code,
                stored=stored,
            )
        return None
    if problems:
        return None
    if not typed and portion is not None:
        return _portion_alone(problems, portion, stored)
    if grams is not None:
        return typed_grams(grams, portion)
    return None
