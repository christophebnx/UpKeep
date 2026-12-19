"""Recipe pages (docs/ui-spec.md "N3 — Recipes"; D-050, D-140, D-141). Thin: JSON body →
`services.recipes` → page or fragment. Refused input re-renders the fragment `200` (D-050); an
unknown or foreign id is a 404. A recipe's id in a path is its food id.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from upkeep.domain import units
from upkeep.domain.catalog import CatalogError
from upkeep.services import foods, recipes
from upkeep.services.recipes import RecipeForm, RecipeView
from upkeep.web import requests
from upkeep.web.auth import device_user
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, RowId, form_errors, row_id
from upkeep.web.rendering import render

router = APIRouter()

TEXT_MAX = 200
LIST_PATH = "/recettes"
FORM_IDS = {"name": "recette-nom", "servings": "recette-portions", "cooked_grams": "recette-cuit"}
DEFAULT_SERVINGS = "4"
SEARCH_ID = "ingredient-recherche"
SAVED_KEY = "status.saved"


class RecipeBody(BaseModel):
    """A recipe as typed: name, servings, cooked weight (grams)."""

    name: str | None = Field(default=None, max_length=TEXT_MAX)
    servings: str | None = Field(default=None, max_length=TEXT_MAX)
    cooked_grams: str | None = Field(default=None, max_length=TEXT_MAX)

    def form(self) -> RecipeForm:
        """The service form."""
        return RecipeForm(self.name, self.servings, self.cooked_grams)


class ItemBody(BaseModel):
    """An ingredient as typed: the food (add) and its grams."""

    food_id: int | None = None
    grams: str | None = Field(default=None, max_length=TEXT_MAX)


def _show(request: Request) -> Display:
    return Display(request.app.state.catalog)


def _view(request: Request, recipe_id: int) -> RecipeView:
    return recipes.get(requests.engine(request), device_user(request), recipe_id)


def _form_values(view: RecipeView | None, body: RecipeBody | None = None) -> dict[str, str]:
    """The recipe form's values: the typed body, the stored recipe, or the new-recipe defaults."""
    if body is not None:
        return {
            "name": body.name or "",
            "servings": body.servings or "",
            "cooked_grams": body.cooked_grams or "",
        }
    if view is None:
        return {"name": "", "servings": DEFAULT_SERVINGS, "cooked_grams": ""}
    cooked = "" if view.cooked_grams is None else units.input_text(units.GRAMS, view.cooked_grams)
    return {"name": view.name, "servings": str(view.servings), "cooked_grams": cooked}


def _context(request: Request, view: RecipeView | None, **overrides: Any) -> dict[str, Any]:
    """Everything the recipe templates read, with the quiet defaults; routes override what they show."""
    context: dict[str, Any] = {
        "recipe": view,
        "form": _form_values(view),
        "errors": NO_ERRORS,
        "saved": False,
        "results": None,
        "q": "",
        "result_food": None,
        "add_errors": NO_ERRORS,
        "add_grams": "",
        "edit_id": None,
        "edit_errors": NO_ERRORS,
        "edit_grams": "",
        "item_focus": None,
        "announce": None,
        "oob": False,
        "refresh": False,
        "archive_focus": None,
        "alias_focus": False,
        "alias_value": "",
        "alias_errors": NO_ERRORS,
        "creating": False,
        "section": "recipes",
    }
    if view is not None:
        context["detail"] = SimpleNamespace(
            food=SimpleNamespace(id=view.id, archived=view.archived), aliases=view.aliases
        )
    return {**context, **overrides}


# --- list and new


@router.get(LIST_PATH, response_class=HTMLResponse)
def recipes_page(request: Request, archives: str | None = None) -> HTMLResponse:
    """The recipe list (live ones, or the archived ones with `?archives=1`)."""
    archived = archives == "1"
    found = recipes.list_recipes(requests.engine(request), device_user(request), archived=archived)
    context = {"recipes": found, "archived": archived, "title_key": "recipes.title", "section": "recipes"}
    return render(request, "recipes.html", context)


@router.get(LIST_PATH + "/nouvelle", response_class=HTMLResponse)
def new_recipe(request: Request) -> HTMLResponse:
    """The create form."""
    context = _context(request, None, title_key="recipe.new_title", creating=True)
    return render(request, "recipe_new.html", context)


@router.post(LIST_PATH, response_class=HTMLResponse)
def create_recipe(request: Request, body: RecipeBody) -> Response:
    """Create the recipe → its page (the ingredients come next)."""
    try:
        recipe_id = recipes.create(
            requests.engine(request), device_user(request), body.form(), requests.now(request)
        )
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, FORM_IDS, "recette-nom")
        context = _context(
            request,
            None,
            form=_form_values(None, body),
            errors=errors,
            announce=errors.first_message,
            creating=True,
        )
        return render(request, "recipe_form.html", context)
    return Response(status_code=204, headers={"HX-Redirect": f"{LIST_PATH}/{recipe_id}"})


# --- the recipe page


@router.get(LIST_PATH + "/{recipe_id}", response_class=HTMLResponse)
def recipe_page(request: Request, recipe_id: RowId) -> HTMLResponse:
    """The recipe page: values, ingredients, edit form, aliases, archive."""
    view = _view(request, recipe_id)
    return render(request, "recipe.html", _context(request, view, page_title=view.name))


