"""Food log rules (N3, D-142 to D-145): entry drafts, the nutrients of what was eaten, meal and
day totals (each rounded once), the steppers of the entry form."""

from __future__ import annotations

from datetime import date
from fractions import Fraction

import pytest

from upkeep.domain import food_log, foods, recipes
from upkeep.domain.catalog import CatalogError, Problem
from upkeep.domain.foods import UNKNOWN, Nutrients
from upkeep.domain.vocabulary import MEALS

TODAY = date(2026, 11, 3)
FOOD = Nutrients.from_mapping({"energy": 116, "protein": 8900})
ENERGY = Nutrients.from_mapping({"energy": 100})


def draft(
    meal: str | None = "lunch",
    grams: str | None = None,
    servings: str | None = None,
    precision: str | None = None,
    *,
    is_recipe: bool = False,
    portion: food_log.PortionRef | None = None,
    local_date: date = TODAY,
) -> food_log.EntryDraft:
    return food_log.entry_draft(
        meal,
        1,
        grams,
        servings,
        precision,
        is_recipe=is_recipe,
        portion=portion,
        local_date=local_date,
        today=TODAY,
    )


def codes(**kwargs: object) -> dict[str, str]:
    with pytest.raises(CatalogError) as caught:
        draft(**kwargs)  # type: ignore[arg-type]
    return {problem.field: problem.code for problem in caught.value.problems}


# --- entry_draft


def test_grams_are_kept_with_the_default_precision() -> None:
    result = draft(grams="150")
    assert (result.meal, result.grams, result.servings, result.portion_id, result.precision) == (
        "lunch", 150, None, None, "estimated",
    )  # fmt: skip


def test_a_portion_alone_gives_its_grams_and_is_kept() -> None:
    result = draft(portion=food_log.PortionRef(7, 200))
    assert (result.grams, result.portion_id) == (200, 7)


def test_typed_grams_equal_to_the_portion_keep_it_others_clear_it() -> None:
    portion = food_log.PortionRef(7, 200)
    assert draft(grams="200", portion=portion).portion_id == 7
    assert draft(grams="150", portion=portion).portion_id is None


@pytest.mark.parametrize(
    ("text", "hundredths"), [("0,5", 50), ("1", 100), ("1,5", 150), ("0,01", 1), ("20", 2000)]
)
def test_servings_are_stored_in_hundredths(text: str, hundredths: int) -> None:
    result = draft(servings=text, is_recipe=True)
    assert (result.servings, result.grams) == (hundredths, None)


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, {"quantity": "quantity_required"}),
        ({"grams": "0"}, {"grams": "must_be_positive"}),
        ({"grams": "5001"}, {"grams": "entry_too_large"}),
        ({"grams": "100", "servings": "1", "is_recipe": True}, {"quantity": "quantity_both"}),
        ({"servings": "1"}, {"servings": "servings_not_recipe"}),
        ({"servings": "0", "is_recipe": True}, {"servings": "must_be_positive"}),
        ({"servings": "20,01", "is_recipe": True}, {"servings": "servings_too_large"}),
        ({"servings": "0,125", "is_recipe": True}, {"servings": "too_many_decimals"}),
        ({"grams": "abc"}, {"grams": "not_a_number"}),
        ({"meal": "brunch", "grams": "1"}, {"meal": "invalid_choice"}),
        ({"meal": None, "grams": "1"}, {"meal": "required"}),
        ({"grams": "1", "precision": "guess"}, {"precision": "invalid_choice"}),
        ({"grams": "1", "local_date": date(2026, 11, 4)}, {"date": "date_in_future"}),
    ],
)
def test_entry_refusals(kwargs: dict[str, object], expected: dict[str, str]) -> None:
    assert codes(**kwargs) == expected


def test_the_bounds_are_accepted() -> None:
    assert draft(grams="5000").grams == 5000
    assert draft(grams="1").grams == 1
    assert draft(grams="1", local_date=TODAY).grams == 1  # today is not the future
    assert draft(grams="1", local_date=date(2020, 1, 1)).grams == 1


