# ruff: noqa: RUF001
"""Roadmap A2b « Done when » criteria through the public web entry points (TestClient, paired device,
scripted `FakeSpeech` and `FakeLlm`): the dictated session of the design note (§B.7) from upload to the
closed session, the include model, the failures, the audio never written, the absent feature."""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm, FakeSpeech, StaticGateway

from upkeep.config import Settings
from upkeep.services import devices, exercises, session_dictation, variables
from upkeep.services.exercises import ExerciseForm
from upkeep.services.llm import LlmError
from upkeep.services.variables import VariableForm
from upkeep.storage import schema
from upkeep.web.app import create_app
from upkeep.web.auth import COOKIE_NAME

USER = 1
NOW = datetime(2026, 12, 17, 18, 40, tzinfo=UTC)  # 19:40 in Brussels
HTMX = {"hx-request": "true"}
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "audio" / "silence.wav"
TRANSCRIPT = (
    "alors aujourd'hui à la salle vers 18h pendant une heure dix euh échauffement 5 minutes de rameur "
    "résistance 6 ensuite développer couché une série d'échauffement de 10 à 40 kilos puis 4x8 à 70 la "
    "dernière à 7 RPE 8 et demi ensuite tractions 3 séries de 6 au poids du corps après presse à cuisses "
    "3 séries de 12 à 120 kilos et pour finir swing kettlebell de 24 3 fois 15 bonne séance un peu fatigué"
)


def _set(reps: int | None, weight: int | None, kind: str = "work", **more: object) -> dict[str, object]:
    return {
        "type": kind,
        "reps": reps,
        "weight_g": weight,
        "duration_s": None,
        "distance_m": None,
        "measures": [],
        **more,
    }


ANSWER = {
    "date": "2026-12-17",
    "start_time": "18:00",
    "duration_s": 4200,
    "location": "gym",
    "exercises": [
        {
            "order": 0,
            "exercise": "e2",
            "said": "rameur",
            "settings": [{"key": "resistance", "value": 6}],
            "sets": [_set(None, None, "warmup", duration_s=300)],
            "notes": None,
        },
        {
            "order": 1,
            "exercise": "e1",
            "said": "développer couché",
            "settings": [],
            "sets": [
                _set(10, 40000, "warmup"),
                _set(8, 70000),
                _set(8, 70000),
                _set(8, 70000),
                _set(7, 70000, measures=[{"key": "rpe", "value": 85}]),
            ],
            "notes": None,
        },
        {
            "order": 2,
            "exercise": "e4",
            "said": "tractions",
            "settings": [],
            "sets": [_set(6, None)] * 3,
            "notes": None,
        },
        {
            "order": 4,
            "exercise": "e3",
            "said": "swing kettlebell",
            "settings": [],
            "sets": [_set(15, 24000)] * 3,
            "notes": None,
        },
    ],
    "unmatched": [{"order": 3, "said": "presse à cuisses", "sets": [_set(12, 120000)] * 3}],
    "notes": "Bonne séance, un peu fatigué.",
}


class Form(HTMLParser):
    """The submitted values of a form: what a browser would send (checked boxes, selected options)."""

    def __init__(self) -> None:
        super().__init__()
        self.values: dict[str, str] = {}
        self._select: str | None = None
        self._area: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        name = a.get("name")
        if tag == "select" and name:
            self._select = name
        elif tag == "option" and self._select and "selected" in a:
            self.values[self._select] = a.get("value", "")
        elif tag == "textarea" and name:
            self._area = name
            self.values[name] = ""
        elif tag == "input" and name:
            kind = a.get("type", "text")
            if kind in ("checkbox", "radio"):
                if "checked" in a:
                    self.values[name] = a.get("value", "on")
            elif kind not in ("file", "submit", "button", "search"):
                self.values[name] = a.get("value", "")

    def handle_data(self, data: str) -> None:
        if self._area:
            self.values[self._area] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "select":
            self._select = None
        if tag == "textarea":
            self._area = None


def form_of(html: str, scope: str = "") -> dict[str, str]:
    parser = Form()
    parser.feed(html[html.index(scope) :] if scope else html)
    return parser.values


