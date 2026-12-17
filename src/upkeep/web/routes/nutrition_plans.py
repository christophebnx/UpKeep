"""The nutrition plan pages (docs/ui-spec.md "N4 — Plans"; D-050, D-150 to D-154): the list, the
form (create and edit) and the soft delete. Thin: JSON body → `services.nutrition_plans` → page or
fragment. Refused input re-renders the form `200` (D-050); an unknown, deleted or foreign plan is a
404. `/plans/nouveau?debut=` prefills the start date (the day view's « Définir un plan »).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from upkeep.domain import metrics
from upkeep.domain.catalog import CatalogError
from upkeep.domain.foods import nutrient_kind
from upkeep.domain.timestamps import parse_day
from upkeep.services import nutrition_plans as service
from upkeep.services.nutrition_plans import PlanForm, PlanFormView, PlanView
from upkeep.web.auth import device_user
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, FormErrors, RowId, form_errors, nutrient_body
from upkeep.web.rendering import render
from upkeep.web.routes.history import local_today

router = APIRouter()

SECTION = "nutrition"
PLANS = "/plans"
TEXT_MAX = 200
FORM_ID = "plan-formulaire"
FORM_IDS = {
    "name": "plan-nom",
    "start": "plan-debut",
    "end": "plan-fin",
    **{key: f"plan-cible-{key}" for key in metrics.NUTRIENTS},
}


class _PlanBase(BaseModel):
    """Text fields of the plan form; the target fields are added from `metrics.NUTRIENTS`."""

    name: str | None = Field(default=None, max_length=TEXT_MAX)
    start: str | None = Field(default=None, max_length=TEXT_MAX)
    end: str | None = Field(default=None, max_length=TEXT_MAX)

    def form(self) -> PlanForm:
        """The service form: the targets by key."""
        targets = {key: getattr(self, key) for key in metrics.NUTRIENTS}
        return PlanForm(self.name, self.start, self.end, targets)

    def texts(self) -> dict[str, Any]:
        """The typed values to show again after a refusal."""
        return {
            "name": self.name or "",
            "start": self.start or "",
            "end": self.end or "",
            "targets": {key: getattr(self, key) or "" for key in metrics.NUTRIENTS},
        }


PlanBody = nutrient_body("PlanBody", _PlanBase, TEXT_MAX)
"""JSON body of the plan form (`json-enc`): one string per nutrient key."""


def _engine(request: Request) -> Any:
    return request.app.state.engine


def _today(request: Request) -> date:
    return date.fromisoformat(local_today(request))


def _show(request: Request) -> Display:
    return Display(request.app.state.catalog)


def _texts_of(request: Request, plan: PlanView | None, view: PlanFormView | None) -> dict[str, Any]:
    """The form's initial texts: the stored plan, or the creation defaults, in input units."""
    show = _show(request)
    source = plan.targets if plan is not None else view.targets if view is not None else None
    return {
        "name": plan.name or "" if plan is not None else "",
        "start": plan.start.isoformat() if plan is not None else view.start.isoformat() if view else "",
        "end": plan.end.isoformat() if plan is not None and plan.end else "",
        "targets": {
            key: show.input_text(nutrient_kind(key), source.of(key)) if source is not None else ""
            for key in metrics.NUTRIENTS
        },
    }


def _form_context(
    request: Request,
    plan: PlanView | None,
    texts: dict[str, Any],
    view: PlanFormView | None,
    **extra: Any,
) -> dict[str, Any]:
    context: dict[str, Any] = {
        "plan": plan,
        "texts": texts,
        "closes": view.closes if view is not None else None,
        "closes_end": view.closes_end if view is not None else None,
        "nutrient_keys": metrics.NUTRIENTS,
        "errors": NO_ERRORS,
        "saved": None,
        "announce": None,
    }
    context.update(extra)
    return context


def _errors(request: Request, error: CatalogError) -> FormErrors:
    return form_errors(request.app.state.catalog, error, FORM_IDS, FORM_ID)


