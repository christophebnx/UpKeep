"""Progress pages (docs/ui-spec.md "L5 — Progress index", "L5 — Progress of an exercise", "L6 —
Settings: export"; D-068 to D-070, D-074): the progression index, an exercise's progress page and
the JSON of its charts (the main indicator, D-068, and the evolution of the sessions, D-380), the
measured RM entries and the data export download (the settings page is `routes/settings`). Thin:
request → `services.progress` → page, fragment or JSON. Refused input re-renders the section `200`
(D-050); unknown or foreign ids are 404."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from upkeep import __version__
from upkeep.domain import evolution, units
from upkeep.domain.catalog import CatalogError
from upkeep.domain.indicators import Series
from upkeep.services import export, progress
from upkeep.services.progress import ChartData, Evolution, RmView
from upkeep.web import requests
from upkeep.web.auth import device_user
from upkeep.web.charts import aligned, chart_json
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, FormErrors, RowId, form_errors
from upkeep.web.rendering import render

router = APIRouter()

TEXT_MAX = 200
RM_FORM_IDS = {"n": "rm-n", "weight": "rm-weight", "date": "rm-date"}
# main series key → (axis key, unit key or None); a duration axis and tooltip read m:ss (D-029)
AXES = {
    "e1rm": ("progress.axis.weight", "unit.kg"),
    "measured_1rm": ("progress.axis.weight", "unit.kg"),
    "load": ("progress.axis.reps", None),
    "max_reps": ("progress.axis.reps", None),
    "max_duration": ("progress.axis.duration", None),
    "duration": ("progress.axis.duration", None),
    "distance": ("progress.axis.distance", "unit.km"),
    "rounds": ("progress.axis.rounds", None),
}


class RmBody(BaseModel):
    """The RM form: the rep count chip, the load typed in kg, the ISO date of the test."""

    n: str | None = Field(default=None, max_length=TEXT_MAX)
    weight: str | None = Field(default=None, max_length=TEXT_MAX)
    date: str | None = Field(default=None, max_length=TEXT_MAX)


def _show(request: Request) -> Display:
    return Display(request.app.state.catalog)


# --- pages


@router.get("/progression", response_class=HTMLResponse)
def progress_index(request: Request) -> HTMLResponse:
    """Exercises with history, most recent first."""
    items = progress.progress_index(requests.engine(request), device_user(request))
    context = {"items": items, "title_key": "progress.title"}
    return render(request, "progress_index.html", context)


def _rm_context(request: Request, rm_section_view: RmView, **extra: Any) -> dict[str, Any]:
    context: dict[str, Any] = {
        "rm": rm_section_view,
        "today": requests.local_today(request),
        "rm_errors": NO_ERRORS,
        "rm_texts": {},
        "focus": None,
        "announce": None,
    }
    context.update(extra)
    return context


def _span(series: tuple[Series, ...]) -> dict[str, Any]:
    """The number of days of the series and their first and last date."""
    dates = aligned(series)[0]
    return {"days": len(dates), "first": dates[0] if dates else "", "last": dates[-1] if dates else ""}


@router.get("/progression/{exercise_id}", response_class=HTMLResponse)
def exercise_progress(request: Request, exercise_id: RowId, serie: str | None = None) -> HTMLResponse:
    """The progress page of an exercise (any of the user's, archived included)."""
    view = progress.exercise_progress(requests.engine(request), device_user(request), exercise_id)
    shown = evolution.chosen(view.evolution.series, serie)
    context = _rm_context(
        request,
        view.rm,
        view=view,
        chart=_span(view.series),
        shown=shown,
        evolution_chart=_span((shown,) if shown else ()),
        page_title=view.exercise.name,
    )
    return render(request, "progress.html", context)


# --- chart JSON


def _chart(request: Request, data: ChartData) -> dict[str, Any]:
    """The JSON of an exercise's chart: the axis and unit of its main series, labels from the formula."""
    show, catalog = _show(request), request.app.state.catalog
    axis_key, unit_key = AXES[data.series[0].key] if data.series else ("", None)
    return chart_json(
        show,
        catalog,
        data.series,
        axis_key=axis_key,
        unit_key=unit_key,
        label_of=lambda item: show.series_label(item, data.formula),
    )


@router.get("/api/progression/{exercise_id}")
def progress_data(request: Request, exercise_id: RowId) -> JSONResponse:
    """The JSON of the exercise's chart (`no-store`, same origin only: D-047)."""
    data = progress.chart_data(requests.engine(request), device_user(request), exercise_id)
    return JSONResponse(_chart(request, data))


def _evolution_chart(request: Request, series: Series, data: Evolution) -> dict[str, Any]:
    """The JSON of one evolution series."""
    show = _show(request)
    return chart_json(
        show,
        request.app.state.catalog,
        (series,),
        label_of=lambda item: show.evolution_label(item, data),
        axis_text=show.evolution_axis(series, data),
        unit_text=show.evolution_unit(series, data) or "",
    )


@router.get("/api/progression/{exercise_id}/seances")
def evolution_json(request: Request, exercise_id: RowId, serie: str | None = None) -> JSONResponse:
    """The JSON of one evolution series; an absent or unoffered `serie` is a 404 (D-380)."""
    data = progress.evolution_data(requests.engine(request), device_user(request), exercise_id)
    series = evolution.chosen(data.series, serie)
    if series is None or series.key != serie:
        raise HTTPException(status_code=404)
    return JSONResponse(_evolution_chart(request, series, data))


# --- RM


@router.get("/rm/{exercise_id}", response_class=HTMLResponse)
def rm_section(request: Request, exercise_id: RowId) -> Response:
    """The RM section (htmx); a navigation goes to the progress page's RM section."""
    view = progress.rm_view(requests.engine(request), device_user(request), exercise_id)
    if not view.available:
        raise HTTPException(status_code=404)
    if request.headers.get("HX-Request") != "true":
        return RedirectResponse(f"/progression/{exercise_id}#rm", status_code=303)
    return render(request, "progress_rm.html", _rm_context(request, view))


def _rm_errors(request: Request, error: CatalogError) -> FormErrors:
    return form_errors(request.app.state.catalog, error, RM_FORM_IDS, "rm-form")


@router.post("/rm/{exercise_id}", response_class=HTMLResponse)
def add_measured_rm(request: Request, exercise_id: RowId, body: RmBody) -> HTMLResponse:
    """Store a measured RM → the RM section (saved, or refused with messages, `200`)."""
    user = device_user(request)
    try:
        saved = progress.add_measured_rm(
            requests.engine(request),
            user,
            exercise_id,
            body.n,
            body.weight,
            body.date,
            now=requests.now(request),
            today=requests.local_today(request),
        )
    except CatalogError as error:
        view = progress.rm_view(requests.engine(request), user, exercise_id)
        errors = _rm_errors(request, error)
        texts = {"n": body.n or "", "weight": body.weight or "", "date": body.date or ""}
        context = _rm_context(request, view, rm_errors=errors, rm_texts=texts, announce=errors.first_message)
        return render(request, "progress_rm.html", context)
    value = _show(request).value(units.WEIGHT, saved.draft.weight_g)
    announce = requests.text(request, "rm.saved", n=saved.draft.n, value=value)
    context = _rm_context(request, saved.view, focus="rm-saisir", announce=announce, saved=announce)
    return render(request, "progress_rm.html", context)


@router.delete("/rm/mesures/{measured_id}", response_class=HTMLResponse)
def delete_measured_rm(request: Request, measured_id: RowId) -> HTMLResponse:
    """Soft delete a manual RM entry → the RM section; focus on the next entry's « Supprimer »."""
    user = device_user(request)
    deleted = progress.delete_measured_rm(requests.engine(request), user, measured_id, requests.now(request))
    focus = f"rm-mesure-{deleted.next_id}-supprimer" if deleted.next_id is not None else "rm-saisir"
    announce = requests.text(request, "rm.deleted")
    return render(
        request, "progress_rm.html", _rm_context(request, deleted.view, focus=focus, announce=announce)
    )


# --- export


@router.get("/api/export")
def export_data(request: Request, fmt: Annotated[str | None, Query(alias="format")] = None) -> Response:
    """The whole database as a JSON or CSV download (D-074): saved by the browser, the settings
    page stays; unknown or missing `format` → 422. `/api/` origin check and `no-store` (D-047)."""
    if fmt not in export.FORMATS:
        raise HTTPException(status_code=422)
    exported = export.export(requests.engine(request), fmt, requests.now(request), __version__)
    headers = {"Content-Disposition": f'attachment; filename="{exported.file_name}"'}
    return Response(exported.data, media_type=exported.media_type, headers=headers)
