"""The connection probe (A2a, D-204) driven by `httpx.MockTransport`: each answer maps to its code."""

from __future__ import annotations

import json

import httpx
import pytest

from upkeep.services.aiport import AiportProbe, ProbeReport

KEY = "aip_secret_key"


def probe(handler: httpx.MockTransport, profile: str | None = "dictation") -> AiportProbe:
    return AiportProbe("http://nas.local:8080", "fast", 30, KEY, profile, transport=handler)


def good(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/api/models":
        return httpx.Response(200, json={"models": [{"alias": "fast", "x": 1}, {"alias": "smart"}]})
    if path == "/api/runs":
        return httpx.Response(200, json={"output": "OK", "model": "fast"})
    return httpx.Response(
        200,
        headers={"X-AIport-STT-Contract": "1"},
        json={
            "profiles": [{"profile": "dictation"}],
            "limits": {"max_file_bytes": 25 * 1024 * 1024, "media_types": ["audio/mp4", "audio/wav"]},
        },
    )


def codes(report: ProbeReport) -> list[tuple[str, bool | None, str | None]]:
    return [(check.name, check.ok, check.code) for check in report.checks]


def test_all_three_checks_pass_with_the_documented_requests() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return good(request)

    report = probe(httpx.MockTransport(handler)).run()
    assert codes(report) == [("models", True, None), ("run", True, None), ("stt", True, None)]
    assert [(r.method, r.url.path) for r in seen] == [
        ("GET", "/api/models"),
        ("POST", "/api/runs"),
        ("GET", "/api/stt/profiles"),
    ]
    assert all(r.headers["authorization"] == f"Bearer {KEY}" for r in seen)
    assert json.loads(seen[1].content)["messages"] == [{"role": "user", "content": "Reply with OK."}]
    stt = report.checks[2].detail
    assert stt["size"] == "25" and stt["types"] == "audio/mp4, audio/wav" and report.passed == 3


def test_without_a_profile_the_stt_check_is_skipped() -> None:
    report = probe(httpx.MockTransport(good), profile=None).run()
    assert report.checks[2].ok is None and report.passed == 2


def test_an_alias_not_granted_is_named() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/models":
            return httpx.Response(200, json={"models": [{"alias": "smart"}]})
        return good(request)

    assert codes(probe(httpx.MockTransport(handler)).run())[0] == ("models", False, "alias_not_granted")


def test_a_profile_not_granted_is_named() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/stt/profiles":
            return httpx.Response(200, headers={"X-AIport-STT-Contract": "1"}, json={"profiles": []})
        return good(request)

    assert codes(probe(httpx.MockTransport(handler)).run())[2] == ("stt", False, "profile_not_granted")


def test_a_missing_contract_header_is_a_contract_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/stt/profiles":
            return httpx.Response(200, json={"profiles": [{"profile": "dictation"}]})
        return good(request)

    assert codes(probe(httpx.MockTransport(handler)).run())[2] == ("stt", False, "ai_contract")


@pytest.mark.parametrize(
    ("status", "code"),
    [(401, "ai_auth"), (403, "ai_config"), (404, "ai_config"), (429, "ai_busy"), (503, "ai_unavailable")],
)
def test_each_status_maps_to_its_code_and_never_hides_the_next_check(status: int, code: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"code": "x", "message": "m"})

    report = probe(httpx.MockTransport(handler)).run()
    assert [check.code for check in report.checks] == [code, code, code]


def test_an_unreachable_server_fails_every_check() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    assert {check.code for check in probe(httpx.MockTransport(handler)).run().checks} == {"ai_unreachable"}


def test_the_key_is_never_in_a_repr() -> None:
    assert KEY not in repr(probe(httpx.MockTransport(good)))
