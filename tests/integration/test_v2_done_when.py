"""V2 done-when: a session report from an uploaded audio file (docs/roadmap.md, milestone V2), through
the public entry point (`POST /seance-texte/audio`) with the scripted fake STT and AI."""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from support.fake_llm import FakeLlm
from support.fake_stt import FakeStt

from upkeep.config import Settings
from upkeep.services import devices, session_text
from upkeep.services.llm import STT_ERROR_CODES, LlmError
from upkeep.storage import schema
from upkeep.web.app import CATALOG, create_app
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
ORIGIN = {"origin": "http://testserver", "hx-request": "true"}
HTMX = {"hx-request": "true"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
SAID = "développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10"
AUDIO = bytes(range(256)) * 800  # about 200 KiB


@pytest.fixture
def stt() -> FakeStt:
    return FakeStt(SAID)


@pytest.fixture
def llm() -> FakeLlm:
    return FakeLlm()


@pytest.fixture
def client(settings: Settings, migrated_engine: Engine, stt: FakeStt, llm: FakeLlm) -> Iterator[TestClient]:
    build_catalog(migrated_engine, with_templates=False)
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False, llm=llm, stt=stt)
    with TestClient(app) as test_client:
        token = devices.pair(migrated_engine, devices.add_device(migrated_engine, "t", NOW).code, NOW).token
        assert token is not None
        test_client.cookies.set(COOKIE_NAME, token)
        yield test_client


def upload(client: TestClient, data: bytes = AUDIO, kind: str = "audio/x-m4a", day: str = "2026-11-02"):
    return client.post(
        "/seance-texte/audio",
        files={"audio": ("memo.m4a", data, kind)},
        data={"local_date": day},
        headers=ORIGIN,
    )


def raw_rows(engine: Engine) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.raw_input).order_by(schema.raw_input.c.id)))


def files_under(*roots: Path) -> set[Path]:
    return {p for root in roots if root.exists() for p in root.rglob("*") if p.is_file()}


def raw_id_of(reply: httpx.Response) -> int:
    assert reply.status_code == 204, reply.text
    return int(reply.headers["HX-Redirect"].rsplit("/", 1)[1])


def test_an_uploaded_m4a_becomes_a_draft_of_six_sets_and_commits_on_that_day(
    client: TestClient, migrated_engine: Engine, stt: FakeStt
) -> None:
    raw_id = raw_id_of(upload(client))
    assert stt.calls == [(len(AUDIO), "audio/x-m4a")]
    row = raw_rows(migrated_engine)[0]
    assert (row.kind, row.subject, row.text, row.stt_profile, row.status, str(row.local_date)) == (
        "audio_transcript",
        "session",
        SAID,
        "fake-stt",
        "parsed",
        "2026-11-02",
    )
    assert row.stt_id == "stt-1"
    view = session_text.draft(migrated_engine, 1, raw_id, date(2026, 11, 3))
    assert len(view.rows) == 2 and sum(len(r.sets) for r in view.rows) == 6
    assert view.included == 6 and view.exercises_included == 2 and view.can_commit
    assert all(r.exercise is not None for r in view.rows)
    assert view.kind == "audio_transcript"
    page = client.get(f"/seance-texte/{raw_id}", headers=PAGE).text
    assert TEXT("session_text.audio_transcript_title") in page and SAID in page
    body = {
        "target": "new",
        "location": "gym",
        "local_date": "2026-11-02",
        "exercises": [
            {
                "key": r.key,
                "exercise_id": r.exercise.id,
                "sets": [{"key": s.key, "type": s.type, "texts": dict(s.texts)} for s in r.sets],
            }
            for r in view.rows
            if r.exercise is not None
        ],
    }
    reply = client.post(f"/seance-texte/{raw_id}/validation", json=body, headers=HTMX)
    assert reply.status_code == 204 and reply.headers["HX-Redirect"].startswith("/seances/")
    with migrated_engine.connect() as connection:
        found = connection.execute(sa.select(schema.session)).one()
        count = connection.execute(sa.select(sa.func.count()).select_from(schema.set_entry)).scalar()
    assert count == 6 and found.status == "closed" and str(found.local_date) == "2026-11-02"
    assert "T11:00:00" in found.started_at  # 12:00 in Brussels in November (D-216)


