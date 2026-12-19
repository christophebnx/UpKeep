"""The voice memo import (S1) end to end through the TestClient and the fake STT adapter."""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm
from support.fake_stt import AUDIO_FIXTURE, FakeAiport

from upkeep.config import Settings
from upkeep.domain.aiport_settings import AiportConfig
from upkeep.services import devices
from upkeep.services.aiport_settings import AiportRuntime
from upkeep.services.llm import LlmError
from upkeep.services.stt import AiportPort
from upkeep.storage import schema
from upkeep.web.app import CATALOG, create_app
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog
from upkeep.web.security import MAX_BODY_BYTES

NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}


@pytest.fixture
def adapter() -> FakeAiport:
    return FakeAiport()


def _client(settings: Settings, engine: Engine, adapter: FakeAiport, stt: bool) -> Iterator[TestClient]:
    def factory(config: AiportConfig) -> AiportPort:
        return adapter

    runtime = AiportRuntime(
        engine,
        AiportConfig(
            base_url="http://aiport.test", model="fast", api_key="k", stt_profile="stt-fr" if stt else None
        ),
        factory,
    )
    app = create_app(settings, engine, clock=lambda: NOW, run_scheduler=False, aiport=runtime)
    code = devices.add_device(engine, "test", NOW).code
    token = devices.pair(engine, code, NOW).token
    assert token is not None
    with TestClient(app) as client:
        client.cookies.set(COOKIE_NAME, token)
        yield client


@pytest.fixture
def web(settings: Settings, migrated_engine: Engine, adapter: FakeAiport) -> Iterator[TestClient]:
    yield from _client(settings, migrated_engine, adapter, True)


@pytest.fixture
def web_without_stt(settings: Settings, migrated_engine: Engine, adapter: FakeAiport) -> Iterator[TestClient]:
    yield from _client(settings, migrated_engine, adapter, False)


def _upload(web: TestClient, cible: str = "meal", text: str = "", data: bytes | None = None) -> str:
    audio = AUDIO_FIXTURE.read_bytes() if data is None else data
    files = {"file": ("memo.m4a", audio, "audio/x-m4a")}
    response = web.post("/memo-vocal", data={"cible": cible, "text": text}, files=files, headers=HTMX)
    assert response.status_code == 200
    return response.text


@pytest.mark.parametrize("page", ["/repas-texte", "/seance-texte"])
def test_the_form_is_on_both_pages_with_a_profile(web: TestClient, page: str) -> None:
    html = web.get(page, headers=PAGE).text
    assert 'id="memo-formulaire"' in html and 'hx-ext="ignore:json-enc"' in html
    assert 'hx-encoding="multipart/form-data"' in html and "25 Mo" in html
    assert 'id="texte-champ"' in html


@pytest.mark.parametrize("page", ["/repas-texte", "/seance-texte"])
def test_the_form_is_absent_without_a_profile(web_without_stt: TestClient, page: str) -> None:
    assert "memo-formulaire" not in web_without_stt.get(page, headers=PAGE).text


def test_without_a_profile_the_route_is_404(web_without_stt: TestClient) -> None:
    files = {"file": ("memo.m4a", b"x", "audio/x-m4a")}
    response = web_without_stt.post("/memo-vocal", data={"cible": "meal"}, files=files, headers=HTMX)
    assert response.status_code == 404


@pytest.mark.parametrize("cible", ["meal", "session"])
def test_a_memo_is_transcribed_and_appended(web: TestClient, adapter: FakeAiport, cible: str) -> None:
    html = _upload(web, cible, "début")
    assert "Transcription ajoutée au texte" in html
    assert 'hx-swap-oob="true"' in html and "début\nbonjour le monde" in html
    assert adapter.transcriptions == [(len(AUDIO_FIXTURE.read_bytes()), "audio/mp4", "stt-fr", None, 300)]


