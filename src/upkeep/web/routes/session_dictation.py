"""Session from an audio dictation (docs/ui-spec.md "A2b"; D-205 to D-211). Thin: JSON body →
`services.session_dictation` → page or fragment. Every route answers 404 without a usable speech-to-text
profile (`web.ai.require_audio`): the feature is absent, not hidden. The audio travels as base64
inside the JSON body (the upload route alone has a larger body cap, `web/security`) and is never
stored. Refused input re-renders `200`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from upkeep.domain.audio import AUDIO_MAX_BYTES, audio_upload, body_max_bytes
from upkeep.domain.catalog import CatalogError
from upkeep.domain.session_resolution import NOTES_MAX as SESSION_NOTES_MAX
from upkeep.domain.session_resolution import RowChoice, SetChoice
from upkeep.domain.sessions import SessionField, SetFacts, set_draft
from upkeep.services import session_dictation as service
from upkeep.services.session_dictation import (
    RowForm,
    SessionCommitForm,
    SessionDictationError,
    SessionDraftRefusedError,
    SessionDraftView,
    SetForm,
)
from upkeep.web.ai import llm_timeout_s, require_audio, stt_timeout_s
from upkeep.web.auth import device_user
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, RowId, checked, form_errors, problem_text, select_id
from upkeep.web.rendering import render
from upkeep.web.routes.history import local_today

BASE = "/seance-audio"
SECTION = "audio_session"
FIELD_MAX = 200
NOTES_MAX = SESSION_NOTES_MAX
FOCUS_PATTERN = re.compile(r"^(inclure|type)-[0-9]+(-[0-9]+)?$")
SETS_MAX = 60
LLM_CALLS = 2
MARGIN_S = 10
KEY_PATTERN = re.compile(r"^\d{1,2}(\.\d{1,2})?$")
ROW_PATTERN = re.compile(r"^\d{1,2}$")
UPLOAD_IDS = {"audio": "dictee-fichier"}
SESSION_IDS = {
    "local_date": "dictee-date",
    "start_time": "dictee-debut",
    "duration_min": "dictee-duree",
    "location": "dictee-lieu",
    "notes": "dictee-notes",
}
MAX_AUDIO_BASE64 = body_max_bytes()

router = APIRouter(dependencies=[Depends(require_audio)])


class UploadBody(BaseModel):
    """The upload as the script sends it: the file as base64 and its media type."""

    model_config = ConfigDict(extra="forbid")

    audio_base64: str | None = Field(default=None, max_length=MAX_AUDIO_BASE64)
    media_type: str | None = Field(default=None, max_length=FIELD_MAX)


class CommitBody(BaseModel):
    """The commit form: the session fields and the flat row fields (`row_<key>`, `include_<key>`,
    `exercise_<key>`, `type_<key.j>`, `<field>_<key.j>`, `setting_<field>_<key>`, `notes_<key>`)."""

    model_config = ConfigDict(extra="allow")

    local_date: str | None = Field(default=None, max_length=FIELD_MAX)
    start_time: str | None = Field(default=None, max_length=FIELD_MAX)
    duration_min: str | None = Field(default=None, max_length=FIELD_MAX)
    location: str | None = Field(default=None, max_length=FIELD_MAX)
    notes: str | None = Field(default=None, max_length=NOTES_MAX * 2)

    def values(self) -> dict[str, Any]:
        """The flat row fields (extras) by name."""
        return dict(self.model_extra or {})


def _engine(request: Request) -> Any:
    return request.app.state.engine


def _tz(request: Request) -> Any:
    return request.app.state.settings.calendar.tz


def _t(request: Request, key: str, **params: object) -> str:
    return str(request.app.state.catalog.text(key, **params))


def _show(request: Request) -> Display:
    return Display(request.app.state.catalog)


def _key(key: str) -> str:
    if not KEY_PATTERN.match(key):
        raise HTTPException(status_code=404)
    return key


def _redirect(url: str) -> Response:
    return Response(status_code=204, headers={"HX-Redirect": url})


def _upload_timeout_ms(request: Request) -> int:
    return (stt_timeout_s(request) + LLM_CALLS * llm_timeout_s(request) + MARGIN_S) * 1000


def _analysis_timeout_ms(request: Request) -> int:
    return (LLM_CALLS * llm_timeout_s(request) + MARGIN_S) * 1000


def _context(request: Request, **overrides: Any) -> dict[str, Any]:
    context: dict[str, Any] = {
        "section": SECTION,
        "timeout_ms": _analysis_timeout_ms(request),
        "upload_timeout_ms": _upload_timeout_ms(request),
        "errors": NO_ERRORS,
        "row_errors": {},
        "field_errors": NO_ERRORS,
        "slot": "",
        "announce": None,
        "max_mb": AUDIO_MAX_BYTES // (1024 * 1024),
        "notes_max": NOTES_MAX,
        "focus_id": "",
        "focus_row": "",
        "tz_name": str(getattr(_tz(request), "key", _tz(request))),
    }
    return {**context, **overrides}


# --- upload


def _upload_page(request: Request, **overrides: Any) -> HTMLResponse:
    context = _context(
        request,
        title_key="session_dictation.title",
        recent=service.recent(_engine(request), device_user(request)),
        **overrides,
    )
    return render(request, "session_dictation.html", context)


@router.get(BASE, response_class=HTMLResponse)
def upload_page(request: Request) -> HTMLResponse:
    """The upload form and the recent dictations."""
    return _upload_page(request)


def _refused_upload(request: Request, **overrides: Any) -> HTMLResponse:
    return render(request, "session_dictation_form.html", _context(request, **overrides))


@router.post(BASE, response_class=HTMLResponse)
def submit(request: Request, body: UploadBody) -> Response:
    """Decode the upload, transcribe and analyse it → the draft page whatever the AI's outcome; a
    refusal or a transcription failure re-renders the form and stores nothing."""
    try:
        upload = audio_upload(body.audio_base64, body.media_type)
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, UPLOAD_IDS, "dictee-fichier")
        return _refused_upload(request, errors=errors, announce=errors.first_message)
    clients = require_audio(request)
    try:
        raw_id = service.submit(
            _engine(request), clients, device_user(request), upload, request.app.state.clock(), _tz(request)
        )
    except SessionDictationError as error:
        message = _show(request).ai_or_catalog_error(error.code)
        return _refused_upload(request, slot=message, announce=message)
    return _redirect(f"{BASE}/{raw_id}")


# --- choices (the page's current picks, from flat fields)


def _text(value: Any) -> str | None:
    return value[:FIELD_MAX] if isinstance(value, str) else None


def _buckets(params: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """The flat fields grouped by their key suffix: `reps_0.1` → `{"0.1": {"reps": …}}`."""
    found: dict[str, dict[str, Any]] = {}
    for name, value in params.items():
        base, _, suffix = name.rpartition("_")
        if base and KEY_PATTERN.match(suffix):
            found.setdefault(suffix, {})[base] = value
    return found


def _set_choice(fields: Mapping[str, Any]) -> SetChoice:
    texts = {name: text for name, value in fields.items() if (text := _text(value)) is not None}
    for reserved in ("include", "type"):
        texts.pop(reserved, None)
    return SetChoice(checked(fields.get("include")), _text(fields.get("type")), texts)


def _row_choice(key: str, buckets: Mapping[str, Mapping[str, Any]]) -> RowChoice:
    fields = buckets[key]
    try:
        count = min(int(fields.get("sets") or 0), SETS_MAX)
    except (TypeError, ValueError):
        count = 0
    settings = {
        name.removeprefix("setting_"): text
        for name, value in fields.items()
        if name.startswith("setting_") and (text := _text(value)) is not None
    }
    sets = {index: _set_choice(buckets.get(f"{key}.{index}", {})) for index in range(count)}
    return RowChoice(select_id(_text(fields.get("exercise"))), checked(fields.get("include")), settings, sets)


def _choices(params: Mapping[str, Any]) -> dict[str, RowChoice]:
    """The picks of every row present in the form (`row_<key>` marks a row)."""
    buckets = _buckets(params)
    return {
        key: _row_choice(key, buckets)
        for key, fields in buckets.items()
        if ROW_PATTERN.match(key) and "row" in fields
    }


# --- draft


def _show_draft(
    request: Request, raw_id: int, choices: Mapping[str, RowChoice] | None = None, **overrides: Any
) -> HTMLResponse:
    view = service.draft(_engine(request), device_user(request), raw_id, _tz(request), choices)
    context = _view_context(request, view, **overrides)
    if view.status == "committed":
        return render(request, "session_dictation_committed.html", context)
    if view.status != "parsed":
        context["error_text"] = _show(request).ai_or_catalog_error(view.error_code)
        return render(request, "session_dictation_failed.html", context)
    if overrides.get("fragment"):
        return render(request, "session_dictation_commit_form.html", context)
    return render(request, "session_dictation_draft.html", context)


def _view_context(request: Request, view: SessionDraftView, **overrides: Any) -> dict[str, Any]:
    context = _context(
        request,
        view=view,
        raw_id=view.id,
        today=local_today(request),
        row_lines=_row_lines(request, view),
        page_title=_t(request, "session_dictation.draft_title"),
        **overrides,
    )
    if view.draft is not None and context["row_errors"]:
        wrong = next((r.key for r in view.draft.rows if r.key in context["row_errors"]), "")
        context["focus_row"] = wrong.replace(".", "-")
    return context


def _row_lines(request: Request, view: SessionDraftView) -> dict[str, str]:
    """For each set of the draft a one-line summary in display units; for each unresolved row the
    dictated sets. A text the rules refuse is shown as typed."""
    show = _show(request)
    lines: dict[str, str] = {}
    if view.draft is None:
        return lines
    for row in view.draft.rows:
        if row.exercise is None:
            lines[row.key] = show.dictated_sets(row.dictated)
            continue
        fields = view.fields[row.exercise.id].measures
        rules: list[SessionField] = [info.field for info in fields]
        for item in row.sets:
            lines[item.key] = _set_line(show, row.exercise.category, rules, fields, item.type, item.texts)
    return lines


def _set_line(
    show: Display, category: str, rules: list[SessionField], fields: Any, kind: str, texts: Any
) -> str:
    try:
        facts: SetFacts = set_draft(category, rules, kind, texts)
    except CatalogError:
        return ", ".join(texts.values())
    return show.set_text(facts, fields)


@router.get(BASE + "/{raw_id}", response_class=HTMLResponse)
def draft_page(request: Request, raw_id: RowId) -> HTMLResponse:
    """The draft (parsed), the failed or pending state, or the committed summary."""
    return _show_draft(request, raw_id)


@router.post(BASE + "/{raw_id}/analyse", response_class=HTMLResponse)
def reprocess(request: Request, raw_id: RowId) -> Response:
    """Analyse the stored transcript again (the AI only) → the same page."""
    try:
        service.reprocess(
            _engine(request),
            require_audio(request),
            device_user(request),
            raw_id,
            request.app.state.clock(),
            _tz(request),
        )
    except SessionDictationError as error:
        return _show_draft(request, raw_id, slot=_show(request).ai_or_catalog_error(error.code))
    return _redirect(f"{BASE}/{raw_id}")


@router.get(BASE + "/{raw_id}/suppression", response_class=HTMLResponse)
def discard_confirm(request: Request, raw_id: RowId, annuler: str | None = None) -> HTMLResponse:
    """The in-place confirmation of the discard (or the button again with `annuler=1`)."""
    service.draft(_engine(request), device_user(request), raw_id, _tz(request))
    return render(
        request, "session_dictation_discard.html", _context(request, raw_id=raw_id, confirming=annuler != "1")
    )


@router.delete(BASE + "/{raw_id}", response_class=HTMLResponse)
def discard(request: Request, raw_id: RowId) -> Response:
    """Discard the dictation from the list (the session already written stays)."""
    service.discard(_engine(request), device_user(request), raw_id, request.app.state.clock())
    return _redirect(BASE)


@router.get(BASE + "/{raw_id}/lignes/{key}", response_class=HTMLResponse)
def draft_row(request: Request, raw_id: RowId, key: str, exercice: str | None = None) -> HTMLResponse:
    """One row re-rendered from the form values (an `exercice=` pick changes its exercise), and the
    commit bar's counts out of band. Nothing is written."""
    key = _key(key)
    choices = _choices(request.query_params)
    picked = select_id(exercice)
    if picked is not None:
        choices[key] = RowChoice(exercise_id=picked)
    view = service.draft(_engine(request), device_user(request), raw_id, _tz(request), choices)
    found = None if view.draft is None else next((r for r in view.draft.rows if r.key == key), None)
    if found is None:
        raise HTTPException(status_code=404)
    rid = key.replace(".", "-")
    trigger = request.headers.get("HX-Trigger", "")
    focus = trigger if FOCUS_PATTERN.match(trigger) else f"changer-{rid}"
    context = _view_context(request, view, row=found, oob=True, focus_id=focus)
    return render(request, "session_dictation_row.html", context)