@pytest.fixture
def speech() -> FakeSpeech:
    return FakeSpeech(TRANSCRIPT)


@pytest.fixture
def llm() -> FakeLlm:
    return FakeLlm(json.dumps(ANSWER))


@pytest.fixture
def catalog(migrated_engine: Engine) -> dict[str, int]:
    rpe = variables.create(migrated_engine, USER, VariableForm("RPE", "decimal", "set", scale="1"))
    resistance = variables.create(migrated_engine, USER, VariableForm("Résistance", "int", "setting"))
    ids: dict[str, int] = {}
    for name, category in (
        ("Développé couché", "strength"),
        ("Rameur", "cardio"),
        ("Swing kettlebell", "kettlebell"),
        ("Tractions", "bodyweight"),
        ("Presse à cuisses", "strength"),
    ):
        ids[name] = exercises.create(migrated_engine, USER, ExerciseForm(name, category, "gym"))
    exercises.add_field(migrated_engine, USER, ids["Développé couché"], variable_id=rpe)
    exercises.add_field(migrated_engine, USER, ids["Rameur"], variable_id=resistance)
    return ids


@pytest.fixture
def client(
    settings: Settings, migrated_engine: Engine, catalog: dict[str, int], llm: FakeLlm, speech: FakeSpeech
) -> Iterator[TestClient]:
    gateway = StaticGateway(llm, speech)
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False, ai=gateway)
    with TestClient(app) as test_client:
        token = devices.pair(migrated_engine, devices.add_device(migrated_engine, "t", NOW).code, NOW).token
        assert token is not None
        test_client.cookies.set(COOKIE_NAME, token)
        yield test_client


def upload(client: TestClient, media_type: str = "audio/x-m4a") -> int:
    body = {"audio_base64": base64.b64encode(FIXTURE.read_bytes()).decode(), "media_type": media_type}
    done = client.post("/seance-audio", json=body, headers=HTMX)
    assert done.status_code == 204, done.text
    return int(str(done.headers["HX-Redirect"]).rsplit("/", 1)[1])


def picked_form(client: TestClient, raw_id: int, key: str, exercise: int) -> dict[str, str]:
    """The page's form after picking `exercise` for row `key`: the row's fields come from its re-render."""
    page = client.get(f"/seance-audio/{raw_id}").text
    values = form_of(page, 'id="dictee-validation"')
    fragment = client.get(
        f"/seance-audio/{raw_id}/lignes/{key}", params={**values, "exercice": str(exercise)}
    ).text
    row = form_of(fragment[: fragment.index('id="dictee-total"')], 'id="ligne-')
    values = {k: v for k, v in values.items() if not re.search(rf"_{re.escape(key)}(\.\d+)?$", k)}
    return {**values, **row}


def commit(client: TestClient, raw_id: int, values: dict[str, str]) -> int:
    done = client.post(f"/seance-audio/{raw_id}/validation", json=values, headers=HTMX)
    assert done.status_code in (200, 204)
    return done.status_code


def stored(engine: Engine) -> dict[str, object]:
    with engine.connect() as connection:
        session = connection.execute(sa.select(schema.session)).all()
        sets = connection.execute(sa.select(schema.set_entry).order_by(schema.set_entry.c.id)).all()
        return {
            "sessions": session,
            "sets": sets,
            "rows": connection.execute(sa.select(schema.session_exercise)).all(),
        }


# --- the dictated session, from audio to a closed session


