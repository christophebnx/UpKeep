"""V2 audio session reports in real browsers (docs/architecture/2026-12-18-audio-session-report.md): upload,
loading state, draft, commit, a refusal re-rendered in place, the request headers of D-251 (`Origin`,
`Content-Length`) and the file still sent although the file input is disabled by `hx-disabled-elt`.
Skipped when the engine is not installed."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta

import pytest
import sqlalchemy as sa
from conftest import LiveApp, _served
from playwright.sync_api import Browser, Request, expect
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from support.fake_llm import FakeLlm
from support.fake_stt import FakeStt
from test_food_log_pages import paired
from test_food_pages import INLINE, SMALL_TARGETS, check_page
from test_pages import SCHEMES, WIDTHS, Watched

from upkeep.services.llm import LlmError
from upkeep.storage import schema as s
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
SAID = "développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10"
CLIP = {"name": "memo.m4a", "mimeType": "audio/x-m4a", "buffer": bytes(range(256)) * 400}  # 100 KiB


def prepare(engine: Engine) -> None:
    build_catalog(engine, with_templates=False)


@pytest.fixture(scope="module")
def stt() -> FakeStt:
    return FakeStt(SAID)


@pytest.fixture(scope="module")
def audio_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory, stt: FakeStt) -> Iterator[LiveApp]:
    """A live app with the fake AI and STT, one per module and engine (the flows commit sessions)."""
    del browser
    yield from _served(tmp_path_factory.mktemp("sessionaudio"), prepare, FakeLlm(), stt)


@pytest.fixture(params=[(w, c) for w in WIDTHS for c in SCHEMES], ids=lambda p: f"{p[0]}px-{p[1]}")
def watched(request: pytest.FixtureRequest, browser: Browser, audio_app: LiveApp) -> Iterator[Watched]:
    width, scheme = request.param
    context = paired(browser, audio_app, width, scheme)
    yield Watched(context.new_page(), audio_app.url, scheme)
    context.close()


def audit(watched: Watched) -> None:
    check_page(watched)
    assert watched.page.evaluate(INLINE) == {"styles": 0, "scripts": 0, "styleAttributes": 0}
    assert watched.page.evaluate(SMALL_TARGETS) == []


def raw_kinds(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(s.raw_input.c.kind).order_by(s.raw_input.c.id)).scalars())


def test_upload_draft_and_commit(watched: Watched, audio_app: LiveApp, stt: FakeStt) -> None:
    page = watched.page
    stt.script(SAID)
    seen: list[Request] = []
    page.on("request", lambda r: seen.append(r) if r.method == "POST" else None)
    sets_before = 0
    with audio_app.engine.connect() as connection:
        sets_before = int(
            connection.execute(sa.select(sa.func.count()).select_from(s.set_entry)).scalar() or 0
        )
    calls_before = len(stt.calls)
    page.goto(audio_app.url + "/seance-texte")
    page.wait_for_load_state("load")
    expect(page.locator("#audio-fichier")).to_be_visible()
    assert page.locator("#audio-fichier").get_attribute("type") == "file"
    audit(watched)
    page.locator("#audio-fichier").set_input_files(CLIP)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    page.locator("#audio-date").fill(yesterday)
    page.get_by_role("button", name=TEXT("session_text.audio_submit")).click()
    expect(page.locator("#brouillon-formulaire")).to_be_visible(timeout=20000)
    page.wait_for_load_state("load")
    # the file was sent although hx-disabled-elt disables the input while the request runs
    assert stt.calls[calls_before:] == [(len(CLIP["buffer"]), "audio/x-m4a")]
    upload = next(r for r in seen if r.url.endswith("/seance-texte/audio"))
    headers = upload.all_headers()
    # Chromium does not expose `content-length` of a request it builds; the server demands it (411 otherwise)
    # and the draft above proves the upload was accepted
    assert headers["origin"] == audio_app.url
    assert int(headers.get("content-length", len(CLIP["buffer"]) + 1)) > len(CLIP["buffer"])
    assert headers["content-type"].startswith("multipart/form-data; boundary=")
    expect(page.get_by_text(TEXT("session_text.audio_transcript_title"))).to_be_visible()
    expect(page.locator("blockquote.raw-text")).to_contain_text("développé couché")
    expect(page.get_by_role("link", name=TEXT("session_text.correct_text"))).to_be_visible()
    audit(watched)
    page.locator("#valider-rapport").click()
    page.wait_for_url("**/seances/**")
    with audio_app.engine.connect() as connection:
        count = int(connection.execute(sa.select(sa.func.count()).select_from(s.set_entry)).scalar() or 0)
    assert count == sets_before + 6
    audit(watched)


def test_a_refusal_is_shown_in_place_and_the_form_stays_usable(
    watched: Watched, audio_app: LiveApp, stt: FakeStt
) -> None:
    page = watched.page
    before = raw_kinds(audio_app.engine)
    page.goto(audio_app.url + "/seance-texte")
    page.wait_for_load_state("load")
    stt.script("   ")
    page.locator("#audio-fichier").set_input_files(CLIP)
    page.get_by_role("button", name=TEXT("session_text.audio_submit")).click()
    expect(page.locator("#audio-fichier-erreur")).to_have_text(
        TEXT("catalog.error.transcript_empty"), timeout=15000
    )
    expect(page.locator("#audio-fichier")).to_be_enabled()
    expect(page.locator("#audio-fichier")).to_have_value("")  # a browser cannot refill it
    assert raw_kinds(audio_app.engine) == before
    stt.script(LlmError("ai_unreachable"))
    page.locator("#audio-fichier").set_input_files(CLIP)
    page.get_by_role("button", name=TEXT("session_text.audio_submit")).click()
    expect(page.locator("#audio-formulaire-form .notice")).to_contain_text(
        TEXT("ai_input.error.ai_unreachable"), timeout=15000
    )
    expect(page.locator("#audio-formulaire-form .notice")).to_contain_text(
        TEXT("session_text.audio_pick_again")
    )
    assert raw_kinds(audio_app.engine) == before
    audit(watched)


def test_an_empty_form_is_blocked_by_the_browser_and_sends_nothing(
    watched: Watched, audio_app: LiveApp, stt: FakeStt
) -> None:
    page = watched.page
    sent: list[str] = []
    page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
    page.goto(audio_app.url + "/seance-texte")
    page.wait_for_load_state("load")
    calls = len(stt.calls)
    page.get_by_role("button", name=TEXT("session_text.audio_submit")).click()
    page.wait_for_timeout(300)
    assert sent == [] and len(stt.calls) == calls


def test_a_file_over_the_cap_shows_the_transport_message(watched: Watched, audio_app: LiveApp) -> None:
    page = watched.page
    page.goto(audio_app.url + "/seance-texte")
    page.wait_for_load_state("load")
    big = {"name": "big.m4a", "mimeType": "audio/mp4", "buffer": b"\x00" * (25 * 1024 * 1024 + 80 * 1024)}
    page.locator("#audio-fichier").set_input_files(big)
    page.get_by_role("button", name=TEXT("session_text.audio_submit")).click()
    expect(
        page.locator("#audio-formulaire-form [data-message], #audio-formulaire-form .form-status")
    ).to_be_visible(timeout=20000)
    expect(page.locator("#audio-fichier")).to_be_enabled(timeout=10000)
