"""Text meal parsing pages (docs/ui-spec.md "A1 — "; D-050, D-160 to D-166). Thin: JSON body →
`services.meal_text` → page or fragment. Every route answers 404 when no AI adapter is configured
(`app.state.llm` is None): the feature is absent, not hidden. Refused input re-renders `200`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from upkeep.domain import metrics
from upkeep.domain.catalog import CatalogError
from upkeep.domain.meal_resolution import KEY_PATTERN, CommitBody, CommitItem
from upkeep.domain.meal_text import default_meal
from upkeep.domain.vocabulary import MEALS
from upkeep.services import meal_text as service
from upkeep.services.food_log import LoggableFood
from upkeep.services.foods import FoodForm
from upkeep.services.meal_text import CaptureForm, DraftRow, DraftView, ItemChoice, MealTextError
from upkeep.web.auth import device_user
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, FormErrors, RowId, as_list, checked, form_errors, row_id, select_id
from upkeep.web.rendering import render
from upkeep.web.routes.foods import FOOD_IDS, FoodBody, food_form_context
from upkeep.web.routes.history import local_today

TEXT_MAX = 2000
FIELD_MAX = 200
BASE = "/repas-texte"
DEFAULT_TIMEOUT_S = 60
LLM_CALLS = 2
LLM_MARGIN_S = 10
SECTION = "nutrition"


def _require_llm(request: Request) -> None:
    """404 on every route of this module when no AI adapter is configured."""
    if request.app.state.llm is None:
        raise HTTPException(status_code=404)


router = APIRouter(dependencies=[Depends(_require_llm)])


class CaptureBody(BaseModel):
    """The capture form as typed."""

    text: str | None = Field(default=None, max_length=TEXT_MAX * 4)
    local_date: str | None = Field(default=None, max_length=FIELD_MAX)
    meal: str | None = Field(default=None, max_length=FIELD_MAX)


class ItemBody(BaseModel):
    """A row of a nested commit body."""

    key: str = Field(max_length=FIELD_MAX)
    food_id: int | None = None
    grams: str | None = Field(default=None, max_length=FIELD_MAX)
    servings: str | None = Field(default=None, max_length=FIELD_MAX)
    portion_id: str | int | None = None
    remember: bool = False


class CommitFormBody(BaseModel):
    """The commit form: the day, the meal and the included rows, either nested (`items`) or flat as
    the page sends them (`include` keys with `food_<key>`, `grams_<key>`, `servings_<key>`,
    `portion_<key>`, `remember_<key>`)."""

    model_config = ConfigDict(extra="allow")

    local_date: str | None = Field(default=None, max_length=FIELD_MAX)
    meal: str | None = Field(default=None, max_length=FIELD_MAX)
    items: list[ItemBody] | None = None
    include: str | list[str] | None = None

    def values(self) -> dict[str, Any]:
        """The flat fields (extras) by name."""
        return dict(self.model_extra or {})

    def commit(self) -> CommitBody:
        """The domain body."""
        if self.items is not None:
            rows = tuple(
                CommitItem(
                    i.key,
                    None if i.food_id is None else row_id(i.food_id),
                    i.grams,
                    i.servings,
                    select_id(None if i.portion_id is None else str(i.portion_id)),
                    i.remember,
                )
                for i in self.items
            )
            return CommitBody(self.local_date, self.meal, rows)
        extra = self.values()
        rows = tuple(
            CommitItem(
                key,
                _food(extra.get(f"food_{key}")),
                _text(extra.get(f"grams_{key}")),
                _text(extra.get(f"servings_{key}")),
                select_id(_text(extra.get(f"portion_{key}"))),
                checked(extra.get(f"remember_{key}")),
            )
            for key in as_list(self.include)
        )
        return CommitBody(self.local_date, self.meal, rows)


def _text(value: Any) -> str | None:
    return value[:FIELD_MAX] if isinstance(value, str) else None


def _food(value: Any) -> int | None:
    return select_id(_text(value))


def _engine(request: Request) -> Any:
    return request.app.state.engine


def _llm(request: Request) -> Any:
    return request.app.state.llm


def _t(request: Request, key: str, **params: object) -> str:
    return str(request.app.state.catalog.text(key, **params))


def _timeout_ms(request: Request) -> int:
    aiport = request.app.state.settings.aiport
    seconds = aiport.timeout_seconds if aiport else DEFAULT_TIMEOUT_S
    return (LLM_CALLS * seconds + LLM_MARGIN_S) * 1000


def _context(request: Request, **overrides: Any) -> dict[str, Any]:
    context: dict[str, Any] = {
        "section": SECTION,
        "timeout_ms": _timeout_ms(request),
        "errors": NO_ERRORS,
        "row_errors": {},
        "slot": "",
        "announce": None,
    }
    return {**context, **overrides}


def _raw_id(raw_id: int) -> int:
    return row_id(raw_id)


def _key(key: str) -> str:
    if not KEY_PATTERN.match(key):
        raise HTTPException(status_code=404)
    return key


def _redirect(url: str) -> Response:
    return Response(status_code=204, headers={"HX-Redirect": url})


# --- capture


def _local_now(request: Request) -> Any:
    return request.app.state.clock().astimezone(request.app.state.settings.calendar.tz)


def _capture_values(request: Request, date_text: str | None, meal: str | None) -> dict[str, str]:
    chosen = meal if meal in MEALS else default_meal(_local_now(request).time())
    return {"text": "", "local_date": date_text or local_today(request), "meal": chosen}


@router.get(BASE, response_class=HTMLResponse)
def capture_page(request: Request, date: str | None = None, repas: str | None = None) -> HTMLResponse:
    """The capture form and the recent texts."""
    context = _context(
        request,
        title_key="meal_text.title",
        values=_capture_values(request, date, repas),
        meals=MEALS,
        recent=service.recent(_engine(request), device_user(request)),
    )
    return render(request, "meal_text.html", context)


@router.post(BASE, response_class=HTMLResponse)
def submit(request: Request, body: CaptureBody) -> Response:
    """Store and parse the text → its draft page whatever the outcome; a refusal re-renders the form."""
    form = CaptureForm(body.text, body.local_date, body.meal)
    today = date.fromisoformat(local_today(request))
    try:
        raw_id = service.submit(
            _engine(request), _llm(request), device_user(request), form, request.app.state.clock(), today
        )
    except CatalogError as error:
        ids = {"text": "texte-saisie", "local_date": "texte-date", "meal": "texte-repas"}
        errors = form_errors(request.app.state.catalog, error, ids, "texte-saisie")
        values = {"text": body.text or "", "local_date": body.local_date or "", "meal": body.meal or ""}
        context = _context(request, values=values, meals=MEALS, errors=errors, announce=errors.first_message)
        return render(request, "meal_text_form.html", context)
    return _redirect(f"{BASE}/{raw_id}")


# --- draft


def _choices(params: Mapping[str, Any]) -> dict[str, ItemChoice]:
    """The page's current picks, from the `food_<key>`, `grams_<key>`… fields."""
    keys = {name.partition("_")[2] for name in params if name.partition("_")[0] in FIELDS}
    found: dict[str, ItemChoice] = {}
    for key in keys:
        if not KEY_PATTERN.match(key):
            continue
        found[key] = ItemChoice(
            _id_param(params.get(f"food_{key}")),
            _param(params.get(f"grams_{key}")),
            _param(params.get(f"servings_{key}")),
            _id_param(params.get(f"portion_{key}")),
        )
    return found


