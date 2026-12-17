"""V1 dictated session reports in real browsers (docs/ui-spec.md "V1 — "), with the scripted fake AI:
capture, draft with one highlighted row, resolve it by search, commit, the session holds the sets; the
open-session entry point; clean render at 360 / 1280 px light and dark. Skipped when the engine is not
installed."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from itertools import count
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from conftest import LiveApp, _served
from playwright.sync_api import Browser, expect
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from support.fake_llm import FakeLlm
from test_food_log_pages import paired
from test_food_pages import INLINE, SMALL_TARGETS, check_page
from test_pages import SCHEMES, WIDTHS, Watched

from upkeep.services import sessions
from upkeep.storage import schema as s
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
_RUNS = count()
UNKNOWN = ("zorglub", "quetzal", "xylophone", "wombat", "jacaranda", "kumquat", "ouistiti", "narval")
"""Said names no exercise matches; each run takes a new one (the draft remembers a pick as an alias)."""


def prepare(engine: Engine) -> None:
    build_catalog(engine, with_templates=False)


def set_count(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(connection.execute(sa.select(sa.func.count()).select_from(s.set_entry)).scalar() or 0)


@pytest.fixture(scope="module")
def ai_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    """A live app with the scripted fake AI, one per module and engine (the flows commit sets)."""
    del browser
    yield from _served(tmp_path_factory.mktemp("sessiontext"), prepare, FakeLlm())


@pytest.fixture(scope="module")
def plain_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser
    yield from _served(tmp_path_factory.mktemp("sessiontextnoai"), prepare)


@pytest.fixture(params=[(w, c) for w in WIDTHS for c in SCHEMES], ids=lambda p: f"{p[0]}px-{p[1]}")
def watched(request: pytest.FixtureRequest, browser: Browser, ai_app: LiveApp) -> Iterator[Watched]:
    width, scheme = request.param
    context = paired(browser, ai_app, width, scheme)
    yield Watched(context.new_page(), ai_app.url, scheme)
    context.close()


def audit(watched: Watched) -> None:
    check_page(watched)
    assert watched.page.evaluate(INLINE) == {"styles": 0, "scripts": 0, "styleAttributes": 0}
    assert watched.page.evaluate(SMALL_TARGETS) == []


def test_capture_draft_resolve_by_search_and_commit(watched: Watched, ai_app: LiveApp) -> None:
    page = watched.page
    before = set_count(ai_app.engine)
    page.goto(ai_app.url + "/")
    page.wait_for_load_state("load")
    if page.locator("a[href='/seance-texte']").count():  # home offers it while no session is open
        page.locator("a[href='/seance-texte']").first.click()
    else:
        page.goto(ai_app.url + "/seance-texte")
    page.wait_for_url("**/seance-texte**")
    area = page.locator("#texte-saisie")
    for attribute, value in (
        ("rows", "6"),
        ("autocorrect", "off"),
        ("spellcheck", "false"),
        ("enterkeyhint", "enter"),
    ):
        assert area.get_attribute(attribute) == value
    expect(page.locator("#texte-saisie-micro")).to_have_text(TEXT("ai_input.dictation_hint"))
    assert "timeout" in (page.locator("#texte-formulaire").get_attribute("hx-request") or "")
    audit(watched)
    area.fill(f"développé couché 3 séries de 8 à 80 kg, puis {UNKNOWN[next(_RUNS) % len(UNKNOWN)]} 3 fois 10")
    page.get_by_role("button", name=TEXT("session_text.submit")).click()
    expect(page.locator("#brouillon-formulaire")).to_be_visible(timeout=15000)
    page.wait_for_load_state("load")
    expect(page.locator(".draft-row--unresolved")).to_have_count(1)
    audit(watched)
    page.locator("#recherche-1").fill("tractions")
    page.locator("#resultats-1 button.row__pick").first.click()
    expect(page.locator(".draft-row--unresolved")).to_have_count(0)
    audit(watched)
    page.locator("#valider-rapport").click()
    page.wait_for_url("**/seances/**")
    assert set_count(ai_app.engine) == before + 6
    audit(watched)


def test_the_open_session_page_offers_the_entry_and_the_target_defaults_to_it(
    watched: Watched, ai_app: LiveApp
) -> None:
    page = watched.page
    sessions.start(
        ai_app.engine, 1, None, "gym", datetime.now(UTC), ZoneInfo("Europe/Brussels")
    )  # no-op when open
    page.goto(ai_app.url + "/")
    page.wait_for_load_state("load")
    assert page.locator("a[href='/seance-texte']").count() == 0  # nothing on home beside a resume block
    page.get_by_role("link", name=TEXT("home.resume")).first.click()
    page.wait_for_url("**/seances/**")
    link = page.get_by_role("link", name=TEXT("session_text.entry_session"))
    expect(link).to_be_visible()
    audit(watched)
    link.click()
    page.wait_for_url("**/seance-texte**")
    page.locator("#texte-saisie").fill("tractions 2 fois 5")
    page.get_by_role("button", name=TEXT("session_text.submit")).click()
    expect(page.locator("#brouillon-formulaire")).to_be_visible(timeout=15000)
    expect(page.locator("input[name=target][value=open]")).to_be_checked()
    page.wait_for_load_state("load")  # styles applied: a layout read earlier can see unstyled widths
    audit(watched)


def test_without_an_ai_adapter_nothing_is_offered(browser: Browser, plain_app: LiveApp) -> None:
    context = paired(browser, plain_app, 360)
    page = context.new_page()
    page.goto(plain_app.url + "/")
    assert page.locator("a[href^='/seance-texte']").count() == 0
    response = page.goto(plain_app.url + "/seance-texte")
    assert response is not None and response.status == 404
    context.close()
