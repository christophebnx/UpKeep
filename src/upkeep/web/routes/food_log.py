"""The food log pages (docs/ui-spec.md "N3 — "; D-050, D-142 to D-146). Thin: JSON body →
`services.food_log` → a day page or fragment. Refused input re-renders the fragment `200`
(D-050); an unknown or foreign id, or an invalid date, is a 404. The day view is built from a
list of panels (`day_panels`): E1, N4 and G1 append theirs there.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from upkeep.domain import metrics
from upkeep.domain.catalog import CatalogError, Problem
from upkeep.domain.foods import nutrient_kind
from upkeep.domain.timestamps import parse_day
from upkeep.domain.vocabulary import MEALS
from upkeep.services import food_log, macro_sets, nutrition_days
from upkeep.services.food_log import (
    DayView,
    EntryChange,
    EntryFormView,
    EntryInput,
    QuickEntryView,
    QuickInput,
    SetFormView,
)
from upkeep.services.nutrition_plans import DayPlanView
from upkeep.web import requests
from upkeep.web.auth import device_user
from upkeep.web.display import Display
from upkeep.web.forms import (
    NO_ERRORS,
    FormErrors,
    RowId,
    checked,
    form_errors,
    nutrient_body,
    row_id,
    select_id,
    tapped_control,
)
from upkeep.web.rendering import render

router = APIRouter()

TEXT_MAX = 200
BASE = "/nutrition"
GENERAL_ID = "saisie-general"
# problem field -> input id of the quantity form (prefixed per form)
FORM_FIELDS = {
    "grams": "grammes",
    "count": "nombre",
    "portion": "portion",
    "servings": "portions",
    "quantity": "quantite",
    "meal": "repas",
    "precision": "precision",
}
# problem field -> input id suffix of the quick entry form (prefixed per form, N5)
QUICK_FIELDS = {
    "energy": "energie",
    "protein": "proteines",
    "carbohydrate": "glucides",
    "sugars": "sucres",
    "fat": "lipides",
    "saturated_fat": "satures",
    "fibre": "fibres",
    "salt": "sel",
    "label": "libelle",
    "meal": "repas",
}
QUICK_OTHERS = ("sugars", "saturated_fat", "fibre", "salt")  # the fold « Autres nutriments »


@dataclass(frozen=True)
class DayPanel:
    """One panel of the day view: its template (reading `view`) and extra context."""

    template: str
    context: Mapping[str, Any] = field(default_factory=dict)


def day_panels(request: Request, view: DayView) -> list[DayPanel]:
    """The panels beside the meals. N3: the day totals; E1: the day's energy; N4: the day judged
    against its plan; G1 (goal summary) appends its own here, without touching the day template.
    Energy and plan come from the one judged-day composition (`nutrition_days`, D-331), as on the
    macros page; R5 (D-320)."""
    found = nutrition_days.nutrition_day(requests.engine(request), device_user(request), view.date)
    plan = DayPlanView(found.plan, found.judgements)
    return [
        DayPanel("food_log_totals.html"),
        DayPanel("food_log_energy.html", {"energy": found.energy, "eaten": view.totals}),
        DayPanel("food_log_plan.html", {"plan": plan}),
    ]


class EntryBody(BaseModel):
    """An entry as typed: the meal, a food (add), a chip's portion or servings, quantity texts."""

    meal: str | None = Field(default=None, max_length=TEXT_MAX)
    food_id: int | None = None
    portion_id: str | int | None = None
    grams: str | None = Field(default=None, max_length=TEXT_MAX)
    servings: str | None = Field(default=None, max_length=TEXT_MAX)
    precision: str | None = Field(default=None, max_length=TEXT_MAX)
    count: str | None = Field(default=None, max_length=TEXT_MAX)

    def entry(self, food_id: int) -> EntryInput:
        """The service input for `food_id`."""
        portion = select_id(None if self.portion_id is None else str(self.portion_id))
        return EntryInput(self.meal, food_id, portion, self.grams, self.servings, self.precision, self.count)

    @property
    def is_chip(self) -> bool:
        """A chip sends no precision (the quantity form always does)."""
        return self.precision is None


