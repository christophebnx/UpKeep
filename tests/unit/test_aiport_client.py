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


# --- A2: models(), stt_profiles(), the key never leaks ---

STT_BODY = {
    "contract_version": 1,
    "limits": {
        "max_file_bytes": 25_000_000,
        "max_audio_seconds": 600,
        "timeout_seconds": 120,
        "media_types": ["audio/mpeg", "audio/mp4"],
        "future": 1,
    },
    "profiles": [
        {"profile": "stt-fr", "kind": "transcription", "provider": "x", "model": "w", "description": "d"},
        {"profile": "stt-en", "kind": "transcription", "provider": "x", "model": "w", "description": "d"},
    ],
}


def test_models_lists_the_granted_aliases() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, json={"models": [{"alias": "fast", "provider": "p", "default": True}, {"alias": "smart"}]}
        )

    assert client(httpx.MockTransport(handler), "http://nas.local:8080/").models() == ("fast", "smart")
    assert seen[0].method == "GET" and str(seen[0].url) == "http://nas.local:8080/api/models"
    assert seen[0].headers["authorization"] == f"Bearer {KEY}"


def test_models_may_be_empty() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"models": []}))
    assert client(transport).models() == ()


def test_stt_profiles_reads_the_confirmed_contract() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=STT_BODY)

    found = client(httpx.MockTransport(handler)).stt_profiles()
    assert str(seen[0].url) == "http://nas.local:8080/api/stt/profiles" and seen[0].method == "GET"
    assert found.profiles == ("stt-fr", "stt-en")
    assert (found.max_file_bytes, found.max_audio_seconds, found.timeout_seconds) == (25_000_000, 600, 120)
    assert found.media_types == ("audio/mpeg", "audio/mp4")


@pytest.mark.parametrize("call", ["models", "stt_profiles"])
@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "ai_auth"),
        (403, "ai_config"),
        (404, "ai_config"),
        (429, "ai_busy"),
        (503, "ai_unavailable"),
        (500, "ai_failed"),
    ],
)
def test_the_a2_calls_map_statuses(call: str, status: int, code: str) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json={"code": "x"}))
    with pytest.raises(LlmError) as caught:
        getattr(client(transport), call)()
    assert caught.value.code == code


@pytest.mark.parametrize("call", ["models", "stt_profiles"])
@pytest.mark.parametrize(
    ("error", "code"),
    [(httpx.ConnectError("down"), "ai_unreachable"), (httpx.ReadTimeout("slow"), "ai_timeout")],
)
def test_the_a2_calls_map_transport_errors(call: str, error: Exception, code: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(LlmError) as caught:
        getattr(client(httpx.MockTransport(handler)), call)()
    assert caught.value.code == code


@pytest.mark.parametrize(
    ("call", "body"),
    [
        ("models", {"nope": 1}),
        ("models", {"models": [{"provider": "p"}]}),
        ("stt_profiles", {"profiles": []}),
        ("stt_profiles", {"limits": {"max_file_bytes": "x"}, "profiles": []}),
    ],
)
def test_a_malformed_body_is_ai_failed(call: str, body: dict[str, object]) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    with pytest.raises(LlmError) as caught:
        getattr(client(transport), call)()
    assert caught.value.code == "ai_failed"


def test_not_json_is_ai_failed() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text="<html>"))
    with pytest.raises(LlmError):
        client(transport).models()


def test_the_key_is_in_no_log_and_no_repr(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    adapter = client(httpx.MockTransport(lambda request: httpx.Response(401, json={"code": "bad"})))
    for call in (adapter.models, adapter.stt_profiles, lambda: adapter.run(MESSAGES)):
        with pytest.raises(LlmError):
            call()
    assert caplog.records and KEY not in caplog.text
    assert KEY not in repr(adapter)


def test_from_config_builds_a_client_and_refuses_an_incomplete_one() -> None:
    from upkeep.domain.aiport_settings import AiportConfig

    built = AiportClient.from_config(AiportConfig("http://h", "fast", KEY, 20))
    assert built.model == "fast" and KEY not in repr(built)
    with pytest.raises(ValueError, match="URL and a key"):
        AiportClient.from_config(AiportConfig("http://h", "fast", None))


def test_a_transcription_is_one_multipart_request_and_is_read_tolerantly() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"text": "salut", "language": "fr", "id": "t1", "usage": {}})

    result = client(httpx.MockTransport(handler)).transcribe(b"AUDIOBYTES", "audio/mp4", "stt-fr", "fr", 100)
    request = seen[0]
    assert str(request.url) == "http://nas.local:8080/api/stt/transcriptions"
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = request.content
    assert b'name="file"; filename="audio"' in body and b"Content-Type: audio/mp4" in body
    assert b'name="profile"' in body and b'name="language"' in body
    assert request.extensions["timeout"]["read"] == 130
    assert (result.text, result.language, result.transcription_id) == ("salut", "fr", "t1")