def test_the_dictation_becomes_a_draft_then_a_closed_session(
    client: TestClient, migrated_engine: Engine, catalog: dict[str, int], speech: FakeSpeech
) -> None:
    raw_id = upload(client)
    assert speech.calls == [(FIXTURE.stat().st_size, "audio/mp4", None)]
    page = client.get(f"/seance-audio/{raw_id}")
    assert page.status_code == 200
    draft = session_dictation.draft(
        migrated_engine, USER, raw_id, __import__("zoneinfo").ZoneInfo("Europe/Brussels")
    )
    assert draft.draft is not None
    assert [r.said for r in draft.draft.rows] == [
        "rameur",
        "développer couché",
        "tractions",
        "presse à cuisses",
        "swing kettlebell",
    ]
    assert [r.state for r in draft.draft.rows] == ["ok", "ok", "ok", "unresolved", "ok"]
    assert "presse à cuisses" in page.text and "Séance enregistrée" not in page.text
    values = picked_form(client, raw_id, "3", catalog["Presse à cuisses"])
    assert commit(client, raw_id, values) == 204
    done = stored(migrated_engine)
    (session,) = done["sessions"]  # type: ignore[misc]
    assert (session.status, session.local_date, session.location) == ("closed", "2026-12-17", "gym")
    assert (session.started_at, session.ended_at) == ("2026-12-17T17:00:00Z", "2026-12-17T18:10:00Z")
    assert session.notes == "Bonne séance, un peu fatigué."
    assert len(done["rows"]) == 5 and len(done["sets"]) == 15  # type: ignore[arg-type]
    weights = [s.weight_g for s in done["sets"]]  # type: ignore[attr-defined]
    assert 40000 in weights and weights.count(70000) == 4 and weights.count(120000) == 3
    assert {s.completed_at for s in done["sets"]} == {"2026-12-17T18:10:00Z"}  # type: ignore[attr-defined]
    with migrated_engine.connect() as connection:
        values_ = {r.value_int for r in connection.execute(sa.select(schema.set_value))}
        settings_ = {r.value_int for r in connection.execute(sa.select(schema.exercise_setting))}
        raw = connection.execute(sa.select(schema.raw_input)).one()
    assert values_ == {85} and settings_ == {6}
    assert raw.status == "committed" and raw.committed_session_id == session.id and raw.kind == "voice"
    closed = client.get(f"/seances/{session.id}?dictee=1")
    assert "Dictée" in closed.text and f"/seance-audio/{raw_id}" in closed.text


def test_ignoring_the_unmatched_row_commits_without_it_and_leaving_it_is_refused(
    client: TestClient, migrated_engine: Engine
) -> None:
    raw_id = upload(client)
    values = form_of(client.get(f"/seance-audio/{raw_id}").text, 'id="dictee-validation"')
    refused = client.post(f"/seance-audio/{raw_id}/validation", json=values, headers=HTMX)
    assert refused.status_code == 200 and "Choisissez un exercice ou décochez la ligne." in refused.text
    assert stored(migrated_engine)["sessions"] == []
    values.pop("include_3")
    assert commit(client, raw_id, values) == 204
    done = stored(migrated_engine)
    assert len(done["rows"]) == 4 and len(done["sets"]) == 12  # type: ignore[arg-type]


def test_a_set_is_committed_only_if_its_row_and_itself_are_checked(
    client: TestClient, migrated_engine: Engine
) -> None:
    raw_id = upload(client)
    values = form_of(client.get(f"/seance-audio/{raw_id}").text, 'id="dictee-validation"')
    values.pop("include_3")
    values.pop("include_1.0")  # the warm-up of the bench press
    for key in ("include_2.0", "include_2.1", "include_2.2"):  # every pull-up set: the row is skipped
        values.pop(key)
    assert commit(client, raw_id, values) == 204
    done = stored(migrated_engine)
    assert len(done["rows"]) == 3 and len(done["sets"]) == 4 + 1 + 3  # type: ignore[arg-type]


def test_nothing_checked_is_refused_and_writes_nothing(client: TestClient, migrated_engine: Engine) -> None:
    raw_id = upload(client)
    values = form_of(client.get(f"/seance-audio/{raw_id}").text, 'id="dictee-validation"')
    values = {k: v for k, v in values.items() if not k.startswith("include_")}
    refused = client.post(f"/seance-audio/{raw_id}/validation", json=values, headers=HTMX)
    assert refused.status_code == 200 and "Rien à ajouter" in refused.text
    assert stored(migrated_engine)["sessions"] == []


# --- the model's answer, the retry, the reprocess


