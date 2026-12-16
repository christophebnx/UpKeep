"""Food pages (docs/ui-spec.md "N1 — "; D-050, D-120 to D-123). Thin: JSON body → `services.foods`
→ page or fragment. Refused input re-renders the fragment `200` (D-050); an unknown or foreign id
is a 404.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, Field, create_model

from upkeep.domain import metrics, units
from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.domain.foods import PART_OF, nutrient_kind
from upkeep.domain.vocabulary import FOOD_STATES, PROVENANCE_CONFIDENCES
from upkeep.services import foods, recipes
from upkeep.services.foods import FoodDetail, FoodForm
from upkeep.web.auth import device_user
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, FormErrors, RowId, form_errors
from upkeep.web.rendering import render

router = APIRouter()

TEXT_MAX = 200
LIST_PATH = "/aliments"
SEARCH_PATH = LIST_PATH + "/recherche"
SAVED_KEY = "status.saved"
# problem field -> input id of the food form
FOOD_IDS = {
    "name": "aliment-nom",
    "state": "aliment-etat-raw",
    "confidence": "aliment-confiance-low",
    **{key: f"aliment-nutriment-{key}" for key in metrics.NUTRIENTS},
}
ADD_PORTION_IDS = {"label": "portion-nouvelle", "grams": "portion-grammes"}
ALIAS_ID = "alias-nouveau"
PORTION_NEW = "portion-nouvelle"
EMPTY_PORTION = {"label": "", "grams": ""}


class _FoodBase(BaseModel):
    """Text fields of the food form; the nutrient fields are added from `metrics.NUTRIENTS`."""

    name: str | None = Field(default=None, max_length=TEXT_MAX)
    state: str | None = Field(default=None, max_length=TEXT_MAX)
    confidence: str | None = Field(default=None, max_length=TEXT_MAX)

    def form(self) -> FoodForm:
        """The service form: the nutrients by key."""
        nutrients = {key: getattr(self, key) for key in metrics.NUTRIENTS}
        return FoodForm(self.name, self.state, self.confidence, nutrients)


FoodBody = create_model(
    "FoodBody",
    __base__=_FoodBase,
    **{key: (str | None, Field(default=None, max_length=TEXT_MAX)) for key in metrics.NUTRIENTS},
)
"""JSON body of the food form (`json-enc`): one string per nutrient key."""


class PortionBody(BaseModel):
    """A portion as typed: its label and its grams."""

    label: str | None = Field(default=None, max_length=TEXT_MAX)
    grams: str | None = Field(default=None, max_length=TEXT_MAX)


class AliasBody(BaseModel):
    """A new alias."""

    alias: str | None = Field(default=None, max_length=TEXT_MAX)


def _engine(request: Request) -> Any:
    return request.app.state.engine


def _text(request: Request, key: str, **params: object) -> str:
    return str(request.app.state.catalog.text(key, **params))


def _show(request: Request) -> Display:
    return Display(request.app.state.catalog)


# --- list and search


def _results_context(request: Request, q: str, show_archived: bool) -> dict[str, Any]:
    user, engine = device_user(request), _engine(request)
    if q.strip():
        found = foods.search(engine, user, q, include_archived=show_archived)
    else:
        found = foods.list_foods(engine, user, include_archived=show_archived)
    return {"q": q, "show_archived": show_archived, "foods": found, "count": len(found)}


@router.get(LIST_PATH, response_class=HTMLResponse)
def foods_page(request: Request, q: str = "", archives: str | None = None) -> HTMLResponse:
    """The food list with its search box (the personal foods when the search is empty)."""
    context = _results_context(request, q[:TEXT_MAX], archives == "1")
    return render(request, "foods.html", {**context, "title_key": "foods.title", "section": "foods"})


@router.get(SEARCH_PATH, response_class=HTMLResponse)
def search_foods(request: Request, q: str = "", archives: str | None = None) -> Response:
    """The results fragment for htmx (URL kept in the history); a navigation gets the page."""
    query = {"q": q[:TEXT_MAX], **({"archives": "1"} if archives == "1" else {})}
    page_url = f"{LIST_PATH}?{urlencode(query)}"
    if "hx-request" not in request.headers:
        return RedirectResponse(page_url, status_code=303)
    context = _results_context(request, q[:TEXT_MAX], archives == "1")
    response = render(request, "food_results.html", {**context, "announce_count": True})
    response.headers["HX-Replace-Url"] = page_url
    return response


# --- page context


def _detail(request: Request, food_id: int) -> FoodDetail:
    return foods.get_detail(_engine(request), device_user(request), food_id)


def _form_values(request: Request, detail: FoodDetail | None, body: Any = None) -> dict[str, Any]:
    """The food form's values: the typed body, the stored food, or empty."""
    if body is not None:
        return {
            "name": body.name or "",
            "state": body.state,
            "confidence": body.confidence or "",
            "nutrients": {key: getattr(body, key) or "" for key in metrics.NUTRIENTS},
        }
    if detail is None:
        return {
            "name": "",
            "state": None,
            "confidence": "",
            "nutrients": dict.fromkeys(metrics.NUTRIENTS, ""),
        }
    show, food = _show(request), detail.food
    return {
        "name": food.name,
        "state": food.state,
        "confidence": food.provenance.confidence or "",
        "nutrients": {
            key: show.input_text(nutrient_kind(key), value) for key, value in food.nutrients.items()
        },
    }