def test_a_transcription_without_language_sends_none() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert b'name="language"' not in request.content
        return httpx.Response(200, json={"text": ""})

    assert client(httpx.MockTransport(handler)).transcribe(b"x", "audio/wav", "p", None, 1).text == ""


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "ai_auth"),
        (403, "stt_profile"),
        (404, "stt_profile"),
        (413, "stt_too_large"),
        (415, "stt_unsupported"),
        (422, "stt_rejected"),
        (429, "ai_busy"),
        (502, "ai_unavailable"),
        (503, "ai_unavailable"),
        (504, "ai_timeout"),
        (500, "ai_failed"),
    ],
)
def test_transcription_statuses_map_to_codes(
    status: int, code: str, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"code": "x_upstream"})

    with pytest.raises(LlmError) as raised:
        client(httpx.MockTransport(handler)).transcribe(b"SECRETAUDIO", "audio/wav", "p", None, 1)
    assert (raised.value.code, raised.value.upstream_code) == (code, "x_upstream")
    assert "SECRETAUDIO" not in caplog.text and KEY not in caplog.text


def test_an_invalid_transcription_body_is_ai_failed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"nothing": 1})

    with pytest.raises(LlmError) as raised:
        client(httpx.MockTransport(handler)).transcribe(b"x", "audio/wav", "p", None, 1)
    assert raised.value.code == "ai_failed"


def test_the_multipart_parts_and_timeout_are_aiports_not_the_llms() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"text": "x"})

    adapter = client(httpx.MockTransport(handler), "http://nas.local:8080/p/")  # LLM timeout is 30 s
    adapter.transcribe(b"RIFF", "audio/wav", "stt-fr", "fr", 7200)
    request = seen[0]
    assert str(request.url) == "http://nas.local:8080/p/api/stt/transcriptions"
    assert request.headers["content-type"].startswith("multipart/form-data; boundary=")
    parts = [
        part for part in request.content.split(b"--" + request.headers["content-type"].split("=")[1].encode())
    ]
    named = [part for part in parts if b"Content-Disposition" in part]
    assert len(named) == 3
    assert sum(b'name="file"' in part for part in named) == 1
    assert any(b'name="profile"' in part and b"stt-fr" in part for part in named)
    assert any(b'name="language"' in part and b"fr" in part for part in named)
    assert any(b"Content-Type: audio/wav" in part and b"RIFF" in part for part in named)
    assert b"application/json" not in request.content
    timeout = request.extensions["timeout"]
    assert timeout["read"] == 7230 and timeout["read"] != 30 and timeout["connect"] < 30


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx.ReadTimeout("slow"), "ai_timeout"),
        (httpx.ConnectTimeout("slow"), "ai_timeout"),
        (httpx.ConnectError("down"), "ai_unreachable"),
    ],
)
def test_transport_failures_of_a_transcription(
    error: httpx.HTTPError, code: str, caplog: pytest.LogCaptureFixture
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(LlmError) as raised:
        client(httpx.MockTransport(handler)).transcribe(b"SECRETAUDIO", "audio/wav", "p", None, 1)
    assert raised.value.code == code
    assert "SECRETAUDIO" not in caplog.text and KEY not in caplog.text


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"text": null}', b""])
def test_unreadable_transcription_bodies_are_ai_failed(body: bytes) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    with pytest.raises(LlmError) as raised:
        client(httpx.MockTransport(handler)).transcribe(b"x", "audio/wav", "p", None, 1)
    assert raised.value.code == "ai_failed"


@pytest.mark.parametrize("upstream", ["stt_file_too_large", "payload_too_large"])
def test_both_413_codes_are_too_large(upstream: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(413, json={"code": upstream})

    with pytest.raises(LlmError) as raised:
        client(httpx.MockTransport(handler)).transcribe(b"x", "audio/wav", "p", None, 1)
    assert (raised.value.code, raised.value.upstream_code) == ("stt_too_large", upstream)
