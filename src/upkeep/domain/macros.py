"""Macro rules (N7, D-332, D-333): the four macros of the Macros page, eaten in percent of a target,
the total over the « counted days » of any period (week or month) and its daily average, the week
and month calendars, the week of a day, each day's gap to a target with its running sum (N11), and what is
eaten of the whole week's plan (N12), and the same gap against the maintenance level (N13).
Pure: values in, values out; the judgement of a day is `domain.nutrition_plans.judge`, reused on
the period's sums."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from upkeep.domain.energy import balance
from upkeep.domain.foods import Amounts, Nutrients
from upkeep.domain.indicators import monday, rounded_ratio
from upkeep.domain.nutrition_plans import Judgement, judge

MACROS: tuple[str, ...] = ("energy", "protein", "carbohydrate", "fat")
"""The four macros of the page, in display order (all `TARGET` role in a plan)."""

WEEK_DAYS = 7

TARGET = "target"
MAINTENANCE = "maintenance"
REFERENCES: tuple[str, ...] = (TARGET, MAINTENANCE)
"""What a day's gap is measured against: the plan's target, or the maintenance level (N13)."""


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


def week_fits(monday: date) -> bool:
    """True when the week starting on `monday` ends inside the calendar (on or before `date.max`)."""
    return (date.max - monday).days >= WEEK_DAYS - 1


def week_of(day: date) -> tuple[date, ...]:
    """The seven dates, Monday to Sunday, of `day`'s ISO week (`day` is a local date, D-065)."""
    first = monday(day)
    return tuple(first + timedelta(days=offset) for offset in range(WEEK_DAYS))


@dataclass(frozen=True)
class DayMacros:
    """One day for the page: what was eaten (None when the day has no entry: empty, not zero),
    whether the day is marked complete, the judgement of each nutrient with a target, and the day's
    estimated expenditure in kcal, its maintenance level (None without a basal, D-420)."""

    local_date: date
    eaten: Amounts | None
    complete: bool
    judgements: Mapping[str, Judgement]
    expenditure: int | None = None


@dataclass(frozen=True)
class PeriodTotal:
    """One macro over a period (D-372): `judgement` of the sums over the counted days (None when no day is
    counted), `eaten_only` (the eaten sum when no day is counted but some have entries), `partial`,
    how many days counted, how many of those are not marked complete, the days with an entry
    (`entry_days`) and the days left out."""

    key: str
    judgement: Judgement | None
    eaten_only: int | None
    partial: bool
    counted: int
    open_days: int
    without_entries: tuple[date, ...]
    without_target: tuple[date, ...]
    entry_days: int


def _counted(key: str, day: DayMacros) -> bool:
    return day.eaten is not None and key in day.judgements


def _sum_judgement(key: str, counted: Sequence[DayMacros]) -> Judgement:
    """The one judgement rule on the sums of the counted days' targets and eaten amounts."""
    target = sum(day.judgements[key].target for day in counted)
    eaten = sum(day.judgements[key].eaten for day in counted)
    unknown = frozenset([key]) if any(day.judgements[key].partial for day in counted) else frozenset()
    (found,) = judge(Nutrients.from_mapping({key: target}), Amounts({key: eaten}, unknown))
    return found


def period_total(key: str, days: Sequence[DayMacros]) -> PeriodTotal:
    """The total of macro `key` over any period (D-332, D-372): the sums run over the counted days
    only (an entry and a target for `key` that day); the others are named, not summed."""
    counted = [day for day in days if _counted(key, day)]
    with_entries = [day for day in days if day.eaten is not None]
    without_entries = tuple(day.local_date for day in days if day.eaten is None)
    without_target = tuple(day.local_date for day in with_entries if key not in day.judgements)
    open_days = sum(1 for day in counted if not day.complete)
    entry_days = len(with_entries)
    if counted:
        found = _sum_judgement(key, counted)
        return PeriodTotal(
            key,
            found,
            None,
            found.partial,
            len(counted),
            open_days,
            without_entries,
            without_target,
            entry_days,
        )
    eaten = None
    partial = False
    if with_entries:
        amounts = [day.eaten for day in with_entries if day.eaten is not None]
        eaten = sum(item.values[key] for item in amounts)
        partial = any(key in item.incomplete for item in amounts)
    return PeriodTotal(key, None, eaten, partial, 0, 0, without_entries, without_target, entry_days)