@router.get(BASE + "/{raw_id}/lignes/{key}/recherche", response_class=HTMLResponse)
def search_row(request: Request, raw_id: RowId, key: str, q: str = "", said: str = "") -> HTMLResponse:
    """The results of a row's search box."""
    key = _key(key)
    found = service.search(_engine(request), device_user(request), raw_id, q[:FIELD_MAX])
    context = _context(request, raw_id=raw_id, key=key, exercises=found, q=q.strip(), said=said[:FIELD_MAX])
    return render(request, "session_dictation_results.html", context)


# --- commit


def _commit_form(body: CommitBody) -> SessionCommitForm:
    params = body.values()
    buckets = _buckets(params)
    rows = tuple(
        _row_form(key, fields, buckets)
        for key, fields in sorted(buckets.items())
        if ROW_PATTERN.match(key) and "row" in fields
    )
    return SessionCommitForm(
        body.local_date, body.start_time, body.duration_min, body.location, body.notes, rows
    )


def _row_form(key: str, fields: Mapping[str, Any], buckets: Mapping[str, Mapping[str, Any]]) -> RowForm:
    choice = _row_choice(key, buckets)
    sets = tuple(
        SetForm(item.include if item.include is not None else False, item.type, dict(item.texts))
        for _, item in sorted(choice.sets.items())
    )
    return RowForm(
        key,
        choice.exercise_id,
        bool(choice.include),
        dict(choice.settings),
        sets,
        _text(fields.get("notes")),
    )


