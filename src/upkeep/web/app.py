"""The FastAPI application factory (no module-level app)."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy.engine import Engine

from upkeep.config import Settings
from upkeep.services.aiport_settings import AiportRuntime
from upkeep.services.llm import LlmPort
from upkeep.web import errors, scheduler
from upkeep.web.auth import DeviceAuthMiddleware
from upkeep.web.locale import load_catalog
from upkeep.web.rendering import create_environment
from upkeep.web.routes import (
    aiport_settings,
    body,
    exclusions,
    exercises,
    food_log,
    food_log_periods,
    foods,
    goals,
    history,
    home,
    macro_sets,
    macros,
    meal_text,
    nutrition_plans,
    pairing,
    progress,
    recipes,
    session_past,
    session_templates,
    session_text,
    sessions,
    variables,
    voice_memo,
)
from upkeep.web.routes import settings as settings_routes
from upkeep.web.security import SecurityMiddleware

WEB = Path(__file__).resolve().parent
STATIC = WEB / "static"
CATALOG = WEB / "locales" / "fr.json"


def create_app(
    settings: Settings,
    engine: Engine,
    *,
    clock: Callable[[], datetime],
    run_scheduler: bool = True,
    llm: LlmPort | None = None,
    aiport: AiportRuntime | None = None,
) -> FastAPI:
    """Build the app: static files, routes, lifespan, and middlewares from the outside in:
    security checks, unhandled errors, device authentication (deny by default)."""

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        del app
        task = asyncio.create_task(scheduler.run_daily_backup(settings, clock)) if run_scheduler else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            engine.dispose()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    catalog = load_catalog(CATALOG)
    app.state.settings = settings
    app.state.engine = engine
    app.state.catalog = catalog
    app.state.clock = clock
    app.state.aiport = aiport or AiportRuntime.fixed(llm)
    app.state.templates = create_environment(catalog)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.include_router(home.router)
    app.include_router(session_past.router)
    app.include_router(pairing.router)
    app.include_router(variables.router)
    app.include_router(exercises.router)
    app.include_router(foods.router)
    app.include_router(recipes.router)
    app.include_router(food_log_periods.router)  # before food_log: /nutrition/semaine and /mois (D-370)
    app.include_router(food_log.router)
    app.include_router(meal_text.router)
    app.include_router(session_text.router)
    app.include_router(voice_memo.router)
    app.include_router(nutrition_plans.router)
    app.include_router(exclusions.router)
    app.include_router(session_templates.router)
    app.include_router(sessions.router)
    app.include_router(history.router)
    app.include_router(progress.router)
    app.include_router(settings_routes.router)
    app.include_router(aiport_settings.router)
    app.include_router(goals.router)
    app.include_router(body.router)
    app.include_router(macros.router)
    app.include_router(macro_sets.router)
    # Starlette: the last middleware added is the outermost
    app.add_middleware(DeviceAuthMiddleware, engine=engine, clock=clock, https=settings.server.https)
    errors.install(app)
    app.add_middleware(
        SecurityMiddleware, public_host=settings.server.public_host, https=settings.server.https
    )
    return app