class QuickBase(BaseModel):
    """A quick entry as typed: the meal and an optional label (the nutrients are added below)."""

    meal: str | None = Field(default=None, max_length=TEXT_MAX)
    label: str | None = Field(default=None, max_length=TEXT_MAX)
    save_set: str | None = Field(default=None, max_length=TEXT_MAX)

    def nutrients(self) -> dict[str, str | None]:
        """The typed nutrient texts by key (also shown again after a refusal)."""
        return {key: getattr(self, key) for key in metrics.NUTRIENTS}

    def item(self) -> QuickInput:
        """The service input."""
        return QuickInput(self.meal, self.label, self.nutrients(), save_as_set=checked(self.save_set))


QuickBody = nutrient_body("QuickBody", QuickBase, TEXT_MAX)


def _show(request: Request) -> Display:
    return Display(request.app.state.catalog)


def _day(text: str) -> date:
    """The local day of a path or query value; anything else is a 404."""
    found = parse_day(text)
    if found is None:
        raise HTTPException(status_code=404)
    return found


def _meal(key: str | None) -> str:
    if key not in MEALS:
        raise HTTPException(status_code=404)
    return key


def _context(request: Request, view: DayView, **overrides: Any) -> dict[str, Any]:
    """Everything the day templates read, with the quiet defaults; routes override what they show."""
    context: dict[str, Any] = {
        "view": view,
        "local_date": view.date.isoformat(),
        "panels": day_panels(request, view),
        "add_meal": None,
        "add_ctx": None,
        "edit_ctx": None,
        "quick_edit_ctx": None,
        "focus": None,
        "meal_slot": None,
        "complete_slot": None,
        "complete_focus": None,
        "announce": None,
        "oob": False,
    }
    return {**context, **overrides}


def _view(request: Request, local_date: date) -> DayView:
    return food_log.day(requests.engine(request), device_user(request), local_date, requests.today(request))


# --- pages


@router.get(BASE, response_class=HTMLResponse)
def today_page(request: Request, repas: str | None = None, date: str | None = None) -> Response:
    """Today's day view (the URL stays short); `?date=` (the date picker) goes to that day."""
    if date is not None:
        return RedirectResponse(f"{BASE}/{_day(date).isoformat()}", status_code=303)
    return _day_response(request, requests.today(request), repas)


@router.get(BASE + "/{day_text}", response_class=HTMLResponse)
def day_page(request: Request, day_text: str, repas: str | None = None) -> Response:
    """The day view of a local day; `?repas=` opens that meal's add panel."""
    return _day_response(request, _day(day_text), repas)


def _day_response(request: Request, local_date: date, meal: str | None) -> HTMLResponse:
    view = _view(request, local_date)
    overrides: dict[str, Any] = {"page_title": _show(request).day_title(local_date)}
    if meal in MEALS and view.can_log:
        overrides["add_meal"] = meal
        overrides["add_ctx"] = _panel_ctx(request, meal, "")
    return render(
        request, "food_log_day.html", _context(request, view, title_key="food_log.title", **overrides)
    )


# --- the add panel


def _panel_ctx(request: Request, meal: str, query: str, slot: str | None = None) -> dict[str, Any]:
    engine, user = requests.engine(request), device_user(request)
    found = food_log.search_foods(engine, user, query, meal)
    sets = macro_sets.loggable(engine, user, query)
    return {"kind": "panel", "meal": meal, "foods": found, "sets": sets, "q": query, "slot": slot}


def _meal_context(request: Request, local_date: date, meal: str, **overrides: Any) -> dict[str, Any]:
    view = _view(request, local_date)
    context = _context(request, view, **overrides)
    context["meal"] = next(m for m in view.meals if m.key == meal)
    return context