FIELDS = frozenset({"food", "grams", "servings", "portion"})


def _param(value: Any) -> str | None:
    return value[:FIELD_MAX] if isinstance(value, str) and value else None


def _id_param(value: Any) -> int | None:
    return select_id(_param(value))


def _view_context(request: Request, view: DraftView, **overrides: Any) -> dict[str, Any]:
    return _context(request, view=view, raw_id=view.id, **overrides)


def _show_draft(request: Request, raw_id: int, **overrides: Any) -> HTMLResponse:
    view = service.draft(_engine(request), device_user(request), raw_id)
    context = _view_context(request, view, page_title=_t(request, "meal_text.draft_title"), **overrides)
    if view.status == "committed":
        return render(request, "meal_text_committed.html", context)
    if view.status != "parsed":
        return render(request, "meal_text_failed.html", context)
    return render(request, "meal_text_draft.html", context)


@router.get(BASE + "/{raw_id}", response_class=HTMLResponse)
def draft_page(request: Request, raw_id: RowId) -> HTMLResponse:
    """The draft (parsed), the failed or pending state, or the committed summary."""
    return _show_draft(request, raw_id)


@router.post(BASE + "/{raw_id}/analyse", response_class=HTMLResponse)
def reprocess(request: Request, raw_id: RowId) -> Response:
    """Parse the text again → the same page."""
    try:
        service.reprocess(
            _engine(request), _llm(request), device_user(request), raw_id, request.app.state.clock()
        )
    except MealTextError as error:
        return _show_draft(request, raw_id, slot=_t(request, f"catalog.error.{error.code}"))
    return _redirect(f"{BASE}/{raw_id}")