def test_an_empty_precision_text_is_the_default() -> None:
    assert draft(grams="1", precision="").precision == "estimated"
    assert draft(grams="1", precision="weighed").precision == "weighed"


def test_problems_are_collected_together() -> None:
    assert codes(meal="x", precision="y", servings="1", local_date=date(2027, 1, 1)) == {
        "meal": "invalid_choice",
        "precision": "invalid_choice",
        "servings": "servings_not_recipe",
        "date": "date_in_future",
    }


# --- edit_draft


def test_edit_draft_clears_the_portion_when_the_grams_change_and_keeps_it_otherwise() -> None:
    portion = food_log.PortionRef(7, 200)
    kept = food_log.edit_draft(
        "dinner", 1, "200", None, "weighed", is_recipe=False, portion=portion, today=TODAY
    )
    changed = food_log.edit_draft(
        "dinner", 1, "250", None, "weighed", is_recipe=False, portion=portion, today=TODAY
    )
    assert (kept.portion_id, changed.portion_id) == (7, None)
    assert changed.meal == "dinner" and changed.food_id == 1


def test_edit_draft_has_no_future_check_and_refuses_like_entry_draft() -> None:
    with pytest.raises(CatalogError):
        food_log.edit_draft("lunch", 1, None, None, None, is_recipe=False, portion=None, today=TODAY)


# --- check_completable


def test_check_completable() -> None:
    food_log.check_completable(TODAY, TODAY)
    food_log.check_completable(date(2020, 1, 1), TODAY)
    with pytest.raises(CatalogError) as caught:
        food_log.check_completable(date(2026, 11, 4), TODAY)
    assert caught.value.problems[0].code == "date_in_future"


# --- entry_parts and totals


def test_entry_parts_of_a_food_and_a_missing_quantity() -> None:
    assert food_log.entry_parts(FOOD, 200, None) == [(FOOD, 200)]
    assert food_log.entry_parts(FOOD, None, None) == [(UNKNOWN, 0)]
    assert food_log.total([food_log.entry_parts(FOOD, 200, None)]).values["energy"] == 232


def test_entry_parts_of_a_recipe_in_grams_and_servings() -> None:
    composition = recipes.Composition(4, None, ((ENERGY, 500), (ENERGY, 250)))
    quarter = food_log.total([food_log.entry_parts(composition, None, 100)])
    by_grams = food_log.total([food_log.entry_parts(composition, 750, None)])
    assert quarter.values["energy"] == 188  # 750 / 4 = 187.5
    assert by_grams.values["energy"] == 750
    assert all(isinstance(grams, Fraction) for _, grams in food_log.entry_parts(composition, None, 100))


def test_a_recipe_emptied_after_being_logged_is_zero_and_partial() -> None:
    empty = recipes.Composition(4, None, ())
    result = food_log.total([food_log.entry_parts(empty, None, 100)])
    assert result.values["energy"] == 0 and "energy" in result.incomplete


def test_unknown_nutrients_stay_partial_in_totals() -> None:
    plain = Nutrients.from_mapping({"energy": 100})
    rich = Nutrients.from_mapping({"energy": 100, "fat": 5000})
    total = food_log.total([[(plain, 100)], [(rich, 100)]])
    assert total.values["energy"] == 200 and total.values["fat"] == 5000
    assert "fat" in total.incomplete and "energy" not in total.incomplete


def test_day_totals_by_meal_include_empty_meals_in_order() -> None:
    meals, day = food_log.day_totals([("dinner", [(FOOD, 100)])])
    assert list(meals) == list(MEALS)
    assert meals["lunch"].values["energy"] == 0 and meals["dinner"].values["energy"] == 116
    assert day.values["energy"] == 116
    empty_meals, empty_day = food_log.day_totals([])
    assert empty_day.values["energy"] == 0 and len(empty_meals) == 4


