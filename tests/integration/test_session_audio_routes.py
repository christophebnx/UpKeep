"""The audio upload route (V2, D-250 to D-257): a multipart upload becomes a draft, refusals store
nothing, the form is hidden without an STT adapter."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from support.fake_llm import FakeLlm
from support.fake_stt import FakeStt

from upkeep.config import Settings
from upkeep.services import devices
from upkeep.services.llm import LlmError
from upkeep.storage import schema
from upkeep.web.app import CATALOG, create_app
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
ORIGIN = {"origin": "http://testserver", "hx-request": "true"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
SAID = "développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10"


def _client(settings: Settings, engine: Engine, stt: FakeStt | None) -> Iterator[TestClient]:
    build_catalog(engine, with_templates=False)
    app = create_app(settings, engine, clock=lambda: NOW, run_scheduler=False, llm=FakeLlm(), stt=stt)
    with TestClient(app) as client:
        pairing = devices.add_device(engine, "t", NOW).code
        token = devices.pair(engine, pairing, NOW).token
        assert token is not None
        client.cookies.set(COOKIE_NAME, token)
        yield client


@pytest.fixture
def stt() -> FakeStt:
    return FakeStt(SAID)


@pytest.fixture
def client(settings: Settings, migrated_engine: Engine, stt: FakeStt) -> Iterator[TestClient]:
    yield from _client(settings, migrated_engine, stt)


def upload(
    client: TestClient, data: bytes = b"\x00" * 4096, kind: str = "audio/x-m4a", day: str = "2026-11-02"
):
    return client.post(
        "/seance-texte/audio",
        files={"audio": ("memo.m4a", data, kind)},
        data={"local_date": day},
        headers=ORIGIN,
    )


def test_an_upload_becomes_a_draft_and_keeps_only_the_transcript(
    client: TestClient, migrated_engine: Engine, stt: FakeStt
) -> None:
    reply = upload(client)
    assert reply.status_code == 204
    draft = reply.headers["HX-Redirect"]
    assert stt.calls == [(4096, "audio/x-m4a")]
    with migrated_engine.connect() as connection:
        row = connection.execute(sa.select(schema.raw_input)).one()
    assert (row.kind, row.text, row.stt_profile, row.status) == (
        "audio_transcript",
        SAID,
        "fake-stt",
        "parsed",
    )
    page = client.get(draft, headers=PAGE).text
    assert TEXT("session_text.audio_transcript_title") in page and TEXT("session_text.correct_text") in page
    assert "memo.m4a" not in page


def test_refusals_store_nothing(client: TestClient, migrated_engine: Engine, stt: FakeStt) -> None:
    assert TEXT("catalog.error.audio_required") in upload(client, b"").text
    assert TEXT("catalog.error.audio_unsupported") in upload(client, kind="video/mp4").text
    assert TEXT("catalog.error.date_in_future") in upload(client, day="2026-12-03").text
    stt.script("   ")
    assert TEXT("catalog.error.transcript_empty") in upload(client).text
    stt.script("x" * 6001)
    assert TEXT("catalog.error.transcript_too_long") in upload(client).text
    stt.script(LlmError("audio_unsupported", "stt_unsupported_file"))
    reply = upload(client)
    assert TEXT("ai_input.error.audio_unsupported") in reply.text
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.raw_input)).scalar() == 0


def test_the_capture_page_offers_the_upload_and_the_correction(client: TestClient) -> None:
    page = client.get("/seance-texte", headers=PAGE).text
    assert 'type="file"' in page and 'hx-encoding="multipart/form-data"' in page
    assert 'hx-ext="ignore:json-enc"' in page and f'"timeout": {(300 + 2 * 60 + 10) * 1000}' in page
    raw_id = int(upload(client).headers["HX-Redirect"].rsplit("/", 1)[1])
    again = client.get(f"/seance-texte?depuis={raw_id}", headers=PAGE).text
    assert SAID in again and 'type="file"' not in again


def test_without_an_stt_adapter_the_form_is_hidden_and_the_route_404(
    settings: Settings, migrated_engine: Engine
) -> None:
    for client in _client(settings, migrated_engine, None):
        assert 'type="file"' not in client.get("/seance-texte", headers=PAGE).text
        assert upload(client).status_code == 404


def test_the_route_demands_origin_and_a_length(client: TestClient) -> None:
    files = {"audio": ("m.m4a", b"abc", "audio/mp4")}
    assert client.post("/seance-texte/audio", files=files).status_code == 403
    assert client.post("/seance-texte/audio", json={}, headers=ORIGIN).status_code == 415
    assert date.fromisoformat("2026-11-03")


def test_a_body_over_the_cap_is_refused_before_anything_is_stored(
    client: TestClient, migrated_engine: Engine, stt: FakeStt
) -> None:
    reply = upload(client, b"\x00" * (25 * 1024 * 1024 + 70 * 1024))
    assert reply.status_code == 413 and stt.calls == []
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.raw_input)).scalar() == 0


def test_a_file_just_over_25_mib_inside_the_envelope_is_refused_by_the_form(
    client: TestClient, stt: FakeStt
) -> None:
    reply = upload(client, b"\x00" * (25 * 1024 * 1024 + 1))
    assert TEXT("catalog.error.audio_too_large") in reply.text and stt.calls == []


def test_the_upload_without_a_file_part_or_a_date_is_a_form_refusal(client: TestClient, stt: FakeStt) -> None:
    reply = client.post(
        "/seance-texte/audio", data={"local_date": "2026-11-02"}, files={"x": ("a", b"b")}, headers=ORIGIN
    )
    assert reply.status_code == 200 and TEXT("catalog.error.audio_required") in reply.text and stt.calls == []
    no_date = client.post(
        "/seance-texte/audio", files={"audio": ("m.m4a", b"abc", "audio/mp4")}, headers=ORIGIN
    )
    assert no_date.status_code == 200 and "HX-Redirect" not in no_date.headers and stt.calls == []


def test_octet_stream_and_an_empty_media_type_are_forwarded(client: TestClient, stt: FakeStt) -> None:
    assert upload(client, kind="application/octet-stream").status_code == 204
    assert stt.calls[-1] == (4096, "application/octet-stream")


def test_without_an_llm_adapter_the_audio_route_404s_even_with_stt(
    settings: Settings, migrated_engine: Engine, stt: FakeStt
) -> None:
    build_catalog(migrated_engine, with_templates=False)
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False, llm=None, stt=stt)
    with TestClient(app) as client:
        token = devices.pair(migrated_engine, devices.add_device(migrated_engine, "t", NOW).code, NOW).token
        assert token is not None
        client.cookies.set(COOKIE_NAME, token)
        assert upload(client).status_code == 404
