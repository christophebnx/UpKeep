"""Body pages (docs/ui-spec.md "B1 — Body"; D-110 to D-113): the Corps page with its quick weight
log and stepper, the measurement list, the measurement form (create and edit), the soft delete
and the chart JSON. Thin: request → `services.body` → page, fragment or JSON. Refused input
re-renders the posting form `200` (D-050); unknown, deleted or foreign measurements are 404."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from upkeep.domain import body, metrics, units
from upkeep.domain.catalog import CatalogError
from upkeep.domain.indicators import Series
from upkeep.services import body as service
from upkeep.services.body import MeasurementForm, MeasurementView
from upkeep.web.auth import device_user
from upkeep.web.charts import chart_json
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, FormErrors, RowId, form_errors, select_id
from upkeep.web.rendering import render
from upkeep.web.routes.history import local_today

router = APIRouter()

SECTION = "body"
BODY = "/corps"
MEASUREMENTS = "/corps/mesures"
TEXT_MAX = 200
RETURNS = (BODY, MEASUREMENTS)
QUICK_ID = "corps-saisie"
QUICK_INPUT = "corps-poids"
FORM_ID = "mesure-formulaire"
MEASUREMENT_FORM_IDS = {
    "value": "mesure-valeur",
    "measured_on": "mesure-date",
    "method": "mesure-methode-inconnue",
    "confidence": "mesure-confiance-inconnue",
    "note": "mesure-note",
}
QUICK_FORM_IDS = dict.fromkeys(MEASUREMENT_FORM_IDS, QUICK_INPUT)
DETAIL_IDS = ("mesure-methode-inconnue", "mesure-confiance-inconnue", "mesure-note")
CHART_UNIT_KEYS = {units.WEIGHT: "unit.kg", units.PERCENT: "body.chart.unit_percent"}
SERIES_LABEL_KEYS = {"reading": "body.chart.reading", "trend": "body.chart.trend"}


class MeasurementBody(BaseModel):
    """A measurement form as typed: the metric key (create only), value, ISO date, method,
    confidence, note, and where to go after a save (`retour`, the full form only)."""

    metric_key: str | None = Field(default=None, max_length=TEXT_MAX)
    value: str | None = Field(default=None, max_length=TEXT_MAX)
    measured_on: str | None = Field(default=None, max_length=TEXT_MAX)
    method: str | None = Field(default=None, max_length=TEXT_MAX)
    confidence: str | None = Field(default=None, max_length=TEXT_MAX)
    note: str | None = Field(default=None, max_length=TEXT_MAX)
    retour: str | None = Field(default=None, max_length=TEXT_MAX)

    def form(self) -> MeasurementForm:
        """The service form."""
        return MeasurementForm(self.value, self.measured_on, self.method, self.confidence, self.note)

    def texts(self) -> dict[str, str]:
        """The typed values to show again after a refusal."""
        return {
            "value": self.value or "",
            "measured_on": self.measured_on or "",
            "method": self.method or "",
            "confidence": self.confidence or "",
            "note": self.note or "",
        }


def _engine(request: Request) -> Any:
    return request.app.state.engine


def _show(request: Request) -> Display:
    return Display(request.app.state.catalog)


def _errors(request: Request, error: CatalogError, ids: dict[str, str], fallback: str) -> FormErrors:
    return form_errors(request.app.state.catalog, error, ids, fallback)


def _return_path(raw: str | None) -> str:
    """Where a saved full form goes: one of the two body pages, else the Corps page."""
    return raw if raw in RETURNS else BODY


def _metric_or_none(key: str | None) -> metrics.MetricDefinition | None:
    try:
        return body.body_metric(key) if key else None
    except CatalogError:
        return None


# --- Corps page and quick log


def _quick_context(request: Request, text: str | None = None, **extra: Any) -> dict[str, Any]:
    quick = service.quick_form(_engine(request), device_user(request), local_today(request))
    context: dict[str, Any] = {
        "quick": quick,
        "text": quick.text if text is None else text,
        "today": local_today(request),
        "errors": NO_ERRORS,
        "announce": None,
        "focus": None,
    }
    context.update(extra)
    return context


def _notice(request: Request, page: service.BodyPage, key: str | None) -> str | None:
    """« Mesure enregistrée : Poids, 99,3 kg. » for a saved metric that has readings."""
    latest = next((item for item in page.latest if item.metric_key == key), None)
    if latest is None:
        return None
    value = service.day_value(_engine(request), device_user(request), latest.metric_key, latest.measured_on)
    show = _show(request)
    metric = show.metric_label(latest.metric_key)
    shown = show.metric_value(latest.metric_key, latest.value if value is None else value)
    return str(request.app.state.catalog.text("body.saved_notice", metric=metric, value=shown))


@router.get(BODY, response_class=HTMLResponse)
def body_page(request: Request, metrique: str | None = None, enregistree: str | None = None) -> HTMLResponse:
    """The Corps page (`?metrique=` the chart's metric, `?enregistree=` the saved notice)."""
    today = local_today(request)
    page = service.body_page(_engine(request), device_user(request), today, metrique)
    context = {
        "page": page,
        "notice": _notice(request, page, enregistree),
        "text": page.quick.text,
        "quick": page.quick,
        "today": today,
        "errors": NO_ERRORS,
        "announce": None,
        "focus": None,
        "title_key": "body.title",
        "section": SECTION,
    }
    return render(request, "body.html", context)


@router.get(f"{BODY}/saisie", response_class=HTMLResponse)
def quick_step(
    request: Request,
    metrique: str | None = None,
    pas: str | None = None,
    valeur: str | None = None,
    value: str | None = None,
) -> Response:
    """One stepper tap on the quick form (htmx, no write); a navigation goes to the page."""
    if request.headers.get("HX-Request") != "true":
        return RedirectResponse(BODY, status_code=303)
    if metrique != service.QUICK_METRIC:
        raise HTTPException(status_code=404)
    text = service.step(metrique, valeur if valeur is not None else value, pas)
    focus = QUICK_INPUT + ("-plus" if pas == "up" else "-moins")
    return render(request, "body_quick_form.html", _quick_context(request, text, focus=focus))


# --- create


def _form_context(
    request: Request,
    metric: metrics.MetricDefinition,
    measurement: MeasurementView | None,
    texts: dict[str, str],
    retour: str,
    **extra: Any,
) -> dict[str, Any]:
    context: dict[str, Any] = {
        "metric": metric,
        "measurement": measurement,
        "texts": texts,
        "retour": retour,
        "today": local_today(request),
        "errors": NO_ERRORS,
        "saved": None,
        "announce": None,
        "details_ids": DETAIL_IDS,
    }
    context.update(extra)
    return context


def _texts(measurement: MeasurementView | None, today: str) -> dict[str, str]:
    """The form's initial texts: today for a new one, else the stored measurement in input units."""
    if measurement is None:
        return {"value": "", "measured_on": today, "method": "", "confidence": "", "note": ""}
    return {
        "value": units.input_text(measurement.metric.kind, measurement.value),
        "measured_on": measurement.measured_on,
        "method": measurement.provenance.method or "",
        "confidence": measurement.provenance.confidence or "",
        "note": measurement.note or "",
    }


def _refused_quick(request: Request, body_: MeasurementBody, error: CatalogError) -> HTMLResponse:
    errors = _errors(request, error, QUICK_FORM_IDS, QUICK_INPUT)
    context = _quick_context(
        request, body_.value or "", errors=errors, announce=errors.first_message, focus=None
    )
    return render(request, "body_quick_form.html", context)


def _refused_full(
    request: Request, body_: MeasurementBody, metric: metrics.MetricDefinition, error: CatalogError
) -> HTMLResponse:
    errors = _errors(request, error, MEASUREMENT_FORM_IDS, FORM_ID)
    context = _form_context(
        request,
        metric,
        None,
        body_.texts(),
        _return_path(body_.retour),
        errors=errors,
        announce=errors.first_message,
    )
    return render(request, "body_measurement_form.html", context)


@router.post(MEASUREMENTS, response_class=HTMLResponse)
def create_measurement(request: Request, body_: MeasurementBody) -> Response:
    """Create a measurement. The quick form (no `retour`) goes to the Corps page with its notice;
    the full form goes to its `retour`. Refused → the posting form `200`; unknown metric 422."""
    user, key = device_user(request), body_.metric_key or ""
    try:
        service.create(
            _engine(request), user, key, body_.form(), local_today(request), request.app.state.clock()
        )
    except CatalogError as error:
        if "metric" in {problem.field for problem in error.problems}:
            return Response(status_code=422)
        if body_.retour is None:
            return _refused_quick(request, body_, error)
        return _refused_full(request, body_, body.body_metric(key), error)
    target = _return_path(body_.retour)
    if target == BODY:
        target = f"{BODY}?enregistree={key}"
    return Response(status_code=204, headers={"HX-Redirect": target})


# --- list


def _chooser(request: Request, retour: str) -> HTMLResponse:
    context = {
        "metric": None,
        "metrics": metrics.of_family(metrics.BODY),
        "retour": retour,
        "title_key": "measurement.new_title",
        "section": SECTION,
    }
    return render(request, "body_measurement_new.html", context)


@router.get(MEASUREMENTS, response_class=HTMLResponse)
def measurements(
    request: Request, metrique: str | None = None, avant: str | None = None, supprimee: str | None = None
) -> Response:
    """The measurements newest first by month (`?metrique=` filter, `?avant={id}` the next page
    as a fragment with `HX-Request`, `?supprimee=1` the delete notice)."""
    metric = _metric_or_none(metrique)
    before = select_id(avant)
    page = service.measurements_page(
        _engine(request), device_user(request), metric_key=metric.key if metric else None, before_id=before
    )
    base = {"page": page, "filter_key": metric.key if metric else ""}
    if before is not None and request.headers.get("HX-Request") == "true":
        return render(request, "body_measurements_page.html", {**base, "fragment": True})
    context = {
        **base,
        "metrics": metrics.of_family(metrics.BODY),
        "deleted": supprimee == "1",
        "title_key": "body.measurements.title",
        "section": SECTION,
    }
    return render(request, "body_measurements.html", context)


# --- form


@router.get(f"{MEASUREMENTS}/nouvelle", response_class=HTMLResponse)
def new_measurement(request: Request, metrique: str | None = None, retour: str | None = None) -> HTMLResponse:
    """The metric chooser, or the creation form of `?metrique=` (unknown: the chooser)."""
    back = _return_path(retour)
    metric = _metric_or_none(metrique)
    if metric is None:
        return _chooser(request, back)
    context = _form_context(request, metric, None, _texts(None, local_today(request)), back)
    context.update({"title_key": "measurement.new_title", "section": SECTION})
    return render(request, "body_measurement_new.html", context)


@router.get(MEASUREMENTS + "/{measurement_id}", response_class=HTMLResponse)
def measurement_page(request: Request, measurement_id: RowId) -> HTMLResponse:
    """The edit page of a measurement: the form and the delete."""
    view = service.get_detail(_engine(request), device_user(request), measurement_id)
    context = _form_context(request, view.metric, view, _texts(view, local_today(request)), MEASUREMENTS)
    context.update({"title_key": "measurement.edit_title", "section": SECTION})
    return render(request, "body_measurement.html", context)


@router.patch(MEASUREMENTS + "/{measurement_id}", response_class=HTMLResponse)
def save_measurement(request: Request, measurement_id: RowId, body_: MeasurementBody) -> HTMLResponse:
    """Save a measurement → the form with its saved state, or refused with messages (`200`)."""
    user, today = device_user(request), local_today(request)
    try:
        view = service.update(_engine(request), user, measurement_id, body_.form(), today)
    except CatalogError as error:
        view = service.get_detail(_engine(request), user, measurement_id)
        errors = _errors(request, error, MEASUREMENT_FORM_IDS, FORM_ID)
        context = _form_context(
            request,
            view.metric,
            view,
            body_.texts(),
            MEASUREMENTS,
            errors=errors,
            announce=errors.first_message,
        )
        return render(request, "body_measurement_form.html", context)
    message = request.app.state.catalog.text("status.saved")
    context = _form_context(
        request, view.metric, view, _texts(view, today), MEASUREMENTS, saved=message, announce=message
    )
    return render(request, "body_measurement_form.html", context)


# --- delete


@router.get(MEASUREMENTS + "/{measurement_id}/suppression", response_class=HTMLResponse)
def delete_confirm(request: Request, measurement_id: RowId, annuler: str | None = None) -> HTMLResponse:
    """The in-place confirmation of a delete (`?annuler=1` puts the button back)."""
    service.get_detail(_engine(request), device_user(request), measurement_id)
    if annuler == "1":
        context = {"measurement_id": measurement_id, "focus": "mesure-supprimer"}
        return render(request, "body_measurement_delete.html", context)
    return render(request, "body_measurement_delete_confirm.html", {"measurement_id": measurement_id})


@router.delete(MEASUREMENTS + "/{measurement_id}", response_class=HTMLResponse)
def delete_measurement(request: Request, measurement_id: RowId) -> Response:
    """Soft delete a measurement → the list with its notice."""
    service.delete(_engine(request), device_user(request), measurement_id, request.app.state.clock())
    return Response(status_code=204, headers={"HX-Redirect": f"{MEASUREMENTS}?supprimee=1"})


# --- chart JSON


def _series_label(request: Request, item: Series) -> str:
    return str(request.app.state.catalog.text(SERIES_LABEL_KEYS[item.key.rsplit(".", 1)[1]]))


@router.get("/api/corps/graphique")
def chart(request: Request, metrique: str | None = None) -> JSONResponse:
    """The JSON of the chart of weight or body fat (`no-store`, same origin only: D-047); any
    other metric is a 404."""
    if metrique not in body.TREND_METRICS:
        raise HTTPException(status_code=404)
    series = service.chart_data(_engine(request), device_user(request), metrique)
    kind = metrics.get(metrique).kind
    data = chart_json(
        _show(request),
        request.app.state.catalog,
        series,
        axis_key=f"metric.{metrique}",
        unit_key=CHART_UNIT_KEYS[kind],
        label_of=lambda item: _series_label(request, item),
    )
    return JSONResponse(data)
