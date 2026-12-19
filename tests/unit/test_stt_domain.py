"""The voice memo upload rules (S1): pure functions."""

from __future__ import annotations

import pytest

from upkeep.domain import stt


@pytest.mark.parametrize(
    ("content_type", "name", "expected"),
    [
        ("audio/x-m4a", None, "audio/mp4"),
        ("audio/m4a", "a.m4a", "audio/mp4"),
        ("Audio/MP4; codecs=x", None, "audio/mp4"),
        ("", "memo.M4A", "audio/mp4"),
        (None, "memo.m4a", "audio/mp4"),
        ("application/octet-stream", "x.mp3", "audio/mpeg"),
        ("application/octet-stream", "x.xyz", "application/octet-stream"),
        (None, None, "application/octet-stream"),
    ],
)
def test_media_type(content_type: str | None, name: str | None, expected: str) -> None:
    assert stt.media_type(content_type, name) == expected


def test_upload_problem_order_and_boundary() -> None:
    types, profiles = ("audio/mp4",), ("p",)
    assert stt.upload_problem(0, "audio/mp4", 10, types, "p", profiles) == "stt_no_file"
    assert stt.upload_problem(11, "audio/zzz", 10, types, "p", profiles) == "stt_too_large"
    assert stt.upload_problem(10, "audio/zzz", 10, types, "p", profiles) == "stt_unsupported"
    assert stt.upload_problem(10, "audio/mp4", 10, types, "q", profiles) == "stt_profile"
    assert stt.upload_problem(10, "application/octet-stream", 10, types, "p", profiles) is None
    assert stt.upload_problem(10, "audio/mp4", 10, ("audio/x-m4a",), "p", profiles) is None


def test_limits_accept_and_merge() -> None:
    assert stt.effective_max_bytes(1) == 1
    assert stt.effective_max_bytes(10**12) == stt.FILE_MAX_BYTES
    accept = stt.accept_attribute(("audio/mp4",))
    assert accept == ",".join(sorted(["audio/mp4", "audio/x-m4a", "audio/m4a", ".m4a", ".mp4"]))
    assert stt.appended("  ", " a ") == "a"
    assert stt.appended("début  ", " a ") == "début\na"


def test_the_alias_map_matches_aiport_contract() -> None:
    assert stt.MEDIA_TYPE_ALIASES == {
        "audio/x-m4a": "audio/mp4",
        "audio/m4a": "audio/mp4",
        "audio/mp3": "audio/mpeg",
        "audio/x-wav": "audio/wav",
        "audio/wave": "audio/wav",
        "audio/x-flac": "audio/flac",
    }
