"""Macro pages (docs/ui-spec.md "N7 — Macros"; D-330 to D-335): the four macros eaten against what
the plan allows, for one day and for a Monday-to-Sunday week (with its energy balance against the
target, N11, D-400, and what is eaten of its plan, N12), each also against the maintenance level
(N13), and the chart JSON they draw. Read
only and thin: request → `services.macros` → page or JSON. An invalid date is a 404; a week date
that is not a Monday redirects to its Monday."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from upkeep.domain import foods, units
from upkeep.domain.energy import balance
from upkeep.domain.indicators import monday as monday_of
from upkeep.domain.macros import (
    MACROS,
    MAINTENANCE,
    TARGET,
    DayMacros,
    WeekMaintenance,
    WeekProgress,
    daily_average,
    maintenance_total,
    percent,
    percent_tenths,
    plan_coverage,
    running_gaps,
    week_maintenance,
    week_progress,
)
from upkeep.domain.nutrition_plans import Judgement
from upkeep.domain.timestamps import parse_day
from upkeep.services import macros as service
from upkeep.services.macros import MacrosDay, MacrosWeek
from upkeep.web import requests
from upkeep.web.auth import device_user
from upkeep.web.charts import CategorySeries, category_json
from upkeep.web.display import Display
from upkeep.web.rendering import render

router = APIRouter()

BASE = "/macros"
WEEK = f"{BASE}/semaine"
FULL = 1000
"""100 % in tenths of a percent: where the target marker sits on the day chart."""
REFERENCE_PARAMS = {"cible": TARGET, "maintenance": MAINTENANCE}
"""The `?reference=` values of the week balance (French URL) and the references they name."""


def _show(request: Request) -> Display:
    return Display(request.app.state.catalog)


def _day(text: str) -> date:
    found = parse_day(text)
    if found is None:
        raise HTTPException(status_code=404)
    return found


def _monday(text: str) -> date:
    """The Monday of a week path value; another day is a 404 (JSON routes) and anything invalid too."""
    found = _day(text)
    if found.weekday() != 0:
        raise HTTPException(status_code=404)
    return found


def _week(request: Request, monday: date) -> MacrosWeek:
    try:
        return service.week_macros(requests.engine(request), device_user(request), monday)
    except OverflowError:
        raise HTTPException(status_code=404) from None


def _day_view(request: Request, local_date: date) -> MacrosDay:
    return service.day_macros(requests.engine(request), device_user(request), local_date)


# --- pages


def _day_maintenance(view: MacrosDay) -> tuple[Judgement, int] | None:
    """The energy judgement and the maintenance the day chart marks: it needs a target, an entry and
    an expenditure (D-424)."""
    judged = view.day.judgements.get("energy")
    if judged is None or view.day.eaten is None or view.day.expenditure is None:
        return None
    return judged, view.day.expenditure


def _day_page(request: Request, local_date: date) -> HTMLResponse:
    view = _day_view(request, local_date)
    today = requests.today(request)
    show = _show(request)
    eaten = view.day.eaten
    maintenance = view.day.expenditure
    context: dict[str, Any] = {
        "page": view,
        "maintenance": maintenance,
        "maintenance_balance": None if eaten is None else balance(eaten.values["energy"], maintenance),
        "marked": _day_maintenance(view) is not None,
        "local_date": local_date,
        "is_today": local_date == today,
        "macros": MACROS,
        "monday": monday_of(local_date),
        "has_chart": view.plan is not None and view.day.eaten is not None,
        "page_title": show.day_title(local_date),
        "title_key": "macros.title",
    }
    return render(request, "macros_day.html", context)


def _draws(week: MacrosWeek, key: str) -> bool:
    """True when the week chart of `key` has something to draw: a bar above zero or a target."""
    bars = any(day.eaten is not None and day.eaten.values[key] > 0 for day in week.days)
    return bars or any(key in day.judgements for day in week.days)


def _balance_context(week: MacrosWeek, reference: str | None) -> dict[str, Any]:
    """The « Bilan de la semaine » section: both energy totals, and the day rows of the one reference
    drawn: the requested one when it has a counted day, else the first that has one (D-426)."""
    total = week.totals["energy"]
    maintenance = maintenance_total(week.days)
    counted = {TARGET: total.counted, MAINTENANCE: maintenance.counted}
    offered = [key for key, count in counted.items() if count]
    wanted = REFERENCE_PARAMS.get(reference or "")
    shown = wanted if wanted in offered else next(iter(offered), None)
    known = any(day.expenditure is not None for day in week.days)
    return {
        "total": total,
        "average": daily_average(total),
        "maintenance": maintenance,
        "known": known,
        "compared": known or bool(maintenance.without_expenditure),
        "offered": offered,
        "shown": shown,
        "open_days": maintenance.open_days if shown == MAINTENANCE else total.open_days,
        "rows": list(zip(week.days, running_gaps("energy", week.days, shown or TARGET), strict=True)),
    }


def _week_progress(week: MacrosWeek, today: date) -> list[WeekProgress]:
    return [week_progress(key, week.days, today) for key in MACROS]


def _progress_row(found: WeekProgress) -> dict[str, Any]:
    """One macro of « Avancement de la semaine » with its whole percents (None without target)."""
    judged = found.judgement
    share = expected_share = None
    if judged is not None:
        share = percent(judged.eaten, judged.target)
        if found.expected is not None:
            expected_share = percent(found.expected, judged.target)
    return {"progress": found, "percent": share, "expected_percent": expected_share}


def _maintenance_progress(found: WeekMaintenance, judged: Judgement) -> dict[str, Any]:
    """The week's maintenance beside its energy target: the whole percents eaten of it and it is of
    the target (both None when a planned day has no expenditure)."""
    share = target_share = None
    if found.expenditure is not None:
        share = percent(judged.eaten, found.expenditure)
        target_share = percent(found.expenditure, judged.target)
    return {"week": found, "percent": share, "target_percent": target_share}


def _progress_context(week: MacrosWeek, today: date) -> dict[str, Any]:
    """The « Avancement de la semaine » section: the rows and what their targets count."""
    found = _week_progress(week, today)
    coverage = plan_coverage(week.days)
    energy = next((item.judgement for item in found if item.key == "energy"), None)
    return {
        "maintenance": None if energy is None else _maintenance_progress(week_maintenance(week.days), energy),
        "rows": [_progress_row(item) for item in found],
        "planned_days": coverage.planned_days,
        "without_target": coverage.without_target,
        "energy_planned": energy is not None,
        "marked": any(item.expected for item in found),
        "drawn": any(item.judgement is not None for item in found),
    }


def _week_section(week: MacrosWeek, key: str) -> dict[str, Any]:
    """One macro's section of the week page; energy also carries its maintenance rows when a day has
    an expenditure (D-425)."""
    has_data = any(day.eaten is not None or key in day.judgements for day in week.days)
    rows = None
    if key == "energy" and any(day.expenditure is not None for day in week.days):
        rows = list(zip(week.days, running_gaps(key, week.days, MAINTENANCE), strict=True))
    return {
        "key": key,
        "total": week.totals[key],
        "data": has_data,
        "chart": has_data and (rows is not None or _draws(week, key)),
        "targeted": any(key in day.judgements for day in week.days),
        "maintenance": rows,
    }


def _week_context(request: Request, week: MacrosWeek) -> dict[str, Any]:
    sections = [_week_section(week, key) for key in MACROS]
    summary = _balance_context(week, request.query_params.get("reference"))
    today = requests.today(request)
    progress = _progress_context(week, today)
    any_week_chart = any(item["chart"] for item in sections)
    return {
        "week": week,
        "balance": summary,
        "progress": progress,
        "sections": sections,
        "last_day": week.days[-1].local_date,
        "is_this_week": week.monday == monday_of(today),
        "any_chart": summary["shown"] is not None or progress["drawn"] or any_week_chart,
        "any_data": any(item["data"] for item in sections),
        "title_key": "macros.title",
    }


@router.get(BASE, response_class=HTMLResponse)
def today_page(request: Request) -> HTMLResponse:
    """Today's macros."""
    return _day_page(request, requests.today(request))


