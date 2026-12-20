"""The STT call of the aiport adapter (V2, D-253) over `httpx.MockTransport`."""

from __future__ import annotations

import httpx
import pytest

from upkeep.services.aiport import AiportClient
from upkeep.services.llm import AudioClip, LlmError

CLIP = AudioClip(b"RIFFdata", "audio/x-m4a")
OK = {"contract_version": 1, "id": "t1", "profile": "p", "engine": "e", "language": "fr", "text": "bonjour"}


def client(handler: httpx.MockTransport, **kwargs: object) -> AiportClient:
    return AiportClient(
        "http://a",
        "m",
        60,
        "secret-key",
        stt_profile="p",
        transport=handler,
        **{"stt_timeout_seconds": 300, **kwargs},
    )  # type: ignore[arg-type]


def test_the_request_and_the_transcript() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=OK, headers={"X-AIport-STT-Contract": "1"})

    transcript = client(httpx.MockTransport(handler), stt_language="fr").transcribe(CLIP)
    request = seen[0]
    assert (request.method, str(request.url)) == ("POST", "http://a/api/stt/transcriptions")
    assert request.headers["authorization"] == "Bearer secret-key"
    body = request.read()
    assert b'name="file"; filename="audio"' in body and b"audio/x-m4a" in body and b'name="language"' in body
    assert (transcript.text, transcript.stt_id, transcript.profile) == ("bonjour", "t1", "p")
    assert "secret-key" not in repr(client(httpx.MockTransport(handler))) and "RIFF" not in repr(CLIP)


@pytest.mark.parametrize(
    ("status", "upstream", "code"),
    [
        (413, "stt_file_too_large", "audio_too_large"),
        (415, "stt_unsupported_file", "audio_unsupported"),
        (422, "validation_error", "audio_unsupported"),
        (403, "stt_profile_not_allowed", "ai_config"),
        (503, "stt_engine_unavailable", "ai_unavailable"),
        (504, "stt_timeout", "ai_timeout"),
        (401, "unauthorized", "ai_auth"),
        (500, "x", "ai_failed"),
    ],
)
def test_each_status_has_its_code_and_nothing_is_retried(status: int, upstream: str, code: str) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(status, json={"code": upstream, "message": "m"})

    with pytest.raises(LlmError) as caught:
        client(httpx.MockTransport(handler)).transcribe(CLIP)
    assert (caught.value.code, caught.value.upstream_code, len(calls)) == (code, upstream, 1)


def test_a_wrong_contract_header_or_body_is_refused() -> None:
    no_header = httpx.MockTransport(lambda r: httpx.Response(200, json=OK))
    with pytest.raises(LlmError) as caught:
        client(no_header).transcribe(CLIP)
    assert (caught.value.code, caught.value.upstream_code) == ("ai_config", "stt_contract_mismatch")
    bad = httpx.MockTransport(
        lambda r: httpx.Response(200, json={"x": 1}, headers={"X-AIport-STT-Contract": "1"})
    )
    with pytest.raises(LlmError) as failed:
        client(bad).transcribe(CLIP)
    assert failed.value.code == "ai_failed"


def test_no_profile_is_a_config_error() -> None:
    with pytest.raises(LlmError) as caught:
        AiportClient("http://a", "m", 60, "k", stt_timeout_seconds=300).transcribe(CLIP)
    assert caught.value.code == "ai_config"
