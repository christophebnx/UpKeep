# ruff: noqa: F811  (fixtures imported from the A2b criteria and the connection tests)
"""A2b edge cases through the web entry points: subjects never mix, the audio is never kept or logged,
the feature is absent without the models, failures of the AI, a double commit, the connection save
without a key (D-205 to D-212, D-219)."""

from __future__ import annotations

import base64
import html
import json
import logging
import threading
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm, FakeSpeech, StaticGateway
from test_a2_done_when import (  # noqa: F401  (fixtures shared with the A2b criteria)
    ANSWER,
    FIXTURE,
    HTMX,
    TRANSCRIPT,
    catalog,
    client,
    commit,
    form_of,
    llm,
    speech,
    stored,
    upload,
)
from test_ai_connection_routes import FORM, KEY, TEXT, Rig, bare, save  # noqa: F401

from upkeep.config import Settings
from upkeep.services import devices, meal_text, session_dictation
from upkeep.services.llm import LlmError
from upkeep.storage import schema
from upkeep.web.app import create_app
from upkeep.web.auth import COOKIE_NAME

USER = 1
NOW = datetime(2026, 12, 17, 18, 40, tzinfo=UTC)
PAGE = {"accept": "text/html"}
BRUSSELS = ZoneInfo("Europe/Brussels")


def raw_rows(engine: Engine) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.raw_input).order_by(schema.raw_input.c.id)))


def meal_id(engine: Engine, text: str = "un yaourt nature") -> int:
    with engine.begin() as connection:
        result = connection.execute(
            sa.insert(schema.raw_input).values(
                user_id=USER, kind="text", subject="meal", text=text, local_date="2026-12-17", meal="lunch",
                status="pending", created_at="2026-12-17T10:00:00Z",
            )
        )  # fmt: skip
        return int(result.inserted_primary_key[0])


# --- the two subjects never cross


def test_the_lists_and_the_pages_show_only_their_own_subject(
    client: TestClient, migrated_engine: Engine
) -> None:
    meal = meal_id(migrated_engine, "un yaourt nature MEALMARK")
    dictation = upload(client)
    voice_list = client.get("/seance-audio", headers=PAGE).text
    meal_list = client.get("/repas-texte", headers=PAGE).text
    assert "alors aujourd" in voice_list and "MEALMARK" not in voice_list
    assert "MEALMARK" in meal_list and "alors aujourd" not in meal_list
    assert f"/seance-audio/{dictation}" in voice_list and f"/seance-audio/{meal}" not in voice_list
    assert f"/repas-texte/{meal}" in meal_list and f"/repas-texte/{dictation}" not in meal_list


def test_a_page_of_the_other_subject_is_a_404_for_every_verb(
    client: TestClient, migrated_engine: Engine
) -> None:
    meal = meal_id(migrated_engine)
    dictation = upload(client)
    assert client.get(f"/seance-audio/{meal}", headers=PAGE).status_code == 404
    assert client.post(f"/seance-audio/{meal}/analyse", json={}, headers=HTMX).status_code == 404
    assert client.request("DELETE", f"/seance-audio/{meal}", json={}, headers=HTMX).status_code == 404
    assert client.post(f"/seance-audio/{meal}/validation", json={}, headers=HTMX).status_code == 404
    assert client.get(f"/repas-texte/{dictation}", headers=PAGE).status_code == 404
    assert client.post(f"/repas-texte/{dictation}/analyse", json={}, headers=HTMX).status_code == 404
    assert client.request("DELETE", f"/repas-texte/{dictation}", json={}, headers=HTMX).status_code == 404
    assert [r.status for r in raw_rows(migrated_engine)] == ["pending", "parsed"]  # nothing was touched


def test_unknown_and_malformed_ids_and_keys_are_refused(client: TestClient) -> None:
    raw_id = upload(client)
    for path in (
        "/seance-audio/999",
        "/seance-audio/999/lignes/0",
        f"/seance-audio/{raw_id}/lignes/99",  # a row that does not exist
        f"/seance-audio/{raw_id}/lignes/abc",
        f"/seance-audio/{raw_id}/lignes/1.2.3",
    ):
        assert client.get(path, headers=PAGE).status_code == 404, path
    assert client.get("/seance-audio/abc", headers=PAGE).status_code == 422


def test_a_meal_service_never_reads_a_voice_row_and_the_converse(
    client: TestClient, migrated_engine: Engine
) -> None:
    meal = meal_id(migrated_engine)
    dictation = upload(client)
    assert [r.id for r in meal_text.recent(migrated_engine, USER)] == [meal]
    assert [r.id for r in session_dictation.recent(migrated_engine, USER)] == [dictation]