@router.delete(BASE + "/{raw_id}", response_class=HTMLResponse)
def discard(request: Request, raw_id: RowId) -> Response:
    """Discard the text from the list."""
    service.discard(_engine(request), device_user(request), raw_id, request.app.state.clock())
    return _redirect(BASE)


@router.get(BASE + "/{raw_id}/suppression", response_class=HTMLResponse)
def discard_confirm(request: Request, raw_id: RowId, annuler: str | None = None) -> HTMLResponse:
    """The in-place confirmation of the discard (or the button again with `annuler=1`)."""
    service.draft(_engine(request), device_user(request), raw_id)
    context = _context(request, raw_id=raw_id, confirming=annuler != "1")
    return render(request, "meal_text_discard.html", context)


def _find(rows: tuple[DraftRow, ...], key: str) -> DraftRow | None:
    for row in rows:
        if row.key == key:
            return row
        inner = _find(row.parts, key)
        if inner is not None:
            return inner
    return None


@router.get(BASE + "/{raw_id}/elements/{key}", response_class=HTMLResponse)
def draft_row(
    request: Request,
    raw_id: RowId,
    key: str,
    aliment: str | None = None,
    portion: str | None = None,
    pas: str | None = None,
    annuler: str | None = None,
) -> HTMLResponse:
    """One row re-rendered with a pick, a portion chip or a stepper tap, and the total out of
    band; every other row's picks come from the form values. Nothing is written."""
    key = _key(key)
    choices = {} if annuler else _choices(request.query_params)
    if aliment is not None:
        choices[key] = ItemChoice(food_id=_id_param(aliment), portion_id=_id_param(portion))
    elif pas is not None:
        current = choices.get(key, ItemChoice())
        choices[key] = ItemChoice(current.food_id, current.grams, current.servings, None, pas)
    view = service.draft(_engine(request), device_user(request), raw_id, choices)
    found = _find(view.rows, key)
    if found is None:
        raise HTTPException(status_code=404)
    context = _view_context(request, view, row=found, created=aliment is not None and annuler is None)
    return render(request, "meal_text_row.html", context)


@router.get(BASE + "/{raw_id}/elements/{key}/recherche", response_class=HTMLResponse)
def search_row(request: Request, raw_id: RowId, key: str, q: str = "") -> HTMLResponse:
    """The results of a row's search box."""
    key = _key(key)
    found: list[LoggableFood] = service.search(
        _engine(request), device_user(request), raw_id, key, q[:FIELD_MAX]
    )
    context = _context(request, raw_id=raw_id, key=key, foods=found, q=q.strip())
    return render(request, "meal_text_results.html", context)


# --- estimate


