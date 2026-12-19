"""In-memory multipart parsing of the voice memo upload (S1, D-291)."""

from __future__ import annotations

import asyncio
import tempfile
from typing import Any

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from upkeep.web.uploads import read_voice_memo

BOUNDARY = "xyz"


def _body(parts: list[tuple[str, str | None, bytes]]) -> bytes:
    out = b""
    for name, filename, data in parts:
        disposition = f'form-data; name="{name}"' + (f'; filename="{filename}"' if filename else "")
        kind = b"Content-Type: audio/x-m4a\r\n" if filename else b""
        out += (
            f"--{BOUNDARY}\r\nContent-Disposition: {disposition}\r\n".encode()
            + kind
            + b"\r\n"
            + data
            + b"\r\n"
        )
    return out + f"--{BOUNDARY}--\r\n".encode()


def _request(body: bytes, content_type: str = f"multipart/form-data; boundary={BOUNDARY}") -> Request:
    sent = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive() -> Any:
        return sent.pop(0) if sent else {"type": "http.disconnect"}

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/memo-vocal",
        "headers": [(b"content-type", content_type.encode())],
    }
    return Request(scope, receive)


def test_a_two_megabyte_part_is_read_without_any_temporary_file(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("a file was created")

    for name in ("TemporaryFile", "NamedTemporaryFile", "mkstemp"):
        monkeypatch.setattr(tempfile, name, boom)
    audio = b"a" * (2 * 1024 * 1024)
    body = _body([("cible", None, b"meal"), ("text", None, b"debut"), ("file", "memo.m4a", audio)])
    memo, fields = asyncio.run(read_voice_memo(_request(body)))
    assert memo is not None and memo.data == audio and memo.content_type == "audio/x-m4a"
    assert fields == {"cible": "meal", "text": "debut"}
    assert "aaa" not in repr(memo)


def test_no_file_part_is_none() -> None:
    memo, fields = asyncio.run(read_voice_memo(_request(_body([("cible", None, b"meal")]))))
    assert memo is None and fields == {"cible": "meal"}


@pytest.mark.parametrize(
    "body",
    [
        _body([("file", "a.m4a", b"x"), ("file", "b.m4a", b"y")]),
        _body([("a", None, b"1"), ("b", None, b"2"), ("c", None, b"3")]),
        b"not multipart at all",
    ],
)
def test_malformed_or_oversized_forms_are_422(body: bytes) -> None:
    with pytest.raises(HTTPException) as raised:
        asyncio.run(read_voice_memo(_request(body)))
    assert raised.value.status_code == 422


def test_a_non_multipart_request_is_422() -> None:
    with pytest.raises(HTTPException):
        asyncio.run(read_voice_memo(_request(b"{}", "application/json")))
