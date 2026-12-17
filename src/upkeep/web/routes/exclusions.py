"""The food exclusion pages (docs/ui-spec.md "N4 — Exclusions"; D-050, D-153, D-154): the lists,
the food search, add by food or by word, change of kind and removal. Thin: JSON body →
`services.exclusions` → the list fragment (with the word form and the announcement out of band).
Refused input re-renders `200` (D-050); an unknown or foreign id is a 404. An exclusion never
blocks anything: it only warns in the day view.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from upkeep.domain.catalog import CatalogError
from upkeep.domain.vocabulary import EXCLUSION_KINDS
from upkeep.services import exclusions as service
from upkeep.services.exclusions import ExclusionForm, ExclusionView
from upkeep.web.auth import device_user
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, FormErrors, RowId, form_errors, select_id
from upkeep.web.rendering import render

router = APIRouter()

SECTION = "exclusions"
EXCLUSIONS = "/exclusions"
TEXT_MAX = 200
TERM_FORM_ID = "exclusion-terme-formulaire"
IDS = {"term": "exclusion-mot", "kind": "exclusion-type-refused", "food_id": "exclusions-liste"}


class ExclusionBody(BaseModel):
    """An exclusion as typed: a food id (a result's button) or a term, and the kind."""

    food_id: str | int | None = Field(default=None)
    term: str | None = Field(default=None, max_length=TEXT_MAX)
    kind: str | None = Field(default=None, max_length=TEXT_MAX)


class KindBody(BaseModel):
    """The kind select: the wanted kind key."""

    kind: str | None = Field(default=None, max_length=TEXT_MAX)


def _engine(request: Request) -> Any:
    return request.app.state.engine


def _text(request: Request, key: str, **params: object) -> str:
    return str(request.app.state.catalog.text(key, **params))


def _list_context(request: Request, **overrides: Any) -> dict[str, Any]:
    views = service.list_exclusions(_engine(request), device_user(request))
    context: dict[str, Any] = {
        "groups": [(kind, [view for view in views if view.kind == kind]) for kind in EXCLUSION_KINDS],
        "any_exclusion": bool(views),
        "slot": None,
        "focus": None,
        "announce": None,
        "term_errors": NO_ERRORS,
        "term_text": "",
        "term_kind": EXCLUSION_KINDS[0],
        "oob": False,
        "section": SECTION,
    }
    return {**context, **overrides}


def _changed(request: Request, **overrides: Any) -> HTMLResponse:
    """The list (htmx target), the word form and the announcement out of band."""
    return render(request, "exclusions_changed.html", _list_context(request, **overrides))


def _announced(request: Request, key: str, view: ExclusionView) -> str:
    show = Display(request.app.state.catalog)
    return _text(request, key, target=view.target, kind=show.exclusion_kind(view.kind).lower())


# --- pages


@router.get(EXCLUSIONS, response_class=HTMLResponse)
def exclusions_page(request: Request) -> HTMLResponse:
    """The exclusions: refused, then limited, and the add forms."""
    return render(request, "exclusions.html", _list_context(request, title_key="exclusions.title"))


@router.get(EXCLUSIONS + "/recherche", response_class=HTMLResponse)
def search_foods(request: Request, q: str = "") -> HTMLResponse:
    """The foods and recipes matching `q`, each with its « Refuser » and « À limiter » buttons."""
    query = q[:TEXT_MAX]
    found = service.search_foods(_engine(request), device_user(request), query)
    return render(request, "exclusion_results.html", {"foods": found, "q": query})


# --- writes


def _refusal(request: Request, error: CatalogError, body: ExclusionBody) -> HTMLResponse:
    catalog = request.app.state.catalog
    errors: FormErrors = form_errors(catalog, error, IDS, TERM_FORM_ID)
    by_food = body.food_id is not None
    return _changed(
        request,
        slot=errors.first_message if by_food else None,
        announce=errors.first_message,
        term_errors=NO_ERRORS if by_food else errors,
        term_text=body.term or "",
        term_kind=body.kind if body.kind in EXCLUSION_KINDS else EXCLUSION_KINDS[0],
        oob=True,
    )


@router.post(EXCLUSIONS, response_class=HTMLResponse)
def create_exclusion(request: Request, body: ExclusionBody) -> HTMLResponse:
    """Add an exclusion by food or by word → the list, announced; refused → `200` with messages."""
    form = ExclusionForm(select_id(None if body.food_id is None else str(body.food_id)), body.term, body.kind)
    try:
        view = service.create(_engine(request), device_user(request), form, request.app.state.clock())
    except CatalogError as error:
        return _refusal(request, error, body)
    return _changed(request, announce=_announced(request, "exclusions.added", view), oob=True)


@router.patch(EXCLUSIONS + "/{exclusion_id}", response_class=HTMLResponse)
def update_exclusion(request: Request, exclusion_id: RowId, body: KindBody) -> HTMLResponse:
    """Change the kind → the list, the changed select keeps the focus; refused → `200`."""
    try:
        view = service.set_kind(_engine(request), device_user(request), exclusion_id, body.kind)
    except CatalogError as error:
        message = form_errors(request.app.state.catalog, error, {}, "exclusions-liste").first_message
        return _changed(request, slot=message, announce=message)
    announce = _announced(request, "exclusions.changed", view)
    return _changed(request, announce=announce, focus=f"exclusion-{view.id}-type")


@router.delete(EXCLUSIONS + "/{exclusion_id}", response_class=HTMLResponse)
def delete_exclusion(request: Request, exclusion_id: RowId) -> HTMLResponse:
    """Remove (soft delete) an exclusion → the list, announced; no confirmation (reversible)."""
    view = service.delete(_engine(request), device_user(request), exclusion_id, request.app.state.clock())
    announce = _text(request, "exclusions.removed", target=view.target)
    return _changed(request, announce=announce, focus=f"exclusions-{view.kind}-titre")
