"""Recipe rules (N3, D-140, D-141): a recipe's composition, yield and the exact parts of a
fraction of it, summed once through `foods.amounts`."""

from __future__ import annotations

from fractions import Fraction

import pytest

from upkeep.domain import foods, recipes
from upkeep.domain.catalog import CatalogError
from upkeep.domain.foods import UNKNOWN, Nutrients, amounts

ENERGY = Nutrients.from_mapping({"energy": 100})


def codes(call: object) -> dict[str, str]:
    """Field -> code of the problems a refused call raises."""
    with pytest.raises(CatalogError) as caught:
        call()  # type: ignore[operator]
    return {problem.field: problem.code for problem in caught.value.problems}


# --- recipe_draft


def test_a_valid_recipe_draft() -> None:
    draft = recipes.recipe_draft("  Bolognaise maison ", "4", "1200")
    assert (draft.name, draft.servings, draft.cooked_grams) == ("Bolognaise maison", 4, 1200)
    assert recipes.recipe_draft("Bolo", "1", "").cooked_grams is None
    assert recipes.recipe_draft("Bolo", "100", None).servings == 100


@pytest.mark.parametrize(
    ("servings", "cooked", "expected"),
    [
        ("0", "", {"servings": "servings_range"}),
        ("101", "", {"servings": "servings_range"}),
        ("-2", "", {"servings": "negative"}),
        ("", "", {"servings": "required"}),
        ("4", "0", {"cooked_grams": "must_be_positive"}),
        ("4", "50001", {"cooked_grams": "cooked_weight_too_large"}),
    ],
)
def test_recipe_draft_refusals(servings: str, cooked: str, expected: dict[str, str]) -> None:
    assert codes(lambda: recipes.recipe_draft("Bolo", servings, cooked)) == expected


def test_recipe_name_is_required_and_bounded() -> None:
    assert codes(lambda: recipes.recipe_draft("  ", "4", "")) == {"name": "required"}
    assert "name" in codes(lambda: recipes.recipe_draft("x" * 1000, "4", ""))
    assert recipes.recipe_draft("é" * 10, "4", "").name == "é" * 10


def test_every_problem_is_collected_together() -> None:
    assert codes(lambda: recipes.recipe_draft("", "101", "60000")) == {
        "name": "required",
        "servings": "servings_range",
        "cooked_grams": "cooked_weight_too_large",
    }


def test_a_recipe_name_is_unique_among_personal_names_case_insensitively() -> None:
    recipes.check_recipe_name("Bolo", ["Lentilles"])
    assert codes(lambda: recipes.check_recipe_name("bolo", ["Bolo"])) != {}


# --- ingredients


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("0", "must_be_positive"), ("20001", "ingredient_too_large"), ("", "required"), (None, "required")],
)
def test_ingredient_grams_refusals(raw: str | None, expected: str) -> None:
    assert codes(lambda: recipes.item_grams(raw)) == {"grams": expected}


def test_ingredient_grams_accept_the_bounds() -> None:
    assert recipes.item_grams("1") == 1
    assert recipes.item_grams("20000") == 20000


@pytest.mark.parametrize(
    ("is_recipe", "archived", "food_id", "live", "code"),
    [
        (True, False, 1, [], "ingredient_is_recipe"),
        (False, True, 1, [], "food_archived"),
        (False, False, 1, [2, 1], "ingredient_taken"),
    ],
)
def test_check_ingredient_refusals(
    is_recipe: bool, archived: bool, food_id: int, live: list[int], code: str
) -> None:
    assert codes(lambda: recipes.check_ingredient(is_recipe, archived, food_id, live)) == {"grams": code}


def test_check_ingredient_accepts_a_new_live_food() -> None:
    recipes.check_ingredient(False, False, 3, [1, 2])


# --- composition, yield and fractions


def test_total_grams_is_the_cooked_weight_or_the_sum() -> None:
    raw = recipes.Composition(4, None, ((ENERGY, 500), (ENERGY, 250)))
    cooked = recipes.Composition(4, 600, ((ENERGY, 500), (ENERGY, 250)))
    assert (raw.total_grams, raw.items_grams) == (750, 750)
    assert (cooked.total_grams, cooked.items_grams) == (600, 750)
    assert recipes.Composition(2, None, ()).total_grams == 0


@pytest.mark.parametrize(("total", "servings", "expected"), [(750, 4, 188), (10, 4, 3), (5, 2, 3), (1, 3, 0)])
def test_serving_grams_round_half_up(total: int, servings: int, expected: int) -> None:
    assert recipes.Composition(servings, None, ((ENERGY, total),)).serving_grams == expected


def test_amounts_accept_fractions_and_round_once() -> None:
    assert amounts([(ENERGY, 3), (ENERGY, Fraction(1, 2))]).values["energy"] == 4  # 3.5 rounds up


def test_a_quarter_of_a_recipe_is_exact() -> None:
    composition = recipes.Composition(4, None, ((ENERGY, 500), (ENERGY, 250)))
    fraction = recipes.fraction_of(composition, grams=None, servings=100)
    assert fraction == Fraction(1, 4)
    assert amounts(recipes.parts(composition, fraction)).values["energy"] == 188  # 750 / 4 = 187.5
    assert recipes.per_serving(composition) == amounts(recipes.parts(composition, fraction))


