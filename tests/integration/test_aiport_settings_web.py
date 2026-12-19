"""The aiport settings page (A2) end to end: save, effect without restart, secrecy of the key,
refusals and the connection check, through the TestClient and a fake adapter factory."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.config import Settings
from upkeep.domain.aiport_settings import AiportConfig
from upkeep.services import devices
from upkeep.services.aiport_settings import AiportRuntime
from upkeep.services.llm import LlmAnswer, LlmError
from upkeep.services.stt import AiportPort, SttProfiles
from upkeep.web.app import create_app
from upkeep.web.auth import COOKIE_NAME

FIXED_NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
KEY = "sk-sentinel-key-4242"
JSON = {"content-type": "application/json", "hx-request": "true"}
PAGE = {"accept": "text/html"}


def pair_device(engine: Engine) -> str:
    code = devices.add_device(engine, "test", FIXED_NOW).code
    token = devices.pair(engine, code, FIXED_NOW).token
    assert token is not None
    return token


class FakeAiport:
    """An adapter whose answers are set by the test."""

    def __init__(self, config: AiportConfig) -> None:
        self.model = config.model or ""
        self.aliases: tuple[str, ...] = ("fast",)
        self.profiles: tuple[str, ...] = ("stt-fr",)
        self.error: str | None = None

    def run(self, messages: object) -> LlmAnswer:
        raise LlmError("ai_failed")

    def models(self) -> tuple[str, ...]:
        if self.error:
            raise LlmError(self.error)
        return self.aliases

    def stt_profiles(self) -> SttProfiles:
        return SttProfiles(1, 1, 1, ("audio/mpeg",), self.profiles)


@pytest.fixture
def adapters() -> list[FakeAiport]:
    return []


@pytest.fixture
def web(settings: Settings, migrated_engine: Engine, adapters: list[FakeAiport]) -> Iterator[TestClient]:
    def factory(config: AiportConfig) -> AiportPort:
        adapter = FakeAiport(config)
        adapters.append(adapter)
        return adapter

    runtime = AiportRuntime(migrated_engine, None, factory)
    app = create_app(settings, migrated_engine, clock=lambda: FIXED_NOW, run_scheduler=False, aiport=runtime)
    with TestClient(app) as test_client:
        test_client.cookies.set(COOKIE_NAME, pair_device(migrated_engine))
        yield test_client


def _save(web: TestClient, **body: str) -> str:
    response = web.patch("/reglages/aiport", json=body, headers=JSON)
    assert response.status_code == 200
    return response.text


def test_the_entry_points_follow_the_saved_settings_without_a_restart(web: TestClient) -> None:
    assert web.get("/repas-texte", headers=PAGE).status_code == 404
    assert "/seance-texte" not in web.get("/", headers=PAGE).text
    _save(web, base_url="http://aiport.test", model="fast", api_key=KEY)
    assert web.get("/repas-texte", headers=PAGE).status_code == 200
    _save(web, base_url="http://aiport.test", model="fast", key_action="clear", api_key="")
    assert web.get("/repas-texte", headers=PAGE).status_code == 404


def test_the_key_is_never_rendered_or_logged(web: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    saved = _save(web, base_url="http://aiport.test", model="fast", api_key=KEY)
    refused = _save(web, base_url="nope", key_action="replace", api_key=KEY)
    pages = [
        saved,
        refused,
        web.get("/reglages/aiport", headers=PAGE).text,
        web.get("/reglages", headers=PAGE).text,
    ]
    pages.append(web.post("/reglages/aiport/verification", json={}, headers=JSON).text)
    assert all(KEY not in page for page in pages)
    assert KEY not in caplog.text
    assert "Clé enregistrée" in pages[2]


def test_a_refused_save_shows_messages_and_writes_nothing(web: TestClient) -> None:
    text = _save(web, base_url="ftp://x", model="Bad Alias", timeout_seconds="4", stt_language="français")
    assert text.count("field__error") == 4
    assert 'value="ftp://x"' in text
    assert "Clé enregistrée" not in web.get("/reglages/aiport", headers=PAGE).text
    assert 'value="ftp://x"' not in web.get("/reglages/aiport", headers=PAGE).text


def test_the_check_reports_each_outcome(web: TestClient, adapters: list[FakeAiport]) -> None:
    incomplete = web.post("/reglages/aiport/verification", json={}, headers=JSON).text
    assert 'data-outcome="incomplete"' in incomplete
    _save(web, base_url="http://aiport.test", model="fast", api_key=KEY, stt_profile="stt-fr")
    ok = web.post("/reglages/aiport/verification", json={}, headers=JSON).text
    assert ok.count('data-outcome="ok"') == 2
    adapters[-1].aliases = ()
    adapters[-1].profiles = ()
    bad = web.post("/reglages/aiport/verification", json={}, headers=JSON).text
    assert 'data-outcome="unknown_alias"' in bad and 'data-outcome="unknown_profile"' in bad
    adapters[-1].error = "ai_auth"
    assert 'data-outcome="wrong_key"' in web.post("/reglages/aiport/verification", json={}, headers=JSON).text


def test_both_entry_points_appear_and_disappear_without_a_restart(web: TestClient) -> None:
    def seen() -> tuple[bool, bool]:
        home = web.get("/", headers=PAGE).text
        return "/seance-texte" in home, web.get("/seance-texte", headers=PAGE).status_code == 200

    assert seen() == (False, False)
    assert web.get("/repas-texte", headers=PAGE).status_code == 404
    _save(web, base_url="http://aiport.test", model="fast", api_key=KEY)
    assert seen() == (True, True)
    assert web.get("/repas-texte", headers=PAGE).status_code == 200
    _save(web, key_action="clear", base_url="http://aiport.test", model="fast")
    assert seen() == (False, False)
    assert web.get("/repas-texte", headers=PAGE).status_code == 404


def test_a_non_json_patch_is_refused_and_nothing_is_written(web: TestClient) -> None:
    form = {"hx-request": "true", "content-type": "application/x-www-form-urlencoded"}
    response = web.patch("/reglages/aiport", content=f"base_url=http://x&api_key={KEY}", headers=form)
    assert response.status_code == 415 and KEY not in response.text
    assert "Clé enregistrée" not in web.get("/reglages/aiport", headers=PAGE).text


def test_an_invalid_body_never_echoes_the_key(web: TestClient) -> None:
    response = web.patch("/reglages/aiport", json={"api_key": KEY, "unknown": 1, "model": 4}, headers=JSON)
    assert response.status_code == 422 and KEY not in response.text
    long = web.patch("/reglages/aiport", json={"api_key": KEY + "x" * 5000}, headers=JSON)
    assert long.status_code == 422 and KEY not in long.text


def test_the_page_needs_a_paired_device(unpaired_client: TestClient) -> None:
    assert unpaired_client.get("/reglages/aiport", headers=PAGE, follow_redirects=False).status_code in (
        303,
        401,
    )
    assert unpaired_client.post("/reglages/aiport/verification", json={}, headers=JSON).status_code in (
        303,
        401,
    )


def test_the_check_shows_distinct_messages(web: TestClient, adapters: list[FakeAiport]) -> None:
    _save(web, base_url="http://aiport.test", model="fast", api_key=KEY, timeout_seconds="45")
    web.get("/repas-texte", headers=PAGE)  # builds the adapter
    expected = {
        "ai_unreachable": "unreachable",
        "ai_timeout": "timeout",
        "ai_busy": "busy",
        "ai_failed": "failed",
        "ai_auth": "wrong_key",
    }
    texts = []
    for code, outcome in expected.items():
        adapters[-1].error = code
        html = web.post("/reglages/aiport/verification", json={}, headers=JSON).text
        assert f'data-outcome="{outcome}"' in html
        texts.append(html)
    assert len(set(texts)) == len(texts)
    assert "45" in texts[1] and KEY not in "".join(texts)


def test_a_saved_value_shows_in_the_form_but_not_the_key(web: TestClient) -> None:
    _save(web, base_url="http://aiport.test:9/", model="fast", api_key=KEY, stt_language="FR")
    page = web.get("/reglages/aiport", headers=PAGE).text
    assert 'value="http://aiport.test:9"' in page and 'value="fast"' in page and 'value="fr"' in page
    assert KEY not in page


def test_the_exports_never_hold_the_key(web: TestClient, migrated_engine: Engine) -> None:
    from support.populated import AIPORT_KEY_SENTINEL, populate

    populate(migrated_engine)
    _save(web, base_url="http://aiport.test", model="fast", api_key=KEY)
    for kind in ("json", "csv"):
        body = web.get(f"/api/export?format={kind}", headers=PAGE).content
        assert KEY.encode() not in body
        if kind == "json":
            assert AIPORT_KEY_SENTINEL.encode() not in body and b"aiport_setting" in body
            assert b'"api_key"' not in body


def test_every_id_of_the_page_is_unique(web: TestClient) -> None:
    import re

    _save(web, base_url="http://aiport.test:9/", model="fast", api_key=KEY)
    ids = re.findall(r'\sid="([^"]+)"', web.get("/reglages/aiport", headers=PAGE).text)
    assert len(ids) == len(set(ids))
