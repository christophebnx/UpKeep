"""HTTP helpers of every AI page (A1, V1, D-162, D-211): the router dependency that hides the
feature without an adapter, and the long request timeout of the controls that call the AI.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import Response

from upkeep.config import AIPORT_STT_DEFAULT_TIMEOUT
from upkeep.domain.catalog import CatalogError
from upkeep.domain.session_report import REPORT_TEXT_MAX
from upkeep.services.ai_inputs import AiInputError
from upkeep.web.forms import NO_ERRORS, FormErrors, form_errors

DEFAULT_TIMEOUT_S = 60
LLM_CALLS = 2
LLM_MARGIN_S = 10
FIELD_MAX = 200
CAPTURE_BODY_MAX = REPORT_TEXT_MAX * 4
"""The longest capture text a request body takes: above the domain limit, so a text a little too
long gets the readable `text_too_long` rather than a 422 (24 000 characters, under 64 KiB, D-256)."""


def require_llm(request: Request) -> None:
    """404 on every route of a router when no AI adapter is configured."""
    if request.app.state.llm is None:
        raise HTTPException(status_code=404)


def require_stt(request: Request) -> None:
    """404 on a route when no speech-to-text adapter is configured (no `aiport.stt_profile`)."""
    if request.app.state.stt is None:
        raise HTTPException(status_code=404)


def timeout_ms(request: Request, *, audio: bool = False) -> int:
    """The htmx timeout of a control that calls the AI: two calls and a margin (D-162); with
    `audio`, the transcription's own timeout comes first (D-255)."""
    aiport = request.app.state.settings.aiport
    seconds = aiport.timeout_seconds if aiport else DEFAULT_TIMEOUT_S
    stt = (aiport.stt_timeout_seconds if aiport else AIPORT_STT_DEFAULT_TIMEOUT) if audio else 0
    return (stt + LLM_CALLS * seconds + LLM_MARGIN_S) * 1000


def redirect(url: str) -> Response:
    """`204` with `HX-Redirect`: the answer of every successful AI write."""
    return Response(status_code=204, headers={"HX-Redirect": url})


def base_context(request: Request, section: str, **overrides: Any) -> dict[str, Any]:
    """The context every AI page starts from: section, long timeout, no errors, no announcement."""
    context: dict[str, Any] = {
        "section": section,
        "timeout_ms": timeout_ms(request),
        "errors": NO_ERRORS,
        "row_errors": {},
        "slot": "",
        "announce": None,
    }
    return {**context, **overrides}


def reprocess_response(
    request: Request, base: str, raw_id: int, run: Callable[[], None], again: Callable[[str], Response]
) -> Response:
    """Run a reprocess: success → the same page (`HX-Redirect`); a refusal (`AiInputError`) → `again`
    called with the message for the page's slot."""
    try:
        run()
    except AiInputError as error:
        return again(str(request.app.state.catalog.text(f"catalog.error.{error.code}")))
    return redirect(f"{base}/{raw_id}")


def text(value: Any) -> str | None:
    """A form text clipped to `FIELD_MAX`; `None` when the field is not a string."""
    return value[:FIELD_MAX] if isinstance(value, str) else None


def first_message(request: Request, error: CatalogError) -> str:
    """The first message of a catalog refusal, in French, for a row or the slot."""
    errors: FormErrors = form_errors(request.app.state.catalog, error, {}, "general")
    return errors.first_message or ""