def _refusal_messages(request: Request, error: SessionDraftRefusedError) -> dict[str, str]:
    catalog = request.app.state.catalog
    return {
        key: " ".join(problem_text(catalog, p) for p in problems) for key, problems in error.refusals.items()
    }


@router.post(BASE + "/{raw_id}/validation", response_class=HTMLResponse)
def commit(request: Request, raw_id: RowId, body: CommitBody) -> Response:
    """Write the checked rows and sets as one closed session → the session page; a refusal re-renders
    the draft with the message on its row or field and every pick kept."""
    form = _commit_form(body)
    row_errors: dict[str, str] = {}
    field_errors = NO_ERRORS
    slot = ""
    try:
        session_id = service.commit(
            _engine(request), device_user(request), raw_id, form, request.app.state.clock(), _tz(request)
        )
    except SessionDraftRefusedError as error:
        row_errors = _refusal_messages(request, error)
        slot = row_errors.get("", "")
    except CatalogError as error:
        field_errors = form_errors(request.app.state.catalog, error, SESSION_IDS, "dictee-date")
        slot = field_errors.first_message or ""
    except SessionDictationError as error:
        slot = _show(request).ai_or_catalog_error(error.code)
    else:
        return _redirect(f"/seances/{session_id}?dictee=1")
    values = {
        "local_date": body.local_date or "",
        "start_time": body.start_time or "",
        "duration_min": body.duration_min or "",
        "location": body.location or "",
        "notes": body.notes or "",
    }
    announce = _t(request, "session_dictation.fix_rows")
    return _show_draft(
        request,
        raw_id,
        _choices(body.values()),
        row_errors=row_errors,
        field_errors=field_errors,
        slot=slot,
        announce=announce,
        session_values=values,
        fragment=True,
    )