@router.get(BASE + "/{day_text}/ajout", response_class=HTMLResponse)
def add_panel(
    request: Request, day_text: str, repas: str | None = None, ferme: str | None = None
) -> Response:
    """The add panel of a meal (htmx fragment); `ferme=1` gives the closed state (the button).
    A navigation gets the day page with the panel open."""
    local_date, meal = _day(day_text), _meal(repas)
    if "hx-request" not in request.headers:
        target = f"{BASE}/{local_date.isoformat()}?repas={meal}#repas-{meal}"
        return RedirectResponse(target, status_code=303)
    if ferme == "1":
        context = _meal_context(request, local_date, meal)
        return render(request, "food_log_add_button.html", context)
    context = _meal_context(request, local_date, meal, add_meal=meal, add_ctx=_panel_ctx(request, meal, ""))
    return render(request, "food_log_add.html", {**context, "fctx": context["add_ctx"]})


@router.get(BASE + "/{day_text}/recherche", response_class=HTMLResponse)
def search_foods(request: Request, day_text: str, repas: str | None = None, q: str = "") -> HTMLResponse:
    """The results of the add panel: the recent foods of the meal, or the search results."""
    local_date, meal = _day(day_text), _meal(repas)
    ctx = _panel_ctx(request, meal, q[:TEXT_MAX])
    context = _meal_context(
        request, local_date, meal, add_meal=meal, add_ctx=ctx, announce_count=bool(q.strip())
    )
    return render(request, "food_log_results.html", {**context, "fctx": ctx})


# --- the quantity form


def _form_ctx(form: EntryFormView, section_meal: str, errors: FormErrors = NO_ERRORS) -> dict[str, Any]:
    prefix = f"saisie-{form.entry_id}" if form.entry_id else f"saisie-{section_meal}"
    return {"kind": "form", "meal": section_meal, "form": form, "errors": errors, "prefix": prefix}


@router.get(BASE + "/{day_text}/saisie", response_class=HTMLResponse)
def entry_form(
    request: Request,
    day_text: str,
    repas: str | None = None,
    aliment: int | None = None,
    food_id: int | None = None,
    entree: int | None = None,
    grams: str | None = None,
    grammes: str | None = None,
    servings: str | None = None,
    portions: str | None = None,
    count: str | None = None,
    nombre: str | None = None,
    precision: str | None = None,
    meal: str | None = None,
    portion_id: str | None = None,
    pas: str | None = None,
    depuis: str | None = None,
) -> HTMLResponse:
    """The quantity form (add, or edit with `entree`), re-rendered for a portion change or a
    stepper tap (`pas`); nothing is written."""
    local_date, section_meal = _day(day_text), _meal(repas)
    chosen = aliment if aliment is not None else food_id
    if chosen is None:
        raise HTTPException(status_code=404)
    texts = {
        "grams": grams if grams is not None else grammes,
        "servings": servings if servings is not None else portions,
        "count": count if count is not None else nombre,
        "precision": precision,
        "meal": meal,
    }
    form = food_log.entry_form(
        requests.engine(request),
        device_user(request),
        row_id(chosen),
        None if entree is None else row_id(entree),
        texts,
        pas,
        select_id(portion_id),
        select_id(depuis),
    )
    view = _view(request, local_date)
    context = _context(
        request, view, fctx=_form_ctx(form, section_meal), focus=tapped_control(pas, portion_id)
    )
    return render(request, "food_log_entry_form.html", context)


# --- the quick entry form (N5)


def _quick_ctx(
    meal: str,
    entry_id: int | None,
    texts: Mapping[str, str | None],
    label: str | None,
    form_meal: str | None = None,
    errors: FormErrors = NO_ERRORS,
    save_set: bool = False,
) -> dict[str, Any]:
    prefix = f"rapide-{entry_id}" if entry_id else f"rapide-{meal}"
    more_open = any(texts.get(key) or errors.get(f"{prefix}-{QUICK_FIELDS[key]}") for key in QUICK_OTHERS)
    return {
        "kind": "quick",
        "meal": meal,
        "entry_id": entry_id,
        "texts": texts,
        "label": label,
        "form_meal": form_meal,
        "errors": errors,
        "prefix": prefix,
        "ids": QUICK_FIELDS,
        "others": QUICK_OTHERS,
        "more_open": more_open,
        "save_set": save_set,
    }


def _quick_texts(show: Display, entry: QuickEntryView) -> dict[str, str | None]:
    return {key: show.input_text(nutrient_kind(key), value) for key, value in entry.nutrients.items()}


