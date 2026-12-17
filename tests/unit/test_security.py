"""The security middleware driven directly as ASGI, with a recording fake app (D-034, D-047)."""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from starlette.types import Message, Receive, Scope, Send

from upkeep.domain.audio import body_max_bytes
from upkeep.web.security import (
    COMMON_HEADERS,
    HSTS,
    MAX_BODY_BYTES,
    SecurityMiddleware,
    hostname,
)

JSON_TYPE = (b"content-type", b"application/json")


class FakeApp:
    """Records what reaches it, answers 200 with an empty body."""

    def __init__(self) -> None:
        self.calls: list[tuple[Scope, list[Message]]] = []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        received: list[Message] = []
        if scope["type"] == "http" and scope["method"] not in {"GET", "HEAD"}:
            received.append(await receive())
        self.calls.append((scope, received))
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b""})


def _scope(
    method: str = "GET",
    path: str = "/",
    headers: list[tuple[bytes, bytes]] | None = None,
    host: bytes = b"upkeep",
) -> Scope:
    return {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [(b"host", host), *(headers or [])],
    }


def _call(
    scope: Scope, chunks: list[Message] | None = None, *, https: bool = False, paired: object = "yes"
) -> tuple[FakeApp, list[Message]]:
    app = FakeApp()
    if paired == "yes":

        async def paired(scope: Scope) -> bool:  # the default: a paired device
            return True

    middleware = SecurityMiddleware(app, public_host="Upkeep", https=https, paired=paired)  # type: ignore[arg-type]
    incoming = list(chunks or [{"type": "http.request", "body": b"", "more_body": False}])
    sent: list[Message] = []

    async def receive() -> Message:
        return incoming.pop(0) if incoming else {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        sent.append(message)

    # own thread: a running loop on the worker (Playwright's sync API) forbids asyncio.run here
    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(asyncio.run, middleware(scope, receive, send)).result()
    return app, sent


def _status(sent: list[Message]) -> int:
    return sent[0]["status"]


def _headers(sent: list[Message]) -> dict[str, str]:
    return {name.decode(): value.decode() for name, value in sent[0]["headers"]}


def _error(sent: list[Message]) -> Any:
    return json.loads(sent[1]["body"])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("upkeep", "upkeep"),
        ("UPKEEP:8765", "upkeep"),
        (" upkeep ", "upkeep"),
        ("[::1]", "[::1]"),
        ("[::1]:8765", "[::1]"),
        ("[::1", "[::1"),
        ("", ""),
        ("127.0.0.1:80", "127.0.0.1"),
    ],
)
def test_hostname(value: str, expected: str) -> None:
    assert hostname(value) == expected


def test_public_host_is_compared_case_insensitively() -> None:
    app, sent = _call(_scope(host=b"UPKEEP:8765"))
    assert _status(sent) == 200
    assert len(app.calls) == 1


@pytest.mark.parametrize("host", [b"[::1", b"upkeep.", b"evil", b"127.0.0.1.evil", b"upkeep@evil"])
def test_unknown_hosts_are_refused_before_the_app(host: bytes) -> None:
    app, sent = _call(_scope(host=host))
    assert (_status(sent), _error(sent)) == (400, {"error": "invalid_host"})
    assert app.calls == []


def test_missing_host_header_is_refused() -> None:
    app, sent = _call({"type": "http", "method": "GET", "path": "/", "headers": []})
    assert _status(sent) == 400
    assert app.calls == []


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_every_unsafe_method_needs_json(method: str) -> None:
    app, sent = _call(_scope(method, headers=[(b"content-type", b"multipart/form-data; boundary=x")]))
    assert (_status(sent), _error(sent)) == (415, {"error": "unsupported_media_type"})
    assert app.calls == []


@pytest.mark.parametrize("media_type", [b"APPLICATION/JSON", b" application/json ; charset=utf-8"])
def test_json_media_type_is_parsed_loosely(media_type: bytes) -> None:
    _, sent = _call(_scope("POST", headers=[(b"content-type", media_type)]))
    assert _status(sent) == 200


@pytest.mark.parametrize("media_type", [b"application/json-patch+json", b"application/jsonx", b"text/json"])
def test_look_alike_media_types_are_refused(media_type: bytes) -> None:
    _, sent = _call(_scope("POST", headers=[(b"content-type", media_type)]))
    assert _status(sent) == 415


def test_head_needs_no_content_type() -> None:
    app, sent = _call(_scope("HEAD"))
    assert _status(sent) == 200
    assert len(app.calls) == 1


@pytest.mark.parametrize("length", [b"abc", b"-1", b"1e3", str(MAX_BODY_BYTES + 1).encode()])
def test_bad_or_oversized_content_length_is_refused(length: str) -> None:
    app, sent = _call(_scope("POST", headers=[JSON_TYPE, (b"content-length", length)]))
    assert (_status(sent), _error(sent)) == (413, {"error": "payload_too_large"})
    assert app.calls == []


