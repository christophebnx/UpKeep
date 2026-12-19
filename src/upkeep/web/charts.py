"""The chart JSON shared by the progress and body pages (D-068, D-113): labels « 03/11 »,
values in display units, tooltip texts ready, the axis scale and step, French texts. The pages
decide the axis, the unit and the series labels; `static/js/progress-chart.js` draws the result."""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from typing import Any

from upkeep.domain import units
from upkeep.domain.body import rounded_to_step
from upkeep.domain.indicators import Series
from upkeep.web.display import Display

SCALES = {
    units.WEIGHT: "decimal",
    units.DISTANCE: "decimal",
    units.DURATION: "duration",
    units.PERCENT: "decimal",
    units.LENGTH: "decimal",
}
"""Value kind of the main series → how the chart writes the axis ticks: decimals with the `fr`
locale, whole counts (`count`), or durations m:ss / h:mm:ss (`duration`)."""


def aligned(
    series: Sequence[Series], dates: Sequence[str] | None = None
) -> tuple[list[str], list[list[int | None]]]:
    """The dates (`dates` when given, else those of every series, ascending) and each series'
    canonical values on them."""
    days = (
        sorted({point.local_date for item in series for point in item.points})
        if dates is None
        else list(dates)
    )
    values = []
    for item in series:
        by_date = {point.local_date: point.value for point in item.points}
        values.append([by_date.get(day) for day in days])
    return days, values


def _series_json(
    label: str, item: Series, values: list[int | None], step: int, gaps: bool = False
) -> dict[str, Any]:
    """One chart series: its label, line or points, the axis numbers and the tooltip texts
    (« 102,5 », « 1:35 »: the unit stays in the JSON `tooltip`); `step` is the display step a
    derived series is rounded to (1: shown as stored)."""
    if step > 1:
        values = [None if value is None else rounded_to_step(value, step) for value in values]
    found: dict[str, Any] = {
        "label": label,
        "kind": item.kind,
        "values": [None if value is None else units.chart_number(item.unit_kind, value) for value in values],
        "texts": [None if value is None else units.column_number(item.unit_kind, value) for value in values],
    }
    if gaps:
        found["gaps"] = True
    return found


def _duration_step(series: Sequence[Series]) -> int | None:
    """The tick step of a duration axis in seconds, else None."""
    if series[0].unit_kind != units.DURATION:
        return None
    found = [point.value for item in series for point in item.points]
    return units.chart_duration_step(min(found), max(found))


def _titles(show: Display, dates: list[str]) -> list[str]:
    """Tooltip titles: the short date, the full date when the chart spans two years or more."""
    if dates[0][:4] == dates[-1][:4]:
        return [show.short_date(day) for day in dates]
    return [show.local_date(day) for day in dates]


def chart_json(
    show: Display,
    catalog: Any,
    series: Sequence[Series],
    *,
    axis_key: str,
    unit_key: str | None,
    label_of: Callable[[Series], str],
    step_of: Callable[[Series], int] = lambda item: 1,
    dates: Sequence[str] | None = None,
    gaps: Collection[str] = (),
) -> dict[str, Any]:
    """The chart's JSON: the axis text `axis_key`, the unit text `unit_key` (None for none), the
    series labelled by `label_of`, each rounded to the display step `step_of` gives (the one chart
    rounding of a derived series, the body trend); the scale and step come from the first series'
    value kind. N8: `dates` fixes the x axis (default: the union of the series' dates) and a series
    whose key is in `gaps` is marked `"gaps": true` (the line breaks on a missing value)."""
    if not series:
        return {
            "unit": "",
            "axis": "",
            "tooltip": "",
            "scale": "",
            "step": None,
            "titles": [],
            "labels": [],
            "series": [],
            "group": units.THOUSANDS_SEPARATOR,
            "decimal": units.DECIMAL_MARK,
        }
    unit = catalog.text(unit_key) if unit_key else ""
    tooltip = catalog.text("progress.chart_tooltip", label="{label}", value="{value}", unit=unit).rstrip()
    dates, values = aligned(series, dates)
    return {
        "group": units.THOUSANDS_SEPARATOR,
        "decimal": units.DECIMAL_MARK,
        "unit": unit,
        "axis": catalog.text(axis_key),
        "tooltip": tooltip,
        "scale": SCALES.get(series[0].unit_kind, "count"),
        "step": _duration_step(series),
        "titles": _titles(show, dates),
        "labels": [show.short_date(day) for day in dates],
        "series": [
            _series_json(label_of(item), item, item_values, step_of(item), item.key in gaps)
            for item, item_values in zip(series, values, strict=True)
        ],
    }