@router.get(BASE + "/{day_text}/rapide", response_class=HTMLResponse)
def quick_form(
    request: Request, day_text: str, repas: str | None = None, entree: int | None = None
) -> Response:
    """The quick entry form (add, or edit with `entree`); nothing is written. A navigation gets
    the day page with the add panel open."""
    local_date, meal = _day(day_text), _meal(repas)
    if "hx-request" not in request.headers:
        target = f"{BASE}/{local_date.isoformat()}?repas={meal}#repas-{meal}"
        return RedirectResponse(target, status_code=303)
    ctx = _quick_ctx(meal, None, {}, None)
    if entree is not None:
        entry = food_log.quick_entry(requests.engine(request), device_user(request), row_id(entree))
        if food_log.quick_date(requests.engine(request), device_user(request), entry.id) != local_date:
            raise HTTPException(status_code=404)
        ctx = _quick_ctx(meal, entry.id, _quick_texts(_show(request), entry), entry.label, entry.meal)
    context = _context(request, _view(request, local_date), qctx=ctx)
    return render(request, "food_log_quick_form.html", context)


# --- the saved set count form (N9)

SET_FIELDS = {"count": "nombre", "date": "general"}  # problem field -> id suffix (prefix `plat-{meal}`)


def _set_ctx(form: SetFormView, meal: str, errors: FormErrors = NO_ERRORS) -> dict[str, Any]:
    return {"kind": "set", "meal": meal, "form": form, "errors": errors, "prefix": f"plat-{meal}"}


@router.get(BASE + "/{day_text}/plat", response_class=HTMLResponse)
def set_form(
    request: Request,
    day_text: str,
    repas: str | None = None,
    plat: int | None = None,
    count: str | None = None,
    pas: str | None = None,
) -> Response:
    """The count form of a saved set, re-rendered for a stepper tap (`pas`); nothing is written. A
    navigation gets the day page with the add panel open."""
    local_date, meal = _day(day_text), _meal(repas)
    if "hx-request" not in request.headers:
        target = f"{BASE}/{local_date.isoformat()}?repas={meal}#repas-{meal}"
        return RedirectResponse(target, status_code=303)
    if plat is None:
        raise HTTPException(status_code=404)
    form = food_log.set_form(requests.engine(request), device_user(request), row_id(plat), count, pas, meal)
    context = _context(
        request, _view(request, local_date), sctx=_set_ctx(form, meal), focus=tapped_control(pas, None)
    )
    return render(request, "food_log_set_form.html", context)


class SetLogBody(BaseModel):
    """A saved set logged: the meal, the set and the count text (the chip sends « 1 »)."""

    meal: str | None = Field(default=None, max_length=TEXT_MAX)
    macro_set_id: int | None = None
    count: str | None = Field(default=None, max_length=TEXT_MAX)


def _set_refusal(
    request: Request, local_date: date, meal: str, error: CatalogError, body: SetLogBody, set_id: int
) -> HTMLResponse:
    """A refused set: the count form with the message on the count field; an archived set (a
    stale panel) gives the add panel with the message in its slot."""
    prefix = f"plat-{meal}"
    ids = {name: f"{prefix}-{suffix}" for name, suffix in SET_FIELDS.items()}
    errors = form_errors(request.app.state.catalog, error, ids, f"{prefix}-general")
    if any(problem.code == "macro_set_archived" for problem in error.problems):
        ctx = _panel_ctx(request, meal, "", slot=errors.first_message)
    else:
        form = food_log.set_form(
            requests.engine(request), device_user(request), set_id, body.count, None, meal
        )
        ctx = _set_ctx(form, meal, errors)
    return _write_response(request, local_date, [meal], errors.first_message, add_meal=meal, add_ctx=ctx)