def test_body_at_the_limit_is_replayed_whole_to_the_app() -> None:
    half = MAX_BODY_BYTES // 2
    chunks: list[Message] = [
        {"type": "http.request", "body": b"a" * half, "more_body": True},
        {"type": "http.request", "body": b"b" * (MAX_BODY_BYTES - half), "more_body": False},
    ]
    app, sent = _call(_scope("POST", headers=[JSON_TYPE]), chunks)
    assert _status(sent) == 200
    [(_, received)] = app.calls
    assert received == [
        {"type": "http.request", "body": b"a" * half + b"b" * (MAX_BODY_BYTES - half), "more_body": False}
    ]


def test_streamed_body_one_byte_over_the_limit_is_refused() -> None:
    chunks: list[Message] = [
        {"type": "http.request", "body": b"a" * MAX_BODY_BYTES, "more_body": True},
        {"type": "http.request", "body": b"b", "more_body": False},
    ]
    app, sent = _call(_scope("POST", headers=[JSON_TYPE]), chunks)
    assert _status(sent) == 413
    assert app.calls == []


def test_client_disconnect_while_reading_is_passed_on() -> None:
    chunks: list[Message] = [{"type": "http.disconnect"}]
    app, _ = _call(_scope("POST", headers=[JSON_TYPE]), chunks)
    [(_, received)] = app.calls
    assert received == [{"type": "http.disconnect"}]


@pytest.mark.parametrize(
    "headers",
    [
        [(b"origin", b"http://evil")],
        [(b"origin", b"https://upkeep")],  # scheme differs from the configured one
        [(b"origin", b"http://upkeep:9999")],
        [(b"sec-fetch-site", b"same-site")],
        [(b"sec-fetch-site", b"cross-site")],
    ],
)
def test_foreign_origin_is_refused_on_unsafe_methods(headers: list[tuple[bytes, bytes]]) -> None:
    app, sent = _call(_scope("POST", headers=[JSON_TYPE, *headers]))
    assert (_status(sent), _error(sent)) == (403, {"error": "forbidden_origin"})
    assert app.calls == []


@pytest.mark.parametrize("site", [b"same-origin", b"none", b"SAME-ORIGIN"])
def test_same_origin_fetch_sites_pass(site: bytes) -> None:
    _, sent = _call(
        _scope("POST", headers=[JSON_TYPE, (b"sec-fetch-site", site), (b"origin", b"HTTP://UPKEEP")])
    )
    assert _status(sent) == 200


def test_origin_check_follows_https() -> None:
    _, sent = _call(_scope("POST", headers=[JSON_TYPE, (b"origin", b"https://upkeep")]), https=True)
    assert _status(sent) == 200
    _, sent = _call(_scope("POST", headers=[JSON_TYPE, (b"origin", b"http://upkeep")]), https=True)
    assert _status(sent) == 403


def test_api_reads_are_origin_checked_but_page_reads_are_not() -> None:
    foreign = [(b"origin", b"http://evil"), (b"sec-fetch-site", b"cross-site")]
    _, sent = _call(_scope("GET", "/api/things", headers=foreign))
    assert _status(sent) == 403
    _, sent = _call(_scope("GET", "/", headers=foreign))  # a link followed from another site
    assert _status(sent) == 200


def test_headers_on_passed_and_refused_responses() -> None:
    for scope in (_scope(), _scope(host=b"evil"), _scope("POST")):
        _, sent = _call(scope)
        headers = _headers(sent)
        for name, value in COMMON_HEADERS.items():
            assert headers[name.lower()] == value
        assert headers["cache-control"] == "no-store"
        assert "strict-transport-security" not in headers
        assert not any(name.startswith("access-control-") for name in headers)


def test_static_responses_may_be_cached_and_hsts_follows_https() -> None:
    _, sent = _call(_scope(path="/static/css/tokens.css"), https=True)
    headers = _headers(sent)
    assert "cache-control" not in headers
    assert headers["strict-transport-security"] == HSTS


def test_rejection_has_a_matching_content_length() -> None:
    _, sent = _call(_scope(host=b"evil"))
    headers = _headers(sent)
    assert headers["content-type"] == "application/json"
    assert int(headers["content-length"]) == len(sent[1]["body"])


def test_non_http_scopes_pass_through_untouched() -> None:
    app, sent = _call({"type": "lifespan"})
    assert [scope["type"] for scope, _ in app.calls] == ["lifespan"]
    assert sent == []


# --- the audio upload route alone has a larger body cap (A2b, D-206)

UPLOAD = "/seance-audio"


def _upload_scope(
    method: str = "POST", path: str = UPLOAD, length: int | None = None, kind: bytes = b"application/json"
) -> Scope:
    headers = [(b"content-type", kind)]
    if length is not None:
        headers.append((b"content-length", str(length).encode()))
    return _scope(method, path, headers)