@pytest.mark.parametrize(
    ("transcript", "data", "message"),
    [
        (LlmError("ai_timeout"), None, "mis trop de temps"),
        (LlmError("stt_unsupported"), None, "format audio"),
        ("   ", None, "Aucune parole détectée"),
        ("x", b"", "absent ou vide"),
    ],
)
def test_a_failure_is_a_readable_refusal_and_leaves_the_text(
    web: TestClient, adapter: FakeAiport, transcript: str | LlmError, data: bytes | None, message: str
) -> None:
    adapter.transcript = transcript
    html = _upload(web, "meal", "début", data)
    assert message in html and 'data-kind="error"' in html
    assert "hx-swap-oob" not in html.replace('<div id="annonce" hx-swap-oob="innerHTML">', "")


def test_a_file_over_the_limit_is_refused_before_aiport(web: TestClient, adapter: FakeAiport) -> None:
    adapter.limits = adapter.limits.__class__(5, 1, 1, ("audio/mp4",), ("stt-fr",))
    html = _upload(web, data=b"123456")
    assert "trop volumineux" in html and adapter.transcriptions == []


def test_the_request_shape_is_checked(web: TestClient) -> None:
    files = {"file": ("memo.m4a", b"x", "audio/x-m4a")}
    assert web.post("/memo-vocal", data={"cible": "nope"}, files=files, headers=HTMX).status_code == 422
    assert web.post("/memo-vocal", json={"cible": "meal"}, headers=HTMX).status_code == 422
    assert web.post("/memo-vocal", data={"cible": "meal"}, files=files).status_code == 415


# --- completion of the S1 test plan ---


def counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table.name: connection.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()
            for table in schema.metadata.sorted_tables
        }


def _upload_raw(web: TestClient, filename: str, content_type: str, data: bytes, cible: str = "meal") -> str:
    files = {"file": (filename, data, content_type)}
    response = web.post("/memo-vocal", data={"cible": cible, "text": "début"}, files=files, headers=HTMX)
    assert response.status_code == 200
    return response.text


def _tree(folder: Path) -> set[str]:
    return {str(path) for path in folder.rglob("*")}


@pytest.fixture
def parsing(settings: Settings, migrated_engine: Engine) -> Iterator[tuple[TestClient, FakeAiport, FakeLlm]]:
    llm = FakeLlm(json.dumps({"items": [{"name": "yaourt", "quantity": 1, "unit": None, "parts": None}]}))
    adapter = FakeAiport(llm=llm)
    yield from ((client, adapter, llm) for client in _client(settings, migrated_engine, adapter, True))


def _oob_text(html: str) -> str:
    start = html.index('id="texte-saisie"')
    return html[html.index(">", start) + 1 : html.index("</textarea>", start)].strip()


def test_the_meal_flow_continues_with_the_merged_text(
    parsing: tuple[TestClient, FakeAiport, FakeLlm], migrated_engine: Engine
) -> None:
    web, _, llm = parsing
    merged = _oob_text(_upload(web, "meal", "un yaourt"))
    assert merged == "un yaourt\nbonjour le monde"
    done = web.post(
        "/repas-texte", json={"text": merged, "local_date": "2026-11-03", "meal": "lunch"}, headers=HTMX
    )
    assert done.status_code == 204 and "/repas-texte/" in done.headers["HX-Redirect"]
    assert "bonjour le monde" in llm.calls[0][-1].content
    with migrated_engine.connect() as connection:
        raw = connection.execute(sa.select(schema.raw_input.c.text)).scalars().all()
    assert raw == [merged]


def test_the_session_flow_continues_with_the_merged_text(
    parsing: tuple[TestClient, FakeAiport, FakeLlm], migrated_engine: Engine
) -> None:
    web, adapter, llm = parsing
    adapter.transcript = "tractions 3 fois 10"
    merged = _oob_text(_upload(web, "session", "squat 3 fois 5"))
    assert merged == "squat 3 fois 5\ntractions 3 fois 10"
    llm.script()  # the auto answer reads a dictated report
    done = web.post("/seance-texte", json={"text": merged, "local_date": "2026-11-03"}, headers=HTMX)
    assert done.status_code == 204 and "/seance-texte/" in done.headers["HX-Redirect"]
    assert "tractions 3 fois 10" in llm.calls[0][-1].content
    page = web.get(done.headers["HX-Redirect"], headers=PAGE).text
    assert "tractions" in page