@router.post(BASE + "/{day_text}/plats", response_class=HTMLResponse)
def log_set(request: Request, day_text: str, body: SetLogBody) -> HTMLResponse:
    """Log a saved set as a quick entry: the meal section, the day panels and the announcement
    come back; a refusal re-renders the count form (or the panel for an archived set)."""
    local_date, meal = _day(day_text), _meal(body.meal)
    if body.macro_set_id is None:
        raise HTTPException(status_code=404)
    set_id = row_id(body.macro_set_id)
    engine, user = requests.engine(request), device_user(request)
    try:
        change = food_log.log_set(
            engine,
            user,
            local_date,
            set_id,
            meal,
            body.count,
            requests.now(request),
            requests.today(request),
        )
    except CatalogError as error:
        return _set_refusal(request, local_date, meal, error, body, set_id)
    view = _view(request, local_date)
    entry = next(q for m in view.meals for q in m.quick_entries if q.id == change.entry_id)
    show = _show(request)
    announce = requests.text(
        request,
        "food_log.set_added",
        label=show.quick_label(entry.label, entry.count),
        energy=show.energy_of(entry.amounts),
        meal=show.meal(meal).lower(),
    )
    return _write_response(request, local_date, [meal], announce, focus=f"ajout-{meal}")


# --- writes


def _write_response(
    request: Request,
    local_date: date,
    meals: list[str],
    announce: str | None,
    **overrides: Any,
) -> HTMLResponse:
    """The first meal section, the other changed meals and the day panels out of band, `#annonce`.
    `meals` keeps its order, not the day's: its first meal is the section the request targets."""
    view = _view(request, local_date)
    context = _context(request, view, announce=announce, **overrides)
    by_key = {m.key: m for m in view.meals}
    context["changed"] = [by_key[key] for key in meals]
    return render(request, "food_log_changed.html", context)


def _refusal(
    request: Request, local_date: date, meal: str, error: CatalogError, body: EntryBody, food_id: int
) -> HTMLResponse:
    """A refused add: the section of the meal with its panel (chip) or form (typed) open."""
    catalog = request.app.state.catalog
    if body.is_chip:
        ids = {}
        errors = form_errors(catalog, error, ids, GENERAL_ID)
        ctx = _panel_ctx(request, meal, "", slot=errors.first_message)
    else:
        form = food_log.entry_form(
            requests.engine(request),
            device_user(request),
            food_id,
            None,
            {
                "grams": body.grams or "",
                "servings": body.servings or "",
                "count": body.count or "",
                "precision": body.precision,
            },
            None,
            select_id(None if body.portion_id is None else str(body.portion_id)),
        )
        prefix = f"saisie-{meal}"
        ids = {name: f"{prefix}-{suffix}" for name, suffix in FORM_FIELDS.items()}
        errors = form_errors(catalog, error, ids, f"{prefix}-general")
        ctx = _form_ctx(form, meal, errors)
    return _write_response(request, local_date, [meal], errors.first_message, add_meal=meal, add_ctx=ctx)


@router.post(BASE + "/{day_text}/entrees", response_class=HTMLResponse)
def add_entry(request: Request, day_text: str, body: EntryBody) -> HTMLResponse:
    """Log an entry (a chip or the quantity form): the meal section, the day panels and the
    announcement come back; a refusal re-renders the open panel or form."""
    local_date, meal = _day(day_text), _meal(body.meal)
    if body.food_id is None:
        raise HTTPException(status_code=404)
    food_id = row_id(body.food_id)
    engine, user = requests.engine(request), device_user(request)
    try:
        ids = food_log.add_entries(
            engine, user, local_date, [body.entry(food_id)], requests.now(request), requests.today(request)
        )
    except CatalogError as error:
        return _refusal(request, local_date, meal, error, body, food_id)
    view = _view(request, local_date)
    entry = next(e for m in view.meals for e in m.entries if e.id == ids[0])
    show = _show(request)
    announce = requests.text(
        request,
        "food_log.added",
        food=entry.name,
        quantity=show.entry_quantity(entry.grams, entry.servings, entry.portion_label, entry.portion_count),
        meal=show.meal(meal).lower(),
    )
    if entry.exclusion is not None:
        announce += " " + show.exclusion_added(entry.exclusion)
    return _write_response(request, local_date, [meal], announce, focus=f"ajout-{meal}")


