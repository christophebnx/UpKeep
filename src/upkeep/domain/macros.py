"""Macro rules (N7, D-332, D-333): the four macros of the Macros page, eaten in percent of a target,
the week total over the « counted days », and the week of a day. Pure: values in, values out; the
judgement of a day is `domain.nutrition_plans.judge`, reused on the week's sums."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from upkeep.domain.foods import Amounts, Nutrients
from upkeep.domain.indicators import monday, rounded_ratio
from upkeep.domain.nutrition_plans import Judgement, judge

MACROS: tuple[str, ...] = ("energy", "protein", "carbohydrate", "fat")
"""The four macros of the page, in display order (all `TARGET` role in a plan)."""

WEEK_DAYS = 7


def percent_tenths(eaten: int, target: int) -> int:
    """`eaten` / `target` in tenths of a percent, half up (1 800 / 2 500 → 720). A target of 0 cannot
    exist (`check_value` refuses it): it is a programming error."""
    return _per(eaten, target, 1000)


def percent(eaten: int, target: int) -> int:
    """`eaten` / `target` in whole percent, half up (1 800 / 2 500 → 72): the chart texts."""
    return _per(eaten, target, 100)


def _per(eaten: int, target: int, scale: int) -> int:
    if target <= 0:
        raise ValueError("a target is positive")
    return rounded_ratio(eaten * scale, target)


def week_of(day: date) -> tuple[date, ...]:
    """The seven dates, Monday to Sunday, of `day`'s ISO week (`day` is a local date, D-065)."""
    first = monday(day)
    return tuple(first + timedelta(days=offset) for offset in range(WEEK_DAYS))


@dataclass(frozen=True)
class DayMacros:
    """One day for the page: what was eaten (None when the day has no entry: empty, not zero),
    whether the day is marked complete, and the judgement of each nutrient with a target."""

    local_date: date
    eaten: Amounts | None
    complete: bool
    judgements: Mapping[str, Judgement]


@dataclass(frozen=True)
class WeekTotal:
    """One macro over a week: `judgement` of the sums over the counted days (None when no day is
    counted), `eaten_only` (the eaten sum when no day is counted but some have entries), `partial`,
    how many days counted, how many of those are not marked complete, and the days left out."""

    key: str
    judgement: Judgement | None
    eaten_only: int | None
    partial: bool
    counted: int
    open_days: int
    without_entries: tuple[date, ...]
    without_target: tuple[date, ...]


def _counted(key: str, day: DayMacros) -> bool:
    return day.eaten is not None and key in day.judgements


def _sum_judgement(key: str, counted: Sequence[DayMacros]) -> Judgement:
    """The one judgement rule on the sums of the counted days' targets and eaten amounts."""
    target = sum(day.judgements[key].target for day in counted)
    eaten = sum(day.judgements[key].eaten for day in counted)
    unknown = frozenset([key]) if any(day.judgements[key].partial for day in counted) else frozenset()
    (found,) = judge(Nutrients.from_mapping({key: target}), Amounts({key: eaten}, unknown))
    return found


def week_total(key: str, days: Sequence[DayMacros]) -> WeekTotal:
    """The week total of macro `key` (D-332): the sums run over the counted days only (an entry and a
    target for `key` that day); the others are named, not summed."""
    counted = [day for day in days if _counted(key, day)]
    with_entries = [day for day in days if day.eaten is not None]
    without_entries = tuple(day.local_date for day in days if day.eaten is None)
    without_target = tuple(day.local_date for day in with_entries if key not in day.judgements)
    open_days = sum(1 for day in counted if not day.complete)
    if counted:
        found = _sum_judgement(key, counted)
        return WeekTotal(
            key, found, None, found.partial, len(counted), open_days, without_entries, without_target
        )
    eaten = None
    partial = False
    if with_entries:
        amounts = [day.eaten for day in with_entries if day.eaten is not None]
        eaten = sum(item.values[key] for item in amounts)
        partial = any(key in item.incomplete for item in amounts)
    return WeekTotal(key, None, eaten, partial, 0, 0, without_entries, without_target)