def _context(request: Request, detail: FoodDetail | None, **overrides: Any) -> dict[str, Any]:
    """Everything the food templates read, with the quiet defaults; routes override what they show."""
    context: dict[str, Any] = {
        "detail": detail,
        "form": _form_values(request, detail),
        "errors": NO_ERRORS,
        "saved": False,
        "states": FOOD_STATES,
        "confidences": PROVENANCE_CONFIDENCES,
        "nutrient_keys": metrics.NUTRIENTS,
        "part_of": PART_OF,
        "add_errors": NO_ERRORS,
        "add_values": EMPTY_PORTION,
        "edit_errors": NO_ERRORS,
        "edit_values": EMPTY_PORTION,
        "edit_id": None,
        "portion_focus": None,
        "alias_errors": NO_ERRORS,
        "alias_value": "",
        "alias_focus": False,
        "archive_focus": None,
        "copy_of": None,
        "announce": None,
        "oob": False,
        "refresh": False,
    }
    return {**context, **overrides}


def food_form_context(request: Request, **overrides: Any) -> dict[str, Any]:
    """The context of the new-food form, for pages that embed it (A1's estimate form)."""
    return _context(request, None, **overrides)


# --- create and edit


@router.get(LIST_PATH + "/nouveau", response_class=HTMLResponse)
def new_food(request: Request) -> HTMLResponse:
    """The create form."""
    context = _context(request, None, title_key="food.new_title", section="foods")
    return render(request, "food_new.html", context)


@router.post(LIST_PATH, response_class=HTMLResponse)
def create_food(request: Request, body: FoodBody) -> Response:
    """Create the food → its page (the next step is a portion)."""
    try:
        food_id = foods.create(_engine(request), device_user(request), body.form(), request.app.state.clock())
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, FOOD_IDS, "aliment-nom")
        values = _form_values(request, None, body)
        context = _context(request, None, form=values, errors=errors, announce=errors.first_message)
        return render(request, "food_form.html", context)
    return Response(status_code=204, headers={"HX-Redirect": f"{LIST_PATH}/{food_id}"})


def _copy_context(request: Request, detail: FoodDetail, **overrides: Any) -> dict[str, Any]:
    return _context(request, detail, copy_of=detail.food, **overrides)


@router.get(LIST_PATH + "/{food_id}/copie", response_class=HTMLResponse)
def copy_food_page(request: Request, food_id: RowId) -> HTMLResponse:
    """The create form prefilled with a CIQUAL food's values (nothing is written until saved)."""
    detail = foods.copy_form(_engine(request), device_user(request), food_id)
    title = _text(request, "food.copy_title", name=detail.food.name)
    return render(
        request, "food_copy.html", _copy_context(request, detail, page_title=title, section="foods")
    )


