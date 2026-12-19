"""The aiport settings page (A2, docs/ui-spec.md "A2 — aiport settings"; D-270, D-275): the
connection form, its save, and « Tester la connexion ». Thin: request → `services.aiport_settings`
→ page or fragment. Not gated by `require_llm` (it is how the AI gets set up). Refused input
re-renders the form `200` (D-050); the key is never rendered, logged or echoed (the typed key is
not put back in the form)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from upkeep.domain.aiport_settings import KEEP, key_action
from upkeep.domain.catalog import CatalogError
from upkeep.services.aiport_settings import AiportForm, AiportPage
from upkeep.web import ai, requests
from upkeep.web.auth import device_user
from upkeep.web.forms import NO_ERRORS, FormErrors, form_errors
from upkeep.web.rendering import render

router = APIRouter()

TEXT_MAX = 400
KEY_BODY_MAX = 2048
FORM_ID = "aiport-reglages"
FORM_IDS = {
    "base_url": "aiport-url",
    "model": "aiport-modele",
    "api_key": "aiport-cle",
    "key_action": "aiport-cle-garder",
    "stt_profile": "aiport-profil-stt",
    "stt_language": "aiport-langue-stt",
    "timeout_seconds": "aiport-delai",
}
TEXT_FIELDS = ("base_url", "model", "timeout_seconds", "stt_profile", "stt_language")


class AiportBody(BaseModel):
    """The settings form: every field optional text; `api_key` only meaningful with `key_action`
    `replace` (or absent, when a key is typed)."""

    base_url: str | None = Field(default=None, max_length=TEXT_MAX)
    model: str | None = Field(default=None, max_length=TEXT_MAX)
    timeout_seconds: str | None = Field(default=None, max_length=TEXT_MAX)
    stt_profile: str | None = Field(default=None, max_length=TEXT_MAX)
    stt_language: str | None = Field(default=None, max_length=TEXT_MAX)
    key_action: str | None = Field(default=None, max_length=TEXT_MAX)
    api_key: str | None = Field(default=None, max_length=KEY_BODY_MAX, repr=False)


def _stored_texts(page: AiportPage) -> dict[str, str]:
    stored = page.stored
    return {
        "base_url": stored.base_url or "",
        "model": stored.model or "",
        "timeout_seconds": "" if stored.timeout_seconds is None else str(stored.timeout_seconds),
        "stt_profile": stored.stt_profile or "",
        "stt_language": stored.stt_language or "",
    }


def _form_context(
    page: AiportPage, texts: dict[str, str], key_choice: str = KEEP, **extra: Any
) -> dict[str, Any]:
    context: dict[str, Any] = {
        "page": page,
        "texts": texts,
        "key_choice": key_choice,
        "errors": NO_ERRORS,
        "saved": None,
        "announce": None,
        "clear_check": False,
    }
    context.update(extra)
    return context


@router.get("/reglages/aiport", response_class=HTMLResponse)
def aiport_page(request: Request) -> HTMLResponse:
    """The page: the form with the stored values, then the connection check."""
    page = requests.aiport(request).page(device_user(request))
    context = {
        **_form_context(page, _stored_texts(page)),
        **ai.base_context(request, "settings"),
        "title_key": "aiport_settings.title",
    }
    return render(request, "settings_aiport.html", context)


def _key_choice(body: AiportBody) -> str:
    return key_action([], body.key_action, body.api_key)


@router.patch("/reglages/aiport", response_class=HTMLResponse)
def save_aiport(request: Request, body: AiportBody) -> HTMLResponse:
    """Save the settings → the form: saved (the check result cleared), or refused with messages
    under the fields (`200`, D-050; nothing written)."""
    runtime, user = requests.aiport(request), device_user(request)
    form = AiportForm(
        body.base_url,
        body.model,
        body.timeout_seconds,
        body.stt_profile,
        body.stt_language,
        body.key_action,
        body.api_key,
    )
    try:
        page = runtime.save(user, form, requests.now(request))
    except CatalogError as error:
        errors: FormErrors = form_errors(request.app.state.catalog, error, FORM_IDS, FORM_ID)
        texts = {name: (getattr(body, name) or "").strip() for name in TEXT_FIELDS}
        context = _form_context(
            runtime.page(user), texts, _key_choice(body), errors=errors, announce=errors.first_message
        )
        return render(request, "settings_aiport_form.html", context)
    message = requests.text(request, "aiport_settings.saved")
    context = _form_context(page, _stored_texts(page), saved=message, announce=message, clear_check=True)
    return render(request, "settings_aiport_form.html", context)


@router.post("/reglages/aiport/verification", response_class=HTMLResponse)
def check_aiport(request: Request) -> HTMLResponse:
    """« Tester la connexion »: the saved settings against aiport, one line per feature."""
    runtime, user = requests.aiport(request), device_user(request)
    report = runtime.check(user)
    config = runtime.config(user)
    context = {
        "report": report,
        "model": config.model or "",
        "profile": config.stt_profile or "",
        "seconds": config.timeout_seconds,
    }
    return render(request, "settings_aiport_check.html", context)
