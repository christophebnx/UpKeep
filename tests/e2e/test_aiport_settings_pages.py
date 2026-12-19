"""A2 (D-270 to D-275) in real browsers at 360 px: the aiport page has no horizontal scroll, saving
URL, alias and key shows « Clé enregistrée » with the key radios (the key input appears only under
« Remplacer », CSS `:has()`, no script), the key is never in the page, and « Tester la connexion »
writes its result in the live region. A fake adapter: no call to aiport. Skipped when the browser
engine is not installed."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from itertools import count

import pytest
from conftest import LiveApp, _served, pairing_code, settled
from playwright.sync_api import Browser, expect

from upkeep.domain.aiport_settings import AiportConfig
from upkeep.services import devices
from upkeep.services.aiport_settings import AiportRuntime
from upkeep.services.llm import LlmAnswer, LlmError
from upkeep.services.stt import SttProfiles
from upkeep.web.auth import COOKIE_NAME

pytestmark = pytest.mark.browser
KEY = "e2e-secret-key-value"
_DEVICES = count()
OVERFLOW = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"


class FakeAiport:
    """Grants the alias `fast` and the profile `stt-fr`."""

    def __init__(self, config: AiportConfig) -> None:
        self.model = config.model or ""

    def run(self, messages: object) -> LlmAnswer:
        raise LlmError("ai_failed")

    def models(self) -> tuple[str, ...]:
        return ("fast",)

    def stt_profiles(self) -> SttProfiles:
        return SttProfiles(1_000_000, 600, 120, ("audio/mp4",), ("stt-fr",))


@pytest.fixture(scope="module")
def aiport_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser  # one app per engine: the first engine's save must not show up in the next
    yield from _served(
        tmp_path_factory.mktemp("aiport"), aiport=lambda engine: AiportRuntime(engine, None, FakeAiport)
    )


def test_save_then_check_at_360_px(browser: Browser, aiport_app: LiveApp) -> None:
    token = devices.pair(
        aiport_app.engine, pairing_code(aiport_app, f"aiport-{next(_DEVICES)}"), datetime.now(UTC)
    ).token
    assert token is not None
    context = browser.new_context(viewport={"width": 360, "height": 780})
    context.add_cookies(
        [
            {
                "name": COOKIE_NAME,
                "value": token,
                "url": aiport_app.url + "/",
                "httpOnly": True,
                "sameSite": "Strict",
            }
        ]
    )
    page = context.new_page()
    page.goto(aiport_app.url + "/reglages/aiport")
    assert page.evaluate(OVERFLOW) <= 0
    key_input = page.locator("#aiport-cle")
    expect(key_input).to_be_visible()  # no key stored: the input is shown directly

    page.fill("#aiport-url", "http://aiport.test:8080")
    page.fill("#aiport-modele", "fast")
    page.fill("#aiport-profil-stt", "stt-fr")
    key_input.fill(KEY)
    page.locator("#aiport-reglages button[type=submit]").click()
    settled(page.locator("#aiport-cle-garder"))

    expect(page.locator("#aiport-cle-etat")).to_contain_text("Clé enregistrée")
    expect(page.locator("#aiport-cle")).to_be_hidden()
    page.locator("#aiport-cle-remplacer").check()
    expect(page.locator("#aiport-cle")).to_be_visible()
    expect(page.locator("#aiport-cle")).to_have_value("")
    assert KEY not in page.content()
    assert page.evaluate(OVERFLOW) <= 0

    page.reload()
    assert KEY not in page.content()
    page.locator("#aiport-verifier").click()
    result = page.locator("#aiport-verification li").first
    expect(result).to_be_visible()
    expect(page.locator("#aiport-verification")).to_contain_text("fast")
    assert page.evaluate(OVERFLOW) <= 0
    context.close()
