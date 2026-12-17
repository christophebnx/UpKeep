"""Home page (`GET /`, docs/ui-spec.md "L4 — Home: start or resume"): the open session to resume,
or the start form (location, templates, « Séance libre »; D-061), then the G1 summary (D-185)."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from upkeep.services import goal_progress, sessions
from upkeep.web.auth import device_user
from upkeep.web.forms import NO_ERRORS
from upkeep.web.rendering import render
from upkeep.web.routes.history import local_today

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    """Home: resume the open session, or start one."""
    engine, user = request.app.state.engine, device_user(request)
    page = sessions.start_page(engine, user)
    summary = goal_progress.home_summary(engine, user, date.fromisoformat(local_today(request)))
    context = {"page": page, "location": page.location, "errors": NO_ERRORS, "summary": summary}
    return render(request, "home.html", {**context, "title_key": "home.title", "current": "home"})
