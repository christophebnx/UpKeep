"""Food rules (N1, D-120 to D-124): drafts, nutrients, names, portions, amounts."""

from __future__ import annotations

import pytest

from upkeep.domain import food_log, foods, metrics, units
from upkeep.domain.catalog import CatalogError, Problem
from upkeep.domain.vocabulary import FOOD_SOURCES, FOOD_STATES, PROVENANCE_SOURCES

ENERGY_ONLY = {"energy": "116"}


def refused(call: object) -> dict[str, str]:
    """The `field: code` of every problem a call raised."""
    with pytest.raises(CatalogError) as caught:
        call()  # type: ignore[operator]
    return {problem.field: problem.code for problem in caught.value.problems}


def draft(**changes: object) -> foods.FoodDraft:
    args: dict[str, object] = {
        "raw_name": "Lentilles vertes, cuites",
        "raw_state": "cooked",
        "raw_nutrients": ENERGY_ONLY,
        "raw_confidence": None,
        "source": "manual",
        **changes,
    }
    return foods.food_draft(**args)  # type: ignore[arg-type]


def test_food_vocabulary() -> None:
    assert FOOD_STATES == ("raw", "cooked", "as_sold")
    assert set(FOOD_SOURCES) <= set(PROVENANCE_SOURCES)


def test_nutrient_kind_is_the_metric_kind_of_every_key() -> None:
    for key in metrics.NUTRIENTS:
        assert foods.nutrient_kind(key) == (units.ENERGY if key == "energy" else units.NUTRIENT)


def test_nutrients_hold_one_value_per_key_in_order() -> None:
    nutrients = foods.Nutrients.from_mapping({"energy": 10, "salt": 5})
    assert [key for key, _ in nutrients.items()] == list(metrics.NUTRIENTS)
    assert nutrients.of("energy") == 10 and nutrients.of("salt") == 5 and nutrients.of("fat") is None
    assert not nutrients.is_complete and not foods.UNKNOWN.is_complete
    assert foods.Nutrients(tuple(range(len(metrics.NUTRIENTS)))).is_complete
    with pytest.raises(ValueError):
        foods.Nutrients((1,))


def test_a_valid_food() -> None:
    result = draft(raw_nutrients={**ENERGY_ONLY, "protein": "8,9", "salt": ".01"}, raw_confidence="medium")
    assert result.name == "Lentilles vertes, cuites" and result.state == "cooked"
    assert result.nutrients.of("energy") == 116 and result.nutrients.of("protein") == 8900
    assert result.nutrients.of("salt") == 10 and result.nutrients.of("fat") is None
    assert (result.provenance.source, result.provenance.confidence) == ("manual", "medium")


def test_empty_optional_nutrients_are_unknown_not_zero() -> None:
    result = draft(raw_nutrients={"energy": "0", "protein": "", "fat": "  ", "salt": "0"})
    assert result.nutrients.of("energy") == 0 and result.nutrients.of("salt") == 0
    assert result.nutrients.of("protein") is None and result.nutrients.of("fat") is None


def test_required_fields_are_collected_together() -> None:
    assert refused(lambda: draft(raw_name=" ", raw_state=None, raw_nutrients={})) == {
        "name": "required",
        "state": "required",
        "energy": "required",
    }


def test_choices_and_lengths() -> None:
    assert refused(lambda: draft(raw_state="frozen", raw_confidence="sure")) == {
        "state": "invalid_choice",
        "confidence": "invalid_choice",
    }
    assert refused(lambda: draft(raw_name="x" * 161)) == {"name": "too_long"}


