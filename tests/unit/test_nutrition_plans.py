"""Nutrition plan rules: draft, roles, periods, judging (D-150, D-152)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

import pytest

from upkeep.domain import metrics
from upkeep.domain.catalog import CatalogError
from upkeep.domain.foods import Amounts, Nutrients
from upkeep.domain.nutrition_plans import (
    ROLES,
    Bar,
    Judgement,
    Period,
    _state,
    bar,
    judge,
    next_default,
    overlapping,
    plan_draft,
    plan_on,
    plans_on,
    successor_of,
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
    assert overlapping(date(2027, 1, 31), None, _periods()) == _periods()


@dataclass
class _Plan:
    period: Period


def _plans(*periods: Period) -> list[_Plan]:
    return [_Plan(p) for p in periods]


def test_plan_on_bounds_and_open_end() -> None:
    plans = _plans(*_periods())
    assert plan_on(plans, date(2027, 1, 31)) is plans[0]
    assert plan_on(plans, date(2027, 2, 1)) is plans[1]
    assert plan_on(plans, date(2099, 1, 1)) is plans[1]
    assert plan_on(plans, date(2026, 12, 31)) is None
    assert plan_on([], D) is None


def _overlapping(default: int | None = None) -> list[_Plan]:
    return _plans(
        Period(1, date(2027, 1, 1), None, default == 1),
        Period(2, date(2027, 3, 1), date(2027, 3, 31), default == 2),
        Period(3, date(2027, 3, 1), None, default == 3),
    )


def test_plan_on_prefers_the_default_when_it_covers_the_day() -> None:
    plans = _overlapping(default=1)
    assert plan_on(plans, D) is plans[0]
    other = _overlapping(default=2)
    assert plan_on(other, D) is other[1]


def test_plan_on_without_cover_by_the_default_takes_the_latest_start_then_highest_id() -> None:
    plans = _overlapping(default=2)
    assert plan_on(plans, date(2027, 4, 5)) is plans[2]  # default ended: latest start 03-01, id 3
    assert plan_on(plans, date(2027, 2, 1)) is plans[0]
    assert plan_on(_overlapping(), D).period.id == 3


def test_plans_on_lists_the_judging_plan_first() -> None:
    plans = _overlapping(default=1)
    assert [p.period.id for p in plans_on(plans, D)] == [1, 3, 2]
    assert [p.period.id for p in plans_on(_overlapping(), D)] == [3, 2, 1]
    assert plans_on(plans, date(2026, 1, 1)) == []


def test_successor_of() -> None:
    plans = [p.period for p in _overlapping(default=1)]
    assert successor_of(date(2027, 6, 1), plans[:1]) == plans[0]
    assert successor_of(date(2027, 1, 1), plans[:1]) is None  # starts the same day
    assert successor_of(date(2027, 6, 1), plans[1:2]) is None  # closed
    assert successor_of(date(2026, 6, 1), plans) is None  # none covers
    assert successor_of(date(2027, 3, 15), plans[:2]) == plans[0]  # the default judges, open, earlier
    assert successor_of(date(2027, 6, 1), [plans[0], plans[2]]) == plans[0]  # default judges


def test_successor_of_two_open_ended_plans_is_the_judging_one() -> None:
    first, second = Period(1, date(2027, 1, 1), None), Period(2, date(2027, 2, 1), None)
    assert successor_of(date(2027, 6, 1), [first, second]) == second
    default_first = replace(first, is_default=True)
    assert successor_of(date(2027, 6, 1), [default_first, second]) == default_first


def test_next_default() -> None:
    plans = [p.period for p in _overlapping(default=1)]
    assert next_default(plans, D, 1) == plans[2]  # judging today among the rest: latest start, id 3
    assert next_default(plans, date(2027, 4, 5), 3) == plans[0]
    assert next_default(plans[:1], D, 1) is None
    only_future = [Period(5, date(2028, 1, 1), None), Period(6, date(2029, 1, 1), None)]
    assert next_default(only_future, D, 9) == only_future[1]


def _judged(eaten: int, target: int, key: str = "energy") -> Judgement:
    role = ROLES[key]
    state, amount = _state(role, target, eaten)
    return Judgement(key, role, target, eaten, state, amount, False)


@pytest.mark.parametrize(
    ("eaten", "step", "beyond"),
    [(0, 0, False), (1, 1, False), (1980, 18, False), (2178, 19, False), (2200, 20, False), (2201, 21, False),
     (3300, 30, False), (3301, 30, True), (8800, 30, True), (2090, 19, False), (2310, 21, False)],
)  # fmt: skip
def test_bar_steps(eaten: int, step: int, beyond: bool) -> None:
    assert bar(_judged(eaten, 2200)) == Bar(step, beyond)


def test_bar_geometry_is_the_same_for_a_cap_and_a_minimum() -> None:
    assert bar(_judged(58_000, 50_000, "sugars")) == Bar(23, False)
    assert bar(_judged(12_000, 30_000, "fibre")) == Bar(8, False)
    assert bar(_judged(30_000, 30_000, "fibre")) == Bar(20, False)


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


# --- N5 gaps: tie-breaks and bar versus state for every role (D-215, D-217)


def test_plan_on_equal_starts_take_the_highest_id_whatever_the_list_order() -> None:
    same = _plans(Period(7, D, None), Period(9, D, date(2027, 6, 1)), Period(8, D, None))
    assert plan_on(same, D) is same[1]
    assert plan_on(list(reversed(same)), D).period.id == 9  # type: ignore[union-attr]


def test_plan_on_a_default_that_does_not_cover_the_day_falls_back_and_ignores_the_flag() -> None:
    plans = _plans(Period(1, date(2027, 1, 1), date(2027, 1, 31), True), Period(2, date(2027, 2, 1), None))
    assert plan_on(plans, D) is plans[1]
    assert [p.period.id for p in plans_on(plans, D)] == [2]
    assert plan_on(plans, date(2027, 1, 15)) is plans[0]


def test_plans_on_with_equal_starts_orders_by_descending_id_after_the_default() -> None:
    plans = _plans(Period(1, D, None), Period(2, D, None), Period(3, D, None, True))
    assert [p.period.id for p in plans_on(plans, D)] == [3, 2, 1]


def test_next_default_ignores_a_stale_default_flag_and_the_removed_plan() -> None:
    plans = [Period(1, D, None, True), Period(2, date(2027, 1, 1), None, True)]
    assert next_default(plans, D, 1) == plans[1]
    assert next_default([], D, 1) is None


_KEYS = ("energy", "protein", "sugars", "fibre")  # target, target, cap, minimum


@pytest.mark.parametrize("key", _KEYS)
@pytest.mark.parametrize("target", [1, 7, 200, 2200, 50_000])
def test_the_bar_never_contradicts_the_state_text_for_any_role(key: str, target: int) -> None:
    """Every role, around every boundary: below, at and above the target, and the 150 % edge."""
    probes = {0, 1, target - 1, target, target + 1, target * 3 // 2 - 1, target * 3 // 2,
              target * 3 // 2 + 1, target * 2, target * 10}  # fmt: skip
    for eaten in sorted(p for p in probes if p >= 0):
        judged = _judged(eaten, target, key)
        found = bar(judged)
        assert 0 <= found.step <= 30, (key, target, eaten)
        assert found.beyond == (eaten * 100 > target * 150)
        if found.beyond:
            assert found.step == 30
        if eaten == 0:
            assert found.step == 0
        elif eaten < target:
            assert 1 <= found.step <= 19, (key, target, eaten)
            assert judged.state in {"remaining", "under_cap", "below_minimum"}
        elif eaten == target:
            assert found.step == 20
            assert judged.state in {"remaining", "under_cap", "minimum_met"}
        else:
            assert 21 <= found.step <= 30, (key, target, eaten)
            assert judged.state in {"exceeded", "over_cap", "minimum_met"}


def test_the_bar_of_a_partial_amount_is_drawn_from_the_known_part_only() -> None:
    judged = Judgement("fibre", "minimum", 30_000, 0, "below_minimum", 30_000, True)
    assert bar(judged) == Bar(0, False)  # a missing value: nothing known, nothing drawn
    some = Judgement("fibre", "minimum", 30_000, 3_000, "below_minimum", 27_000, True)
    assert bar(some) == Bar(2, False)


def test_the_bar_is_monotonic_in_the_amount_eaten() -> None:
    steps = [bar(_judged(eaten, 2200)).step for eaten in range(0, 2200 * 3, 7)]
    assert steps == sorted(steps)