def test_meal_and_day_totals_each_round_once_so_the_day_may_differ_by_one() -> None:
    """Three meals of 0,5 kcal each: every meal shows 1 (half up), the day 2 (1,5 rounded once)."""
    half = Nutrients.from_mapping({"energy": 1})
    meals, day = food_log.day_totals(
        [("breakfast", [(half, 50)]), ("lunch", [(half, 50)]), ("dinner", [(half, 50)])]
    )
    assert [meals[m].values["energy"] for m in ("breakfast", "lunch", "snack", "dinner")] == [1, 1, 0, 1]
    assert sum(m.values["energy"] for m in meals.values()) == 3
    assert day.values["energy"] == 2  # 1,5 rounded once; the sum of the meals is 3: not equal


# --- steppers


@pytest.mark.parametrize(
    ("grams", "servings", "step", "field", "expected"),
    [
        ("100", None, "grams:up", "grams", "110"),
        ("100", None, "grams:down", "grams", "90"),
        ("5", None, "grams:down", "grams", "0"),
        ("0", None, "grams:down", "grams", "0"),
        (None, None, "grams:up", "grams", "10"),
        ("", None, "grams:up", "grams", "10"),
        (None, "1", "servings:up", "servings", "1,50"),
        (None, "1", "servings:down", "servings", "0,50"),
        (None, "0,5", "servings:down", "servings", "0,00"),
        (None, None, "servings:up", "servings", "0,50"),
    ],
)
def test_steppers(grams: str | None, servings: str | None, step: str, field: str, expected: str) -> None:
    assert food_log.step_texts(grams, servings, step)[field] == expected


def test_no_step_leaves_the_texts_untouched() -> None:
    assert food_log.step_texts("120", None, None) == {"grams": "120", "servings": None}


def test_a_garbage_step_is_ignored() -> None:
    assert food_log.step_texts("120", None, "banana") == {"grams": "120", "servings": None}


# --- quick entries (N5, D-230 to D-232)


def quick(
    nutrients: dict[str, str | None], meal: str | None = "lunch", label: str | None = None, **kw: date
) -> food_log.QuickDraft:
    return food_log.quick_draft(meal, label, nutrients, local_date=kw.get("local_date", TODAY), today=TODAY)


def quick_codes(nutrients: dict[str, str | None], **kw: str | None) -> set[tuple[str, str]]:
    with pytest.raises(CatalogError) as refused:
        food_log.quick_draft(
            kw.get("meal", "lunch"), kw.get("label"), nutrients, local_date=TODAY, today=TODAY
        )
    return {(p.field, p.code) for p in refused.value.problems}


def test_a_full_quick_draft_and_an_energy_only_one() -> None:
    full = quick({"energy": "850", "protein": "40", "salt": "0,5"}, label="  Resto midi ")
    assert (full.meal, full.label) == ("lunch", "Resto midi")
    assert (full.nutrients.of("energy"), full.nutrients.of("protein"), full.nutrients.of("salt")) == (
        850,
        40_000,
        500,
    )
    only = quick({"energy": "600"}, label="")
    assert only.label is None and only.nutrients.of("protein") is None


def test_quick_ranges_and_codes() -> None:
    assert quick({"energy": "5 000"}).nutrients.of("energy") == 5000
    assert quick_codes({"energy": "5001"}) == {("energy", "quick_energy_too_high")}
    assert quick_codes({}) == {("energy", "required")}
    assert quick_codes({"energy": "0"}) == {("energy", "must_be_positive")}
    assert quick({"energy": "1", "protein": "500"}).nutrients.of("protein") == 500_000
    assert quick_codes({"energy": "1", "protein": "500,001"}) == {("protein", "quick_nutrient_too_large")}
    assert quick_codes({"energy": "1", "carbohydrate": "1", "sugars": "2"}) == {
        ("sugars", "part_exceeds_total")
    }
    assert quick_codes({"energy": "1"}, label="x" * 61) == {("label", "too_long")}
    assert quick_codes({"energy": "1"}, meal="brunch") == {("meal", "invalid_choice")}


def test_quick_draft_refuses_the_future_and_reports_everything_at_once() -> None:
    with pytest.raises(CatalogError) as refused:
        food_log.quick_draft(None, "x" * 61, {"energy": "0"}, local_date=date(2027, 1, 1), today=TODAY)
    assert {p.code for p in refused.value.problems} == {
        "required",
        "too_long",
        "must_be_positive",
        "date_in_future",
    }
    edited = food_log.quick_edit_draft("dinner", None, {"energy": "5"}, today=TODAY)
    assert edited.meal == "dinner"