@pytest.mark.parametrize(
    ("nutrients", "expected"),
    [
        ({"energy": "901"}, {"energy": "energy_too_high"}),
        ({"energy": "116", "fat": "100,001"}, {"fat": "nutrient_above_100g"}),
        ({"energy": "1,5"}, {"energy": "too_many_decimals"}),
        ({"energy": "116", "protein": "1,2345"}, {"protein": "too_many_decimals"}),
        ({"energy": "116", "fibre": "-1"}, {"fibre": "negative"}),
        ({"energy": "116", "salt": "abc"}, {"salt": "not_a_number"}),
        ({"energy": "116", "sugars": "5", "carbohydrate": "4,9"}, {"sugars": "part_exceeds_total"}),
        ({"energy": "116", "saturated_fat": "2", "fat": "1"}, {"saturated_fat": "part_exceeds_total"}),
        (
            {"energy": "901", "sugars": "5", "carbohydrate": "4", "salt": "101"},
            {"energy": "energy_too_high", "salt": "nutrient_above_100g", "sugars": "part_exceeds_total"},
        ),
    ],
)
def test_nutrient_refusals(nutrients: dict[str, str], expected: dict[str, str]) -> None:
    assert refused(lambda: draft(raw_nutrients=nutrients)) == expected


def test_a_part_is_not_compared_with_an_unknown_total() -> None:
    result = draft(raw_nutrients={"energy": "116", "sugars": "50", "saturated_fat": "9"})
    assert result.nutrients.of("sugars") == 50000 and result.nutrients.of("carbohydrate") is None
    equal = draft(raw_nutrients={"energy": "116", "sugars": "5", "carbohydrate": "5"})
    assert equal.nutrients.of("sugars") == 5000


def test_the_source_decides_the_confidence_and_a_form_never_creates_ciqual() -> None:
    estimate = draft(source="llm_estimate", raw_confidence="high")
    assert (estimate.provenance.source, estimate.provenance.confidence) == ("llm_estimate", "low")
    assert refused(lambda: draft(source="ciqual")) == {"source": "invalid_choice"}


def test_every_mg_and_kcal_value_round_trips_through_its_input_text() -> None:
    for value in range(foods.MASS_MAX_MG + 1):
        text = units.input_text(units.NUTRIENT, value)
        assert units.parse(units.NUTRIENT, text) == value
    for kcal in range(foods.ENERGY_MAX_KCAL + 1):
        assert units.parse(units.ENERGY, units.input_text(units.ENERGY, kcal)) == kcal


def test_every_mg_and_kcal_value_round_trips_through_nutrients_draft() -> None:
    for value in range(foods.MASS_MAX_MG + 1):
        text = units.input_text(units.NUTRIENT, value)
        problems: list[foods.Problem] = []
        got = foods.nutrients_draft(problems, {"energy": "1", "fat": text}, energy_required=True)
        assert problems == [] and got.of("fat") == value
    for kcal in range(foods.ENERGY_MAX_KCAL + 1):
        problems = []
        got = foods.nutrients_draft(
            problems, {"energy": units.input_text(units.ENERGY, kcal)}, energy_required=True
        )
        assert problems == [] and got.of("energy") == kcal


def test_spellings_of_a_nutrient_are_accepted() -> None:
    for text in ("0,5", "0.5", ",5", "0,500"):
        assert draft(raw_nutrients={"energy": "1", "fat": text}).nutrients.of("fat") == 500
    assert draft(raw_nutrients={"energy": "1", "fat": "12"}).nutrients.of("fat") == 12000


def test_food_names_are_unique_among_personal_foods() -> None:
    foods.check_food_name("Lentilles vertes", ["Riz", "Lentilles vertes, cuites"])
    assert refused(lambda: foods.check_food_name("Épinards", ["epinards"])) == {"name": "food_name_taken"}
    foods.check_food_name("Épinards", [])


def test_editability() -> None:
    foods.check_editable("manual", archived=False)
    foods.check_editable("llm_estimate", archived=False)
    foods.check_editable(None, archived=False)
    assert refused(lambda: foods.check_editable("ciqual", archived=False)) == {"name": "food_read_only"}
    assert refused(lambda: foods.check_editable("manual", archived=True)) == {"name": "food_archived"}


@pytest.mark.parametrize(
    ("label", "key"),
    [
        ("un bol", "bol"),
        ("Bol", "bol"),
        ("le bol", "bol"),
        ("une tasse", "tasse"),
        ("2 bols", "2 bols"),
        ("une c. à soupe", "c soupe"),
        ("un", "un"),
        ("  Une  Assiette  ", "assiette"),
    ],
)
def test_portion_key(label: str, key: str) -> None:
    assert foods.portion_key(label) == key