@router.get(WEEK, response_class=HTMLResponse)
def this_week_page(request: Request) -> HTMLResponse:
    """This week's macros (the week of today's local date)."""
    week = _week(request, monday_of(requests.today(request)))
    return render(request, "macros_week.html", _week_context(request, week))


@router.get(WEEK + "/{day_text}", response_class=HTMLResponse)
def week_page(request: Request, day_text: str) -> Response:
    """A week's macros; a date that is not its Monday goes to the Monday (303)."""
    found = _day(day_text)
    first = monday_of(found)
    if first != found:
        return RedirectResponse(f"{WEEK}/{first.isoformat()}", status_code=303)
    return render(request, "macros_week.html", _week_context(request, _week(request, first)))


@router.get(BASE + "/{day_text}", response_class=HTMLResponse)
def day_page(request: Request, day_text: str) -> HTMLResponse:
    """The macros of one day."""
    return _day_page(request, _day(day_text))


# --- chart JSON


def _percent_text(show: Display, request: Request, judged: Judgement, text_key: str) -> str:
    whole = percent(judged.eaten, judged.target)
    return requests.text(request, text_key, progress=show.plan_progress(judged), percent=whole)


def _percent_series(
    request: Request,
    show: Display,
    judged: Mapping[str, Judgement | None],
    text_key: str,
    *,
    eaten: bool = True,
) -> tuple[list[int | None], list[str | None], list[int | None]]:
    """Per macro, the bar (eaten / target in percent), its text and the 100 % marker; None without a
    target, and no bar at all when `eaten` is False (a day without entries)."""
    bars: list[int | None] = []
    texts: list[str | None] = []
    marks: list[int | None] = []
    for key in MACROS:
        found = judged.get(key)
        marks.append(None if found is None else FULL)
        if found is None or not eaten:
            bars.append(None)
            texts.append(None)
        else:
            bars.append(percent_tenths(found.eaten, found.target))
            texts.append(_percent_text(show, request, found, text_key))
    return bars, texts, marks