def _typed_start(request: Request, texts: dict[str, Any]) -> date:
    return parse_day(texts["start"].strip()) or _today(request)


# --- pages


@router.get(PLANS, response_class=HTMLResponse)
def plans_page(request: Request, supprime: str | None = None) -> HTMLResponse:
    """The plans: current, upcoming, past (`?supprime=1`: the delete notice)."""
    page = service.plans_page(_engine(request), device_user(request), _today(request))
    context = {"page": page, "deleted": supprime == "1", "title_key": "plans.title", "section": SECTION}
    return render(request, "plans.html", context)


@router.get(PLANS + "/nouveau", response_class=HTMLResponse)
def new_plan(request: Request, debut: str | None = None) -> HTMLResponse:
    """The creation form; `?debut=` (a local day, else today) prefills the start."""
    start = parse_day(debut or "") or _today(request)
    view = service.new_form(_engine(request), device_user(request), start)
    context = _form_context(request, None, _texts_of(request, None, view), view)
    context.update({"title_key": "plan.new_title", "section": SECTION})
    return render(request, "plan_new.html", context)


@router.post(PLANS, response_class=HTMLResponse)
def create_plan(request: Request, body: PlanBody) -> Response:
    """Create a plan → `HX-Redirect` to it; refused → the form `200` with messages."""
    engine, user = _engine(request), device_user(request)
    try:
        plan_id = service.create(engine, user, body.form(), request.app.state.clock())
    except CatalogError as error:
        texts = body.texts()
        errors = _errors(request, error)
        view = service.new_form(engine, user, _typed_start(request, texts))
        context = _form_context(request, None, texts, view, errors=errors, announce=errors.first_message)
        return render(request, "plan_form.html", context)
    return Response(status_code=204, headers={"HX-Redirect": f"{PLANS}/{plan_id}"})


@router.get(PLANS + "/{plan_id}", response_class=HTMLResponse)
def plan_page(request: Request, plan_id: RowId) -> HTMLResponse:
    """A plan: its form (edit mode) and the delete section."""
    plan = service.get(_engine(request), device_user(request), plan_id)
    context = _form_context(request, plan, _texts_of(request, plan, None), None)
    context.update({"title_key": "plan.edit_title", "section": SECTION})
    return render(request, "plan.html", context)


@router.patch(PLANS + "/{plan_id}", response_class=HTMLResponse)
def update_plan(request: Request, plan_id: RowId, body: PlanBody) -> HTMLResponse:
    """Save a plan → the form with its saved state, or refused with messages (`200`)."""
    engine, user = _engine(request), device_user(request)
    try:
        plan = service.update(engine, user, plan_id, body.form())
    except CatalogError as error:
        current = service.get(engine, user, plan_id)
        errors = _errors(request, error)
        context = _form_context(
            request, current, body.texts(), None, errors=errors, announce=errors.first_message
        )
        return render(request, "plan_form.html", context)
    message = request.app.state.catalog.text("status.saved")
    context = _form_context(
        request, plan, _texts_of(request, plan, None), None, saved=message, announce=message
    )
    return render(request, "plan_form.html", context)


# --- delete


@router.get(PLANS + "/{plan_id}/suppression", response_class=HTMLResponse)
def confirm_delete_plan(request: Request, plan_id: RowId, annuler: str | None = None) -> HTMLResponse:
    """The in-place confirmation of a plan delete (`?annuler=1` puts the button back)."""
    plan = service.get(_engine(request), device_user(request), plan_id)
    if annuler == "1":
        return render(request, "plan_delete.html", {"plan": plan, "focus": "plan-supprimer"})
    return render(request, "plan_delete_confirm.html", {"plan": plan})


@router.delete(PLANS + "/{plan_id}", response_class=HTMLResponse)
def delete_plan(request: Request, plan_id: RowId) -> Response:
    """Soft delete a plan → the list with its notice."""
    service.delete(_engine(request), device_user(request), plan_id, request.app.state.clock())
    return Response(status_code=204, headers={"HX-Redirect": f"{PLANS}?supprime=1"})