# --- the audio is never stored nor logged


def test_the_audio_and_the_key_are_in_no_row_no_file_and_no_log(
    client: TestClient,
    migrated_engine: Engine,
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    audio = FIXTURE.read_bytes()
    encoded = base64.b64encode(audio).decode()
    caplog.set_level(logging.DEBUG)
    raw_id = upload(client)
    page = client.get(f"/seance-audio/{raw_id}").text
    assert encoded not in caplog.text and encoded[:60] not in caplog.text and encoded[:60] not in page
    (row,) = raw_rows(migrated_engine)
    for value in row:
        assert not isinstance(value, str) or encoded[:60] not in value
        assert not isinstance(value, bytes)
    with migrated_engine.connect() as connection:
        for table in schema.metadata.sorted_tables:
            for stored_row in connection.execute(sa.select(table)):
                assert all(encoded[:60] not in str(v) and not isinstance(v, bytes) for v in stored_row)
    assert row.text == TRANSCRIPT and row.stt_profile == "dictation" and row.stt_engine == "fake@1/tiny"
    for path in settings.storage.data_dir.rglob("*"):
        if path.is_file():
            assert audio not in path.read_bytes(), path


def test_a_failed_transcription_is_logged_without_the_audio(
    client: TestClient, speech: FakeSpeech, caplog: pytest.LogCaptureFixture
) -> None:
    speech.script(LlmError("ai_unreachable"))
    audio = b"SECRET-AUDIO-BYTES" * 50
    caplog.set_level(logging.DEBUG)
    body = {"audio_base64": base64.b64encode(audio).decode(), "media_type": "audio/mp4"}
    assert client.post("/seance-audio", json=body, headers=HTMX).status_code == 200
    assert "SECRET-AUDIO" not in caplog.text and base64.b64encode(audio).decode()[:40] not in caplog.text


# --- the body cap belongs to the upload route alone


def test_a_big_body_is_refused_on_every_other_route_and_accepted_on_the_upload(
    client: TestClient, migrated_engine: Engine
) -> None:
    raw_id = upload(client)
    big = {"local_date": "x" * 100_000}
    assert client.post(f"/seance-audio/{raw_id}/validation", json=big, headers=HTMX).status_code == 413
    assert client.post("/repas-texte", json={"text": "x" * 70_000}, headers=HTMX).status_code == 413
    body = {"audio_base64": base64.b64encode(b"\0" * 200_000).decode(), "media_type": "audio/mp4"}
    assert client.post("/seance-audio", json=body, headers=HTMX).status_code == 204


def test_an_upload_body_over_its_cap_is_refused(client: TestClient, speech: FakeSpeech) -> None:
    from upkeep.domain.audio import body_max_bytes

    done = client.post(
        "/seance-audio",
        content=b"{" + b" " * body_max_bytes() + b"}",
        headers={**HTMX, "content-type": "application/json"},
    )
    assert done.status_code == 413 and speech.calls == []


def test_the_upload_refuses_a_form_body(client: TestClient, speech: FakeSpeech) -> None:
    done = client.post("/seance-audio", data={"audio_base64": "YQ=="}, headers=HTMX)
    assert done.status_code == 415 and speech.calls == []


# --- the feature needs the model and the profile


def test_without_a_model_connection_the_feature_is_absent_and_not_linked(
    settings: Settings, migrated_engine: Engine
) -> None:
    class Off:
        def clients(self, user_id: int) -> None:
            return None

        def reload(self, user_id: int) -> None:
            return None

    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False, ai=Off())
    with TestClient(app) as off:
        token = devices.pair(migrated_engine, devices.add_device(migrated_engine, "o", NOW).code, NOW).token
        assert token is not None
        off.cookies.set(COOKIE_NAME, token)
        for path in ("/seance-audio", "/seance-audio/1", "/seance-audio/1/analyse"):
            assert off.get(path, headers=PAGE).status_code in (404, 405)
        assert off.post("/seance-audio", json={}, headers=HTMX).status_code == 404
        assert off.request("DELETE", "/seance-audio/1", json={}, headers=HTMX).status_code == 404
        for page in ("/", "/historique", "/exercices", "/reglages/aiport"):
            assert "/seance-audio" not in off.get(page, headers=PAGE).text, page