@router.patch(BASE + "/entrees/{entry_id}", response_class=HTMLResponse)
def update_entry(request: Request, entry_id: RowId, body: EntryBody) -> HTMLResponse:
    """Change an entry: its section (and the old meal's when the meal changed), the panels and the
    announcement come back; a refusal re-renders the open edit form."""
    engine, user = requests.engine(request), device_user(request)
    local_date = food_log.entry_date(engine, user, entry_id)
    try:
        change = food_log.update_entry(engine, user, entry_id, body.entry(0), requests.today(request))
    except CatalogError as error:
        return _edit_refusal(request, local_date, entry_id, error, body)
    meals = list(dict.fromkeys([change.previous_meal, change.meal]))  # the form's target first
    announce = requests.text(request, "food_log.saved", food=change.name)
    return _write_response(request, change.date, meals, announce, focus=f"entree-{entry_id}")


def _edit_refusal(
    request: Request, local_date: date, entry_id: int, error: CatalogError, body: EntryBody
) -> HTMLResponse:
    view = _view(request, local_date)
    found = next(((m, e) for m in view.meals for e in m.entries if e.id == entry_id), None)
    if found is None:
        raise HTTPException(status_code=404)
    section, entry = found
    form = food_log.entry_form(
        requests.engine(request),
        device_user(request),
        entry.food_id,
        entry_id,
        {
            "grams": body.grams or "",
            "servings": body.servings or "",
            "count": body.count or "",
            "precision": body.precision,
            "meal": body.meal,
        },
        None,
        select_id(None if body.portion_id is None else str(body.portion_id)),
    )
    prefix = f"saisie-{entry_id}"
    ids = {name: f"{prefix}-{suffix}" for name, suffix in FORM_FIELDS.items()}
    errors = form_errors(request.app.state.catalog, error, ids, f"{prefix}-general")
    context = _context(
        request,
        view,
        edit_ctx={**_form_ctx(form, section.key, errors), "entry_id": entry_id},
        announce=errors.first_message,
    )
    context["changed"] = [section]
    return render(request, "food_log_changed.html", context)


@router.delete(BASE + "/entrees/{entry_id}", response_class=HTMLResponse)
def delete_entry(request: Request, entry_id: RowId) -> HTMLResponse:
    """Remove (soft delete) an entry; the section and the panels come back."""
    engine, user = requests.engine(request), device_user(request)
    change: EntryChange = food_log.delete_entry(engine, user, entry_id, requests.now(request))
    announce = requests.text(request, "food_log.removed", food=change.name)
    return _write_response(request, change.date, [change.meal], announce, focus=f"ajout-{change.meal}")


# --- quick entry writes (N5)


def _quick_errors(request: Request, error: CatalogError, prefix: str) -> FormErrors:
    ids = {name: f"{prefix}-{suffix}" for name, suffix in QUICK_FIELDS.items()}
    return form_errors(request.app.state.catalog, error, ids, f"{prefix}-general")


def _set_label_error(error: CatalogError) -> CatalogError:
    """A missing label is `required` for every form; « Enregistrer comme plat » says why it is
    needed (a per-field message would also reach the portion and menu labels)."""
    return CatalogError(
        [
            Problem(p.field, "macro_set_label_required") if (p.field, p.code) == ("label", "required") else p
            for p in error.problems
        ]
    )


@router.post(BASE + "/{day_text}/rapides", response_class=HTMLResponse)
def add_quick(request: Request, day_text: str, body: QuickBody) -> HTMLResponse:
    """Log a quick entry: the meal section, the day panels and the announcement come back; a
    refusal re-renders the open form with its messages (typed values kept)."""
    local_date, meal = _day(day_text), _meal(body.meal)
    engine, user = requests.engine(request), device_user(request)
    try:
        new_id = food_log.add_quick(
            engine, user, local_date, body.item(), requests.now(request), requests.today(request)
        )
    except CatalogError as error:
        errors = _quick_errors(request, _set_label_error(error), f"rapide-{meal}")
        ctx = _quick_ctx(
            meal, None, body.nutrients(), body.label, errors=errors, save_set=checked(body.save_set)
        )
        return _write_response(request, local_date, [meal], errors.first_message, add_meal=meal, add_ctx=ctx)
    view = _view(request, local_date)
    entry = next(q for m in view.meals for q in m.quick_entries if q.id == new_id)
    show = _show(request)
    announce = requests.text(
        request,
        "food_log.quick_added",
        label=show.quick_label(entry.label),
        energy=show.energy_of(entry.amounts),
        meal=show.meal(meal).lower(),
    )
    return _write_response(request, local_date, [meal], announce, focus=f"ajout-{meal}")


