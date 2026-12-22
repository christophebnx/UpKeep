"""Saved macro set rules (N9, D-350 to D-353): the draft, live-name uniqueness, set times count and
the log draft."""

from __future__ import annotations

from datetime import date

import pytest

from upkeep.domain import macro_sets
from upkeep.domain.catalog import CatalogError
from upkeep.domain.foods import Nutrients

TODAY = date(2026, 12, 20)
PIZZA = {"energy": "1100", "protein": "45", "carbohydrate": "120,5", "fat": "50", "salt": "2,3"}


def refused(call: object) -> set[tuple[str, str]]:
    with pytest.raises(CatalogError) as caught:
        call()  # type: ignore[operator]
    return {(p.field, p.code) for p in caught.value.problems}


def test_a_draft_holds_the_name_and_the_nutrients_of_one_item() -> None:
    draft = macro_sets.macro_set_draft("  Pizza 4 fromages ", PIZZA)
    assert draft.name == "Pizza 4 fromages"
    assert draft.nutrients.of("energy") == 1100
    assert draft.nutrients.of("protein") == 45_000
    assert draft.nutrients.of("carbohydrate") == 120_500
    assert draft.nutrients.of("fibre") is None


@pytest.mark.parametrize(
    ("name", "nutrients", "expected"),
    [
        (None, PIZZA, {("name", "required")}),
        ("x" * 61, PIZZA, {("name", "too_long")}),
        ("ok", {}, {("energy", "required")}),
        ("ok", {"energy": "0"}, {("energy", "must_be_positive")}),
        ("ok", {"energy": "5001"}, {("energy", "quick_energy_too_high")}),
        ("ok", {"energy": "9", "protein": "500,001"}, {("protein", "quick_nutrient_too_large")}),
        ("ok", {"energy": "9", "carbohydrate": "10", "sugars": "11"}, {("sugars", "part_exceeds_total")}),
    ],
)
def test_a_draft_refuses(name: str | None, nutrients: dict[str, str], expected: set[tuple[str, str]]) -> None:
    assert refused(lambda: macro_sets.macro_set_draft(name, nutrients)) == expected


def test_a_draft_reports_every_problem_at_once() -> None:
    assert refused(lambda: macro_sets.macro_set_draft("", {"energy": "0"})) == {
        ("name", "required"),
        ("energy", "must_be_positive"),
    }


def test_a_name_is_taken_after_normalising_and_the_field_can_change() -> None:
    macro_sets.check_set_name("Kebab", ["Pizza"])
    assert refused(lambda: macro_sets.check_set_name("  PIZZA ", ["pizza"])) == {
        ("name", "macro_set_name_taken")
    }
    assert refused(lambda: macro_sets.check_set_name("Crème", ["creme"], field="label")) == {
        ("label", "macro_set_name_taken")
    }


def test_an_archived_set_is_refused() -> None:
    macro_sets.check_live(False)
    assert refused(lambda: macro_sets.check_live(True)) == {("macro_set", "macro_set_archived")}


@pytest.mark.parametrize(
    ("value", "count", "expected"),
    [
        (1100, 100, 1100),
        (1100, 50, 550),
        (1100, 200, 2200),
        (1, 50, 1),
        (3, 50, 2),
        (45_001, 50, 22_501),
        (5, 150, 8),
    ],
)
def test_scaling_rounds_half_up_once(value: int, count: int, expected: int) -> None:
    assert macro_sets.scaled(Nutrients.from_mapping({"energy": value}), count).of("energy") == expected


def test_scaling_keeps_unknown_values_unknown() -> None:
    result = macro_sets.scaled(Nutrients.from_mapping({"energy": 100, "fat": 10_000}), 250)
    assert (result.of("energy"), result.of("fat"), result.of("protein")) == (250, 25_000, None)


def log(
    raw_meal: str | None = "lunch",
    raw_count: str | None = "1",
    *,
    kcal: int = 1100,
    mg: int = 45_000,
    local_date: date = TODAY,
) -> macro_sets.SetLog:
    nutrients = Nutrients.from_mapping({"energy": kcal, "protein": mg})
    return macro_sets.set_log(
        raw_meal, raw_count, name="Pizza", nutrients=nutrients, local_date=local_date, today=TODAY
    )


def test_a_log_scales_the_nutrients_and_keeps_the_name_and_the_count() -> None:
    result = log(raw_count="0,5")
    assert (result.meal, result.label, result.count) == ("lunch", "Pizza", 50)
    assert (result.nutrients.of("energy"), result.nutrients.of("protein")) == (550, 22_500)


@pytest.mark.parametrize(
    ("raw_count", "code"),
    [
        ("0", "macro_set_count_range"),
        ("50,5", "macro_set_count_range"),
        ("abc", "not_a_number"),
        ("1,234", "too_many_decimals"),
    ],
)
def test_a_log_refuses_a_bad_count(raw_count: str, code: str) -> None:
    assert refused(lambda: log(raw_count=raw_count)) == {("count", code)}


def test_a_log_refuses_a_scaled_energy_of_zero_and_totals_too_large() -> None:
    assert refused(lambda: log(raw_count="0,4", kcal=1)) == {("count", "must_be_positive")}
    assert refused(lambda: log(raw_count="3", kcal=2000)) == {("count", "macro_set_total_too_large")}
    assert refused(lambda: log(raw_count="2", mg=300_000)) == {("count", "macro_set_total_too_large")}


def test_a_log_refuses_the_future_and_reports_everything_at_once() -> None:
    assert refused(lambda: log(local_date=date(2026, 12, 21))) == {("date", "date_in_future")}
    assert refused(lambda: log("brunch", "0", local_date=date(2026, 12, 21))) == {
        ("meal", "invalid_choice"),
        ("count", "macro_set_count_range"),
        ("date", "date_in_future"),
    }