@router.post(LIST_PATH + "/{food_id}/copie", response_class=HTMLResponse)
def copy_food(request: Request, food_id: RowId, body: FoodBody) -> Response:
    """Create the personal copy → its page; a refusal re-renders the form."""
    engine, user = _engine(request), device_user(request)
    try:
        copy_id = foods.create_copy(engine, user, food_id, body.form(), request.app.state.clock())
    except CatalogError as error:
        detail = foods.copy_form(engine, user, food_id)
        errors = form_errors(request.app.state.catalog, error, FOOD_IDS, "aliment-nom")
        values = _form_values(request, None, body)
        context = _copy_context(request, detail, form=values, errors=errors, announce=errors.first_message)
        return render(request, "food_form.html", context)
    return Response(status_code=204, headers={"HX-Redirect": f"{LIST_PATH}/{copy_id}"})


@router.get(LIST_PATH + "/{food_id}", response_class=HTMLResponse)
def food_page(request: Request, food_id: RowId) -> Response:
    """The food page: values, portions, aliases, edit form, archive. A recipe's id goes to the
    recipe page (D-140)."""
    try:
        detail = _detail(request, food_id)
    except NotFoundError:
        recipes.get(_engine(request), device_user(request), food_id)  # not a recipe either: 404
        return RedirectResponse(f"/recettes/{food_id}", status_code=303)
    context = _context(request, detail, page_title=detail.food.name, section="foods")
    return render(request, "food.html", context)


@router.patch(LIST_PATH + "/{food_id}", response_class=HTMLResponse)
def update_food(request: Request, food_id: RowId, body: FoodBody) -> HTMLResponse:
    """Save the food; the form comes back saved or with its refusals."""
    detail = _detail(request, food_id)
    try:
        foods.update(_engine(request), device_user(request), food_id, body.form())
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, FOOD_IDS, "aliment-nom")
        values = _form_values(request, detail, body)
        context = _context(request, detail, form=values, errors=errors, announce=errors.first_message)
        return render(request, "food_form.html", context)
    saved = _detail(request, food_id)
    context = _context(request, saved, saved=True, refresh=True, announce=_text(request, SAVED_KEY))
    return render(request, "food_form.html", context)


# --- archive


def _archive_response(request: Request, food_id: int, focus: str, key: str) -> HTMLResponse:
    context = _context(
        request, _detail(request, food_id), archive_focus=focus, oob=True, announce=_text(request, key)
    )
    return render(request, "food_archive.html", context)


@router.post(LIST_PATH + "/{food_id}/archive", response_class=HTMLResponse)
def archive_food(request: Request, food_id: RowId) -> HTMLResponse:
    """Archive the food (hidden from search, past entries stay readable)."""
    foods.set_archived(_engine(request), device_user(request), food_id, request.app.state.clock())
    return _archive_response(request, food_id, "restore", "food.archived_announce")


@router.delete(LIST_PATH + "/{food_id}/archive", response_class=HTMLResponse)
def restore_food(request: Request, food_id: RowId) -> HTMLResponse:
    """Restore the food."""
    foods.set_archived(_engine(request), device_user(request), food_id, None)
    return _archive_response(request, food_id, "archive", "food.restored_announce")


# --- aliases


def _alias_owner(request: Request, food_id: int) -> Any:
    """What the alias block reads (`food.id`, `food.archived`, `aliases`): the food's detail, or
    a recipe's (a recipe takes aliases too, D-140)."""
    try:
        return _detail(request, food_id)
    except NotFoundError:
        view = recipes.get(_engine(request), device_user(request), food_id)
        return SimpleNamespace(food=SimpleNamespace(id=view.id, archived=view.archived), aliases=view.aliases)


def _aliases_response(
    request: Request,
    food_id: int,
    *,
    errors: FormErrors = NO_ERRORS,
    value: str = "",
    announce: str | None = None,
) -> HTMLResponse:
    context = _context(
        request,
        None,
        alias_errors=errors,
        alias_value=value,
        alias_focus=True,
        announce=announce,
    )
    context["detail"] = _alias_owner(request, food_id)
    return render(request, "food_aliases.html", context)