@router.patch(BASE + "/rapides/{entry_id}", response_class=HTMLResponse)
def update_quick(request: Request, entry_id: RowId, body: QuickBody) -> HTMLResponse:
    """Change a quick entry: its section (and the old meal's when the meal changed), the panels
    and the announcement come back; a refusal re-renders the open edit form."""
    engine, user = requests.engine(request), device_user(request)
    local_date = food_log.quick_date(engine, user, entry_id)
    try:
        change = food_log.update_quick(engine, user, entry_id, body.item(), requests.today(request))
    except CatalogError as error:
        return _quick_edit_refusal(request, local_date, entry_id, error, body)
    meals = list(dict.fromkeys([change.previous_meal, change.meal]))  # the form's target first
    announce = requests.text(
        request, "food_log.quick_saved", label=_show(request).quick_label(change.name or None)
    )
    return _write_response(request, change.date, meals, announce, focus=f"rapide-{entry_id}")


def _quick_edit_refusal(
    request: Request, local_date: date, entry_id: int, error: CatalogError, body: Any
) -> HTMLResponse:
    view = _view(request, local_date)
    section = next((m for m in view.meals if any(q.id == entry_id for q in m.quick_entries)), None)
    if section is None:
        raise HTTPException(status_code=404)
    errors = _quick_errors(request, error, f"rapide-{entry_id}")
    ctx = _quick_ctx(section.key, entry_id, body.nutrients(), body.label, body.meal, errors)
    context = _context(request, view, quick_edit_ctx=ctx, announce=errors.first_message)
    context["changed"] = [section]
    return render(request, "food_log_changed.html", context)


@router.delete(BASE + "/rapides/{entry_id}", response_class=HTMLResponse)
def delete_quick(request: Request, entry_id: RowId) -> HTMLResponse:
    """Remove (soft delete) a quick entry; the section and the panels come back."""
    engine, user = requests.engine(request), device_user(request)
    change = food_log.delete_quick(engine, user, entry_id, requests.now(request))
    label = _show(request).quick_label(change.name or None)
    announce = requests.text(request, "food_log.quick_removed", label=label)
    return _write_response(request, change.date, [change.meal], announce, focus=f"ajout-{change.meal}")


# --- day completion


def _complete_response(
    request: Request, local_date: date, *, complete: bool, error: CatalogError | None = None
) -> HTMLResponse:
    view = _view(request, local_date)
    slot = None
    announce = None
    if error is not None:
        slot = form_errors(request.app.state.catalog, error, {}, "jour-complet").first_message
        announce = slot
    else:
        announce = requests.text(
            request, "food_log.complete_announce" if complete else "food_log.reopen_announce"
        )
    context = _context(request, view, complete_slot=slot, complete_focus=error is None, announce=announce)
    return render(request, "food_log_complete.html", context)


def _set_complete(request: Request, day_text: str, complete: bool) -> HTMLResponse:
    local_date = _day(day_text)
    try:
        food_log.set_complete(
            requests.engine(request),
            device_user(request),
            local_date,
            complete,
            requests.now(request),
            requests.today(request),
        )
    except CatalogError as error:
        return _complete_response(request, local_date, complete=not complete, error=error)
    return _complete_response(request, local_date, complete=complete)


@router.post(BASE + "/{day_text}/complet", response_class=HTMLResponse)
def mark_complete(request: Request, day_text: str) -> HTMLResponse:
    """Mark the day complete (today and past days only)."""
    return _set_complete(request, day_text, True)


@router.delete(BASE + "/{day_text}/complet", response_class=HTMLResponse)
def unmark_complete(request: Request, day_text: str) -> HTMLResponse:
    """Reopen the day."""
    return _set_complete(request, day_text, False)