def test_an_invalid_answer_is_retried_once_then_stored_as_failed_and_reprocess_skips_the_speech(
    client: TestClient, migrated_engine: Engine, llm: FakeLlm, speech: FakeSpeech
) -> None:
    llm.script("not json", "{}")
    raw_id = upload(client)
    assert len(llm.calls) == 2 and len(speech.calls) == 1
    page = client.get(f"/seance-audio/{raw_id}")
    assert "L’analyse a échoué" in page.text and "illisible" in page.text and "alors aujourd" in page.text
    llm.script(json.dumps(ANSWER))
    again = client.post(f"/seance-audio/{raw_id}/analyse", json={}, headers=HTMX)
    assert again.status_code == 204 and len(speech.calls) == 1
    assert "Vérifier la séance" in client.get(f"/seance-audio/{raw_id}").text


def test_the_prompt_carries_the_catalog_the_transcript_and_the_recording_day(
    client: TestClient, llm: FakeLlm
) -> None:
    upload(client)
    system, user = llm.calls[0]
    assert system.role == "system" and "session-v1" not in system.content and '"properties"' in system.content
    assert "Recording date: 2026-12-17 (Thursday), local time 19:40" in user.content
    assert '"key": "e1"' in user.content and "Développé couché" in user.content and TRANSCRIPT in user.content


# --- failures store nothing


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (LlmError("ai_unreachable"), "injoignable"),
        (LlmError("ai_audio_too_large", "stt_file_too_large"), "trop volumineux"),
        (LlmError("ai_audio_unsupported", "stt_unsupported_file"), "format audio"),
        (LlmError("ai_contract"), "reconnaissance vocale"),
        ("   ", "Aucune parole reconnue"),
        ("x" * 30_001, "trop longue"),
    ],
)
def test_a_failed_transcription_stores_nothing_and_says_so(
    client: TestClient, migrated_engine: Engine, speech: FakeSpeech, answer: str | LlmError, message: str
) -> None:
    speech.script(answer)
    body = {"audio_base64": base64.b64encode(b"audio").decode(), "media_type": "audio/mp4"}
    done = client.post("/seance-audio", json=body, headers=HTMX)
    assert done.status_code == 200 and message in done.text and "Rien n’a été enregistré" in done.text
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.raw_input)).scalar_one() == 0


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"audio_base64": "", "media_type": "audio/mp4"}, "Choisissez un fichier audio"),
        ({"audio_base64": "***", "media_type": "audio/mp4"}, "n’a pas pu être lu"),
        ({"audio_base64": "YQ==", "media_type": "video/mp4"}, "Format non pris en charge"),
    ],
)
def test_a_refused_upload_shows_its_message_under_the_input(
    client: TestClient, speech: FakeSpeech, body: dict[str, str], message: str
) -> None:
    done = client.post("/seance-audio", json=body, headers=HTMX)
    assert done.status_code == 200 and message in done.text and speech.calls == []


def test_the_audio_is_never_written_to_disk(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    def files() -> set[Path]:
        return {p for root in (settings.storage.data_dir, tmp_path) for p in root.rglob("*") if p.is_file()}

    before = files()
    upload(client)
    assert {p for p in files() - before if p.suffix in {".wav", ".m4a", ".audio"}} == set()
    assert not any(FIXTURE.read_bytes() in p.read_bytes() for p in files() - before)


# --- the feature is absent without a speech-to-text profile


def test_without_a_speech_profile_every_route_is_absent(
    settings: Settings, migrated_engine: Engine, llm: FakeLlm
) -> None:
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False, ai=StaticGateway(llm))
    with TestClient(app) as bare:
        token = devices.pair(migrated_engine, devices.add_device(migrated_engine, "b", NOW).code, NOW).token
        assert token is not None
        bare.cookies.set(COOKIE_NAME, token)
        for path in ("/seance-audio", "/seance-audio/1", "/seance-audio/1/lignes/0"):
            assert bare.get(path).status_code == 404
        assert bare.post("/seance-audio", json={}, headers=HTMX).status_code == 404
        for page in ("/", "/historique", "/exercices"):
            assert "/seance-audio" not in bare.get(page).text


def test_with_a_speech_profile_the_entry_points_appear(client: TestClient) -> None:
    for page in ("/", "/historique", "/exercices"):
        assert "/seance-audio" in client.get(page).text
