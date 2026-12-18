"""What every route reads from the application state of a request: the engine, the AI adapter,
the catalog text, and the injected clock in the configured zone (D-065). One place, so a router
never re-derives them."""

from __future__ import annotations

from datetime import date, datetime, tzinfo

from fastapi import Request
from sqlalchemy.engine import Engine

from upkeep.domain.sessions import local_start
from upkeep.services.llm import LlmPort


def engine(request: Request) -> Engine:
    """The database engine given to `app.create_app`."""
    found: Engine = request.app.state.engine
    return found


def llm(request: Request) -> LlmPort | None:
    """The AI adapter given to `app.create_app`; `None` when no AI is configured."""
    found: LlmPort | None = request.app.state.llm
    return found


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
