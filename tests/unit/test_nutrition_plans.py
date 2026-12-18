"""Nutrition plan rules: draft, roles, periods, judging (D-150, D-152)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pytest

from upkeep.domain import metrics
from upkeep.domain.catalog import CatalogError
from upkeep.domain.foods import Amounts, Nutrients
from upkeep.domain.nutrition_plans import (
    ROLES,
    Period,
    check_no_overlap,
    day_before,
    judge,
    overlapping,
    plan_draft,
    plan_on,
    to_close,
)

D = date(2027, 3, 10)


def _codes(error: CatalogError) -> set[tuple[str, str]]:
    return {(problem.field, problem.code) for problem in error.problems}


def test_roles_cover_every_nutrient() -> None:
    assert tuple(ROLES) == metrics.NUTRIENTS


def test_plan_draft_valid_converts_units() -> None:
    draft = plan_draft(" Maintien ", "2027-01-01", "", {"energy": "2200", "sugars": "50"})
    assert draft.name == "Maintien"
    assert draft.end is None
    assert draft.targets.of("energy") == 2200
    assert draft.targets.of("sugars") == 50_000
    assert draft.targets.of("salt") is None


def test_plan_draft_reports_every_problem() -> None:
    with pytest.raises(CatalogError) as raised:
        plan_draft("x" * 61, "nope", "2020-01-01", {"energy": "", "protein": "5000", "fat": "0.01"})
    codes = _codes(raised.value)
    assert ("name", "too_long") in codes
    assert ("start", "bad_date") in codes
    assert ("energy", "required") in codes
    assert ("protein", "out_of_range_nutrient") in codes
    assert ("fat", "out_of_range_nutrient") in codes


def test_plan_draft_end_before_start_and_energy_range() -> None:
    with pytest.raises(CatalogError) as raised:
        plan_draft(None, "2027-02-01", "2027-01-01", {"energy": "22000"})
    assert _codes(raised.value) == {("end", "end_before_start"), ("energy", "out_of_range_energy")}


def _periods() -> list[Period]:
    return [Period(1, date(2027, 1, 1), date(2027, 1, 31)), Period(2, date(2027, 2, 1), None)]


def test_adjacent_periods_do_not_overlap() -> None:
    assert overlapping(date(2026, 12, 1), date(2026, 12, 31), _periods()) == []
    assert to_close(date(2026, 12, 1), date(2026, 12, 31), _periods()) is None


def test_to_close_open_earlier_plan() -> None:
    assert to_close(date(2027, 5, 1), None, _periods()) == _periods()[1]


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (date(2027, 1, 10), date(2027, 1, 20)),
        (date(2027, 2, 1), None),
        (date(2026, 12, 1), date(2027, 1, 1)),
        (date(2027, 1, 20), None),
        (date(2026, 1, 1), None),
    ],
)
def test_to_close_refuses_other_overlaps(start: date, end: date | None) -> None:
    with pytest.raises(CatalogError) as raised:
        to_close(start, end, _periods())
    assert _codes(raised.value) == {("start", "plan_overlap")}
    with pytest.raises(CatalogError):
        check_no_overlap(start, end, _periods())


@dataclass
class _Plan:
    period: Period


def test_plan_on_bounds_and_open_end() -> None:
    plans = [_Plan(p) for p in _periods()]
    assert plan_on(plans, date(2027, 1, 31)) is plans[0]
    assert plan_on(plans, date(2027, 2, 1)) is plans[1]
    assert plan_on(plans, date(2099, 1, 1)) is plans[1]
    assert plan_on(plans, date(2026, 12, 31)) is None


def _targets(**values: int) -> Nutrients:
    return Nutrients.from_mapping(values)


def test_judge_remaining_and_under_cap() -> None:
    eaten = Amounts({"energy": 1640, "sugars": 20_000}, frozenset())
    result = {j.key: j for j in judge(_targets(energy=2200, sugars=50_000), eaten)}
    assert (result["energy"].state, result["energy"].amount) == ("remaining", 560)
    assert (result["sugars"].state, result["sugars"].amount) == ("under_cap", 30_000)
    assert set(result) == {"energy", "sugars"}


def test_judge_over_cap_exceeded_and_minimum() -> None:
    eaten = Amounts({"energy": 2300, "sugars": 58_000, "fibre": 12_000}, frozenset({"sugars"}))
    result = {j.key: j for j in judge(_targets(energy=2200, sugars=50_000, fibre=30_000), eaten)}
    assert (result["energy"].state, result["energy"].amount) == ("exceeded", 100)
    assert (result["sugars"].state, result["sugars"].amount, result["sugars"].partial) == (
        "over_cap",
        8000,
        True,
    )
    assert (result["fibre"].state, result["fibre"].amount) == ("below_minimum", 18_000)


def test_judge_minimum_met_and_energy_override() -> None:
    eaten = Amounts({"energy": 2400, "fibre": 35_000}, frozenset())
    result = {j.key: j for j in judge(_targets(energy=2200, fibre=30_000), eaten, energy=2750)}
    assert result["fibre"].state == "minimum_met"
    assert (result["energy"].target, result["energy"].state) == (2750, "remaining")


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2027, 3, 10), date(2027, 3, 9)),
        (date(2027, 1, 1), date(2026, 12, 31)),
        (date(2028, 3, 1), date(2028, 2, 29)),
        (date(2027, 3, 1), date(2027, 2, 28)),
    ],
)
def test_day_before(day: date, expected: date) -> None:
    assert day_before(day) == expected