def test_a_portion_draft() -> None:
    result = foods.portion_draft(" un bol ", "200", ["tasse"])
    assert (result.label, result.key, result.grams) == ("un bol", "bol", 200)


@pytest.mark.parametrize(
    ("label", "grams", "expected"),
    [
        ("", "", {"label": "required", "grams": "required"}),
        ("x" * 41, "10", {"label": "too_long"}),
        ("un bol", "0", {"grams": "must_be_positive"}),
        ("un bol", "5001", {"grams": "portion_too_large"}),
        ("un bol", "12,5", {"grams": "too_many_decimals"}),
        ("un bol", "-3", {"grams": "negative"}),
        ("un bol", "abc", {"grams": "not_a_number"}),
        ("le bol", "100", {"label": "portion_taken"}),
    ],
)
def test_portion_refusals(label: str, grams: str, expected: dict[str, str]) -> None:
    assert refused(lambda: foods.portion_draft(label, grams, ["bol"])) == expected
    assert foods.portion_draft("un bol", "5000", []).grams == 5000


def nutrients(**values: int | None) -> foods.Nutrients:
    return foods.Nutrients.from_mapping(values)


def test_amounts_of_a_portion() -> None:
    result = foods.amounts([(nutrients(energy=116, protein=8900), 200)])
    assert result.values["energy"] == 232 and result.values["protein"] == 17800
    assert result.incomplete == frozenset(set(metrics.NUTRIENTS) - {"energy", "protein"})
    assert foods.amounts([(foods.UNKNOWN, 0)]).values["energy"] == 0


def test_amounts_round_half_up_once_over_the_parts() -> None:
    # 50 g of 1 kcal and 50 g of 1 kcal: 0,5 + 0,5 = 1 (rounding each part would give 2)
    parts = [(nutrients(energy=1), 50), (nutrients(energy=1), 50)]
    assert foods.amounts(parts).values["energy"] == 1
    assert foods.amounts([(nutrients(energy=1), 50)]).values["energy"] == 1
    assert foods.amounts([(nutrients(energy=1), 49)]).values["energy"] == 0


def test_an_unknown_nutrient_in_a_part_is_incomplete_but_sums_the_known_ones() -> None:
    parts = [(nutrients(energy=100, fat=1000), 100), (nutrients(energy=50), 200)]
    result = foods.amounts(parts)
    assert result.values["energy"] == 200 and result.values["fat"] == 1000
    assert "fat" in result.incomplete and "energy" not in result.incomplete


def test_amounts_with_fraction_grams_equal_the_integer_path_on_whole_values() -> None:
    from fractions import Fraction

    for grams in (0, 1, 49, 50, 99, 200, 5000):
        assert foods.amounts([(nutrients(energy=1, fat=333), Fraction(grams))]) == foods.amounts(
            [(nutrients(energy=1, fat=333), grams)]
        )


def test_amounts_round_a_fraction_half_up_once() -> None:
    from fractions import Fraction

    energy = nutrients(energy=100)
    assert foods.amounts([(energy, Fraction(1, 2))]).values["energy"] == 1  # 0,5
    assert foods.amounts([(energy, Fraction(149, 300))]).values["energy"] == 0  # 0,4966
    assert (
        foods.amounts([(energy, Fraction(1, 3)), (energy, Fraction(1, 6))]).values["energy"] == 1
    )  # 0,5 total
    assert foods.amounts([(energy, Fraction(1, 3)), (energy, Fraction(1, 3))]).values["energy"] == 1  # 0,667


def test_fraction_grams_keep_incomplete_keys() -> None:
    from fractions import Fraction

    result = foods.amounts([(nutrients(energy=100, fat=1000), Fraction(1, 4)), (nutrients(energy=100), 1)])
    assert "fat" in result.incomplete and result.values["fat"] == 3  # 1000 * 1/4 / 100 = 2,5


def test_nutrients_draft_limits_default_and_quick() -> None:
    raw = {"energy": "901", "protein": "101"}
    default: list[Problem] = []
    foods.nutrients_draft(default, raw, energy_required=True)
    assert [(p.code, dict(p.params)) for p in default] == [
        ("energy_too_high", {"max": 900}),
        ("nutrient_above_100g", {}),
    ]
    quick: list[Problem] = []
    foods.nutrients_draft(
        quick, {"energy": "5001", "protein": "501"}, energy_required=True, limits=food_log.QUICK_LIMITS
    )
    assert [(p.code, dict(p.params)) for p in quick] == [
        ("quick_energy_too_high", {"max": 5000}),
        ("quick_nutrient_too_large", {"max": 500}),
    ]


