"""Macro pages (docs/ui-spec.md "N7 — Macros"; D-330 to D-335): the four macros eaten against what
the plan allows, for one day and for a Monday-to-Sunday week (with its energy balance against the
target, N11, D-400), and the chart JSON they draw. Read
only and thin: request → `services.macros` → page or JSON. An invalid date is a 404; a week date
that is not a Monday redirects to its Monday."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from upkeep.domain import foods, units
from upkeep.domain.indicators import monday as monday_of
from upkeep.domain.macros import (
    MACROS,
    DayMacros,
    daily_average,
    percent,
    percent_tenths,
    running_gaps,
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


def _day_page(request: Request, local_date: date) -> HTMLResponse:
    view = _day_view(request, local_date)
    today = requests.today(request)
    show = _show(request)
    context: dict[str, Any] = {
        "page": view,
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


def _balance_context(week: MacrosWeek) -> dict[str, Any]:
    """The « Bilan de la semaine » section: the energy total, its daily average and the day rows."""
    total = week.totals["energy"]
    return {
        "total": total,
        "average": daily_average(total),
        "rows": list(zip(week.days, running_gaps("energy", week.days), strict=True)),
    }


def _week_context(request: Request, week: MacrosWeek) -> dict[str, Any]:
    this_week = monday_of(requests.today(request))
    sections = []
    for key in MACROS:
        total = week.totals[key]
        has_data = any(day.eaten is not None or key in day.judgements for day in week.days)
        sections.append(
            {"key": key, "total": total, "data": has_data, "chart": has_data and _draws(week, key)}
        )
    balance = _balance_context(week)
    return {
        "week": week,
        "balance": balance,
        "sections": sections,
        "last_day": week.days[-1].local_date,
        "is_this_week": week.monday == this_week,
        "any_chart": balance["total"].judgement is not None or any(item["chart"] for item in sections),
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


def _percent_text(show: Display, request: Request, judged: Judgement) -> str:
    whole = percent(judged.eaten, judged.target)
    return requests.text(request, "macros.chart.text", progress=show.plan_progress(judged), percent=whole)


def day_chart(request: Request, view: MacrosDay) -> dict[str, Any]:
    """The day chart: one bar per macro at eaten / target in percent, a marker at 100 % where
    there is a target; the texts carry the absolute numbers (D-333)."""
    show = _show(request)
    day = view.day
    bars: list[int | None] = []
    texts: list[str | None] = []
    marks: list[int | None] = []
    for key in MACROS:
        judged = day.judgements.get(key)
        marks.append(None if judged is None else FULL)
        if judged is None or day.eaten is None:
            bars.append(None)
            texts.append(None)
        else:
            bars.append(percent_tenths(judged.eaten, judged.target))
            texts.append(_percent_text(show, request, judged))
    labels = [show.plan_label(key) for key in MACROS]
    series = (
        CategorySeries(requests.text(request, "macros.chart.eaten"), "bars", units.PERCENT, bars, texts),
        CategorySeries(requests.text(request, "macros.chart.target"), "target", units.PERCENT, marks),
    )
    return category_json(
        request.app.state.catalog,
        labels=labels,
        titles=labels,
        series=series,
        axis_key="macros.chart.percent_axis",
        unit_key=None,
        horizontal=True,
    )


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


def week_chart(request: Request, week: MacrosWeek, key: str) -> dict[str, Any]:
    """The week chart of macro `key`: a bar per day with an entry (hollow when the day is not
    marked complete), a target marker per day with a target, `null` elsewhere (D-334)."""
    show = _show(request)
    kind = foods.nutrient_kind(key)
    eaten = [None if day.eaten is None else day.eaten.values[key] for day in week.days]
    targets = [day.judgements[key].target if key in day.judgements else None for day in week.days]
    opened = [day.eaten is not None and not day.complete for day in week.days]
    series = [CategorySeries(requests.text(request, "macros.chart.eaten"), "bars", kind, eaten, open=opened)]
    if any(target is not None for target in targets):
        series.append(CategorySeries(requests.text(request, "macros.chart.target"), "target", kind, targets))
    return category_json(
        request.app.state.catalog,
        labels=_week_labels(request, show, week.days),
        titles=_week_titles(request, show, week.days),
        series=series,
        axis_key=f"plan.nutrient.{key}",
        unit_key=units.input_unit_key(kind),
    )


def balance_chart(request: Request, week: MacrosWeek) -> dict[str, Any]:
    """The week energy balance chart: a bar per counted day (eaten minus target, hollow when the day
    is not marked complete) and the running sum from Monday as a line broken on uncounted days
    (D-401, D-403)."""
    show = _show(request)
    days = running_gaps("energy", week.days)
    gaps = [day.gap for day in days]
    sums = [day.cumulative for day in days]
    series = (
        CategorySeries(
            requests.text(request, "macros.balance.gap"),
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
        axis_key="macros.balance.axis",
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
def balance_chart_json(request: Request, day_text: str) -> JSONResponse:
    """The week energy balance chart JSON; a date that is not a Monday is a 404."""
    return JSONResponse(balance_chart(request, _week(request, _monday(day_text))))