@router.post(LIST_PATH + "/{food_id}/alias", response_class=HTMLResponse)
def add_alias(request: Request, food_id: RowId, body: AliasBody) -> HTMLResponse:
    """Add an alias; the input comes back empty and focused (aliases often come in twos)."""
    try:
        alias = foods.add_alias(_engine(request), device_user(request), food_id, body.alias)
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, {}, ALIAS_ID)
        return _aliases_response(
            request, food_id, errors=errors, value=body.alias or "", announce=errors.first_message
        )
    return _aliases_response(request, food_id, announce=_text(request, "food.alias_added", alias=alias))


@router.delete(LIST_PATH + "/{food_id}/alias/{alias_id}", response_class=HTMLResponse)
def remove_alias(request: Request, food_id: RowId, alias_id: RowId) -> HTMLResponse:
    """Remove an alias."""
    try:
        alias = foods.remove_alias(_engine(request), device_user(request), food_id, alias_id)
    except CatalogError as error:
        message = form_errors(request.app.state.catalog, error, {}, ALIAS_ID).first_message
        return _aliases_response(request, food_id, announce=message)
    return _aliases_response(request, food_id, announce=_text(request, "food.alias_removed", alias=alias))


# --- portions


def _portions_response(request: Request, food_id: int, **overrides: Any) -> HTMLResponse:
    context = _context(request, _detail(request, food_id), **overrides)
    return render(request, "food_portions.html", context)


@router.post(LIST_PATH + "/{food_id}/portions", response_class=HTMLResponse)
def add_portion(request: Request, food_id: RowId, body: PortionBody) -> HTMLResponse:
    """Add a portion; the add form comes back empty and focused (portions come in twos)."""
    engine, user = _engine(request), device_user(request)
    try:
        portion_id = foods.add_portion(engine, user, food_id, body.label, body.grams)
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, ADD_PORTION_IDS, PORTION_NEW)
        values = {"label": body.label or "", "grams": body.grams or ""}
        return _portions_response(
            request, food_id, add_errors=errors, add_values=values, announce=errors.first_message
        )
    return _portions_response(
        request, food_id, portion_focus=PORTION_NEW, announce=_added(request, food_id, portion_id)
    )


def _added(request: Request, food_id: int, portion_id: int) -> str:
    """The announcement of a portion just added: its label and its grams as stored."""
    portion = next(p for p in _detail(request, food_id).portions if p.id == portion_id)
    return _text(
        request,
        "food.portion_added",
        label=portion.label,
        grams=_show(request).value(units.GRAMS, portion.grams),
    )


@router.patch(LIST_PATH + "/{food_id}/portions/{portion_id}", response_class=HTMLResponse)
def update_portion(request: Request, food_id: RowId, portion_id: RowId, body: PortionBody) -> HTMLResponse:
    """Edit a portion; the row's « Modifier » keeps the focus."""
    focus = f"portion-{portion_id}-modifier"
    try:
        foods.update_portion(
            _engine(request), device_user(request), food_id, portion_id, body.label, body.grams
        )
    except CatalogError as error:
        ids = {"label": f"portion-{portion_id}-libelle", "grams": f"portion-{portion_id}-grammes"}
        errors = form_errors(request.app.state.catalog, error, ids, ids["label"])
        values = {"label": body.label or "", "grams": body.grams or ""}
        return _portions_response(
            request,
            food_id,
            edit_errors=errors,
            edit_values=values,
            edit_id=portion_id,
            announce=errors.first_message,
        )
    announce = _text(request, "food.portion_saved", label=(body.label or "").strip())
    return _portions_response(request, food_id, portion_focus=focus, announce=announce)


@router.delete(LIST_PATH + "/{food_id}/portions/{portion_id}", response_class=HTMLResponse)
def remove_portion(request: Request, food_id: RowId, portion_id: RowId) -> HTMLResponse:
    """Remove (soft delete) a portion; the add form takes the focus."""
    label = next((p.label for p in _detail(request, food_id).portions if p.id == portion_id), "")
    try:
        foods.remove_portion(
            _engine(request), device_user(request), food_id, portion_id, request.app.state.clock()
        )
    except CatalogError as error:
        message = form_errors(request.app.state.catalog, error, {}, PORTION_NEW).first_message
        return _portions_response(request, food_id, announce=message)
    announce = _text(request, "food.portion_removed", label=label)
    return _portions_response(request, food_id, portion_focus=PORTION_NEW, announce=announce)