def test_the_upload_path_accepts_a_body_far_above_the_default_cap() -> None:
    size = body_max_bytes()
    assert size > 20 * 1024 * 1024
    chunk: Message = {"type": "http.request", "body": b"a" * size, "more_body": False}
    app, sent = _call(_upload_scope(length=size), [chunk])
    assert _status(sent) == 200 and len(app.calls) == 1


def test_the_upload_path_needs_a_content_length_and_refuses_above_its_cap() -> None:
    app, sent = _call(_upload_scope())
    assert (_status(sent), _error(sent)) == (413, {"error": "payload_too_large"}) and app.calls == []
    app, sent = _call(_upload_scope(length=body_max_bytes() + 1))
    assert _status(sent) == 413 and app.calls == []


def test_the_upload_path_still_refuses_streamed_bodies_above_its_cap() -> None:
    cap = body_max_bytes()
    chunks: list[Message] = [
        {"type": "http.request", "body": b"a" * cap, "more_body": True},
        {"type": "http.request", "body": b"b", "more_body": False},
    ]
    app, sent = _call(_upload_scope(length=cap), chunks)
    assert _status(sent) == 413 and app.calls == []


def test_the_upload_path_refuses_multipart() -> None:
    app, sent = _call(_upload_scope(length=10, kind=b"multipart/form-data; boundary=x"))
    assert (_status(sent), _error(sent)) == (415, {"error": "unsupported_media_type"}) and app.calls == []


@pytest.mark.parametrize(
    ("method", "path"), [("PUT", UPLOAD), ("POST", "/seance-audio/1"), ("POST", "/repas-texte")]
)
def test_every_other_method_and_path_keeps_the_default_cap(method: str, path: str) -> None:
    app, sent = _call(_upload_scope(method, path, length=MAX_BODY_BYTES + 1))
    assert _status(sent) == 413 and app.calls == []


# --- the larger cap needs a paired device, and one upload runs at a time (review A2b)


def _verdict(answer: bool):  # type: ignore[no-untyped-def]
    async def paired(scope: Scope) -> bool:
        return answer

    return paired


def test_an_unpaired_client_is_held_to_the_default_cap_on_the_upload_path() -> None:
    size = MAX_BODY_BYTES + 1
    app, sent = _call(_upload_scope(length=size), paired=_verdict(False))
    assert (_status(sent), _error(sent)) == (413, {"error": "payload_too_large"}) and app.calls == []


def test_a_paired_client_gets_the_upload_cap() -> None:
    size = MAX_BODY_BYTES + 1
    chunk: Message = {"type": "http.request", "body": b"a" * size, "more_body": False}
    app, sent = _call(_upload_scope(length=size), [chunk], paired=_verdict(True))
    assert _status(sent) == 200 and len(app.calls) == 1


def test_a_second_upload_in_flight_is_refused_busy() -> None:
    release = asyncio.Event()

    class Slow:
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            await release.wait()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b""})

    middleware = SecurityMiddleware(Slow(), public_host="Upkeep", https=False, paired=_verdict(True))
    done: list[list[Message]] = []

    async def run() -> None:
        async def one() -> list[Message]:
            sent: list[Message] = []
            incoming = [{"type": "http.request", "body": b"x", "more_body": False}]

            async def receive() -> Message:
                return incoming.pop(0) if incoming else {"type": "http.disconnect"}

            async def send(message: Message) -> None:
                sent.append(message)

            await middleware(_upload_scope(length=1), receive, send)
            return sent

        first = asyncio.create_task(one())
        await asyncio.sleep(0.05)
        second = await one()
        release.set()
        done.extend([second, await first])
        third = await one()
        done.append(third)

    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(asyncio.run, run()).result()
    second, first, third = done
    assert (_status(second), _error(second)) == (429, {"error": "busy"})
    assert _status(first) == 200 and _status(third) == 200


def test_without_a_paired_check_the_default_cap_applies_to_every_path() -> None:
    app, sent = _call(_upload_scope(length=MAX_BODY_BYTES + 1), paired=None)
    assert _status(sent) == 413 and app.calls == []


def test_headers_are_checked_before_the_paired_check_is_asked() -> None:
    asked: list[Scope] = []

    async def paired(scope: Scope) -> bool:
        asked.append(scope)
        return True

    cross = _scope(
        "POST", UPLOAD, [JSON_TYPE, (b"origin", b"http://evil.example"), (b"content-length", b"2")]
    )
    app, sent = _call(cross, paired=paired)
    assert _status(sent) == 403 and asked == [] and app.calls == []
    wrong_type = _upload_scope(length=2, kind=b"text/plain")
    _, sent = _call(wrong_type, paired=paired)
    assert _status(sent) == 415 and asked == []
