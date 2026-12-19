"""Session report pages (docs/ui-spec.md "V1 — "; D-050, D-210 to D-218). Thin: JSON body →
`services.session_text` → page or fragment. Every route answers 404 when no AI adapter is configured
(`requests.llm(request)` is None, from the effective aiport settings of A2). Refused input
re-renders `200`. The picks of the draft live in the form values until « Ajouter »: every row change
is a GET re-render, nothing is written.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import partial
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from upkeep.domain import report_resolution as resolution
from upkeep.domain.ai_answer import KEY_PATTERN
from upkeep.domain.catalog import CatalogError
from upkeep.domain.report_resolution import CommitBody, ExercisePick, SetPick
from upkeep.domain.sessions import is_set_field
from upkeep.domain.vocabulary import SESSION_LOCATIONS
from upkeep.services import session_text as service
from upkeep.services.ai_inputs import AiInputError
from upkeep.services.session_text import ReportChoice, ReportDraft, ReportForm, ReportRow
from upkeep.web import requests
from upkeep.web.ai import (
    CAPTURE_BODY_MAX,
    FIELD_MAX,
    base_context,
    first_message,
    redirect,
    reprocess_response,
    require_llm,
    text,
    voice_memo,
)
from upkeep.web.auth import device_user
from upkeep.web.forms import RowId, as_list, checked, form_errors, row_id, select_id
from upkeep.web.rendering import render

BASE = "/seance-texte"
_NAMED_KEY = re.compile(r"^(?P<name>[a-z][a-z_0-9]*?)_(?P<key>\d{1,2}(?:\.\d{1,2})?)$")

SET_TEXTS_MAX = 64
"""The most field texts a set of the nested commit body carries (four core quantities and the
variables of an exercise): above it, 422, as the flat form's texts are clipped to `FIELD_MAX`."""
BoundedText = Annotated[str, Field(max_length=FIELD_MAX)]

router = APIRouter(dependencies=[Depends(require_llm)])


class CaptureBody(BaseModel):
    """The capture form as typed."""

    text: str | None = Field(default=None, max_length=CAPTURE_BODY_MAX)
    local_date: str | None = Field(default=None, max_length=FIELD_MAX)


class SetBody(BaseModel):
    """A set of a nested commit body."""

    key: str = Field(max_length=FIELD_MAX)
    type: str | None = Field(default=None, max_length=FIELD_MAX)
    texts: dict[BoundedText, BoundedText | None] = Field(default_factory=dict, max_length=SET_TEXTS_MAX)


class ExerciseBody(BaseModel):
    """An exercise of a nested commit body."""

    key: str = Field(max_length=FIELD_MAX)
    exercise_id: int | None = None
    remember: bool = False
    sets: list[SetBody] = Field(default_factory=list)


class CommitFormBody(BaseModel):
    """The commit form, either nested (`exercises`) or flat as the page sends it: `include` set
    keys, `exercise_<i>`, `remember_<i>`, `type_<i.j>` and `<field>_<i.j>`."""

    model_config = ConfigDict(extra="allow")

    target: str | None = Field(default=None, max_length=FIELD_MAX)
    local_date: str | None = Field(default=None, max_length=FIELD_MAX)
    location: str | None = Field(default=None, max_length=FIELD_MAX)
    exercises: list[ExerciseBody] | None = None
    include: str | list[str] | None = None

    def values(self) -> dict[str, Any]:
        """The flat fields (extras) by name."""
        return dict(self.model_extra or {})

    def commit(self) -> CommitBody:
        """The domain body."""
        if self.exercises is not None:
            picks = tuple(
                ExercisePick(
                    e.key,
                    None if e.exercise_id is None else row_id(e.exercise_id),
                    e.remember,
                    tuple(SetPick(s.key, s.type, s.texts) for s in e.sets),
                )
                for e in self.exercises
            )
            return CommitBody(self.target, self.local_date, self.location, picks)
        extra = self.values()
        keys = [k for k in as_list(self.include) if KEY_PATTERN.match(k) and "." in k]
        by_exercise: dict[str, list[str]] = {}
        for key in keys:
            by_exercise.setdefault(key.partition(".")[0], []).append(key)
        picks = tuple(
            ExercisePick(
                head,
                _id(extra.get(f"exercise_{head}")),
                checked(extra.get(f"remember_{head}")),
                tuple(SetPick(k, text(extra.get(f"type_{k}")), _set_texts(extra, k)) for k in sets),
            )
            for head, sets in by_exercise.items()
        )
        return CommitBody(self.target, self.local_date, self.location, picks)


def _id(value: Any) -> int | None:
    return select_id(text(value))


