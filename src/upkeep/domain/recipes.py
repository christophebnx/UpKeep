"""Recipe rules (N3, D-140, D-141): a recipe is a food made of ingredients (non-recipe foods, in
whole grams); its nutrients are never stored but computed from the ingredients scaled by an exact
fraction through `foods.amounts`, the one computation of a quantity's nutrients (D-124).
Refusals are `catalog.CatalogError` (codes map to `catalog.error.*` strings in `web/`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from fractions import Fraction

from upkeep.domain import foods, units
from upkeep.domain.catalog import CatalogError, Problem, check_name, raise_if, text_input, unit_input
from upkeep.domain.foods import UNKNOWN, Amounts, Counted, Nutrients, PortionRef

SERVINGS_MAX = 100
COOKED_MAX_G = 50_000
ITEM_MAX_G = 20_000


@dataclass(frozen=True)
class RecipeDraft:
    """A recipe's validated attributes: name, servings, optional cooked weight (whole grams)."""

    name: str
    servings: int
    cooked_grams: int | None


def recipe_draft(raw_name: str | None, raw_servings: str | None, raw_cooked: str | None) -> RecipeDraft:
    """Validate a recipe form (every problem at once)."""
    problems: list[Problem] = []
    name = text_input(problems, "name", raw_name, foods.NAME_MAX, required=True)
    servings = unit_input(problems, "servings", units.INT, raw_servings, required=True)
    if servings is not None and not 1 <= servings <= SERVINGS_MAX:
        problems.append(Problem("servings", "servings_range", {"max": SERVINGS_MAX}))
    cooked = unit_input(problems, "cooked_grams", units.GRAMS, raw_cooked, required=False)
    if cooked is not None and cooked <= 0:
        problems.append(Problem("cooked_grams", "must_be_positive"))
    elif cooked is not None and cooked > COOKED_MAX_G:
        problems.append(Problem("cooked_grams", "cooked_weight_too_large", {"max": COOKED_MAX_G}))
    raise_if(problems)
    assert name is not None and servings is not None
    return RecipeDraft(name, servings, cooked)


def check_recipe_name(name: str, personal_names: Iterable[str]) -> None:
    """Refuse `name` (`recipe_name_taken`) when a personal food or recipe has it (D-121)."""
    check_name(name, personal_names, code="recipe_name_taken")


def item_grams(raw_grams: str | None) -> int:
    """The whole grams of an ingredient typed in a form: required, above 0, at most `ITEM_MAX_G`."""
    problems: list[Problem] = []
    grams = unit_input(problems, "grams", units.GRAMS, raw_grams, required=True)
    if grams is not None and grams <= 0:
        problems.append(Problem("grams", "must_be_positive"))
    elif grams is not None and grams > ITEM_MAX_G:
        problems.append(Problem("grams", "ingredient_too_large", {"max": ITEM_MAX_G}))
    raise_if(problems)
    assert grams is not None
    return grams


type ItemQuantity = Counted
"""The resolved quantity of an ingredient: grams, and the portion and count it was typed as."""


def item_quantity(
    raw_grams: str | None,
    raw_count: str | None,
    portion: PortionRef | None,
    stored: Counted | None = None,
) -> ItemQuantity:
    """The quantity of an ingredient typed in a form (D-315): a `portion`
    and a count (`by_portion`), a portion alone (one portion), or typed grams (`item_grams`'s rules;
    the portion is kept only while they equal its grams). A count needs a portion and excludes grams."""
    problems: list[Problem] = []
    typed = bool((raw_grams or "").strip())
    grams = item_grams(raw_grams) if typed and not (raw_count or "").strip() else None
    counted = foods.resolve_quantity(
        problems,
        raw_count,
        typed=typed,
        grams=grams,
        portion=portion,
        max_grams=ITEM_MAX_G,
        too_large_code="ingredient_too_large",
        stored=stored,
    )
    raise_if(problems)
    return counted if counted is not None else Counted(item_grams(raw_grams))


def check_ingredient(is_recipe: bool, archived: bool, food_id: int, live_food_ids: Iterable[int]) -> None:
    """Refuse an ingredient that is a recipe (`ingredient_is_recipe`), archived (`food_archived`)
    or already among the recipe's live items (`ingredient_taken`); field `grams`."""
    if is_recipe:
        raise CatalogError([Problem("grams", "ingredient_is_recipe")])
    if archived:
        raise CatalogError([Problem("grams", "food_archived")])
    if food_id in set(live_food_ids):
        raise CatalogError([Problem("grams", "ingredient_taken")])


@dataclass(frozen=True)
class Composition:
    """What a recipe contains: servings, optional cooked weight and live items
    `(nutrients per 100 g, grams)` of its ingredients."""

    servings: int
    cooked_grams: int | None
    items: tuple[tuple[Nutrients, int], ...]

    @property
    def items_grams(self) -> int:
        """The sum of the ingredients' grams."""
        return sum(grams for _, grams in self.items)

    @property
    def total_grams(self) -> int:
        """The recipe's weight: the cooked dish when weighed, else the ingredients' sum."""
        return self.cooked_grams if self.cooked_grams else self.items_grams

    @property
    def is_empty(self) -> bool:
        """True when nothing can be computed: no ingredient, or a recipe weighing nothing."""
        return not self.items or self.total_grams <= 0

    @property
    def serving_grams(self) -> int:
        """The weight of one serving, rounded half up (shown only)."""
        return (2 * self.total_grams + self.servings) // (2 * self.servings)


def parts(composition: Composition, fraction: Fraction | None) -> list[tuple[Nutrients, int | Fraction]]:
    """The ingredients scaled by `fraction` of the recipe, for `foods.amounts`. An empty
    composition, or no fraction, contributes zero with every key unknown."""
    if fraction is None or composition.is_empty:
        return [(UNKNOWN, 0)]
    return [(nutrients, grams * fraction) for nutrients, grams in composition.items]


def fraction_of(composition: Composition, *, grams: int | None, servings: int | None) -> Fraction | None:
    """The fraction of the whole recipe that `grams` or `servings` (hundredths) stand for; None
    when the recipe weighs nothing or no quantity is given."""
    if composition.total_grams <= 0:
        return None
    if grams is not None:
        return Fraction(grams, composition.total_grams)
    if servings is not None:
        return Fraction(servings, 100 * composition.servings)
    return None


def per_100g(composition: Composition) -> Amounts:
    """The nutrients of 100 g of the recipe."""
    total = composition.total_grams
    return foods.amounts(parts(composition, Fraction(100, total) if total > 0 else None))


def per_serving(composition: Composition) -> Amounts:
    """The nutrients of one serving."""
    return foods.amounts(parts(composition, Fraction(1, composition.servings)))


def whole(composition: Composition) -> Amounts:
    """The nutrients of the whole recipe."""
    return foods.amounts(parts(composition, Fraction(1)))