@dataclass(frozen=True)
class DailyAverage:
    """The per-day average of a `PeriodTotal` (D-372): `judgement` over the counted days, or
    `eaten_only` over the days with an entry when no day is counted; `days` is the divisor."""

    key: str
    judgement: Judgement | None
    eaten_only: int | None
    partial: bool
    days: int


def daily_average(total: PeriodTotal) -> DailyAverage | None:
    """The average per day of `total`, half up once from the exact sums; None without any entry."""
    if total.judgement is not None:
        key = total.key
        eaten = rounded_ratio(total.judgement.eaten, total.counted)
        target = rounded_ratio(total.judgement.target, total.counted)
        unknown = frozenset([key]) if total.partial else frozenset()
        (found,) = judge(Nutrients.from_mapping({key: target}), Amounts({key: eaten}, unknown))
        return DailyAverage(key, found, None, total.partial, total.counted)
    if total.eaten_only is not None and total.entry_days:
        average = rounded_ratio(total.eaten_only, total.entry_days)
        return DailyAverage(total.key, None, average, total.partial, total.entry_days)
    return None


@dataclass(frozen=True)
class DayGap:
    """One day of a period against its reference for one macro (D-401, D-422): `gap` is eaten minus
    the reference when the day counts, else None; `cumulative` the running sum of the counted gaps up
    to it (None on an uncounted day); `open` a counted day not marked complete; `partial` when the key
    is incomplete that day."""

    local_date: date
    gap: int | None
    cumulative: int | None
    open: bool
    partial: bool


def _reference_gap(key: str, day: DayMacros, reference: str) -> int | None:
    """Eaten minus the reference for a counted day, else None. A target counts with an entry and a
    target for `key` (D-332); maintenance with an entry and an expenditure (D-422)."""
    if day.eaten is None:
        return None
    if reference == MAINTENANCE:
        return balance(day.eaten.values[key], day.expenditure)
    if not _counted(key, day):
        return None
    judged = day.judgements[key]
    return judged.eaten - judged.target


def running_gaps(key: str, days: Sequence[DayMacros], reference: str = TARGET) -> tuple[DayGap, ...]:
    """Each day's gap (positive above the reference) and the running sum from the first day, over the
    counted days only. An uncounted day has neither, and the sum continues unchanged after it.
    Maintenance exists for energy only (`ValueError` otherwise, D-420)."""
    if reference not in REFERENCES or (reference == MAINTENANCE and key != "energy"):
        raise ValueError(f"no {reference} reference for {key}")
    found: list[DayGap] = []
    running = 0
    for day in days:
        gap = _reference_gap(key, day, reference)
        cumulative = None
        if gap is not None:
            running += gap
            cumulative = running
        partial = day.eaten is not None and key in day.eaten.incomplete
        opened = gap is not None and not day.complete
        found.append(DayGap(day.local_date, gap, cumulative, opened, partial))
    return tuple(found)


@dataclass(frozen=True)
class MaintenanceTotal:
    """The energy balance of a period against maintenance (D-422): `balance` the sum of the counted
    days' gaps and `average` that sum per counted day (both None when no day counts), how many days
    counted, how many of those are open, whether one is partial, the days without an entry and the
    days with an entry but no expenditure."""

    balance: int | None
    average: int | None
    counted: int
    open_days: int
    partial: bool
    without_entries: tuple[date, ...]
    without_expenditure: tuple[date, ...]