def _percent_chart(request: Request, show: Display, series: tuple[CategorySeries, ...]) -> dict[str, Any]:
    """Horizontal bars, one per macro, on a percent of target axis (D-333, D-414)."""
    labels = [show.plan_label(key) for key in MACROS]
    return category_json(
        request.app.state.catalog,
        labels=labels,
        titles=labels,
        series=series,
        axis_key="macros.chart.percent_axis",
        unit_key=None,
        horizontal=True,
    )


def _slots(
    request: Request,
    eaten: CategorySeries,
    target: CategorySeries | None,
    expected: CategorySeries | None,
    maintenance: CategorySeries | None,
) -> tuple[CategorySeries, ...]:
    """The series in their slots (D-428): eaten 0, target 1, « Prévu à ce jour » 2, maintenance 3.
    With maintenance, a missing one before it is all null, so it is always the fourth series."""
    if maintenance is None:
        return tuple(item for item in (eaten, target, expected) if item is not None)

    def blank(label_key: str, kind: str) -> CategorySeries:
        label = requests.text(request, label_key)
        return CategorySeries(label, kind, eaten.unit_kind, [None] * len(eaten.values))

    return (
        eaten,
        target or blank("macros.chart.target", "target"),
        expected or blank("macros.progress.expected", "points"),
        maintenance,
    )


def _energy_points(
    request: Request, unit_kind: str, values: list[int | None], texts: list[str | None]
) -> CategorySeries:
    label = requests.text(request, "macros.maintenance.label")
    return CategorySeries(label, "points", unit_kind, values, texts)


def _on_energy_row(value: int | str) -> list[Any]:
    """A per-macro list holding `value` on the energy row only."""
    return [value if key == "energy" else None for key in MACROS]


def _day_marker(request: Request, show: Display, view: MacrosDay) -> CategorySeries | None:
    found = _day_maintenance(view)
    if found is None:
        return None
    judged, maintenance = found
    text = requests.text(
        request,
        "macros.maintenance.chart_text",
        eaten=judged.eaten,
        maintenance=show.kcal(maintenance),
        percent=percent(judged.eaten, maintenance),
    )
    values = _on_energy_row(percent_tenths(maintenance, judged.target))
    return _energy_points(request, units.PERCENT, values, _on_energy_row(text))


