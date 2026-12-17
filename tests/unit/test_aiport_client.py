"""The aiport adapter (A1, D-162) driven by `httpx.MockTransport`: no socket is opened."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from upkeep.services.aiport import AiportClient
from upkeep.services.llm import LlmError, LlmMessage

KEY = "aip_secret_key"
MESSAGES = [LlmMessage("system", "rules"), LlmMessage("user", "un yaourt")]


def client(handler: httpx.MockTransport, base_url: str = "http://nas.local:8080") -> AiportClient:
    return AiportClient(base_url, "fast", 30, KEY, transport=handler)


def ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={"output": "{}", "model": "fast", "id": "run1", "finish_reason": "stop", "usage": {"x": 1}},
    )


def test_the_request_is_exactly_the_documented_one() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return ok(request)

    answer = client(httpx.MockTransport(handler), "http://nas.local:8080/prefix/").run(MESSAGES)
    request = seen[0]
    assert request.method == "POST" and str(request.url) == "http://nas.local:8080/prefix/api/runs"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert request.headers["content-type"] == "application/json"
    assert request.headers["accept"] == "application/json"
    assert json.loads(request.content) == {
        "model": "fast",
        "messages": [{"role": "system", "content": "rules"}, {"role": "user", "content": "un yaourt"}],
        "stream": False,
    }
    assert (answer.output, answer.model, answer.run_id, answer.truncated) == ("{}", "fast", "run1", False)


def test_a_cut_answer_is_marked_truncated() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"output": "{", "model": "fast", "finish_reason": "length"})

    assert client(httpx.MockTransport(handler)).run(MESSAGES).truncated


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "ai_auth"),
        (403, "ai_config"),
        (404, "ai_config"),
        (422, "ai_config"),
        (429, "ai_busy"),
        (502, "ai_unavailable"),
        (503, "ai_unavailable"),
        (400, "ai_refused"),
        (504, "ai_timeout"),
        (500, "ai_failed"),
    ],
)
def test_each_status_maps_to_a_code_and_keeps_the_upstream_one(status: int, code: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"code": "upstream_code", "message": "x"})

    with pytest.raises(LlmError) as caught:
        client(httpx.MockTransport(handler)).run(MESSAGES)
    assert (caught.value.code, caught.value.upstream_code) == (code, "upstream_code")


def test_a_non_json_error_body_is_a_generic_failure() -> None:
    with pytest.raises(LlmError) as caught:
        client(httpx.MockTransport(lambda r: httpx.Response(502, text="<html>"))).run(MESSAGES)
    assert (caught.value.code, caught.value.upstream_code) == ("ai_unavailable", None)
    with pytest.raises(LlmError) as unreadable:
        client(httpx.MockTransport(lambda r: httpx.Response(200, text="nope"))).run(MESSAGES)
    assert unreadable.value.code == "ai_failed"


def test_transport_errors_and_timeouts() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(LlmError) as unreachable:
        client(httpx.MockTransport(refuse)).run(MESSAGES)
    with pytest.raises(LlmError) as timeout:
        client(httpx.MockTransport(slow)).run(MESSAGES)
    assert unreachable.value.code == "ai_unreachable" and timeout.value.code == "ai_timeout"


def test_the_key_and_the_text_never_leak(caplog: pytest.LogCaptureFixture) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    adapter = client(httpx.MockTransport(refuse))
    with caplog.at_level(logging.DEBUG), pytest.raises(LlmError) as caught:
        adapter.run(MESSAGES)
    seen = repr(adapter) + str(caught.value) + caplog.text
    assert KEY not in seen and "un yaourt" not in seen


def test_any_other_http_error_is_a_generic_failure() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.DecodingError("bad body", request=request)

    with pytest.raises(LlmError) as caught:
        client(httpx.MockTransport(broken)).run(MESSAGES)
    assert caught.value.code == "ai_failed"


# --- the speech-to-text adapter (A2b, D-211)

from upkeep.services.aiport import AiportSttClient  # noqa: E402

CONTRACT = {"X-AIport-STT-Contract": "1"}


def stt(handler: httpx.MockTransport) -> AiportSttClient:
    return AiportSttClient("http://nas.local:8080/", "dictation", "fr", 60, KEY, transport=handler)


def transcribed(request: httpx.Request) -> httpx.Response:
    body = {
        "contract_version": 1,
        "id": "stt_1",
        "profile": "dictation",
        "engine": "faster-whisper@1.2/small",
        "language": "fr",
        "text": "bonjour",
        "usage": {"audio_seconds": 3},
        "created_at": "2026-12-17T10:00:00Z",
    }
    return httpx.Response(200, json=body, headers=CONTRACT)


def test_the_transcription_request_is_exactly_the_contract() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return transcribed(request)

    result = stt(httpx.MockTransport(handler)).transcribe(b"AUDIO-BYTES", "audio/mp4", None)
    request = seen[0]
    assert request.method == "POST" and str(request.url) == "http://nas.local:8080/api/stt/transcriptions"
    assert (
        request.headers["authorization"] == f"Bearer {KEY}"
        and request.headers["accept"] == "application/json"
    )
    assert request.headers["content-type"].startswith("multipart/form-data; boundary=")
    body = request.content
    assert body.count(b"Content-Disposition: form-data;") == 3
    assert b'name="file"' in body and b"Content-Type: audio/mp4" in body and b"AUDIO-BYTES" in body
    assert b'name="profile"\r\n\r\ndictation' in body and b'name="language"\r\n\r\nfr' in body
    assert (result.text, result.profile, result.engine, result.language, result.transcription_id) == (
        "bonjour",
        "dictation",
        "faster-whisper@1.2/small",
        "fr",
        "stt_1",
    )


def test_a_language_passed_in_overrides_the_configured_one() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return transcribed(request)

    stt(httpx.MockTransport(handler)).transcribe(b"a", "audio/wav", "en")
    assert b'name="language"\r\n\r\nen' in seen[0].content


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "ai_auth"),
        (403, "ai_config"),
        (404, "ai_config"),
        (413, "ai_audio_too_large"),
        (415, "ai_audio_unsupported"),
        (422, "ai_audio_unreadable"),
        (429, "ai_busy"),
        (502, "ai_unavailable"),
        (503, "ai_unavailable"),
        (504, "ai_timeout"),
        (500, "ai_failed"),
    ],
)
def test_every_status_maps_to_its_code(status: int, code: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"code": "stt_file_too_large", "message": "x"}, headers=CONTRACT)

    with pytest.raises(LlmError) as caught:
        stt(httpx.MockTransport(handler)).transcribe(b"a", "audio/wav", None)
    assert caught.value.code == code and caught.value.upstream_code == "stt_file_too_large"


def test_a_missing_or_wrong_contract_header_is_a_contract_error() -> None:
    for headers in ({}, {"X-AIport-STT-Contract": "2"}):

        def handler(request: httpx.Request, headers: dict[str, str] = headers) -> httpx.Response:
            return httpx.Response(200, json={"engine": "e", "text": "t"}, headers=headers)

        with pytest.raises(LlmError) as caught:
            stt(httpx.MockTransport(handler)).transcribe(b"a", "audio/wav", None)
        assert caught.value.code == "ai_contract"


def test_an_unreadable_answer_and_transport_failures_are_errors() -> None:
    def garbage(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>", headers=CONTRACT)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    for handler, code in ((garbage, "ai_contract"), (down, "ai_unreachable"), (slow, "ai_timeout")):
        with pytest.raises(LlmError) as caught:
            stt(httpx.MockTransport(handler)).transcribe(b"a", "audio/wav", None)
        assert caught.value.code == code


def test_the_key_and_the_audio_never_reach_the_logs_or_the_repr(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"code": "unauthorized", "message": "no"}, headers=CONTRACT)

    caplog.set_level(logging.DEBUG)
    with pytest.raises(LlmError):
        stt(httpx.MockTransport(handler)).transcribe(b"SECRET-AUDIO", "audio/wav", None)
    assert KEY not in caplog.text and "SECRET-AUDIO" not in caplog.text
    assert KEY not in repr(stt(httpx.MockTransport(handler)))


@pytest.mark.parametrize("status", [413, 415])
def test_the_run_call_keeps_its_own_status_table(status: int) -> None:
    """413 and 415 are read as audio refusals by the transcription call only (A1 mapping unchanged)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"code": "x", "message": "x"})

    with pytest.raises(LlmError) as caught:
        client(httpx.MockTransport(handler)).run(MESSAGES)
    assert caught.value.code == "ai_failed"