def _set_texts(params: Mapping[str, Any], key: str) -> dict[str, str | None]:
    """The texts of set `key` by field name, from the `<field>_<key>` fields."""
    texts: dict[str, str | None] = {}
    for name, value in params.items():
        found = _NAMED_KEY.match(name)
        if found and found["key"] == key and is_set_field(found["name"]):
            texts[found["name"]] = text(value)
    return texts


def _context(request: Request, **overrides: Any) -> dict[str, Any]:
    return base_context(request, **overrides)


def _key(key: str, *, exercise: bool = True) -> str:
    if not KEY_PATTERN.match(key) or (exercise and "." in key):
        raise HTTPException(status_code=404)
    return key


def _choices(params: Mapping[str, Any], includes: list[str]) -> dict[str, ReportChoice]:
    """The page's current picks, from `exercise_<i>`, `type_<i.j>` and `<field>_<i.j>` fields."""
    found: dict[str, ReportChoice] = {}
    sets: dict[str, dict[str, Any]] = {}
    for name, value in params.items():
        match = _NAMED_KEY.match(name)
        if match is None or not isinstance(value, str):
            continue
        field_name, key = match["name"], match["key"]
        if field_name == "exercise" and "." not in key:
            found[key] = ReportChoice(exercise_id=_id(value))
        elif field_name == "type" and "." in key:
            sets.setdefault(key, {"texts": {}})["type"] = text(value) or None
        elif is_set_field(field_name) and "." in key:
            sets.setdefault(key, {"texts": {}})["texts"][field_name] = text(value)
    for key, item in sets.items():
        found[key] = ReportChoice(type=item.get("type"), texts=item["texts"], included=key in includes)
    return found


# --- capture


@router.get(BASE, response_class=HTMLResponse)
def capture_page(request: Request, date: str | None = None) -> HTMLResponse:
    """The capture form and the recent reports."""
    user = device_user(request)
    day = service.capture_day(requests.engine(request), user, date, requests.today(request))
    context = _context(
        request,
        title_key="session_text.title",
        values={"text": "", "local_date": day},
        today=requests.local_today(request),
        recent=service.recent(requests.engine(request), user),
        voice_memo=voice_memo(request, "session"),
    )
    return render(request, "session_text.html", context)


@router.post(BASE, response_class=HTMLResponse)
def submit(request: Request, body: CaptureBody) -> Response:
    """Store and parse the text → its draft page whatever the outcome; a refusal re-renders the form."""
    form = ReportForm(body.text, body.local_date)
    try:
        raw_id = service.submit(
            requests.engine(request),
            requests.llm(request),
            device_user(request),
            form,
            requests.now(request),
            requests.today(request),
        )
    except CatalogError as error:
        ids = {"text": "texte-saisie", "local_date": "texte-date"}
        errors = form_errors(request.app.state.catalog, error, ids, "texte-saisie")
        values = {"text": body.text or "", "local_date": body.local_date or ""}
        context = _context(
            request,
            values=values,
            today=requests.local_today(request),
            errors=errors,
            announce=errors.first_message,
        )
        return render(request, "session_text_form.html", context)
    return redirect(f"{BASE}/{raw_id}")


# --- draft


def _view_context(request: Request, view: ReportDraft, **overrides: Any) -> dict[str, Any]:
    chosen = {
        "target": view.target.default if view.target else "new",
        "local_date": view.local_date,
        "location": view.target.location if view.target else "gym",
    }
    context = _context(request, view=view, raw_id=view.id, locations=SESSION_LOCATIONS)
    context["chosen"] = {**chosen, **overrides.pop("chosen", {})}
    return {**context, **overrides}


def _show_draft(request: Request, raw_id: int, **overrides: Any) -> HTMLResponse:
    view = service.draft(requests.engine(request), device_user(request), raw_id, requests.today(request))
    context = _view_context(
        request, view, page_title=requests.text(request, "session_text.draft_title"), **overrides
    )
    if view.status == "committed":
        return render(request, "session_text_committed.html", context)
    if view.status != "parsed":
        return render(request, "session_text_failed.html", context)
    return render(request, "session_text_draft.html", context)


@router.get(BASE + "/{raw_id}", response_class=HTMLResponse)
def draft_page(request: Request, raw_id: RowId) -> HTMLResponse:
    """The draft (parsed), the failed or pending state, or the committed summary."""
    return _show_draft(request, raw_id)


@router.post(BASE + "/{raw_id}/analyse", response_class=HTMLResponse)
def reprocess(request: Request, raw_id: RowId) -> Response:
    """Parse the text again → the same page."""
    run = partial(
        service.reprocess,
        requests.engine(request),
        requests.llm(request),
        device_user(request),
        raw_id,
        requests.now(request),
    )

    def again(slot: str) -> Response:
        return _show_draft(request, raw_id, slot=slot)

    return reprocess_response(request, BASE, raw_id, run, again)


