"""HTTP helpers of every AI page (A1, V1, D-162, D-211): the router dependency that hides the
feature without an adapter, and the long request timeout of the controls that call the AI.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import Response

from upkeep.domain import stt as stt_rules
from upkeep.domain.ai_answer import TEXT_MAX
from upkeep.domain.catalog import CatalogError
from upkeep.services import voice_memo as memo_service
from upkeep.services.ai_inputs import AiInputError
from upkeep.web import requests
from upkeep.web.auth import device_user
from upkeep.web.forms import NO_ERRORS, FormErrors, form_errors

LLM_CALLS = 2
LLM_MARGIN_S = 10
STT_MARGIN_S = 60
STT_TIMEOUT_FALLBACK_S = 7200
FIELD_MAX = 200
CAPTURE_BODY_MAX = TEXT_MAX * 4
"""The longest capture text a request body takes: above the domain limit, so a text a little too
long gets the readable `text_too_long` rather than a 422."""


def require_llm(request: Request) -> None:
    """404 on every route of a router when no AI adapter is configured."""
    if requests.llm(request) is None:
        raise HTTPException(status_code=404)


def require_stt(request: Request) -> None:
    """404 on every route of a router when no transcription profile is set (S1)."""
    if requests.stt(request) is None:
        raise HTTPException(status_code=404)


def voice_memo(request: Request, subject: str) -> dict[str, Any] | None:
    """The voice memo form's context for the capture page of `subject` (`meal` / `session`), or None
    when no STT profile is set (the field is absent). Limits come from the cached `GET /api/stt/profiles`."""
    if requests.stt(request) is None:
        return None
    found = memo_service.limits(requests.aiport(request), device_user(request))
    seconds = STT_TIMEOUT_FALLBACK_S if found is None else found.timeout_seconds
    return {
        "subject": subject,
        "max_bytes": stt_rules.FILE_MAX_BYTES
        if found is None
        else stt_rules.effective_max_bytes(found.max_file_bytes),
        "accept": stt_rules.accept_attribute(
            stt_rules.DEFAULT_MEDIA_TYPES if found is None else found.media_types
        ),
        "timeout_ms": (seconds + STT_MARGIN_S) * 1000,
    }


def timeout_ms(request: Request) -> int:
    """The htmx timeout of a control that calls the AI: two calls and a margin (D-162)."""
    seconds = requests.aiport(request).config(device_user(request)).timeout_seconds
    return (LLM_CALLS * seconds + LLM_MARGIN_S) * 1000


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
        return again(requests.text(request, f"catalog.error.{error.code}"))
    return redirect(f"{base}/{raw_id}")


def text(value: Any) -> str | None:
    """A form text clipped to `FIELD_MAX`; `None` when the field is not a string."""
    return value[:FIELD_MAX] if isinstance(value, str) else None


def first_message(request: Request, error: CatalogError) -> str:
    """The first message of a catalog refusal, in French, for a row or the slot."""
    errors: FormErrors = form_errors(request.app.state.catalog, error, {}, "general")
    return errors.first_message or ""