def test_an_empty_text_field_takes_the_transcript_alone(web: TestClient) -> None:
    assert _oob_text(_upload(web, "meal", "")) == "bonjour le monde"


FAILURES = [
    ("ai_auth", "ai_input.error.ai_auth"),
    ("ai_busy", "ai_input.error.ai_busy"),
    ("ai_unavailable", "ai_input.error.ai_unavailable"),
    ("ai_timeout", "ai_input.error.ai_timeout"),
    ("ai_unreachable", "ai_input.error.ai_unreachable"),
    ("ai_failed", "ai_input.error.ai_failed"),
    ("stt_too_large", "ai_input.error.stt_too_large"),
    ("stt_unsupported", "ai_input.error.stt_unsupported"),
    ("stt_profile", "ai_input.error.stt_profile"),
    ("stt_rejected", "ai_input.error.stt_rejected"),
]


@pytest.mark.parametrize(("code", "key"), FAILURES)
@pytest.mark.parametrize("cible", ["meal", "session"])
def test_every_aiport_failure_is_a_readable_message_and_stores_nothing(
    web: TestClient, adapter: FakeAiport, migrated_engine: Engine, code: str, key: str, cible: str
) -> None:
    adapter.transcript = LlmError(code)
    before = counts(migrated_engine)
    html = _upload(web, cible, "début")
    expected = TEXT(key, size="25 Mo") if code == "stt_too_large" else TEXT(key)
    assert expected.replace("'", "&#39;") in html or expected in html
    assert 'data-kind="error"' in html and 'id="texte-saisie"' not in html
    assert counts(migrated_engine) == before


def test_a_file_over_the_fixed_cap_is_refused_and_nothing_is_sent(
    web: TestClient, adapter: FakeAiport
) -> None:
    big = b"\0" * (25 * 1024 * 1024 + 1)
    html = _upload(web, "meal", "x", big)
    assert "Taille maximale" in html and "25 Mo" in html and adapter.transcriptions == []


def test_an_unsupported_type_is_refused_before_aiport(web: TestClient, adapter: FakeAiport) -> None:
    html = _upload_raw(web, "photo.png", "image/png", b"\x89PNG")
    assert TEXT("ai_input.error.stt_unsupported") in html and adapter.transcriptions == []


def test_a_memo_without_a_file_part_is_refused(web: TestClient, adapter: FakeAiport) -> None:
    response = web.post(
        "/memo-vocal",
        data={"cible": "meal", "text": "t"},
        files={"x": ("a", b"y", "text/plain")},
        headers=HTMX,
    )
    assert response.status_code in (200, 422) and adapter.transcriptions == []
    if response.status_code == 200:
        assert TEXT("ai_input.error.stt_no_file") in response.text


