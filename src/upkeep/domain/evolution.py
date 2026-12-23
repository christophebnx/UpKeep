"""The per-day evolution of one exercise's counted sets and numeric variables (P1, D-381 to
D-383): one series each, one point per local date, computed from stored facts and never stored.
Enum, bool and text fields are left out; a day without a value has no point, never 0."""

from __future__ import annotations

import operator
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from upkeep.domain import units
from upkeep.domain.indicators import LoggedSet, Point, Series, daily
from upkeep.domain.sessions import SessionField

SETS = "sets"
TOTAL_REPS = "total_reps"
BEST_REPS = "best_reps"
TOP_LOAD = "top_load"
TOTAL_DURATION = "total_duration"
TOTAL_DISTANCE = "total_distance"
CORE_SERIES: tuple[str, ...] = (SETS, TOTAL_REPS, BEST_REPS, TOP_LOAD, TOTAL_DURATION, TOTAL_DISTANCE)

# core series key → (quantity the exercise needs, value kind, set value, day combination)
_CORE: dict[str, tuple[str | None, str, Callable[[LoggedSet], int | None], Callable[[int, int], int]]] = {
    SETS: (None, units.INT, lambda item: 1, operator.add),
    TOTAL_REPS: ("reps", units.INT, lambda item: item.reps, operator.add),
    BEST_REPS: ("reps", units.INT, lambda item: item.reps, max),
    TOP_LOAD: ("weight", units.WEIGHT, lambda item: item.weight_g, max),
    TOTAL_DURATION: ("duration", units.DURATION, lambda item: item.duration_s, operator.add),
    TOTAL_DISTANCE: ("distance", units.DISTANCE, lambda item: item.distance_m, operator.add),
}


@dataclass(frozen=True)
class SettingFact:
    """One stored setting of a session row, in history order (session start, session id, row
    id); `local_date` is the session's local date `YYYY-MM-DD`."""

    session_id: int
    local_date: str
    variable_id: int
    value: int | str


def _core_series(counted: Sequence[LoggedSet], quantities: Collection[str]) -> list[Series]:
    return [
        Series(key, kind, daily(counted, value, combine))
        for key in CORE_SERIES
        for needed, kind, value, combine in (_CORE[key],)
        if needed is None or needed in quantities
    ]


def _set_points(
    counted: Sequence[LoggedSet], variable_id: int, set_values: Mapping[int, Mapping[int, int | str]]
) -> tuple[Point, ...]:
    def held(item: LoggedSet) -> int | None:
        found = set_values.get(item.set_id, {}).get(variable_id)
        return found if isinstance(found, int) else None

    return daily(counted, held, max)


def _setting_points(
    variable_id: int, facts: Sequence[SettingFact], session_ids: Collection[int]
) -> tuple[Point, ...]:
    """The value of the day's last row, among the sessions holding a counted set."""
    days = {
        fact.local_date: fact.value
        for fact in facts
        if fact.variable_id == variable_id and fact.session_id in session_ids
    }
    return tuple(Point(day, value) for day, value in sorted(days.items()) if isinstance(value, int))


def _variable_series(field: SessionField, points: tuple[Point, ...]) -> Series:
    return Series(field.name, field.kind.kind, points, scale=field.kind.scale, variable_id=field.variable_id)


def evolution_series(
    sets: Iterable[LoggedSet],
    quantities: Collection[str],
    measures: Sequence[SessionField],
    settings: Sequence[SessionField],
    set_values: Mapping[int, Mapping[int, int | str]],
    setting_facts: Sequence[SettingFact],
) -> tuple[Series, ...]:
    """The evolution series of an exercise (D-382, D-383), one point per local date, in the order
    `CORE_SERIES` then the variable fields in display order (measures, then settings); series
    without points are left out."""
    counted = [item for item in sets if item.counted]
    session_ids = {item.session_id for item in counted}
    found = _core_series(counted, quantities)
    for field in measures:
        if field.variable_id is not None and field.kind.numeric:
            found.append(_variable_series(field, _set_points(counted, field.variable_id, set_values)))
    for field in settings:
        if field.variable_id is not None and field.kind.numeric:
            points = _setting_points(field.variable_id, setting_facts, session_ids)
            found.append(_variable_series(field, points))
    return tuple(series for series in found if series.points)


def chosen(series: Sequence[Series], key: str | None) -> Series | None:
    """The series of `key`, else the first one; None when there is none (D-380)."""
    return next((item for item in series if item.key == key), series[0] if series else None)
