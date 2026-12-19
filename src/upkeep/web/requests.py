"""What every route reads from the application state of a request: the engine, the aiport runtime,
the catalog text, and the injected clock in the configured zone (D-065). One place, so a router
never re-derives them."""

from __future__ import annotations

from datetime import date, datetime, tzinfo

from fastapi import Request
from sqlalchemy.engine import Engine

from upkeep.domain.sessions import local_start
from upkeep.services.aiport_settings import AiportRuntime, SttSettings
from upkeep.services.llm import LlmPort


def engine(request: Request) -> Engine:
    """The database engine given to `app.create_app`."""
    found: Engine = request.app.state.engine
    return found


def aiport(request: Request) -> AiportRuntime:
    """The aiport runtime given to `app.create_app` (effective settings, adapters, A2)."""
    found: AiportRuntime = request.app.state.aiport
    return found


def llm(request: Request) -> LlmPort | None:
    """The AI adapter of the paired user; `None` when text analysis is not set up."""
    from upkeep.web.auth import optional_device_user  # auth imports errors, which import this module

    user = optional_device_user(request)
    return None if user is None else aiport(request).llm(user)


def stt(request: Request) -> SttSettings | None:
    """The transcription settings of the paired user; `None` without a profile or a paired device (S1)."""
    from upkeep.web.auth import optional_device_user  # auth imports errors, which import this module

    user = optional_device_user(request)
    return None if user is None else aiport(request).stt(user)


def ai_enabled(request: Request) -> bool:
    """Whether the AI entry points show: false without a paired device (pairing, error pages)."""
    return llm(request) is not None


def text(request: Request, key: str, **params: object) -> str:
    """A catalog text (`locales/fr.json`) with its placeholders filled."""
    return str(request.app.state.catalog.text(key, **params))


def now(request: Request) -> datetime:
    """The current instant of the injected clock (UTC-aware)."""
    instant: datetime = request.app.state.clock()
    return instant


def tz(request: Request) -> tzinfo:
    """The configured zone of local dates and times (`calendar.time_zone`, D-065)."""
    zone: tzinfo = request.app.state.settings.calendar.tz
    return zone


def local_now(request: Request) -> datetime:
    """The current instant of the injected clock in the configured zone."""
    return now(request).astimezone(tz(request))


def local_today(request: Request) -> str:
    """Today's local date (`YYYY-MM-DD`) from the injected clock in the configured zone."""
    return local_start(now(request), tz(request))[0]


def today(request: Request) -> date:
    """Today's local date as a `date`."""
    return date.fromisoformat(local_today(request))