def test_check_not_archived() -> None:
    foods.check_not_archived(False)
    with pytest.raises(CatalogError) as error:
        foods.check_not_archived(True)
    assert error.value.problems == (Problem("name", "food_archived"),)


def test_check_copyable() -> None:
    foods.check_copyable(foods.CIQUAL, False)
    for source, archived in ((foods.MANUAL, False), (None, False), (foods.CIQUAL, True)):
        with pytest.raises(CatalogError):
            foods.check_copyable(source, archived)


# --- portion counts (N6, D-311 to D-314)


def problems_of(
    raw: str | None, portion: foods.PortionRef, stored: foods.Counted | None = None
) -> tuple[object, list[Problem]]:
    found: list[Problem] = []
    result = foods.by_portion(
        found, raw, portion, max_grams=5000, too_large_code="entry_too_large", stored=stored
    )
    return result, found


@pytest.mark.parametrize(
    ("portion_grams", "count", "grams"),
    [(50, 200, 100), (25, 150, 38), (30, 300, 90), (1, 100, 1), (25, 50, 13), (1, 25, 0), (7, 50, 4)],
)
def test_counted_grams_rounds_half_up_once(portion_grams: int, count: int, grams: int) -> None:
    assert foods.counted_grams(portion_grams, count) == grams


def test_the_count_constants() -> None:
    assert (foods.COUNT_SCALE, foods.COUNT_MAX, foods.COUNT_STEP, foods.COUNT_START) == (2, 5000, 50, 100)


def test_portion_ref_is_shared_with_the_food_log() -> None:
    assert food_log.PortionRef is foods.PortionRef


@pytest.mark.parametrize(
    ("raw", "count", "grams"),
    [
        ("2", 200, 60),
        ("1,5", 150, 45),
        ("0,5", 50, 15),
        ("50", 5000, 1500),
        ("1,25", 125, 38),
        (" 3 ", 300, 90),
    ],
)
def test_a_valid_count_gives_counted_grams(raw: str, count: int, grams: int) -> None:
    result, found = problems_of(raw, foods.PortionRef(7, 30))
    assert found == []
    assert result == foods.Counted(grams, 7, count)


@pytest.mark.parametrize("raw", ["0", "0,00", "50,01", "51", "100", "-1", "-0,5"])
def test_a_count_outside_zero_to_fifty_is_refused(raw: str) -> None:
    result, found = problems_of(raw, foods.PortionRef(7, 30))
    assert result is None
    assert [p.field for p in found] == ["count"]
    if raw != "-1" and raw != "-0,5":  # a negative sign may be refused by the unit parser first
        assert [(p.code, p.params) for p in found] == [("portion_count_range", {"max": 50})]


def test_the_boundary_of_fifty_portions_is_accepted() -> None:
    result, found = problems_of("50", foods.PortionRef(7, 100))
    assert found == [] and result == foods.Counted(5000, 7, 5000)


def test_unit_codes_come_from_the_parser() -> None:
    assert [p.code for p in problems_of("0,125", foods.PortionRef(1, 50))[1]] == ["too_many_decimals"]
    assert [p.code for p in problems_of("deux", foods.PortionRef(1, 50))[1]] == ["not_a_number"]
    assert [p.code for p in problems_of("", foods.PortionRef(1, 50))[1]] == ["required"]
    assert [p.code for p in problems_of(None, foods.PortionRef(1, 50))[1]] == ["required"]


def test_grams_rounding_to_zero_are_refused() -> None:
    result, found = problems_of("0,25", foods.PortionRef(1, 1))
    assert result is None and [(p.field, p.code) for p in found] == [("count", "must_be_positive")]


