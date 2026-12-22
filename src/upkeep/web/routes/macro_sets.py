"""Saved macro set pages (docs/ui-spec.md "N9 — "; D-050, D-350 to D-355). Thin: JSON body →
`services.macro_sets` → page or fragment. Refused input re-renders the fragment `200` (D-050); an
unknown or foreign id is a 404. Logging a set is `routes/food_log`.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from upkeep.domain import metrics
from upkeep.domain.catalog import CatalogError
from upkeep.domain.foods import nutrient_kind
from upkeep.services import macro_sets
from upkeep.services.macro_sets import MacroSetForm, MacroSetView
from upkeep.web import requests
from upkeep.web.auth import device_user
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, RowId, form_errors, nutrient_body
from upkeep.web.rendering import render

router = APIRouter()

TEXT_MAX = 200
LIST_PATH = "/plats"
SET_FIELDS = {
    "name": "plat-nom",
    "energy": "plat-energie",
    "protein": "plat-proteines",
    "carbohydrate": "plat-glucides",
    "sugars": "plat-sucres",
    "fat": "plat-lipides",
    "saturated_fat": "plat-satures",
    "fibre": "plat-fibres",
    "salt": "plat-sel",
}
OTHERS = ("sugars", "saturated_fat", "fibre", "salt")  # the fold « Autres nutriments »


class MacroSetBase(BaseModel):
    """A set as typed: the name (the nutrients of one item are added below)."""

    name: str | None = Field(default=None, max_length=TEXT_MAX)


MacroSetBody = nutrient_body("MacroSetBody", MacroSetBase, TEXT_MAX)


def _form(body: MacroSetBase) -> MacroSetForm:
    return MacroSetForm(body.name, {key: getattr(body, key) for key in metrics.NUTRIENTS})


def _values(show: Display, view: MacroSetView | None, body: MacroSetBase | None = None) -> dict[str, Any]:
    """The form's texts: the typed body, the stored set, or empty."""
    if body is not None:
        return {"name": body.name or "", "nutrients": {key: getattr(body, key) for key in metrics.NUTRIENTS}}
    if view is None:
        return {"name": "", "nutrients": {}}
    texts = {key: show.input_text(nutrient_kind(key), value) for key, value in view.nutrients.items()}
    return {"name": view.name, "nutrients": texts}


def _context(request: Request, view: MacroSetView | None, **overrides: Any) -> dict[str, Any]:
    """Everything the set templates read, with the quiet defaults; routes override what they show."""
    context: dict[str, Any] = {
        "macro_set": view,
        "form": _values(Display(request.app.state.catalog), view),
        "errors": NO_ERRORS,
        "saved": False,
        "refresh": False,
        "announce": None,
        "oob": False,
        "archive_focus": None,
        "archive_slot": None,
        "creating": view is None,
        "ids": SET_FIELDS,
        "others": OTHERS,
        "more_open": False,
    }
    return {**context, **overrides}


def _more_open(form: dict[str, Any], errors: Any) -> bool:
    return any(form["nutrients"].get(key) or errors.get(SET_FIELDS[key]) for key in OTHERS)


def _get(request: Request, set_id: int) -> MacroSetView:
    return macro_sets.get(requests.engine(request), device_user(request), set_id)


# --- list and new


@router.get(LIST_PATH, response_class=HTMLResponse)
def sets_page(request: Request, archives: str | None = None) -> HTMLResponse:
    """The saved sets (live ones, or the archived ones with `?archives=1`)."""
    archived = archives == "1"
    found = macro_sets.list_sets(requests.engine(request), device_user(request), archived=archived)
    context = {"sets": found, "archived": archived, "title_key": "macro_sets.title"}
    return render(request, "macro_sets.html", context)


@router.get(LIST_PATH + "/nouveau", response_class=HTMLResponse)
def new_set(request: Request) -> HTMLResponse:
    """The create form."""
    context = _context(request, None, title_key="macro_sets.new")
    return render(request, "macro_set_new.html", context)


@router.post(LIST_PATH, response_class=HTMLResponse)
def create_set(request: Request, body: MacroSetBody) -> Response:
    """Create the set → its page."""
    try:
        set_id = macro_sets.create(
            requests.engine(request), device_user(request), _form(body), requests.now(request)
        )
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, SET_FIELDS, SET_FIELDS["name"])
        form = _values(Display(request.app.state.catalog), None, body)
        context = _context(
            request,
            None,
            form=form,
            errors=errors,
            announce=errors.first_message,
            more_open=_more_open(form, errors),
        )
        return render(request, "macro_set_form.html", context)
    return Response(status_code=204, headers={"HX-Redirect": f"{LIST_PATH}/{set_id}"})


# --- the set page


def _page_context(request: Request, view: MacroSetView, **overrides: Any) -> dict[str, Any]:
    form = overrides.get("form") or _values(Display(request.app.state.catalog), view)
    errors = overrides.get("errors", NO_ERRORS)
    return _context(request, view, **{**overrides, "form": form, "more_open": _more_open(form, errors)})


@router.get(LIST_PATH + "/{set_id}", response_class=HTMLResponse)
def set_page(request: Request, set_id: RowId) -> HTMLResponse:
    """The set page: values, edit form, archive."""
    view = _get(request, set_id)
    return render(request, "macro_set.html", _page_context(request, view, page_title=view.name))


@router.patch(LIST_PATH + "/{set_id}", response_class=HTMLResponse)
def update_set(request: Request, set_id: RowId, body: MacroSetBody) -> HTMLResponse:
    """Save the set; the form comes back saved or with its refusals, the title and the values are
    refreshed out of band."""
    view = _get(request, set_id)
    try:
        saved = macro_sets.update(requests.engine(request), device_user(request), set_id, _form(body))
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, SET_FIELDS, SET_FIELDS["name"])
        form = _values(Display(request.app.state.catalog), view, body)
        context = _page_context(request, view, form=form, errors=errors, announce=errors.first_message)
        return render(request, "macro_set_form.html", context)
    context = _page_context(
        request,
        saved,
        saved=True,
        refresh=True,
        announce=requests.text(request, "macro_sets.saved"),
    )
    return render(request, "macro_set_form.html", context)


# --- archive


def _archive_response(
    request: Request, view: MacroSetView, focus: str, key: str, slot: str | None = None
) -> HTMLResponse:
    context = _page_context(
        request,
        view,
        archive_focus=focus,
        archive_slot=slot,
        oob=True,
        announce=slot or requests.text(request, key),
    )
    return render(request, "macro_set_archive.html", context)


@router.post(LIST_PATH + "/{set_id}/archive", response_class=HTMLResponse)
def archive_set(request: Request, set_id: RowId) -> HTMLResponse:
    """Archive the set (no longer offered in the journal, past days unchanged)."""
    view = macro_sets.set_archived(
        requests.engine(request), device_user(request), set_id, requests.now(request)
    )
    return _archive_response(request, view, "restore", "macro_sets.archived_announce")


@router.delete(LIST_PATH + "/{set_id}/archive", response_class=HTMLResponse)
def restore_set(request: Request, set_id: RowId) -> HTMLResponse:
    """Restore the set; refused while a live set has its name."""
    try:
        view = macro_sets.set_archived(requests.engine(request), device_user(request), set_id, None)
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, {}, "plat-archivage")
        return _archive_response(
            request, _get(request, set_id), "restore", "macro_sets.archived_announce", errors.first_message
        )
    return _archive_response(request, view, "archive", "macro_sets.restored_announce")
