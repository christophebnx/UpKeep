"""The audio upload rules (A2b, D-206)."""

from __future__ import annotations

import base64

import pytest

from upkeep.domain import audio
from upkeep.domain.catalog import CatalogError


def code(raw: str | None, media: str | None) -> str:
    with pytest.raises(CatalogError) as caught:
        audio.audio_upload(raw, media)
    (problem,) = caught.value.problems
    assert problem.field == "audio"
    return problem.code


def encoded(data: bytes) -> str:
    return base64.b64encode(data).decode()


def test_a_valid_upload_is_decoded_with_its_normalised_type() -> None:
    upload = audio.audio_upload(encoded(b"abc"), "audio/x-m4a")
    assert (upload.data, upload.media_type) == (b"abc", "audio/mp4")


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ("audio/m4a", "audio/mp4"),
        ("audio/mp3", "audio/mpeg"),
        ("audio/x-wav", "audio/wav"),
        ("audio/wave", "audio/wav"),
        ("audio/x-flac", "audio/flac"),
        ("audio/webm;codecs=opus", "audio/webm"),
        (" AUDIO/OGG ", "audio/ogg"),
        ("", "audio/mp4"),
        (None, "audio/mp4"),
        ("application/octet-stream", "audio/mp4"),
    ],
)
def test_media_types_follow_aiports_aliases(declared: str | None, expected: str) -> None:
    assert audio.audio_upload(encoded(b"a"), declared).media_type == expected


def test_padding_is_accepted_and_garbage_is_not() -> None:
    assert audio.audio_upload("YQ==", "audio/wav").data == b"a"
    assert code("YQ=", "audio/wav") == "audio_unreadable"
    assert code("not base64 !", "audio/wav") == "audio_unreadable"


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_nothing_sent_is_required(raw: str | None) -> None:
    assert code(raw, "audio/wav") == "audio_required"


def test_size_bounds() -> None:
    assert audio.audio_upload(encoded(b"a" * audio.AUDIO_MAX_BYTES), "audio/wav")
    assert code(encoded(b"a" * (audio.AUDIO_MAX_BYTES + 1)), "audio/wav") == "audio_too_large"


def test_an_unsupported_type_is_refused() -> None:
    assert code(encoded(b"a"), "video/mp4") == "audio_unsupported"


def test_the_body_cap_holds_the_largest_file_in_base64() -> None:
    assert audio.body_max_bytes() >= len(encoded(b"a" * audio.AUDIO_MAX_BYTES))
