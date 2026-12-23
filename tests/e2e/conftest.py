"""Browser test fixtures (D-042): a live server in a thread and Playwright browsers, no pytest-playwright.

Each browser engine is launched separately and skipped when its executable is missing, unless
`UPKEEP_REQUIRE_BROWSER=1`, which turns the skip into a failure. The browsers folder is recorded
before the isolation guard redirects the home folder, which would otherwise hide it.
"""

from __future__ import annotations

import os
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
import uvicorn
from playwright._impl._api_structures import SetCookieParam
from playwright.sync_api import Browser, BrowserType, Locator, Playwright, expect, sync_playwright
from sqlalchemy.engine import Engine
from support.catalog import build_catalog

from upkeep.config import load_settings
from upkeep.services import devices
from upkeep.services.aiport_settings import AiportRuntime
from upkeep.services.llm import LlmPort
from upkeep.storage import db, migrate
from upkeep.web.app import create_app
from upkeep.web.auth import COOKIE_NAME

ENGINES = ("chromium", "webkit")
REQUIRE_BROWSER = "UPKEEP_REQUIRE_BROWSER"
BROWSERS_PATH_VARIABLE = "PLAYWRIGHT_BROWSERS_PATH"
_BROWSERS: dict[str, str] = {}

SERVER_SETTINGS = """\
server:
  host: "127.0.0.1"
  port: {port}
  public_host: "127.0.0.1"

storage:
  data_dir: "data"
"""


def _default_browsers_path(home: Path) -> Path:
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / "ms-playwright"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local")) / "ms-playwright"
    return Path(os.environ.get("XDG_CACHE_HOME", home / ".cache")) / "ms-playwright"


def pytest_configure(config: pytest.Config) -> None:
    """Record the browsers folder before any home redirection."""
    del config
    _BROWSERS["path"] = os.environ.get(BROWSERS_PATH_VARIABLE) or str(_default_browsers_path(Path.home()))
    _BROWSERS["require"] = os.environ.get(REQUIRE_BROWSER, "")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@dataclass(frozen=True)
class LiveApp:
    """The served app: its base URL and the engine on its database."""

    url: str
    engine: Engine


@pytest.fixture(scope="session")
def live_server(live_app: LiveApp) -> str:
    """Base URL of the live app."""
    return live_app.url


def _served(
    folder: Path,
    prepare: Callable[[Engine], None] | None = None,
    llm: LlmPort | None = None,
    aiport: Callable[[Engine], AiportRuntime] | None = None,
) -> Iterator[LiveApp]:
    """The app served by uvicorn on a free loopback port, on a new migrated database in `folder`
    (`prepare` runs on it before the server starts; `llm` is the AI port of A1, none by default;
    `aiport` builds the A2 runtime on the engine, in place of `llm`)."""
    settings_path = folder / "settings.yaml"
    settings_path.write_text(SERVER_SETTINGS.format(port=_free_port()), encoding="utf-8")
    settings = load_settings(settings_path)
    settings.storage.data_dir.mkdir()
    engine = db.create_engine(settings.database_path)
    migrate.upgrade_to_head(engine)
    if prepare is not None:
        prepare(engine)
    app = create_app(
        settings,
        engine,
        clock=lambda: datetime.now(UTC),
        run_scheduler=False,
        llm=llm,
        aiport=aiport(engine) if aiport is not None else None,
    )
    config = uvicorn.Config(app, host="127.0.0.1", port=settings.server.port, log_config=None, lifespan="on")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            pytest.fail("live server did not start")
        time.sleep(0.02)
    yield LiveApp(f"http://127.0.0.1:{settings.server.port}", engine)
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="session")
def live_app(tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    """The app served by uvicorn on a free loopback port, on a temp migrated database."""
    yield from _served(tmp_path_factory.mktemp("live"))


@pytest.fixture(scope="session")
def catalog_built(live_app: LiveApp) -> None:
    """The test catalog written once into the shared `live_app` database (the template tests)."""
    build_catalog(live_app.engine)


@pytest.fixture(scope="module")
def catalog_live_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    """A second live app whose database holds the test catalog (41 exercises, 4 templates), for
    the session logging flows; the shared `live_app` stays empty for the catalog tests. One app
    per module and browser engine: the sessions one engine's flows log never change the prefill
    and records the next engine expects."""
    del browser  # orders the fixture after the engine: a new app for each engine
    yield from _served(tmp_path_factory.mktemp("catalog"), build_catalog)


@pytest.fixture(scope="module")
def playwright() -> Iterator[Playwright]:
    """The Playwright driver, pointed at the browsers folder recorded at start-up.

    Module scope: while the sync driver runs, its event loop is the running loop of the main
    thread, so `asyncio.run` in another module's test on the same worker would fail.
    """
    previous = os.environ.get(BROWSERS_PATH_VARIABLE)
    os.environ[BROWSERS_PATH_VARIABLE] = _BROWSERS["path"]  # read by the driver subprocess at start
    try:
        with sync_playwright() as driver:
            yield driver
    finally:
        if previous is None:
            os.environ.pop(BROWSERS_PATH_VARIABLE, None)
        else:
            os.environ[BROWSERS_PATH_VARIABLE] = previous


def _skip_or_fail(message: str) -> None:
    if _BROWSERS.get("require") == "1":
        pytest.fail(f"{message} ({REQUIRE_BROWSER}=1)")
    pytest.skip(message)


@pytest.fixture(scope="module", params=ENGINES)
def browser(request: pytest.FixtureRequest, playwright: Playwright) -> Iterator[Browser]:
    """One browser per engine; skipped when the engine is not installed."""
    engine: BrowserType = getattr(playwright, request.param)
    if not Path(engine.executable_path).exists():
        _skip_or_fail(f"{request.param} not installed")
    try:
        launched = engine.launch()
    except Exception as error:  # missing system libraries, broken install
        _skip_or_fail(f"{request.param} cannot start: {str(error).splitlines()[0]}")
        raise
    yield launched
    launched.close()


def pairing_code(live_app: LiveApp, name: str) -> str:
    """Add a device to the live app's database and return its pairing code."""
    return devices.add_device(live_app.engine, name, datetime.now(UTC)).code


def paired_cookies(live_app: LiveApp, name: str) -> list[SetCookieParam]:
    """Pair a new device `name` through the service; its Playwright cookies."""
    token = devices.pair(live_app.engine, pairing_code(live_app, name), datetime.now(UTC)).token
    assert token is not None
    url = live_app.url + "/"
    return [{"name": COOKIE_NAME, "value": token, "url": url, "httpOnly": True, "sameSite": "Strict"}]


@pytest.fixture(scope="session")
def device_cookies(live_app: LiveApp) -> list[SetCookieParam]:
    """Cookies of one paired device of the shared app, for a paired browser context."""
    return paired_cookies(live_app, "e2e")


def settled(swapped: Locator) -> None:
    """Wait until the htmx swap that brought `swapped` in has settled, before acting on the page.

    htmx inserts new content marked `htmx-added` (its target `htmx-settling`) in one task and
    binds the content's `hx-*` triggers in the settle step, 20 ms later (`defaultSettleDelay`).
    The browser's own `autofocus` and Playwright's actionability checks do not wait for that
    step: text typed before it fires no request, and a submit clicked before it is a native
    form post. `swapped` must be new content: once it is visible, the swap has happened, and no
    element left in either state proves every trigger is bound. When an older element of the
    same name can still be on the page, first wait for something only the new content shows.
    """
    expect(swapped).to_be_visible()
    expect(swapped.page.locator(".htmx-added, .htmx-settling")).to_have_count(0)