def test_the_cap_code_and_max_are_the_callers() -> None:
    found: list[Problem] = []
    result = foods.by_portion(
        found, "30", foods.PortionRef(1, 200), max_grams=5000, too_large_code="entry_too_large"
    )
    assert result is None
    assert [(p.field, p.code, p.params) for p in found] == [("count", "entry_too_large", {"max": 5000})]
    found = []
    foods.by_portion(
        found, "3", foods.PortionRef(1, 10_000), max_grams=20_000, too_large_code="ingredient_too_large"
    )
    assert [(p.code, p.params) for p in found] == [("ingredient_too_large", {"max": 20_000})]


def test_an_unchanged_edit_keeps_the_stored_grams_after_a_weight_change() -> None:
    stored = foods.Counted(100, 4, 200)  # 2 x 50 g
    result, found = problems_of("2", foods.PortionRef(4, 60), stored=stored)
    assert found == [] and result == stored


def test_a_changed_count_or_portion_recomputes_with_the_current_weight() -> None:
    stored = foods.Counted(100, 4, 200)
    assert problems_of("3", foods.PortionRef(4, 60), stored=stored)[0] == foods.Counted(180, 4, 300)
    assert problems_of("2", foods.PortionRef(5, 60), stored=stored)[0] == foods.Counted(120, 5, 200)


def test_a_refused_count_never_returns_stored() -> None:
    result, found = problems_of("0", foods.PortionRef(4, 60), stored=foods.Counted(60, 4, 0))
    assert result is None and found


def test_one_portion_and_typed_grams() -> None:
    ref = foods.PortionRef(3, 200)
    assert foods.one_portion(ref) == foods.Counted(200, 3, 100)
    assert foods.typed_grams(200, ref) == foods.Counted(200, 3, 100)
    assert foods.typed_grams(150, ref) == foods.Counted(150)
    assert foods.typed_grams(150, None) == foods.Counted(150)


def test_a_portion_alone_keeps_the_stored_quantity_when_it_is_the_stored_portion() -> None:
    stored = foods.Counted(100, 4, 200)  # 2 x 50 g, the portion weighs 60 g now
    for removed in (False, True):
        found: list[Problem] = []
        result = foods.resolve_quantity(
            found,
            None,
            typed=False,
            grams=None,
            portion=foods.PortionRef(4, 60, removed),
            max_grams=5000,
            too_large_code="entry_too_large",
            stored=stored,
        )
        assert found == [] and result == stored


def test_a_removed_portion_alone_is_refused_unless_stored() -> None:
    found: list[Problem] = []
    result = foods.resolve_quantity(
        found,
        None,
        typed=False,
        grams=None,
        portion=foods.PortionRef(5, 60, True),
        max_grams=5000,
        too_large_code="entry_too_large",
        stored=foods.Counted(100, 4, 200),
    )
    assert result is None and [(p.field, p.code) for p in found] == [("portion", "portion_unavailable")]


# --- the count reader shared by portions and saved sets (N9, D-311)


@pytest.mark.parametrize(
    ("raw", "count", "code"),
    [
        ("1", 100, None),
        ("0,5", 50, None),
        ("50", 5000, None),
        ("", None, "required"),
        ("abc", None, "not_a_number"),
        ("1,234", None, "too_many_decimals"),
        ("0", None, "portion_count_range"),
        ("50,5", None, "portion_count_range"),
    ],
)
def test_count_input(raw: str, count: int | None, code: str | None) -> None:
    found: list[Problem] = []
    assert foods.count_input(found, raw) == count
    assert [(p.field, p.code) for p in found] == ([] if code is None else [("count", code)])


def test_within_compares_energy_in_kcal_and_masses_in_mg() -> None:
    limits = foods.NutrientLimits(900, 100_000, "energy_code", "mass_code")
    assert foods.within(limits, "energy", 900) and not foods.within(limits, "energy", 901)
    assert foods.within(limits, "protein", 100_000) and not foods.within(limits, "salt", 100_001)


@pytest.mark.parametrize(
    ("amount", "count", "expected"),
    [(900, 100, 900), (900, 200, 1800), (900, 50, 450), (5, 50, 3), (3, 50, 2), (1, 25, 0), (0, 150, 0)],
)
def test_counted_scales_by_hundredths_and_rounds_half_up_once(amount: int, count: int, expected: int) -> None:
    assert foods.counted(amount, count) == expected