@router.delete(BASE + "/{raw_id}", response_class=HTMLResponse)
def discard(request: Request, raw_id: RowId) -> Response:
    """Discard the report from the list."""
    service.discard(requests.engine(request), device_user(request), raw_id, requests.now(request))
    return redirect(BASE)


@router.get(BASE + "/{raw_id}/suppression", response_class=HTMLResponse)
def discard_confirm(request: Request, raw_id: RowId, annuler: str | None = None) -> HTMLResponse:
    """The in-place confirmation of the discard (or the button again with `annuler=1`)."""
    service.draft(requests.engine(request), device_user(request), raw_id, requests.today(request))
    context = _context(request, raw_id=raw_id, confirming=annuler != "1")
    return render(request, "session_text_discard.html", context)


def _find(rows: tuple[ReportRow, ...], key: str) -> ReportRow | None:
    return next((row for row in rows if row.key == key), None)


@router.get(BASE + "/{raw_id}/exercices/{key}", response_class=HTMLResponse)
def draft_row(
    request: Request,
    raw_id: RowId,
    key: str,
    exercice: str | None = None,
    pas: str | None = None,
) -> HTMLResponse:
    """One exercise row re-rendered with a pick or a stepper tap on one of its sets, and the commit
    bar out of band; every other row's picks come from the form values. Nothing is written."""
    key = _key(key)
    params = request.query_params
    choices = _choices(params, params.getlist("include"))
    if exercice is not None:
        for name in [n for n in choices if n.startswith(f"{key}.")]:
            del choices[name]
        choices[key] = ReportChoice(exercise_id=_id(exercice))
    elif pas is not None:
        set_key, _, step = pas.partition(":")
        if set_key in choices and set_key.startswith(f"{key}."):
            current = choices[set_key]
            choices[set_key] = ReportChoice(
                type=current.type, texts=current.texts, included=current.included, step=step
            )
    view = service.draft(
        requests.engine(request), device_user(request), raw_id, requests.today(request), choices
    )
    found = _find(view.rows, key)
    if found is None:
        raise HTTPException(status_code=404)
    context = _view_context(request, view, row=found, picked=exercice is not None)
    return render(request, "session_text_row.html", context)


@router.get(BASE + "/{raw_id}/exercices/{key}/recherche", response_class=HTMLResponse)
def search_row(request: Request, raw_id: RowId, key: str, q: str = "") -> HTMLResponse:
    """The results of a row's search box."""
    key = _key(key)
    found = service.search(requests.engine(request), device_user(request), raw_id, q[:FIELD_MAX])
    context = _context(request, raw_id=raw_id, key=key, exercises=found, q=q.strip())
    return render(request, "session_text_results.html", context)


# --- commit


@router.post(BASE + "/{raw_id}/validation", response_class=HTMLResponse)
def commit(request: Request, raw_id: RowId, body: CommitFormBody) -> Response:
    """Add the included sets → the session page; a refusal re-renders the draft with the message on
    its set (or in the slot) and every pick kept."""
    engine, user = requests.engine(request), device_user(request)
    row_errors: dict[str, str] = {}
    slot = ""
    chosen: dict[str, str] = {}
    try:
        result = service.commit(
            engine,
            user,
            raw_id,
            body.commit(),
            requests.now(request),
            requests.today(request),
            requests.tz(request),
        )
    except service.SetRefusedError as error:
        row_errors[error.key] = first_message(request, error)
        slot = requests.text(request, "session_text.sets_refused")
    except CatalogError as error:
        slot = first_message(request, error)
        if any(p.code == "no_open_session" for p in error.problems):
            slot, chosen = requests.text(request, "session_text.target_closed"), {"target": resolution.NEW}
    except AiInputError as error:
        slot = requests.text(request, f"catalog.error.{error.code}")
    else:
        return redirect(f"/seances/{result.session_id}")
    values = body.values()
    choices = _choices(values, as_list(body.include))
    view = service.draft(engine, user, raw_id, requests.today(request), choices)
    context = _view_context(
        request,
        view,
        row_errors=row_errors,
        slot=slot,
        announce=slot or None,
        chosen={**_posted(body), **chosen},
    )
    return render(request, "session_text_commit_form.html", context)


def _posted(body: CommitFormBody) -> dict[str, str]:
    posted = {"target": body.target, "local_date": body.local_date, "location": body.location}
    return {name: value for name, value in posted.items() if value}