def day_chart(request: Request, view: MacrosDay) -> dict[str, Any]:
    """The day chart: one bar per macro at eaten / target in percent, a marker at 100 % where
    there is a target and one at the maintenance on the energy row (D-424); the texts carry the
    absolute numbers (D-333)."""
    show = _show(request)
    day = view.day
    bars, texts, marks = _percent_series(
        request, show, day.judgements, "macros.chart.text", eaten=day.eaten is not None
    )
    eaten = CategorySeries(requests.text(request, "macros.chart.eaten"), "bars", units.PERCENT, bars, texts)
    target = CategorySeries(requests.text(request, "macros.chart.target"), "target", units.PERCENT, marks)
    series = _slots(request, eaten, target, None, _day_marker(request, show, view))
    return _percent_chart(request, show, series)


def _expected_series(request: Request, show: Display, found: list[WeekProgress]) -> CategorySeries | None:
    """The « Prévu à ce jour » points (D-412); None when no ended day has a target."""
    values: list[int | None] = []
    texts: list[str | None] = []
    for item in found:
        if item.judgement is None or not item.expected:
            values.append(None)
            texts.append(None)
            continue
        target = item.judgement.target
        values.append(percent_tenths(item.expected, target))
        texts.append(
            requests.text(
                request,
                "macros.progress.expected_text",
                value=show.nutrient(item.key, item.expected),
                percent=percent(item.expected, target),
            )
        )
    if all(value is None for value in values):
        return None
    label = requests.text(request, "macros.progress.expected")
    return CategorySeries(label, "points", units.PERCENT, values, texts)


def _week_marker(
    request: Request, show: Display, week: MacrosWeek, target: Judgement | None
) -> CategorySeries | None:
    """The week's maintenance against its energy target (D-427); None without either."""
    if target is None:
        return None
    maintenance = week_maintenance(week.days)
    total = maintenance.expenditure
    if total is None:
        return None
    shares = _maintenance_progress(maintenance, target)
    text = requests.text(
        request,
        "macros.maintenance.week_text",
        kcal=show.kcal(total),
        percent=shares["target_percent"],
    )
    values = _on_energy_row(percent_tenths(total, target.target))
    return _energy_points(request, units.PERCENT, values, _on_energy_row(text))


def progress_chart(request: Request, week: MacrosWeek, today: date) -> dict[str, Any]:
    """The week progress chart: per macro, eaten in percent of the whole week's plan, a marker at
    100 %, on the current week the ended days' share (D-413, D-414), and the week's maintenance on
    the energy row (D-427)."""
    show = _show(request)
    found = _week_progress(week, today)
    judged = {item.key: item.judgement for item in found}
    bars, texts, marks = _percent_series(request, show, judged, "macros.progress.text")
    eaten = CategorySeries(requests.text(request, "macros.chart.eaten"), "bars", units.PERCENT, bars, texts)
    target = CategorySeries(requests.text(request, "macros.progress.target"), "target", units.PERCENT, marks)
    expected = _expected_series(request, show, found)
    series = _slots(request, eaten, target, expected, _week_marker(request, show, week, judged.get("energy")))
    return _percent_chart(request, show, series)


def _week_titles(request: Request, show: Display, days: tuple[DayMacros, ...]) -> list[str]:
    titles = []
    for day in days:
        title = show.macro_day_label(day.local_date.isoformat())
        if day.eaten is not None and not day.complete:
            title = requests.text(request, "macros.chart.open_title", date=title)
        titles.append(title)
    return titles


def _week_labels(request: Request, show: Display, days: tuple[DayMacros, ...]) -> list[str]:
    return [
        requests.text(request, "macros.chart.axis_day", weekday=show.weekday(day.local_date.isoformat()))
        for day in days
    ]


def _day_points(request: Request, show: Display, week: MacrosWeek) -> CategorySeries | None:
    """A maintenance point per day with an expenditure (D-425); None when no day has one."""
    values = [day.expenditure for day in week.days]
    if all(value is None for value in values):
        return None
    texts = [None if value is None else show.kcal(value) for value in values]
    return _energy_points(request, units.ENERGY, values, texts)