@router.patch(LIST_PATH + "/{recipe_id}", response_class=HTMLResponse)
def update_recipe(request: Request, recipe_id: RowId, body: RecipeBody) -> HTMLResponse:
    """Save the recipe; the form comes back saved or with its refusals, the title and the
    nutrients are refreshed out of band."""
    view = _view(request, recipe_id)
    try:
        recipes.update(requests.engine(request), device_user(request), recipe_id, body.form())
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, FORM_IDS, "recette-nom")
        context = _context(
            request, view, form=_form_values(view, body), errors=errors, announce=errors.first_message
        )
        return render(request, "recipe_form.html", context)
    saved = _view(request, recipe_id)
    context = _context(
        request, saved, saved=True, refresh=True, announce=requests.text(request, "recipe.saved_announce")
    )
    return render(request, "recipe_form.html", context)


# --- ingredients


def _items_response(request: Request, recipe_id: int, **overrides: Any) -> HTMLResponse:
    """The ingredients section, the nutrients and the announcement out of band."""
    context = _context(request, _view(request, recipe_id), refresh=True, **overrides)
    return render(request, "recipe_items.html", context)


@router.get(LIST_PATH + "/{recipe_id}/ingredients/recherche", response_class=HTMLResponse)
def search_ingredients(request: Request, recipe_id: RowId, q: str = "") -> HTMLResponse:
    """The ingredient search results (foods only, no recipe)."""
    view = _view(request, recipe_id)
    query = q[:TEXT_MAX]
    found = (
        recipes.search_ingredients(requests.engine(request), device_user(request), query)
        if query.strip()
        else []
    )
    context = _context(request, view, results=found, q=query, announce_count=bool(query.strip()))
    return render(request, "recipe_item_results.html", context)


@router.post(LIST_PATH + "/{recipe_id}/ingredients", response_class=HTMLResponse)
def add_item(request: Request, recipe_id: RowId, body: ItemBody) -> HTMLResponse:
    """Add an ingredient; the list and the nutrients refresh, the search comes back emptied."""
    engine, user = requests.engine(request), device_user(request)
    food_id = row_id(body.food_id if body.food_id is not None else 0)
    try:
        recipes.add_item(engine, user, recipe_id, food_id, body.grams)
    except CatalogError as error:
        ids = {"grams": f"resultat-{food_id}-grammes"}
        errors = form_errors(request.app.state.catalog, error, ids, ids["grams"])
        return _items_response(
            request,
            recipe_id,
            result_food=foods.summary(engine, user, food_id),
            add_errors=errors,
            add_grams=body.grams or "",
            announce=errors.first_message,
        )
    view = _view(request, recipe_id)
    item = next(i for i in view.items if i.food_id == food_id)
    announce = requests.text(
        request, "recipe.item_added", food=item.name, grams=_show(request).value("grams", item.grams)
    )
    return _items_response(request, recipe_id, item_focus=SEARCH_ID, announce=announce)


@router.patch(LIST_PATH + "/{recipe_id}/ingredients/{item_id}", response_class=HTMLResponse)
def update_item(request: Request, recipe_id: RowId, item_id: RowId, body: ItemBody) -> HTMLResponse:
    """Change an ingredient's grams; its « Modifier » keeps the focus."""
    name = next((i.name for i in _view(request, recipe_id).items if i.id == item_id), "")
    try:
        recipes.update_item(requests.engine(request), device_user(request), recipe_id, item_id, body.grams)
    except CatalogError as error:
        ids = {"grams": f"ingredient-{item_id}-grammes"}
        errors = form_errors(request.app.state.catalog, error, ids, ids["grams"])
        return _items_response(
            request,
            recipe_id,
            edit_id=item_id,
            edit_errors=errors,
            edit_grams=body.grams or "",
            announce=errors.first_message,
        )
    announce = requests.text(request, "recipe.item_saved", food=name)
    return _items_response(request, recipe_id, item_focus=f"ingredient-{item_id}-modifier", announce=announce)


@router.delete(LIST_PATH + "/{recipe_id}/ingredients/{item_id}", response_class=HTMLResponse)
def remove_item(request: Request, recipe_id: RowId, item_id: RowId) -> HTMLResponse:
    """Remove (soft delete) an ingredient; the search takes the focus."""
    name = next((i.name for i in _view(request, recipe_id).items if i.id == item_id), "")
    recipes.remove_item(
        requests.engine(request), device_user(request), recipe_id, item_id, requests.now(request)
    )
    announce = requests.text(request, "recipe.item_removed", food=name)
    return _items_response(request, recipe_id, item_focus=SEARCH_ID, announce=announce)


# --- archive


def _archive_response(request: Request, recipe_id: int, focus: str, key: str) -> HTMLResponse:
    context = _context(
        request,
        _view(request, recipe_id),
        archive_focus=focus,
        oob=True,
        announce=requests.text(request, key),
    )
    return render(request, "recipe_archive.html", context)


@router.post(LIST_PATH + "/{recipe_id}/archive", response_class=HTMLResponse)
def archive_recipe(request: Request, recipe_id: RowId) -> HTMLResponse:
    """Archive the recipe (hidden from search, past days stay readable)."""
    recipes.set_archived(requests.engine(request), device_user(request), recipe_id, requests.now(request))
    return _archive_response(request, recipe_id, "restore", "recipe.archived_announce")


@router.delete(LIST_PATH + "/{recipe_id}/archive", response_class=HTMLResponse)
def restore_recipe(request: Request, recipe_id: RowId) -> HTMLResponse:
    """Restore the recipe."""
    recipes.set_archived(requests.engine(request), device_user(request), recipe_id, None)
    return _archive_response(request, recipe_id, "archive", "recipe.restored_announce")
