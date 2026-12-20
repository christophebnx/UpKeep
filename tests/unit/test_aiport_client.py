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
    return AiportClient(base_url, "fast", 30, KEY, stt_timeout_seconds=300, transport=handler)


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