def week_chart(request: Request, week: MacrosWeek, key: str) -> dict[str, Any]:
    """The week chart of macro `key`: a bar per day with an entry (hollow when the day is not
    marked complete), a target marker per day with a target, `null` elsewhere (D-334); energy also
    marks each day's maintenance (D-425)."""
    show = _show(request)
    kind = foods.nutrient_kind(key)
    eaten = [None if day.eaten is None else day.eaten.values[key] for day in week.days]
    targets = [day.judgements[key].target if key in day.judgements else None for day in week.days]
    opened = [day.eaten is not None and not day.complete for day in week.days]
    bars = CategorySeries(requests.text(request, "macros.chart.eaten"), "bars", kind, eaten, open=opened)
    target = None
    if any(value is not None for value in targets):
        target = CategorySeries(requests.text(request, "macros.chart.target"), "target", kind, targets)
    maintenance = _day_points(request, show, week) if key == "energy" else None
    series = _slots(request, bars, target, None, maintenance)
    return category_json(
        request.app.state.catalog,
        labels=_week_labels(request, show, week.days),
        titles=_week_titles(request, show, week.days),
        series=series,
        axis_key=f"plan.nutrient.{key}",
        unit_key=units.input_unit_key(kind),
    )


def balance_chart(request: Request, week: MacrosWeek, reference: str = TARGET) -> dict[str, Any]:
    """The week energy balance chart: a bar per counted day (eaten minus `reference`, hollow when the
    day is not marked complete) and the running sum from Monday as a line broken on uncounted days
    (D-401, D-403, D-426)."""
    show = _show(request)
    days = running_gaps("energy", week.days, reference)
    against_maintenance = reference == MAINTENANCE
    gaps = [day.gap for day in days]
    sums = [day.cumulative for day in days]
    series = (
        CategorySeries(
            requests.text(request, "macros.maintenance.gap" if against_maintenance else "macros.balance.gap"),
            "bars",
            units.ENERGY,
            gaps,
            texts=[None if value is None else show.signed_kcal(value) for value in gaps],
            open=[day.open for day in days],
        ),
        CategorySeries(
            requests.text(request, "macros.balance.cumulative"),
            "line",
            units.ENERGY,
            sums,
            texts=[None if value is None else show.signed_kcal(value) for value in sums],
            gaps=True,
        ),
    )
    return category_json(
        request.app.state.catalog,
        labels=_week_labels(request, show, week.days),
        titles=_week_titles(request, show, week.days),
        series=series,
        axis_key="macros.maintenance.axis" if against_maintenance else "macros.balance.axis",
        unit_key=units.input_unit_key(units.ENERGY),
    )


@router.get("/api/macros/jour/{day_text}")
def day_chart_json(request: Request, day_text: str) -> JSONResponse:
    """The day chart JSON (`no-store`, same origin only: D-047)."""
    return JSONResponse(day_chart(request, _day_view(request, _day(day_text))))


@router.get("/api/macros/semaine/{day_text}")
def week_chart_json(request: Request, day_text: str, nutriment: str | None = None) -> JSONResponse:
    """One macro's week chart JSON; an unknown nutrient or a date that is not a Monday is a 404."""
    if nutriment not in MACROS:
        raise HTTPException(status_code=404)
    return JSONResponse(week_chart(request, _week(request, _monday(day_text)), nutriment))


@router.get("/api/macros/semaine/{day_text}/bilan")
def balance_chart_json(request: Request, day_text: str, reference: str = "cible") -> JSONResponse:
    """The week energy balance chart JSON; an unknown reference or a date that is not a Monday is
    a 404."""
    if reference not in REFERENCE_PARAMS:
        raise HTTPException(status_code=404)
    week = _week(request, _monday(day_text))
    return JSONResponse(balance_chart(request, week, REFERENCE_PARAMS[reference]))


@router.get("/api/macros/semaine/{day_text}/avancement")
def progress_chart_json(request: Request, day_text: str) -> JSONResponse:
    """The week progress chart JSON; a date that is not a Monday is a 404."""
    week = _week(request, _monday(day_text))
    return JSONResponse(progress_chart(request, week, requests.today(request)))
