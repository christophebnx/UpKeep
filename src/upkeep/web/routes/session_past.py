"""Log a session after the fact (docs/ui-spec.md "L7 — Past session"; D-280, D-281, D-285).
Thin: `GET /seance-passee` renders the form; `POST /seance-passee` (JSON) calls
`services.sessions.start_past` and redirects to the session in past mode. A refusal re-renders the
form fragment `200` with every message under its input (D-050). The path stays outside `/seances/`
so it never meets `/seances/{id}` (as D-217)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from upkeep.domain.catalog import CatalogError
from upkeep.domain.vocabulary import SESSION_LOCATIONS
from upkeep.services import sessions
from upkeep.web import requests
from upkeep.web.auth import device_user
from upkeep.web.forms import NO_ERRORS, form_errors, select_id
from upkeep.web.rendering import render
from upkeep.web.routes.sessions import PLAN_ID, SESSIONS

router = APIRouter()

PAST_PATH = "/seance-passee"
TEXT_MAX = 200
PAST_IDS = {"date": "passee-date", "start": "passee-debut", "end": "passee-fin", "location": "passee-lieu"}
PAST_FALLBACK = "passee-modele"


class PastBody(BaseModel):
    """The past-session form: the submitter's `template_id` (empty: free session), the place and
    the raw date, start and end texts."""

    template_id: str | None = Field(default=None, max_length=TEXT_MAX)
    location: str | None = Field(default=None, max_length=TEXT_MAX)
    date: str | None = Field(default=None, max_length=TEXT_MAX)
    start: str | None = Field(default=None, max_length=TEXT_MAX)
    end: str | None = Field(default=None, max_length=TEXT_MAX)


def _context(request: Request, location: str | None, values: dict[str, str], **extra: Any) -> dict[str, Any]:
    page = sessions.past_page(requests.engine(request), device_user(request))
    chosen = location if location in SESSION_LOCATIONS else page.location
    context: dict[str, Any] = {
        "page": page,
        "location": chosen,
        "values": values,
        "today": requests.today(request).isoformat(),
        "errors": NO_ERRORS,
    }
    context.update(extra)
    return context


@router.get(PAST_PATH, response_class=HTMLResponse)
def past_form(request: Request) -> HTMLResponse:
    """The form, the date prefilled with yesterday."""
    yesterday = (requests.today(request) - timedelta(days=1)).isoformat()
    context = _context(request, None, {"date": yesterday, "start": "", "end": ""})
    return render(
        request, "session_past.html", {**context, "page_title": requests.text(request, "past.title")}
    )


@router.post(PAST_PATH, response_class=HTMLResponse)
def create_past(request: Request, body: PastBody) -> Response:
    """Create the closed session → its page in past mode; a refusal → the form with messages."""
    try:
        session_id = sessions.start_past(
            requests.engine(request),
            device_user(request),
            select_id(body.template_id),
            body.location,
            body.date,
            body.start,
            body.end,
            requests.now(request),
            requests.tz(request),
        )
    except CatalogError as error:
        values = {"date": body.date or "", "start": body.start or "", "end": body.end or ""}
        errors = form_errors(request.app.state.catalog, error, PAST_IDS, PAST_FALLBACK)
        context = _context(request, body.location, values, errors=errors)
        return render(request, "session_past_form.html", context)
    return Response(status_code=204, headers={"HX-Redirect": f"{SESSIONS}/{session_id}?saisie=1#{PLAN_ID}"})