def _estimate_context(
    request: Request, raw_id: int, key: str, form: FoodForm, **overrides: Any
) -> dict[str, Any]:
    values = {
        "name": form.name or "",
        "state": form.state,
        "confidence": form.confidence or "",
        "nutrients": {k: (form.nutrients.get(k) or "") for k in metrics.NUTRIENTS},
    }
    return {
        **food_form_context(request, form=values, **overrides),
        "raw_id": raw_id,
        "key": key,
        "form_action": f"{BASE}/{raw_id}/elements/{key}/aliment",
        "form_target": f"#estimation-{key.replace('.', '-')}",
        "timeout_ms": _timeout_ms(request),
        "row_errors": {},
        "slot": "",
    }


@router.post(BASE + "/{raw_id}/elements/{key}/estimation", response_class=HTMLResponse)
def estimate(request: Request, raw_id: RowId, key: str) -> HTMLResponse:
    """The N1 food form prefilled with an AI estimate (a paid call, so a POST); nothing is written."""
    key = _key(key)
    try:
        form = service.estimate(_engine(request), _llm(request), device_user(request), raw_id, key)
    except MealTextError as error:
        context = _context(
            request, raw_id=raw_id, key=key, slot=Display(request.app.state.catalog).ai_error(error.code)
        )
        return render(request, "meal_text_estimate_error.html", context)
    return render(request, "meal_text_estimate.html", _estimate_context(request, raw_id, key, form))


@router.post(BASE + "/{raw_id}/elements/{key}/aliment", response_class=HTMLResponse)
def create_estimated_food(request: Request, raw_id: RowId, key: str, body: FoodBody) -> HTMLResponse:
    """Save the estimate as a food (`llm_estimate`, low confidence) → the row resolved to it."""
    key = _key(key)
    form = body.form()  # type: ignore[attr-defined]
    engine, user = _engine(request), device_user(request)
    try:
        food_id = service.create_estimated_food(engine, user, raw_id, key, form, request.app.state.clock())
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, FOOD_IDS, "aliment-nom")
        context = _estimate_context(request, raw_id, key, form, errors=errors, announce=errors.first_message)
        return render(request, "meal_text_estimate.html", context)
    choices = _choices(request.query_params)
    choices[key] = ItemChoice(food_id=food_id)
    view = service.draft(engine, user, raw_id, choices)
    found = _find(view.rows, key)
    if found is None:
        raise HTTPException(status_code=404)
    announce = _t(request, "meal_text.food_created", food=found.food.name if found.food else "")
    context = _view_context(request, view, row=found, created=True, announce=announce)
    response = render(request, "meal_text_row.html", context)
    response.headers["HX-Retarget"] = f"#ligne-{key.replace('.', '-')}"
    return response


# --- commit


@router.post(BASE + "/{raw_id}/validation", response_class=HTMLResponse)
def commit(request: Request, raw_id: RowId, body: CommitFormBody) -> Response:
    """Add the included rows to the day log → the day view; a refusal re-renders the draft with
    the message on its row and every pick kept."""
    engine, user = _engine(request), device_user(request)
    today = date.fromisoformat(local_today(request))
    row_errors: dict[str, str] = {}
    slot = ""
    try:
        result = service.commit(engine, user, raw_id, body.commit(), request.app.state.clock(), today)
    except service.EntryRefusedError as error:
        row_errors[error.key] = _first_message(request, error)
    except CatalogError as error:
        slot = _first_message(request, error)
    except MealTextError as error:
        slot = _t(request, f"catalog.error.{error.code}")
    else:
        return _redirect(f"/nutrition/{result.local_date.isoformat()}#repas-{result.meal}")
    choices = _choices(body.values())
    view = service.draft(engine, user, raw_id, choices)
    context = _view_context(request, view, row_errors=row_errors, slot=slot, announce=slot or None)
    return render(request, "meal_text_commit_form.html", context)


def _first_message(request: Request, error: CatalogError) -> str:
    errors: FormErrors = form_errors(request.app.state.catalog, error, {}, "general")
    return errors.first_message or ""
