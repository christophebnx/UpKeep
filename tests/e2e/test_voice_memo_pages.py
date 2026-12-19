"""S1 voice memo import in real browsers (docs/ui-spec.md "S1 — "), with the fake STT adapter: the form
renders on both capture pages without inline script or style, no horizontal scroll at 360 px, and
choosing a file appends the transcription to the text field. Skipped when the engine is not installed."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from conftest import LiveApp, _served
from playwright.sync_api import Browser, expect
from sqlalchemy.engine import Engine
from support.fake_stt import AUDIO_FIXTURE, FakeAiport
from test_food_log_pages import paired
from test_food_pages import INLINE, SMALL_TARGETS, check_page
from test_pages import SCHEMES, WIDTHS, Watched

from upkeep.domain.aiport_settings import AiportConfig
from upkeep.services.aiport_settings import AiportRuntime
from upkeep.services.stt import AiportPort

pytestmark = pytest.mark.browser
PAGES = ("/repas-texte", "/seance-texte")
OVERFLOW = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"


@pytest.fixture(scope="module")
def memo_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser  # one app per engine
    fake = FakeAiport(transcript="séance dictée")

    def runtime(engine: Engine) -> AiportRuntime:
        def factory(config: AiportConfig) -> AiportPort:
            return fake

        config = AiportConfig(base_url="http://aiport.test", model="fast", api_key="k", stt_profile="stt-fr")
        return AiportRuntime(engine, config, factory)

    yield from _served(tmp_path_factory.mktemp("memo"), aiport=runtime)


@pytest.fixture(params=[(w, s) for w in WIDTHS for s in SCHEMES], ids=lambda p: f"{p[0]}px-{p[1]}")
def watched(request: pytest.FixtureRequest, browser: Browser, memo_app: LiveApp) -> Iterator[Watched]:
    width, scheme = request.param
    context = paired(browser, memo_app, width, scheme)
    yield Watched(context.new_page(), memo_app.url, scheme)
    context.close()


@pytest.mark.parametrize("path", PAGES)
def test_the_memo_form_renders_cleanly(watched: Watched, memo_app: LiveApp, path: str) -> None:
    page = watched.page
    page.goto(memo_app.url + path)
    page.wait_for_load_state("load")
    expect(page.locator("#memo-fichier")).to_be_visible()
    check_page(watched)
    assert page.evaluate(INLINE) == {"styles": 0, "scripts": 0, "styleAttributes": 0}
    assert page.evaluate(SMALL_TARGETS) == []
    assert page.evaluate(OVERFLOW) <= 0
    assert page.locator("#memo-formulaire #texte-saisie").count() == 0  # never nested


@pytest.mark.parametrize("path", PAGES)
def test_choosing_a_file_appends_the_transcription(browser: Browser, memo_app: LiveApp, path: str) -> None:
    context = paired(browser, memo_app, 360)
    page = context.new_page()
    page.goto(memo_app.url + path)
    page.wait_for_load_state("load")
    page.locator("#texte-saisie").fill("début")
    page.locator("#memo-fichier").set_input_files(AUDIO_FIXTURE)
    expect(page.locator("#texte-saisie")).to_have_value("début\nséance dictée", timeout=15000)
    assert page.evaluate(OVERFLOW) <= 0
    context.close()
