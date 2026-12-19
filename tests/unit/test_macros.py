"""Macro rules (N7, D-332, D-333): percent of a target, week total over counted days, week of a day."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from upkeep.domain.foods import Amounts
from upkeep.domain.macros import MACROS, DayMacros, percent, percent_tenths, week_of, week_total
from upkeep.domain.nutrition_plans import Judgement

MONDAY = date(2026, 12, 14)


def judged(key: str, target: int, eaten: int, partial: bool = False) -> Judgement:
    state, amount = ("remaining", target - eaten) if eaten <= target else ("exceeded", eaten - target)
    return Judgement(key, "target", target, eaten, state, amount, partial)


def day(
    offset: int,
    eaten: int | None,
    target: int | None = 2200,
    *,
    complete: bool = True,
    partial: bool = False,
    key: str = "energy",
) -> DayMacros:
    amounts = None if eaten is None else Amounts({k: eaten if k == key else 0 for k in MACROS}, frozenset())
    if amounts is not None and partial:
        amounts = Amounts(amounts.values, frozenset([key]))
    found = {} if target is None else {key: judged(key, target, eaten or 0, partial)}
    return DayMacros(MONDAY + timedelta(days=offset), amounts, complete, found)


def test_percent_tenths() -> None:
    assert percent_tenths(1800, 2500) == 720
    assert percent_tenths(2600, 2500) == 1040
    assert percent_tenths(1, 2000) == 1  # 0,05 % rounds half up
    with pytest.raises(ValueError):
        percent_tenths(1, 0)


def test_percent_whole() -> None:
    assert percent(1800, 2500) == 72
    assert percent(1, 200) == 1  # 0,5 % rounds half up
    with pytest.raises(ValueError):
        percent(1, 0)


def test_week_of_a_monday_a_sunday_and_a_year_end() -> None:
    assert week_of(MONDAY)[0] == MONDAY and week_of(MONDAY)[-1] == date(2026, 12, 20)
    assert week_of(date(2026, 12, 20)) == week_of(MONDAY)
    assert week_of(date(2026, 1, 1))[0] == date(2025, 12, 29)
    assert len(week_of(MONDAY)) == 7


def test_total_sums_counted_days_and_names_the_others() -> None:
    days = [
        day(0, 1000, None),
        day(1, 1800),
        day(2, 2000),
        day(3, 2100, complete=False),
        day(4, None),
        day(5, 1500),
        day(6, None),
    ]
    total = week_total("energy", days)
    assert total.judgement is not None
    assert (total.judgement.eaten, total.judgement.target) == (7400, 8800)
    assert total.judgement.state == "remaining" and total.judgement.amount == 1400
    assert (total.counted, total.open_days, total.eaten_only) == (4, 1, None)
    assert total.without_entries == (MONDAY + timedelta(days=4), MONDAY + timedelta(days=6))
    assert total.without_target == (MONDAY,)


def test_a_missing_target_for_the_key_excludes_the_day_and_partial_is_the_union() -> None:
    days = [
        day(0, 100, 150, key="protein"),
        day(1, 120, None, key="protein"),
        day(2, 90, 150, partial=True, key="protein"),
    ]
    total = week_total("protein", days)
    assert total.judgement is not None and (total.judgement.eaten, total.judgement.target) == (190, 300)
    assert total.partial and total.counted == 2 and total.without_target == (days[1].local_date,)


def test_eaten_only_without_a_counted_day_and_empty_week() -> None:
    only = week_total("energy", [day(0, 900, None), day(1, 800, None, partial=True), day(2, None, None)])
    assert only.judgement is None and only.eaten_only == 1700 and only.partial and only.counted == 0
    nothing = week_total("energy", [day(0, None, None), day(1, None)])
    assert nothing.judgement is None and nothing.eaten_only is None