def test_the_audio_never_reaches_the_disk(
    web: TestClient, settings: Settings, adapter: FakeAiport, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    data_before = _tree(settings.storage.data_dir)
    _upload(web, "meal", "x", b"\0" * (3 * 1024 * 1024))
    adapter.transcript = LlmError("ai_timeout")
    _upload(web, "meal", "x", b"\0" * (3 * 1024 * 1024))
    assert _tree(scratch) == set()
    assert _tree(settings.storage.data_dir) == data_before


def test_the_entry_point_hides_and_the_route_refuses_without_a_profile(
    web_without_stt: TestClient, adapter: FakeAiport
) -> None:
    for page in ("/repas-texte", "/seance-texte"):
        assert 'name="file"' not in web_without_stt.get(page, headers=PAGE).text
    files = {"file": ("m.m4a", b"x", "audio/x-m4a")}
    assert (
        web_without_stt.post("/memo-vocal", data={"cible": "session"}, files=files, headers=HTMX).status_code
        == 404
    )
    assert adapter.transcriptions == []


def test_the_upload_needs_a_paired_device(web: TestClient, adapter: FakeAiport) -> None:
    web.cookies.clear()
    files = {"file": ("m.m4a", b"x", "audio/x-m4a")}
    response = web.post("/memo-vocal", data={"cible": "meal"}, files=files, headers=HTMX)
    assert response.status_code == 401 and adapter.transcriptions == []


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"origin": "http://evil.test"}, 403),
        ({"sec-fetch-site": "cross-site"}, 403),
        ({"host": "evil.test"}, 400),
    ],
)
def test_the_upload_keeps_the_origin_and_host_checks(
    web: TestClient, adapter: FakeAiport, headers: dict[str, str], status: int
) -> None:
    files = {"file": ("m.m4a", b"x", "audio/x-m4a")}
    response = web.post("/memo-vocal", data={"cible": "meal"}, files=files, headers=HTMX | headers)
    assert response.status_code == status and adapter.transcriptions == []


def _flatten(routes: Sequence[object], prefix: str = "") -> Iterator[tuple[str, frozenset[str]]]:
    """Every (path, methods) of the app, whatever the FastAPI version nests routers (`app.routes`)."""
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            context = getattr(route, "include_context", None)
            yield from _flatten(inner.routes, prefix + str(getattr(context, "prefix", "")))
        elif isinstance(route, APIRoute):
            yield prefix + route.path, frozenset(route.methods)


def _unsafe_routes(web: TestClient) -> list[tuple[str, str]]:
    found = []
    app = web.app
    assert isinstance(app, FastAPI)
    for path, methods in _flatten(app.routes):
        concrete = re.sub(r"\{[^}]+\}", "1", path)
        found.extend((method, concrete) for method in sorted(methods - {"GET", "HEAD", "OPTIONS"}))
    return found


def test_the_route_table_is_covered(web: TestClient) -> None:
    routes = _unsafe_routes(web)
    assert len(routes) > 50 and ("POST", "/memo-vocal") in routes


def test_only_the_upload_route_takes_a_non_json_body(web: TestClient) -> None:
    files = {"file": ("m.m4a", b"x", "audio/x-m4a")}
    for method, path in _unsafe_routes(web):
        form = web.request(method, path, data={"a": "b"}, headers=HTMX)
        assert form.status_code == 415, (method, path, "form")
        plain = web.request(method, path, content=b"hello", headers=HTMX | {"content-type": "text/plain"})
        assert plain.status_code == 415, (method, path, "text")
        multipart = web.request(method, path, data={"cible": "meal"}, files=files, headers=HTMX)
        if (method, path) == ("POST", "/memo-vocal"):
            assert multipart.status_code == 200
            assert web.post(path, data={"cible": "meal"}, headers=HTMX).status_code == 415
        else:
            assert multipart.status_code == 415, (method, path, "multipart")


def test_a_large_json_body_is_refused_on_every_route(web: TestClient) -> None:
    big = json.dumps({"text": "x" * (MAX_BODY_BYTES + 1)}).encode()
    for method, path in _unsafe_routes(web):
        reply = web.request(method, path, content=big, headers=HTMX | {"content-type": "application/json"})
        assert reply.status_code == 413, (method, path)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("PUT", "/memo-vocal"),
        ("DELETE", "/memo-vocal"),
        ("POST", "/memo-vocal/"),
        ("POST", "/memo-vocal.json"),
    ],
)
def test_other_methods_and_look_alike_paths_stay_json_only(web: TestClient, method: str, path: str) -> None:
    files = {"file": ("m.m4a", b"x", "audio/x-m4a")}
    assert web.request(method, path, data={"cible": "meal"}, files=files, headers=HTMX).status_code == 415