def test_quick_parts_give_the_typed_totals_and_keep_incomplete() -> None:
    entry = quick({"energy": "850", "protein": "40"})
    total = food_log.total([food_log.quick_parts(entry.nutrients)])
    assert (total.values["energy"], total.values["protein"]) == (850, 40_000)
    assert "fat" in total.incomplete and "energy" not in total.incomplete
    mixed = food_log.total([food_log.quick_parts(entry.nutrients), [(FOOD, 100)]])
    assert mixed.values["energy"] == 966


@pytest.mark.parametrize(
    ("raw_grams", "raw_servings", "expected"),
    [
        ("150", None, (150, None)),
        (None, "1,5", (None, 150)),
        ("150", "2", (150, 200)),
        (None, None, (None, None)),
        ("", " ", (None, None)),
        ("0", None, (None, None)),
        ("5001", None, (None, None)),
        ("5000", None, (5000, None)),
        ("abc", None, (None, None)),
        (None, "0", (None, None)),
        (None, "21", (None, None)),
        (None, "20", (None, 2000)),
        ("0", "2", (None, 200)),
        ("150", "x", (150, None)),
    ],
)
def test_readable_quantity_hides_what_an_entry_refuses(
    raw_grams: str | None, raw_servings: str | None, expected: tuple[int | None, int | None]
) -> None:
    assert food_log.readable_quantity(raw_grams, raw_servings) == expected


# --- portion counts (N6, D-311, D-313, D-314)

BOWL = food_log.PortionRef(9, 200)
SLICE = food_log.PortionRef(4, 30)


def counted(
    *,
    grams: str | None = None,
    servings: str | None = None,
    is_recipe: bool = False,
    portion: food_log.PortionRef | None = None,
    count: str | None = None,
    stored: food_log.Counted | None = None,
) -> food_log.EntryDraft:
    return food_log.entry_draft(
        "lunch",
        1,
        grams,
        servings,
        None,
        is_recipe=is_recipe,
        portion=portion,
        local_date=TODAY,
        today=TODAY,
        raw_count=count,
        stored=stored,
    )


def quantity(result: food_log.EntryDraft) -> tuple[int | None, int | None, int | None, int | None]:
    return result.grams, result.servings, result.portion_id, result.count


def refusal(
    *,
    grams: str | None = None,
    servings: str | None = None,
    is_recipe: bool = False,
    portion: food_log.PortionRef | None = None,
    count: str | None = None,
    stored: food_log.Counted | None = None,
) -> dict[str, str]:
    with pytest.raises(CatalogError) as caught:
        counted(
            grams=grams, servings=servings, is_recipe=is_recipe, portion=portion, count=count, stored=stored
        )
    return {problem.field: problem.code for problem in caught.value.problems}


def test_a_portion_and_a_count_store_the_counted_grams() -> None:
    assert quantity(counted(portion=SLICE, count="3")) == (90, None, 4, 300)
    assert quantity(counted(portion=SLICE, count="1,5")) == (45, None, 4, 150)
    assert quantity(counted(portion=food_log.PortionRef(4, 25), count="1,5")) == (38, None, 4, 150)  # half up


def test_a_portion_alone_is_one_portion_count_one_hundredth() -> None:
    assert quantity(counted(portion=BOWL)) == (200, None, 9, 100)


def test_a_portion_with_equal_grams_keeps_count_one_and_other_grams_drop_it() -> None:
    assert quantity(counted(portion=BOWL, grams="200")) == (200, None, 9, 100)
    assert quantity(counted(portion=BOWL, grams="150")) == (150, None, None, None)


def test_grams_without_a_portion_have_no_count() -> None:
    assert quantity(counted(grams="120")) == (120, None, None, None)


def test_servings_never_carry_a_count() -> None:
    assert quantity(counted(servings="1", is_recipe=True)) == (None, 100, None, None)


def test_grams_and_a_count_together_are_refused() -> None:
    assert refusal(portion=BOWL, grams="100", count="2") == {"quantity": "quantity_both"}