def test_a_speech_profile_without_a_model_is_still_absent(
    settings: Settings, migrated_engine: Engine
) -> None:
    gateway = StaticGateway(FakeLlm("{}"), None)
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False, ai=gateway)
    with TestClient(app) as only_text:
        token = devices.pair(migrated_engine, devices.add_device(migrated_engine, "t", NOW).code, NOW).token
        assert token is not None
        only_text.cookies.set(COOKIE_NAME, token)
        assert only_text.get("/seance-audio", headers=PAGE).status_code == 404
        assert only_text.get("/repas-texte", headers=PAGE).status_code == 200  # the text feature stays


def test_an_unpaired_browser_is_sent_to_the_pairing_page(settings: Settings, migrated_engine: Engine) -> None:
    app = create_app(
        settings, migrated_engine, clock=lambda: NOW, run_scheduler=False,
        ai=StaticGateway(FakeLlm("{}"), FakeSpeech("x")),
    )  # fmt: skip
    with TestClient(app, follow_redirects=False) as anonymous:
        done = anonymous.get("/seance-audio", headers=PAGE)
        assert done.status_code in (303, 307, 401, 403) and "/appairage" in done.headers.get(
            "location", "/appairage"
        )
        assert anonymous.post("/seance-audio", json={}, headers=HTMX).status_code in (401, 403, 303, 307)


# --- failures of the model


def test_a_model_failure_after_the_transcription_keeps_the_transcript_and_can_be_retried(
    client: TestClient, migrated_engine: Engine, llm: FakeLlm, speech: FakeSpeech
) -> None:
    llm.script(LlmError("ai_timeout"))
    raw_id = upload(client)
    (row,) = raw_rows(migrated_engine)
    assert (row.status, row.error_code, row.text) == ("failed", "ai_timeout", TRANSCRIPT)
    assert "alors aujourd" in client.get(f"/seance-audio/{raw_id}").text
    llm.script(json.dumps(ANSWER))
    assert client.post(f"/seance-audio/{raw_id}/analyse", json={}, headers=HTMX).status_code == 204
    assert len(speech.calls) == 1 and raw_rows(migrated_engine)[0].status == "parsed"
    assert raw_rows(migrated_engine)[0].error_code is None


