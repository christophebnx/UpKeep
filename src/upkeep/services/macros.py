"""Macro page operations (N7, D-330 to D-335): one day and one Monday-to-Sunday week of the four
macros, eaten against what the plan allows. Each call reads in one `db.read_transaction` through
`nutrition_days.nutrition_days_in` (the composition G1 shares), nothing written, nothing stored
(invariant 9)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.engine import Engine

from upkeep.domain.energy import DayEnergy
from upkeep.domain.macros import (
    MACROS,
    WEEK_DAYS,
    DayMacros,
    PeriodTotal,
    month_of,
    month_weeks,
    period_total,
    week_fits,
    week_of,
)
from upkeep.services.nutrition_days import NutritionDay, nutrition_day, nutrition_days_in
from upkeep.services.nutrition_plans import PlanView
from upkeep.storage import db


@dataclass(frozen=True)
class MacrosDay:
    """One day: its macros, the plan covering it, its energy and the neighbouring days (None at the
    ends of the calendar)."""

    day: DayMacros
    plan: PlanView | None
    energy: DayEnergy
    previous: date | None
    next: date | None


@dataclass(frozen=True)
class MacrosWeek:
    """A Monday-to-Sunday week: its seven days, the total of each macro and the neighbouring Mondays."""

    monday: date
    days: tuple[DayMacros, ...]
    totals: Mapping[str, PeriodTotal]
    previous_monday: date | None
    next_monday: date | None


@dataclass(frozen=True)
class MacrosMonth:
    """A calendar month: its days, the grid (rows of seven, None outside the month), the total of each
    macro and the neighbouring months' first days (None at the ends of the calendar)."""

    first: date
    days: tuple[DayMacros, ...]
    weeks: tuple[tuple[DayMacros | None, ...], ...]
    totals: Mapping[str, PeriodTotal]
    previous_month: date | None
    next_month: date | None


def macros_of(found: NutritionDay) -> DayMacros:
    """A judged nutrition day as the page reads it: `eaten` is None without an entry."""
    eaten = found.totals.amounts if found.totals.entry_count else None
    judged = {judgement.key: judgement for judgement in found.judgements}
    return DayMacros(found.local_date, eaten, found.totals.complete, judged, found.energy.expenditure)


def day_macros(engine: Engine, user_id: int, local_date: date) -> MacrosDay:
    """The macros of one day (neighbours None at `date.min` / `date.max`)."""
    found = nutrition_day(engine, user_id, local_date)
    previous = None if local_date == date.min else local_date - timedelta(days=1)
    following = None if local_date == date.max else local_date + timedelta(days=1)
    return MacrosDay(macros_of(found), found.plan, found.energy, previous, following)


def _period(
    engine: Engine, user_id: int, first: date, last: date
) -> tuple[tuple[DayMacros, ...], dict[str, PeriodTotal]]:
    """The days `first` to `last` read in one snapshot, and the total of each macro over them."""
    with db.read_transaction(engine) as connection:
        found = nutrition_days_in(connection, user_id, first, last)
    days = tuple(macros_of(found[day]) for day in sorted(found))
    return days, {key: period_total(key, days) for key in MACROS}


def week_macros(engine: Engine, user_id: int, monday: date) -> MacrosWeek:
    """The week starting `monday` (a Monday: `ValueError` otherwise, the route redirects first;
    `OverflowError` when the week would end past the calendar)."""
    if monday.weekday() != 0:
        raise ValueError("a week starts on a Monday")
    days, totals = _period(engine, user_id, monday, week_of(monday)[-1])
    previous = None if monday == date.min else monday - timedelta(days=WEEK_DAYS)
    following = None
    if (date.max - monday).days >= WEEK_DAYS and week_fits(monday + timedelta(days=WEEK_DAYS)):
        following = monday + timedelta(days=WEEK_DAYS)
    return MacrosWeek(monday, days, totals, previous, following)


def month_macros(engine: Engine, user_id: int, first: date) -> MacrosMonth:
    """The month starting `first` (the 1st: `ValueError` otherwise). Only the month's own days are
    read; the blank cells of the grid stay None."""
    if first.day != 1:
        raise ValueError("a month starts on the 1st")
    dates = month_of(first)
    days, totals = _period(engine, user_id, dates[0], dates[-1])
    by_date = {day.local_date: day for day in days}
    weeks = tuple(
        tuple(None if cell is None else by_date[cell] for cell in row) for row in month_weeks(first)
    )
    previous = (
        None
        if first.year == date.min.year and first.month == 1
        else (first - timedelta(days=1)).replace(day=1)
    )
    following = None if dates[-1] == date.max else dates[-1] + timedelta(days=1)
    return MacrosMonth(first, days, weeks, totals, previous, following)
