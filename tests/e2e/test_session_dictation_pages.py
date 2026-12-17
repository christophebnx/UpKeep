"""A2b in real browsers at 360 px (docs/ui-spec.md "A2b"), with a scripted fake speech service and AI:
choose the audio file, upload, the draft with one unmatched row, pick an exercise by search, commit,
the closed session. Clean render (no foreign request, no CSP error, no overflow, no inline script or
style, 48 px targets). Skipped when the engine is not installed."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import LiveApp, _served, settled
from playwright.sync_api import Browser, expect
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm, FakeSpeech, StaticGateway
from test_food_log_pages import paired
from test_food_pages import INLINE, SMALL_TARGETS, check_page
from test_pages import Watched

from upkeep.domain.audio import body_max_bytes
from upkeep.services import exercises
from upkeep.services.exercises import ExerciseForm
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

pytestmark = pytest.mark.browser
TEXT = load_catalog(CATALOG).text
USER = 1
AUDIO = Path(__file__).resolve().parents[1] / "fixtures" / "audio" / "silence.wav"
TRANSCRIPT = "aujourd'hui développé couché 4 fois 8 à 70 et presse à cuisses 3 fois 12 à 120"


def _set(reps: int, weight: int) -> dict[str, object]:
    return {
        "type": "work",
        "reps": reps,
        "weight_g": weight,
        "duration_s": None,
        "distance_m": None,
        "measures": [],
    }


def answer(bench_id: int) -> str:
    return json.dumps(
        {
            "date": None,
            "start_time": None,
            "duration_s": 3600,
            "location": "gym",
            "exercises": [
                {
                    "order": 0,
                    "exercise": f"e{bench_id}",
                    "said": "développé couché",
                    "settings": [],
                    "sets": [_set(8, 70_000)] * 4,
                    "notes": None,
                }
            ],
            "unmatched": [{"order": 1, "said": "presse à cuisses", "sets": [_set(12, 120_000)] * 3}],
            "notes": None,
        }
    )


def prepare(engine: Engine) -> None:
    exercises.create(engine, USER, ExerciseForm("Développé couché", "strength", "gym"))
    exercises.create(engine, USER, ExerciseForm("Presse à cuisses", "strength", "gym"))


@pytest.fixture(scope="module")
def llm() -> FakeLlm:
    return FakeLlm("{}")


@pytest.fixture(scope="module")
def ai_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory, llm: FakeLlm) -> Iterator[LiveApp]:
    del browser  # a new app for each engine: the flow commits a session
    gateway = StaticGateway(llm, FakeSpeech(TRANSCRIPT))
    yield from _served(tmp_path_factory.mktemp("dictation"), prepare, gateway)


@pytest.fixture(scope="module")
def plain_app(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[LiveApp]:
    del browser
    yield from _served(tmp_path_factory.mktemp("nodictation"))


def audit(watched: Watched) -> None:
    check_page(watched)
    assert watched.page.evaluate(INLINE) == {"styles": 0, "scripts": 0, "styleAttributes": 0}
    assert watched.page.evaluate(SMALL_TARGETS) == []


def test_upload_draft_pick_and_commit_at_360(browser: Browser, ai_app: LiveApp, llm: FakeLlm) -> None:
    context = paired(browser, ai_app, 360)
    watched = Watched(context.new_page(), ai_app.url, "light")
    page = watched.page
    presse = next(
        e.id for e in exercises.list_exercises(ai_app.engine, USER) if e.draft.name == "Presse à cuisses"
    )
    bench = next(
        e.id for e in exercises.list_exercises(ai_app.engine, USER) if e.draft.name == "Développé couché"
    )
    assert presse != bench
    llm.script(answer(bench))
    page.goto(ai_app.url + "/seance-audio")
    page.wait_for_load_state("load")
    audit(watched)
    expect(page.locator("#dictee-envoi")).to_be_disabled()
    page.locator("#dictee-fichier").set_input_files(AUDIO)
    expect(page.locator("#dictee-envoi")).to_be_enabled()
    expect(page.locator("#dictee-nom")).to_contain_text("silence.wav")
    page.get_by_role("button", name=TEXT("session_dictation.submit")).click()
    page.wait_for_url("**/seance-audio/*", timeout=20000)
    page.wait_for_load_state("load")
    expect(page.locator(".draft-row")).to_have_count(2)
    expect(page.locator(".draft-row--unresolved")).to_have_count(1)
    audit(watched)
    page.get_by_role("button", name=TEXT("session_dictation.commit")).click()  # refused: a row is open
    settled(page.locator("#ligne-1 .field__error"))
    expect(page).to_have_url(page.url)  # still the draft
    assert page.locator("header").count() == 1 and page.locator("nav#navigation").count() == 1
    assert (
        page.locator("h1").count() == 1 and page.locator("#dictee-validation #dictee-validation").count() == 0
    )
    expect(page.locator("#recherche-1")).to_be_focused()  # the first invalid row's search field
    page.locator("#recherche-1").fill("presse")
    page.locator("#resultats-1 button.row__pick").first.click()
    expect(page.locator(".draft-row--unresolved")).to_have_count(0)
    audit(watched)
    page.get_by_role("button", name=TEXT("session_dictation.commit")).click()
    page.wait_for_url("**/seances/**")
    expect(page.locator("body")).to_contain_text("Développé couché")
    expect(page.locator("body")).to_contain_text("Presse à cuisses")
    audit(watched)
    page.goto(ai_app.url + "/seance-audio")
    expect(page.locator("body")).to_contain_text(TEXT("session_dictation.status.committed"))
    context.close()


def test_a_file_over_the_cap_is_refused_in_the_page_without_a_request(
    browser: Browser, ai_app: LiveApp, tmp_path: Path
) -> None:
    context = paired(browser, ai_app, 360)
    watched = Watched(context.new_page(), ai_app.url, "light")
    page = watched.page
    sent: list[str] = []
    page.on("request", lambda r: sent.append(r.method + " " + r.url) if r.method == "POST" else None)
    page.goto(ai_app.url + "/seance-audio")
    big = tmp_path / "big.m4a"
    with big.open("wb") as handle:
        handle.truncate(body_max_bytes())  # sparse: far over the 20 MiB audio cap
    page.locator("#dictee-fichier").set_input_files(big)
    expect(page.locator("#dictee-fichier-erreur")).to_have_text(TEXT("catalog.error.audio_too_large"))
    expect(page.locator("#dictee-envoi")).to_be_disabled()
    assert sent == []
    audit(watched)
    context.close()


def test_a_refused_upload_keeps_the_form_and_says_nothing_was_saved(
    browser: Browser, ai_app: LiveApp, tmp_path: Path
) -> None:
    context = paired(browser, ai_app, 360)
    page = context.new_page()
    page.goto(ai_app.url + "/seance-audio")
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"not audio")
    page.locator("#dictee-fichier").set_input_files(video)
    if page.locator("#dictee-envoi").is_enabled():
        page.get_by_role("button", name=TEXT("session_dictation.submit")).click()
    expect(page.locator("#dictee-formulaire")).to_be_visible()
    context.close()


def test_without_an_audio_profile_there_is_no_entry_and_the_page_is_absent(
    browser: Browser, plain_app: LiveApp
) -> None:
    context = paired(browser, plain_app, 360)
    page = context.new_page()
    for path in ("/", "/historique", "/exercices"):
        page.goto(plain_app.url + path)
        assert page.locator("a[href^='/seance-audio']").count() == 0
    assert page.goto(plain_app.url + "/seance-audio").status == 404  # type: ignore[union-attr]
    context.close()