def test_a_truncated_answer_is_retried_once_and_two_bad_answers_fail(
    client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    llm.script("not json", "still [not json")
    upload(client)
    assert len(llm.calls) == 2
    (row,) = raw_rows(migrated_engine)
    assert (row.status, row.error_code, row.parse_json) == ("failed", "invalid_answer", None)
    retry = llm.calls[1]
    assert [m.role for m in retry] == ["system", "user", "assistant", "user"] and retry[
        2
    ].content == "not json"


def test_an_answer_with_an_extra_key_or_a_wrong_type_is_not_a_draft(
    client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    llm.script(json.dumps({**ANSWER, "surprise": 1}), json.dumps({**ANSWER, "duration_s": "1h10"}))
    upload(client)
    assert raw_rows(migrated_engine)[0].status == "failed"


def test_a_fenced_answer_is_accepted(client: TestClient, migrated_engine: Engine, llm: FakeLlm) -> None:
    llm.script("```json\n" + json.dumps(ANSWER) + "\n```")
    upload(client)
    assert [r.status for r in raw_rows(migrated_engine)] == ["parsed"] and len(llm.calls) == 1


def test_a_reprocess_of_a_committed_or_discarded_dictation_is_refused(
    client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    raw_id = upload(client)
    values = form_of(client.get(f"/seance-audio/{raw_id}").text, 'id="dictee-validation"')
    values.pop("include_3")
    assert commit(client, raw_id, values) == 204
    calls = len(llm.calls)
    again = client.post(f"/seance-audio/{raw_id}/analyse", json={}, headers=HTMX)
    assert again.status_code == 200 and len(llm.calls) == calls
    assert raw_rows(migrated_engine)[0].status == "committed"
    assert client.request("DELETE", f"/seance-audio/{raw_id}", json={}, headers=HTMX).status_code == 204
    assert client.get(f"/seance-audio/{raw_id}", headers=PAGE).status_code == 404
    assert len(stored(migrated_engine)["sessions"]) == 1  # the session stays


# --- a second commit never writes a second session


def test_a_double_submit_writes_one_session(client: TestClient, migrated_engine: Engine) -> None:
    raw_id = upload(client)
    values = form_of(client.get(f"/seance-audio/{raw_id}").text, 'id="dictee-validation"')
    values.pop("include_3")
    first = client.post(f"/seance-audio/{raw_id}/validation", json=values, headers=HTMX)
    second = client.post(f"/seance-audio/{raw_id}/validation", json=values, headers=HTMX)
    assert first.status_code == 204 and second.status_code != 204
    assert len(stored(migrated_engine)["sessions"]) == 1


def test_two_simultaneous_commits_write_one_session(
    client: TestClient, migrated_engine: Engine, settings: Settings
) -> None:
    raw_id = upload(client)
    values = form_of(client.get(f"/seance-audio/{raw_id}").text, 'id="dictee-validation"')
    values.pop("include_3")
    results: list[int] = []

    def post() -> None:
        results.append(
            client.post(f"/seance-audio/{raw_id}/validation", json=values, headers=HTMX).status_code
        )

    threads = [threading.Thread(target=post) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(results)[0] in (200, 204, 409) and results.count(204) == 1
    assert len(stored(migrated_engine)["sessions"]) == 1


def test_a_forged_row_key_or_exercise_is_refused_and_writes_nothing(
    client: TestClient, migrated_engine: Engine
) -> None:
    raw_id = upload(client)
    values = form_of(client.get(f"/seance-audio/{raw_id}").text, 'id="dictee-validation"')
    values["exercise_3"] = "99999"  # an exercise that does not exist
    refused = client.post(f"/seance-audio/{raw_id}/validation", json=values, headers=HTMX)
    assert refused.status_code == 200
    assert stored(migrated_engine)["sessions"] == []


def test_a_session_date_in_the_future_or_a_bad_time_is_refused_with_its_message(
    client: TestClient, migrated_engine: Engine
) -> None:
    raw_id = upload(client)
    values = form_of(client.get(f"/seance-audio/{raw_id}").text, 'id="dictee-validation"')
    values.pop("include_3")
    for change in ({"local_date": "2026-12-18"}, {"start_time": "25:00"}, {"duration_min": "9999"}):
        refused = client.post(f"/seance-audio/{raw_id}/validation", json={**values, **change}, headers=HTMX)
        assert refused.status_code == 200, change
    assert stored(migrated_engine)["sessions"] == []
    assert raw_rows(migrated_engine)[0].status == "parsed"


# --- saving the connection without a key (D-219)


def test_saving_an_enabled_connection_without_a_key_says_the_ai_stays_off(bare: Rig) -> None:
    html = save(bare, api_key="")
    assert TEXT("aiport.saved_no_key") in html and TEXT("aiport.saved") not in html.replace(
        TEXT("aiport.saved_no_key"), ""
    )
    assert bare.client.get("/repas-texte", headers=PAGE).status_code == 404
    assert "/repas-texte" not in bare.client.get("/exercices", headers=PAGE).text


def test_saving_with_a_key_says_saved_and_saving_disabled_without_a_key_says_off(bare: Rig) -> None:
    assert TEXT("aiport.saved_no_key") not in save(bare)
    off = save(bare, enabled=None, api_key="")
    assert TEXT("aiport.saved_off") in off and TEXT("aiport.saved_no_key") not in off


def test_the_key_is_not_in_the_no_key_answer(bare: Rig) -> None:
    assert KEY not in save(bare, api_key="")
    assert FORM["api_key"] == KEY


# --- a flagged value must not break the draft page


@pytest.mark.parametrize(
    "tweak",
    [
        lambda a: a["exercises"][2]["sets"][0].update(weight_g=20_000),  # pull-ups record reps only: dropped
        lambda a: a["exercises"][1]["sets"][1].update(measures=[{"key": "nope", "value": 1}]),  # unknown key
    ],
    ids=["dropped_core_value", "unknown_variable_key"],
)
def test_a_dropped_value_shows_its_reason_instead_of_a_server_error(
    client: TestClient, llm: FakeLlm, tweak: object, request: pytest.FixtureRequest
) -> None:
    answer = json.loads(json.dumps(ANSWER))
    tweak(answer)  # type: ignore[operator]
    llm.script(json.dumps(answer))
    raw_id = upload(client)
    page = client.get(f"/seance-audio/{raw_id}")
    assert page.status_code == 200 and "Valeur ignorée" in page.text
    expected = {
        "dropped_core_value": "Valeur ignorée : Charge (20 kg)",
        "unknown_variable_key": "Valeur ignorée : nope (1)",
    }
    assert expected[request.node.callspec.id] in html.unescape(page.text).replace("\u202f", " ").replace(
        "\u00a0", " "
    )
