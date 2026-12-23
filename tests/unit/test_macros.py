"""Macro rules (N7, D-332, D-333): percent of a target, week total over counted days, week of a day."""

from __future__ import annotations

import random
from datetime import date, timedelta

import pytest

from upkeep.domain.foods import Amounts
from upkeep.domain.macros import (
    MACROS,
    DayMacros,
    daily_average,
    month_of,
    month_weeks,
    percent,
    percent_tenths,
    period_anchor,
    period_total,
    running_gaps,
    week_fits,
    week_of,
)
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
    total = period_total("energy", days)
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
    total = period_total("protein", days)
    assert total.judgement is not None and (total.judgement.eaten, total.judgement.target) == (190, 300)
    assert total.partial and total.counted == 2 and total.without_target == (days[1].local_date,)


def test_eaten_only_without_a_counted_day_and_empty_week() -> None:
    only = period_total("energy", [day(0, 900, None), day(1, 800, None, partial=True), day(2, None, None)])
    assert only.judgement is None and only.eaten_only == 1700 and only.partial and only.counted == 0
    nothing = period_total("energy", [day(0, None, None), day(1, None)])
    assert nothing.judgement is None and nothing.eaten_only is None


def test_entry_days_counts_the_days_with_an_entry() -> None:
    assert period_total("energy", [day(0, 900), day(1, None), day(2, 0, None)]).entry_days == 2
    long = [DayMacros(date(2026, 12, 1) + timedelta(days=n), None, False, {}) for n in range(31)]
    assert period_total("energy", long).entry_days == 0


def test_daily_average_over_counted_days_half_up() -> None:
    days = [day(0, 1800), day(1, 2000), day(2, 2100, complete=False), day(3, 1500), day(4, None)]
    average = daily_average(period_total("energy", days))
    assert average is not None and average.judgement is not None and average.days == 4
    assert (average.judgement.eaten, average.judgement.target) == (1850, 2200)
    assert average.judgement.state == "remaining" and average.judgement.amount == 350
    half = daily_average(period_total("energy", [day(0, 1801), day(1, 2000)]))
    assert half is not None and half.judgement is not None and half.judgement.eaten == 1901  # 1900,5


def test_daily_average_carries_partial() -> None:
    average = daily_average(period_total("energy", [day(0, 1800, partial=True), day(1, 2000)]))
    assert average is not None and average.partial and average.judgement is not None
    assert average.judgement.partial


def test_daily_average_eaten_only_and_none() -> None:
    average = daily_average(
        period_total("energy", [day(0, 900, None), day(1, 801, None), day(2, None, None)])
    )
    assert average is not None and average.judgement is None
    assert (average.eaten_only, average.days) == (851, 2)  # 1701 / 2 = 850,5
    assert daily_average(period_total("energy", [day(0, None, None)])) is None


def test_month_of_lengths_and_calendar_ends() -> None:
    assert [len(month_of(date(2026, m, 15))) for m in (2, 4, 12)] == [28, 30, 31]
    assert len(month_of(date(2028, 2, 1))) == 29
    assert month_of(date(1, 1, 1))[0] == date(1, 1, 1)
    last = month_of(date(9999, 12, 5))
    assert len(last) == 31 and last[-1] == date.max


def test_month_weeks_rows_and_blanks() -> None:
    rows = month_weeks(date(2026, 6, 1))  # a Monday, 30 days
    assert len(rows) == 5 and rows[0][0] == date(2026, 6, 1) and rows[-1][-1] is None
    sunday = month_weeks(date(2026, 3, 1))  # starts on a Sunday, 31 days
    assert len(sunday) == 6 and sunday[0][:6] == (None,) * 6 and sunday[0][6] == date(2026, 3, 1)
    assert len(month_weeks(date(2027, 2, 1))) == 4
    assert all(len(row) == 7 for row in sunday)


def test_period_anchor_today_inside_else_first_day() -> None:
    days = month_of(date(2026, 12, 1))
    assert period_anchor(days, date(2026, 12, 16)) == date(2026, 12, 16)
    assert period_anchor(days, date(2026, 11, 30)) == date(2026, 12, 1)
    assert period_anchor(days, date(2027, 1, 2)) == date(2026, 12, 1)


