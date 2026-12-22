"""Day log by week and month (docs/ui-spec.md "N10 — Journal semaine et mois"; D-370 to D-376):
read only pages over `services.macros` (the Macros week and its monthly sibling). Included before
`food_log.router` so the bare `/nutrition/semaine` and `/nutrition/mois` win over `/nutrition/{date}`.
An invalid date or month is a 404; a week date that is not a Monday redirects to its Monday."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from upkeep.domain.indicators import monday as monday_of
from upkeep.domain.macros import MACROS, DailyAverage, PeriodTotal, daily_average, period_anchor, week_of
from upkeep.domain.timestamps import month_text, parse_day, parse_month
from upkeep.services import macros as service
from upkeep.services.macros import MacrosMonth, MacrosWeek
from upkeep.web import requests
from upkeep.web.auth import device_user
from upkeep.web.rendering import render

router = APIRouter()

WEEK = "/nutrition/semaine"
MONTH = "/nutrition/mois"


@dataclass(frozen=True)
class SummaryRow:
    """One macro of the shared summary partial: its period total and daily average."""

    key: str
    total: PeriodTotal
    average: DailyAverage | None


def _summary(totals: Mapping[str, PeriodTotal]) -> list[SummaryRow]:
    """Per macro, its period total and daily average (the shared summary partial's rows)."""
    return [SummaryRow(key, totals[key], daily_average(totals[key])) for key in MACROS]


def _week_page(request: Request, monday: date) -> HTMLResponse:
    try:
        week: MacrosWeek = service.week_macros(requests.engine(request), device_user(request), monday)
    except OverflowError:
        raise HTTPException(status_code=404) from None
    today = requests.today(request)
    dates = [day.local_date for day in week.days]
    context = {
        "week": week,
        "switch_current": "week",
        "anchor": period_anchor(dates, today),
        "today": today,
        "is_this_week": week.monday == monday_of(today),
        "last_day": dates[-1],
        "summary": _summary(week.totals),
        "any_data": any(day.eaten is not None for day in week.days),
        "macros_monday": week.monday,
        "title_key": "food_log.title",
    }
    return render(request, "food_log_week.html", context)


def _month_page(request: Request, first: date) -> HTMLResponse:
    month: MacrosMonth = service.month_macros(requests.engine(request), device_user(request), first)
    today = requests.today(request)
    dates = [day.local_date for day in month.days]
    anchor = period_anchor(dates, today)
    context = {
        "month": month,
        "month_key": month_text(first),
        "heads": week_of(first),
        "switch_current": "month",
        "anchor": anchor,
        "today": today,
        "is_this_month": first == today.replace(day=1),
        "summary": _summary(month.totals),
        "any_data": any(day.eaten is not None for day in month.days),
        "macros_monday": monday_of(anchor),
        "title_key": "food_log.title",
    }
    return render(request, "food_log_month.html", context)


@router.get(WEEK, response_class=HTMLResponse)
def this_week(request: Request) -> HTMLResponse:
    """This week of the day log (the week of today's local date)."""
    return _week_page(request, monday_of(requests.today(request)))


@router.get(WEEK + "/{day_text}", response_class=HTMLResponse)
def week(request: Request, day_text: str) -> Response:
    """A week of the day log; a date that is not its Monday goes to the Monday (303)."""
    found = parse_day(day_text)
    if found is None:
        raise HTTPException(status_code=404)
    first = monday_of(found)
    if first != found:
        return RedirectResponse(f"{WEEK}/{first.isoformat()}", status_code=303)
    return _week_page(request, first)


@router.get(MONTH, response_class=HTMLResponse)
def this_month(request: Request) -> HTMLResponse:
    """This month of the day log."""
    return _month_page(request, requests.today(request).replace(day=1))


@router.get(MONTH + "/{month_path}", response_class=HTMLResponse)
def month(request: Request, month_path: str) -> HTMLResponse:
    """A month of the day log (`YYYY-MM`); anything else is a 404."""
    first = parse_month(month_path)
    if first is None:
        raise HTTPException(status_code=404)
    return _month_page(request, first)