def test_the_audio_is_never_stored(
    client: TestClient,
    migrated_engine: Engine,
    settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))  # a spooled part would land here
    roots = (settings.storage.data_dir, scratch)
    before = files_under(*roots)
    upload(client)
    created = {p for p in files_under(*roots) - before if p.suffix not in {".sqlite-wal", ".sqlite-shm"}}
    assert [p for p in created if p.stat().st_size >= len(AUDIO) // 2] == []
    with migrated_engine.connect() as connection:
        for table in schema.metadata.tables.values():
            for row in connection.execute(sa.select(table)):
                assert not any(isinstance(value, bytes) for value in row), table.name
    assert max(len(r.text) for r in raw_rows(migrated_engine)) == len(SAID)
    page = client.get("/seance-texte", headers=PAGE).text
    assert "memo.m4a" not in page and AUDIO[:8].hex() not in page


def test_the_transcript_is_correctable_into_a_new_text_report(
    client: TestClient, migrated_engine: Engine
) -> None:
    raw_id = raw_id_of(upload(client))
    page = client.get(f"/seance-texte/{raw_id}", headers=PAGE).text
    assert f"/seance-texte?depuis={raw_id}" in page
    form = client.get(f"/seance-texte?depuis={raw_id}", headers=PAGE).text
    assert SAID in form and "2026-11-02" in form and 'type="file"' not in form
    fixed = "développé couché 3 séries de 8 à 85 kg"
    reply = client.post("/seance-texte", json={"text": fixed, "local_date": "2026-11-02"}, headers=HTMX)
    assert reply.status_code == 204
    first, second = raw_rows(migrated_engine)
    assert (first.kind, first.text, first.stt_profile) == ("audio_transcript", SAID, "fake-stt")
    assert (second.kind, second.text, second.stt_profile, second.stt_id) == ("text", fixed, None, None)


@pytest.mark.parametrize("code", STT_ERROR_CODES)
def test_every_stt_error_code_shows_its_message_and_stores_nothing(
    client: TestClient, migrated_engine: Engine, stt: FakeStt, code: str
) -> None:
    stt.script(LlmError(code))
    reply = upload(client)
    assert reply.status_code == 200 and "HX-Redirect" not in reply.headers
    assert TEXT(f"ai_input.error.{code}") in reply.text
    assert raw_rows(migrated_engine) == []


def test_an_empty_or_too_long_transcript_stores_nothing(
    client: TestClient, migrated_engine: Engine, stt: FakeStt
) -> None:
    stt.script("  \n ")
    assert TEXT("catalog.error.transcript_empty") in upload(client).text
    stt.script("a" * 6000)
    assert upload(client).status_code == 204  # the boundary is accepted
    stt.script("a" * 6001)
    assert TEXT("catalog.error.transcript_too_long") in upload(client).text
    assert len(raw_rows(migrated_engine)) == 1


def test_an_llm_failure_keeps_the_transcript_and_retry_parses_it(
    client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    llm.script(LlmError("ai_unreachable"))
    raw_id = raw_id_of(upload(client))
    row = raw_rows(migrated_engine)[0]
    assert (row.status, row.text, row.kind) == ("failed", SAID, "audio_transcript")
    failed = client.get(f"/seance-texte/{raw_id}", headers=PAGE).text
    assert TEXT("action.retry") in failed and TEXT("session_text.correct_text") in failed
    llm.script()  # the auto answer reads the dictated report
    assert client.post(f"/seance-texte/{raw_id}/analyse", json={}, headers=HTMX).status_code == 204
    assert raw_rows(migrated_engine)[0].status == "parsed"


def test_the_recent_list_tags_the_audio_report(client: TestClient) -> None:
    upload(client)
    assert TEXT("session_text.kind.audio_transcript") in client.get("/seance-texte", headers=PAGE).text


def test_a_correction_source_must_be_a_session_report(client: TestClient, migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(
            sa.insert(schema.raw_input).values(
                user_id=1,
                kind="text",
                subject="meal",
                meal="lunch",
                text="pomme",
                local_date="2026-11-03",
                status="pending",
                created_at="2026-11-03T18:00:00Z",
            )
        )
    assert client.get("/seance-texte?depuis=1", headers=PAGE).status_code == 404
    assert client.get("/seance-texte?depuis=999", headers=PAGE).status_code == 404
