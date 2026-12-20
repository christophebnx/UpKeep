"""Session report pages (docs/ui-spec.md "V1 — "; D-050, D-210 to D-218). Thin: JSON body →
`services.session_text` → page or fragment. Every route answers 404 when no AI adapter is configured
(`app.state.llm` is None). Refused input re-renders `200`. The picks of the draft live in the form
values until « Ajouter »: every row change is a GET re-render, nothing is written.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from functools import partial
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from upkeep.domain import report_resolution as resolution
from upkeep.domain.ai_answer import AUDIO_MAX_BYTES, KEY_PATTERN
from upkeep.domain.catalog import CatalogError
from upkeep.domain.report_resolution import CommitBody, ExercisePick, SetPick
from upkeep.domain.vocabulary import SESSION_LOCATIONS
from upkeep.services import session_text as service
from upkeep.services.ai_inputs import AiInputError
from upkeep.services.session_text import (
    AudioReportForm,
    ReportChoice,
    ReportDraft,
    ReportForm,
    ReportRow,
)
from upkeep.web.ai import (
    CAPTURE_BODY_MAX,
    FIELD_MAX,
    base_context,
    first_message,
    redirect,
    reprocess_response,
    require_llm,
    require_stt,
    text,
    timeout_ms,
)
from upkeep.web.auth import device_user
from upkeep.web.forms import NO_ERRORS, RowId, as_list, checked, form_errors, row_id, select_id
from upkeep.web.rendering import render
from upkeep.web.routes.history import local_today

BASE = "/seance-texte"
SECTION = "history"
SET_FIELDS = frozenset({"reps", "weight", "duration", "distance"})
_NAMED_KEY = re.compile(r"^(?P<name>[a-z][a-z_0-9]*?)_(?P<key>\d{1,2}(?:\.\d{1,2})?)$")

router = APIRouter(dependencies=[Depends(require_llm)])


class CaptureBody(BaseModel):
    """The capture form as typed."""

    text: str | None = Field(default=None, max_length=CAPTURE_BODY_MAX)
    local_date: str | None = Field(default=None, max_length=FIELD_MAX)


class SetBody(BaseModel):
    """A set of a nested commit body."""

    key: str = Field(max_length=FIELD_MAX)
    type: str | None = Field(default=None, max_length=FIELD_MAX)
    texts: dict[str, str | None] = Field(default_factory=dict)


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
        if found and found["key"] == key and _is_field(found["name"]):
            texts[found["name"]] = text(value)
    return texts


def _is_field(name: str) -> bool:
    return name in SET_FIELDS or (name.startswith("var_") and name[4:].isdigit())


def _engine(request: Request) -> Any:
    return request.app.state.engine


def _llm(request: Request) -> Any:
    return request.app.state.llm


def _t(request: Request, key: str, **params: object) -> str:
    return str(request.app.state.catalog.text(key, **params))


def _now(request: Request) -> Any:
    return request.app.state.clock()


def _today(request: Request) -> date:
    return date.fromisoformat(local_today(request))


def _context(request: Request, **overrides: Any) -> dict[str, Any]:
    return base_context(request, SECTION, **overrides)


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
        elif _is_field(field_name) and "." in key:
            sets.setdefault(key, {"texts": {}})["texts"][field_name] = text(value)
    for key, item in sets.items():
        found[key] = ReportChoice(type=item.get("type"), texts=item["texts"], included=key in includes)
    return found


# --- capture


@router.get(BASE, response_class=HTMLResponse)
def capture_page(request: Request, date: str | None = None, depuis: RowId | None = None) -> HTMLResponse:
    """The capture form, the upload form and the recent reports; `depuis` prefills the text form
    from an earlier report (« Corriger le texte », D-257, no upload form then)."""
    user = device_user(request)
    day = service.capture_day(_engine(request), user, date, _today(request))
    values = {"text": "", "local_date": day}
    if depuis is not None:
        earlier = service.capture_from(_engine(request), user, depuis)
        values = {"text": earlier.text or "", "local_date": earlier.local_date or day}
    context = _context(
        request,
        title_key="session_text.title",
        values=values,
        from_text=depuis is not None,
        notice="",
        timeout_ms_audio=timeout_ms(request, audio=True),
        today=local_today(request),
        recent=service.recent(_engine(request), user),
    )
    return render(request, "session_text.html", context)


@router.post(BASE, response_class=HTMLResponse)
def submit(request: Request, body: CaptureBody) -> Response:
    """Store and parse the text → its draft page whatever the outcome; a refusal re-renders the form."""
    form = ReportForm(body.text, body.local_date)
    try:
        raw_id = service.submit(
            _engine(request),
            _llm(request),
            device_user(request),
            form,
            _now(request),
            _today(request),
        )
    except CatalogError as error:
        ids = {"text": "texte-saisie", "local_date": "texte-date"}
        errors = form_errors(request.app.state.catalog, error, ids, "texte-saisie")
        values = {"text": body.text or "", "local_date": body.local_date or ""}
        context = _context(
            request, values=values, today=local_today(request), errors=errors, announce=errors.first_message
        )
        return render(request, "session_text_form.html", context)
    return redirect(f"{BASE}/{raw_id}")


def _audio_refusal(request: Request, values: dict[str, str], **overrides: Any) -> Response:
    """The upload form re-rendered `200` (D-050) with its messages."""
    errors = overrides.pop("errors", NO_ERRORS)
    overrides.setdefault("notice", "")
    announce = "" if overrides["notice"] else errors.first_message
    context = _context(
        request,
        values=values,
        today=local_today(request),
        errors=errors,
        announce=announce,
        timeout_ms_audio=timeout_ms(request, audio=True),
        **overrides,
    )
    return render(request, "session_text_audio_form.html", context)


@router.post(BASE + "/audio", response_class=HTMLResponse, dependencies=[Depends(require_stt)])
async def submit_audio(request: Request) -> Response:
    """Transcribe an uploaded audio file, then parse the transcript → its draft page (D-251, D-255).
    The one multipart route; the audio lives in memory for this request only (D-252). A refusal
    re-renders the upload form, nothing stored."""
    async with request.form(max_files=1, max_fields=2, max_part_size=FIELD_MAX) as form:
        upload = form.get("audio")
        raw_date = text(form.get("local_date"))
        media_type, data = None, None
        if isinstance(upload, UploadFile):
            media_type = upload.content_type
            data = await upload.read(AUDIO_MAX_BYTES + 1)
    values = {"local_date": raw_date or local_today(request)}
    try:
        raw_id = await run_in_threadpool(
            service.submit_audio,
            _engine(request),
            request.app.state.stt,
            _llm(request),
            device_user(request),
            AudioReportForm(media_type, data, raw_date),
            _now(request),
            _today(request),
        )
    except CatalogError as error:
        ids = {"audio": "audio-fichier", "local_date": "audio-date"}
        errors = form_errors(request.app.state.catalog, error, ids, "audio-fichier")
        return _audio_refusal(request, values, errors=errors)
    except AiInputError as error:
        return _audio_refusal(request, values, notice=_t(request, f"ai_input.error.{error.code}"))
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
    view = service.draft(_engine(request), device_user(request), raw_id, _today(request))
    context = _view_context(request, view, page_title=_t(request, "session_text.draft_title"), **overrides)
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
        service.reprocess, _engine(request), _llm(request), device_user(request), raw_id, _now(request)
    )

    def again(slot: str) -> Response:
        return _show_draft(request, raw_id, slot=slot)

    return reprocess_response(request, BASE, raw_id, run, again)


@router.delete(BASE + "/{raw_id}", response_class=HTMLResponse)
def discard(request: Request, raw_id: RowId) -> Response:
    """Discard the report from the list."""
    service.discard(_engine(request), device_user(request), raw_id, _now(request))
    return redirect(BASE)


@router.get(BASE + "/{raw_id}/suppression", response_class=HTMLResponse)
def discard_confirm(request: Request, raw_id: RowId, annuler: str | None = None) -> HTMLResponse:
    """The in-place confirmation of the discard (or the button again with `annuler=1`)."""
    service.draft(_engine(request), device_user(request), raw_id, _today(request))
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
    view = service.draft(_engine(request), device_user(request), raw_id, _today(request), choices)
    found = _find(view.rows, key)
    if found is None:
        raise HTTPException(status_code=404)
    context = _view_context(request, view, row=found, picked=exercice is not None)
    return render(request, "session_text_row.html", context)


@router.get(BASE + "/{raw_id}/exercices/{key}/recherche", response_class=HTMLResponse)
def search_row(request: Request, raw_id: RowId, key: str, q: str = "") -> HTMLResponse:
    """The results of a row's search box."""
    key = _key(key)
    found = service.search(_engine(request), device_user(request), raw_id, q[:FIELD_MAX])
    context = _context(request, raw_id=raw_id, key=key, exercises=found, q=q.strip())
    return render(request, "session_text_results.html", context)


# --- commit


@router.post(BASE + "/{raw_id}/validation", response_class=HTMLResponse)
def commit(request: Request, raw_id: RowId, body: CommitFormBody) -> Response:
    """Add the included sets → the session page; a refusal re-renders the draft with the message on
    its set (or in the slot) and every pick kept."""
    engine, user = _engine(request), device_user(request)
    row_errors: dict[str, str] = {}
    slot = ""
    chosen: dict[str, str] = {}
    try:
        result = service.commit(
            engine,
            user,
            raw_id,
            body.commit(),
            _now(request),
            _today(request),
            request.app.state.settings.calendar.tz,
        )
    except service.SetRefusedError as error:
        row_errors[error.key] = first_message(request, error)
        slot = _t(request, "session_text.sets_refused")
    except CatalogError as error:
        slot = first_message(request, error)
        if any(p.code == "no_open_session" for p in error.problems):
            slot, chosen = _t(request, "session_text.target_closed"), {"target": resolution.NEW}
    except AiInputError as error:
        slot = _t(request, f"catalog.error.{error.code}")
    else:
        return redirect(f"/seances/{result.session_id}")
    values = body.values()
    choices = _choices(values, as_list(body.include))
    view = service.draft(engine, user, raw_id, _today(request), choices)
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