def test_calendar_helpers_edges() -> None:
    assert month_of(date(2026, 12, 20))[0] == date(2026, 12, 1)
    assert len(month_of(date(2100, 2, 1))) == 28  # 2100 is not a leap year
    last = month_weeks(date(9999, 12, 1))
    assert last[-1][last[-1].index(date.max)] == date.max
    assert sum(1 for row in last for cell in row if cell is not None) == 31
    assert all(cell is None or cell.month == 2 for row in month_weeks(date(2026, 2, 1)) for cell in row)
    assert period_anchor([date(2026, 12, 14)], date(2026, 12, 14)) == date(2026, 12, 14)
    assert daily_average(period_total("energy", [])) is None


def test_week_fits_stops_at_the_calendar_end() -> None:
    assert week_fits(date(9999, 12, 20))
    assert not week_fits(date(9999, 12, 27))
    assert week_fits(date(1, 1, 1))


def test_running_gaps_skips_uncounted_days_and_ends_on_the_total() -> None:
    days = [
        day(0, None),
        day(1, 2800),
        day(2, 1900, complete=False),
        day(3, 1500, None),
        day(4, 2000, partial=True),
    ]
    found = running_gaps("energy", days)
    assert [item.gap for item in found] == [None, 600, -300, None, -200]
    assert [item.cumulative for item in found] == [None, 600, 300, None, 100]
    assert [item.open for item in found] == [False, False, True, False, False]
    assert [item.partial for item in found] == [False, False, False, False, True]
    total = period_total("energy", days).judgement
    assert total is not None and total.eaten - total.target == found[-1].cumulative


def test_running_gaps_without_counted_day_and_on_another_key() -> None:
    assert [item.cumulative for item in running_gaps("energy", [day(0, 900, None), day(1, None)])] == [
        None,
        None,
    ]
    protein = running_gaps("protein", [day(0, 100, 150, key="protein")])
    assert (protein[0].gap, protein[0].cumulative) == (-50, -50)


def test_running_gaps_all_counted_surplus_then_deficits_returns_to_balance() -> None:
    days = [day(0, 2800), day(1, 2000), day(2, 2000), day(3, 2000), day(4, 2200)]
    found = running_gaps("energy", days)
    assert [item.local_date for item in found] == [item.local_date for item in days]
    assert [item.cumulative for item in found] == [600, 400, 200, 0, 0]
    assert found[-1].gap == 0  # exactly on target is counted, not empty


def test_running_gaps_of_no_day_and_of_a_day_with_only_a_plan() -> None:
    assert running_gaps("energy", []) == ()
    (only_plan,) = running_gaps("energy", [day(0, None, complete=False, partial=True)])
    assert (only_plan.gap, only_plan.cumulative, only_plan.open, only_plan.partial) == (
        None,
        None,
        False,
        False,
    )


def test_running_gaps_uncounted_open_day_keeps_its_partial_flag_but_is_not_open() -> None:
    (found,) = running_gaps("energy", [day(0, 900, None, complete=False, partial=True)])
    assert (found.gap, found.open, found.partial) == (None, False, True)


def test_running_gaps_ends_on_the_period_total_over_random_weeks() -> None:
    rng = random.Random(400)
    for _ in range(300):
        days = [
            day(
                offset,
                rng.choice((None, rng.randrange(0, 6000))),
                rng.choice((None, rng.randrange(1, 4000))),
                complete=rng.random() < 0.5,
            )
            for offset in range(7)
        ]
        found = running_gaps("energy", days)
        sums = [item.cumulative for item in found if item.cumulative is not None]
        total = period_total("energy", days)
        if total.judgement is None:
            assert not sums
            continue
        assert len(sums) == total.counted
        assert sums[-1] == total.judgement.eaten - total.judgement.target
        assert sum(item.gap for item in found if item.gap is not None) == sums[-1]
        assert sum(item.open for item in found) == total.open_days