def test_servings_and_a_count_together_are_refused() -> None:
    assert refusal(servings="1", count="2", is_recipe=True, portion=BOWL) == {"quantity": "quantity_both"}


def test_a_count_without_a_portion_is_refused() -> None:
    assert refusal(count="2") == {"count": "portion_required"}


@pytest.mark.parametrize(
    ("count", "code"),
    [
        ("0", "portion_count_range"),
        ("50,5", "portion_count_range"),
        ("0,125", "too_many_decimals"),
        ("deux", "not_a_number"),
        ("30", "entry_too_large"),  # 30 x 200 g
    ],
)
def test_a_bad_count_is_refused_on_the_count_field(count: str, code: str) -> None:
    assert refusal(portion=BOWL, count=count) == {"count": code}


def test_a_blank_count_is_no_count() -> None:
    assert quantity(counted(portion=BOWL, count="  ")) == (200, None, 9, 100)


def test_a_count_of_fifty_is_accepted_when_the_grams_fit() -> None:
    assert quantity(counted(portion=food_log.PortionRef(4, 100), count="50")) == (5000, None, 4, 5000)


def test_the_stored_quantity_is_kept_for_the_same_portion_and_count() -> None:
    stored = foods.Counted(100, 9, 200)  # the portion weighed 50 g then, 200 g now
    assert quantity(counted(portion=BOWL, count="2", stored=stored)) == (100, None, 9, 200)
    assert quantity(counted(portion=BOWL, count="3", stored=stored)) == (600, None, 9, 300)


def test_edit_draft_passes_count_and_stored() -> None:
    stored = foods.Counted(100, 9, 200)
    result = food_log.edit_draft(
        "dinner",
        1,
        None,
        None,
        None,
        is_recipe=False,
        portion=BOWL,
        today=TODAY,
        raw_count="2",
        stored=stored,
    )
    assert quantity(result) == (100, None, 9, 200)
    assert result.meal == "dinner"


@pytest.mark.parametrize(
    ("count", "step", "expected"),
    [("1", "count:up", 1.5), ("0,5", "count:down", 0.0), ("", "count:up", 0.5), ("2", "count:down", 1.5)],
)
def test_the_count_stepper_moves_by_half_a_portion(count: str, step: str, expected: float) -> None:
    # Known deviation: the text keeps two decimals (« 1,50 »); the value is what is tested.
    text = food_log.step_texts(None, None, step, count)["count"]
    assert text is not None and float(text.replace(",", ".")) == expected


def test_the_count_stepper_leaves_other_fields_and_ignores_a_missing_count() -> None:
    texts = food_log.step_texts("120", None, "count:up", "1")
    assert texts["grams"] == "120" and float((texts["count"] or "").replace(",", ".")) == 1.5
    assert "count" not in food_log.step_texts("120", None, "grams:up")


# --- whole items shared with saved sets (N9)


def test_whole_nutrients_requires_a_positive_energy() -> None:
    found: list[Problem] = []
    food_log.whole_nutrients(found, {"energy": "0"})
    assert [(p.field, p.code) for p in found] == [("energy", "must_be_positive")]
    found = []
    assert food_log.whole_nutrients(found, {"energy": "850"}).of("energy") == 850
    assert found == []


def test_a_quick_draft_saved_as_a_set_needs_a_label() -> None:
    with pytest.raises(CatalogError) as refused:
        food_log.quick_draft("lunch", " ", {"energy": "850"}, local_date=TODAY, today=TODAY, save_as_set=True)
    assert {(p.field, p.code) for p in refused.value.problems} == {("label", "macro_set_label_required")}
    kept = food_log.quick_draft(
        "lunch", "Kebab", {"energy": "850"}, local_date=TODAY, today=TODAY, save_as_set=True
    )
    assert kept.label == "Kebab"


def test_a_set_link_is_kept_only_while_the_nutrients_are_unchanged() -> None:
    assert food_log.keeps_set_link(ENERGY, Nutrients.from_mapping({"energy": 100}))
    assert not food_log.keeps_set_link(ENERGY, Nutrients.from_mapping({"energy": 101}))