def test_four_quarters_make_the_whole_with_no_drift() -> None:
    composition = recipes.Composition(
        4, None, ((Nutrients.from_mapping({"energy": 333}), 333), (Nutrients.from_mapping({"energy": 7}), 11))
    )
    quarter = recipes.parts(composition, Fraction(1, 4))
    assert amounts(quarter * 4) == recipes.whole(composition)


@pytest.mark.parametrize(
    ("fraction", "energy"), [(Fraction(1), 750), (Fraction(1, 4), 188), (Fraction(1, 3), 250)]
)
def test_parts_scale_every_ingredient(fraction: Fraction, energy: int) -> None:
    composition = recipes.Composition(4, None, ((ENERGY, 500), (ENERGY, 250)))
    assert amounts(recipes.parts(composition, fraction)).values["energy"] == energy


def test_an_empty_recipe_is_zero_and_unknown() -> None:
    empty = recipes.Composition(2, None, ())
    assert recipes.parts(empty, Fraction(1)) == [(UNKNOWN, 0)]
    assert recipes.fraction_of(empty, grams=10, servings=None) is None
    assert recipes.parts(recipes.Composition(2, None, ((ENERGY, 5),)), None) == [(UNKNOWN, 0)]
    result = recipes.whole(empty)
    assert result.values["energy"] == 0 and "energy" in result.incomplete


def test_fraction_of_grams_and_servings() -> None:
    composition = recipes.Composition(4, 600, ((ENERGY, 500), (ENERGY, 250)))
    assert recipes.fraction_of(composition, grams=150, servings=None) == Fraction(1, 4)
    assert recipes.fraction_of(composition, grams=None, servings=150) == Fraction(3, 8)
    assert recipes.fraction_of(composition, grams=None, servings=None) is None


def test_per_100g_is_denser_when_the_cooked_weight_is_smaller_than_the_raw_sum() -> None:
    raw = recipes.Composition(4, None, ((ENERGY, 500),))
    evaporated = recipes.Composition(4, 400, ((ENERGY, 500),))
    assert recipes.per_100g(raw).values["energy"] == 100
    assert recipes.per_100g(evaporated).values["energy"] == 125
    assert recipes.per_100g(recipes.Composition(1, None, ())).values["energy"] == 0


def test_an_unknown_nutrient_of_one_ingredient_makes_the_recipe_partial() -> None:
    fat = Nutrients.from_mapping({"energy": 100, "fat": 1000})
    composition = recipes.Composition(2, None, ((fat, 100), (ENERGY, 100)))
    whole = recipes.whole(composition)
    assert "fat" in whole.incomplete and "energy" not in whole.incomplete
    assert whole.values["fat"] == 1000


# --- item_quantity (N6, D-311, D-315)

EGG = foods.PortionRef(3, 50)


def quantity_codes(
    raw_grams: str | None,
    raw_count: str | None,
    portion: foods.PortionRef | None,
    stored: foods.Counted | None = None,
) -> dict[str, str]:
    return codes(lambda: recipes.item_quantity(raw_grams, raw_count, portion, stored))


def test_a_count_of_a_portion_stores_the_grams() -> None:
    assert recipes.item_quantity(None, "2", EGG) == foods.Counted(100, 3, 200)
    assert recipes.item_quantity("", "1,5", EGG) == foods.Counted(75, 3, 150)


def test_a_portion_alone_is_one_portion() -> None:
    assert recipes.item_quantity(None, None, EGG) == foods.Counted(50, 3, 100)
    assert recipes.item_quantity("", "  ", EGG) == foods.Counted(50, 3, 100)


def test_typed_grams_keep_the_portion_only_when_equal() -> None:
    assert recipes.item_quantity("50", None, EGG) == foods.Counted(50, 3, 100)
    assert recipes.item_quantity("120", None, EGG) == foods.Counted(120)
    assert recipes.item_quantity("120", None, None) == foods.Counted(120)


def test_grams_rules_are_those_of_item_grams() -> None:
    assert quantity_codes("0", None, None) == {"grams": "must_be_positive"}
    assert quantity_codes(None, None, None) == {"grams": "required"}
    assert quantity_codes("20001", None, None) == {"grams": "ingredient_too_large"}


def test_count_refusals() -> None:
    assert quantity_codes("100", "2", EGG) == {"quantity": "quantity_both"}
    assert quantity_codes(None, "2", None) == {"count": "portion_required"}
    assert quantity_codes(None, "0", EGG) == {"count": "portion_count_range"}
    assert quantity_codes(None, "51", EGG) == {"count": "portion_count_range"}
    assert quantity_codes(None, "0,125", EGG) == {"count": "too_many_decimals"}


def test_the_ingredient_cap_is_20000_g() -> None:
    big = foods.PortionRef(3, 1000)
    assert recipes.item_quantity(None, "20", big) == foods.Counted(20_000, 3, 2000)
    assert quantity_codes(None, "21", big) == {"count": "ingredient_too_large"}


def test_an_unchanged_count_keeps_the_stored_grams() -> None:
    stored = foods.Counted(100, 3, 200)
    assert recipes.item_quantity(None, "2", foods.PortionRef(3, 60), stored) == stored
    assert recipes.item_quantity(None, "3", foods.PortionRef(3, 60), stored) == foods.Counted(180, 3, 300)