def maintenance_total(days: Sequence[DayMacros]) -> MaintenanceTotal:
    """Built from `running_gaps`: the balance is its last running sum, never a second one."""
    counted = [found for found in running_gaps("energy", days, MAINTENANCE) if found.gap is not None]
    total = counted[-1].cumulative if counted else None
    return MaintenanceTotal(
        total,
        None if total is None else rounded_ratio(total, len(counted)),
        len(counted),
        sum(1 for found in counted if found.open),
        any(found.partial for found in counted),
        tuple(day.local_date for day in days if day.eaten is None),
        tuple(day.local_date for day in days if day.eaten is not None and day.expenditure is None),
    )


@dataclass(frozen=True)
class WeekMaintenance:
    """The maintenance of the days a week's energy target covers (D-427): `expenditure` their sum,
    None when there is no such day or one of them has no expenditure (then named)."""

    expenditure: int | None
    planned_days: int
    without_expenditure: tuple[date, ...]


def week_maintenance(days: Sequence[DayMacros]) -> WeekMaintenance:
    """Over the days with an energy judgement, the days `week_progress` sums (D-410)."""
    planned = [day for day in days if "energy" in day.judgements]
    known = [day.expenditure for day in planned if day.expenditure is not None]
    without = tuple(day.local_date for day in planned if day.expenditure is None)
    total = sum(known) if planned and not without else None
    return WeekMaintenance(total, len(planned), without)


@dataclass(frozen=True)
class WeekProgress:
    """One macro over a week against the whole week's plan (D-410 to D-412): `judgement` of the sums
    over every day with a target for `key` (None when no day has one), `expected` the target of the
    ended days (None when `today` is not in the period), the days with a target and those without."""

    key: str
    judgement: Judgement | None
    expected: int | None
    planned_days: int
    without_target: tuple[date, ...]


def week_progress(key: str, days: Sequence[DayMacros], today: date) -> WeekProgress:
    """Eaten so far against the sum of the targets of every day of `days` that has one for `key`
    (past, today and future; a day without entries adds its target and eats 0). A day ends before
    `today`, or on `today` once marked complete; `expected` sums the ended days' targets."""
    planned = [day for day in days if key in day.judgements]
    expected = None
    if any(day.local_date == today for day in days):
        expected = sum(
            day.judgements[key].target
            for day in planned
            if day.local_date < today or (day.local_date == today and day.complete)
        )
    return WeekProgress(
        key,
        _sum_judgement(key, planned) if planned else None,
        expected,
        len(planned),
        tuple(day.local_date for day in days if key not in day.judgements),
    )


@dataclass(frozen=True)
class PlanCoverage:
    """Which days of a week the plan covers: the number with a target for at least one of `MACROS`
    and the dates without any."""

    planned_days: int
    without_target: tuple[date, ...]


def plan_coverage(days: Sequence[DayMacros]) -> PlanCoverage:
    """A day is covered when it has a target for at least one macro."""
    without = tuple(day.local_date for day in days if not any(key in day.judgements for key in MACROS))
    return PlanCoverage(len(days) - len(without), without)


def month_of(first: date) -> tuple[date, ...]:
    """Every date of the month of `first` (a local date, D-065), without overflow at 9999-12."""
    day = first.replace(day=1)
    found = []
    while day.month == first.month:
        found.append(day)
        if day == date.max:
            break
        day += timedelta(days=1)
    return tuple(found)


def month_weeks(first: date) -> tuple[tuple[date | None, ...], ...]:
    """The month of `first` as rows of seven, Monday first; None for the neighbouring months' days."""
    days = month_of(first)
    lead = days[0].weekday()
    cells: list[date | None] = [None] * lead + list(days)
    cells += [None] * (-len(cells) % WEEK_DAYS)
    return tuple(tuple(cells[start : start + WEEK_DAYS]) for start in range(0, len(cells), WEEK_DAYS))


def period_anchor(days: Sequence[date], today: date) -> date:
    """`today` when it lies in the period `days`, else the period's first day (D-371)."""
    return today if today in days else days[0]
