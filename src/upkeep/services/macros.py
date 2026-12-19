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
from upkeep.domain.macros import MACROS, WEEK_DAYS, DayMacros, WeekTotal, week_of, week_total
from upkeep.services.nutrition_days import NutritionDay, nutrition_days_in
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
    totals: Mapping[str, WeekTotal]
    previous_monday: date | None
    next_monday: date | None


def macros_of(found: NutritionDay) -> DayMacros:
    """A judged nutrition day as the page reads it: `eaten` is None without an entry."""
    eaten = found.totals.amounts if found.totals.entry_count else None
    judged = {judgement.key: judgement for judgement in found.judgements}
    return DayMacros(found.local_date, eaten, found.totals.complete, judged)


def day_macros(engine: Engine, user_id: int, local_date: date) -> MacrosDay:
    """The macros of one day (neighbours None at `date.min` / `date.max`)."""
    with db.read_transaction(engine) as connection:
        found = nutrition_days_in(connection, user_id, local_date, local_date)[local_date]
    previous = None if local_date == date.min else local_date - timedelta(days=1)
    following = None if local_date == date.max else local_date + timedelta(days=1)
    return MacrosDay(macros_of(found), found.plan, found.energy, previous, following)


def _fits(first_monday: date) -> bool:
    """True when the week starting `first_monday` ends before the calendar does."""
    return (date.max - first_monday).days >= WEEK_DAYS - 1


def week_macros(engine: Engine, user_id: int, monday: date) -> MacrosWeek:
    """The week starting `monday` (a Monday: `ValueError` otherwise, the route redirects first;
    `OverflowError` when the week would end past the calendar)."""
    if monday.weekday() != 0:
        raise ValueError("a week starts on a Monday")
    last = week_of(monday)[-1]
    with db.read_transaction(engine) as connection:
        found = nutrition_days_in(connection, user_id, monday, last)
    days = tuple(macros_of(found[day]) for day in sorted(found))
    totals = {key: week_total(key, days) for key in MACROS}
    previous = None if monday == date.min else monday - timedelta(days=WEEK_DAYS)
    following = monday + timedelta(days=WEEK_DAYS) if monday <= date.max - timedelta(days=WEEK_DAYS) else None
    if following is not None and not _fits(following):
        following = None
    return MacrosWeek(monday, days, totals, previous, following)
