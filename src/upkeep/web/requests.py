"""What every route reads from the application state of a request: the engine, the AI adapter,
the catalog text, and the injected clock in the configured zone (D-065). One place, so a router
never re-derives them."""

from __future__ import annotations

from datetime import date, datetime

from fastapi import Request
from sqlalchemy.engine import Engine

from upkeep.domain.sessions import local_start
from upkeep.services.llm import LlmPort


def engine(request: Request) -> Engine:
    """The database engine given to `app.create_app`."""
    return request.app.state.engine  # type: ignore[no-any-return]


def llm(request: Request) -> LlmPort | None:
    """The AI adapter given to `app.create_app`; `None` when no AI is configured."""
    return request.app.state.llm  # type: ignore[no-any-return]


def text(request: Request, key: str, **params: object) -> str:
    """A catalog text (`locales/fr.json`) with its placeholders filled."""
    return str(request.app.state.catalog.text(key, **params))


def now(request: Request) -> datetime:
    """The current instant of the injected clock (UTC-aware)."""
    return request.app.state.clock()  # type: ignore[no-any-return]


def local_now(request: Request) -> datetime:
    """The current instant of the injected clock in the configured zone."""
    return now(request).astimezone(request.app.state.settings.calendar.tz)


def local_today(request: Request) -> str:
    """Today's local date (`YYYY-MM-DD`) from the injected clock in the configured zone."""
    return local_start(now(request), request.app.state.settings.calendar.tz)[0]


def today(request: Request) -> date:
    """Today's local date as a `date`."""
    return date.fromisoformat(local_today(request))
