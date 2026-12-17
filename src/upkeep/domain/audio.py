"""Audio upload rules (A2b, D-206), pure: the browser sends the file as base64 inside a JSON body;
this turns it into bytes and a media type aiport accepts, or refuses it. The bytes live in memory
only: never written to disk, never logged.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

from upkeep.domain.catalog import CatalogError, Problem

AUDIO_MAX_BYTES = 20 * 1024 * 1024
BODY_FIELDS_BYTES = 64 * 1024
FIELD = "audio"
UNKNOWN_TYPES = ("", "application/octet-stream")
DEFAULT_TYPE = "audio/mp4"
MEDIA_TYPES: dict[str, str] = {
    "audio/flac": "audio/flac",
    "audio/x-flac": "audio/flac",
    "audio/mpeg": "audio/mpeg",
    "audio/mp3": "audio/mpeg",
    "audio/mp4": "audio/mp4",
    "audio/m4a": "audio/mp4",
    "audio/x-m4a": "audio/mp4",
    "audio/ogg": "audio/ogg",
    "audio/wav": "audio/wav",
    "audio/x-wav": "audio/wav",
    "audio/wave": "audio/wav",
    "audio/webm": "audio/webm",
}
"""Media types aiport accepts by default and their aliases, normalised as aiport does."""


def body_max_bytes() -> int:
    """The largest JSON body of the upload route: base64 of the largest file plus the other fields."""
    return -(-AUDIO_MAX_BYTES // 3) * 4 + BODY_FIELDS_BYTES


@dataclass(frozen=True)
class AudioUpload:
    """A decoded recording and its normalised media type."""

    data: bytes
    media_type: str


def _refuse(code: str) -> CatalogError:
    return CatalogError([Problem(FIELD, code)])


def audio_upload(raw_base64: str | None, raw_media_type: str | None) -> AudioUpload:
    """The decoded upload. Refusals: `audio_required` (nothing sent), `audio_unreadable` (not
    base64), `audio_too_large` (above `AUDIO_MAX_BYTES`), `audio_unsupported` (a media type aiport
    does not take; an empty or generic type is left to aiport's own detection, as `audio/mp4`)."""
    text = (raw_base64 or "").strip()
    if not text:
        raise _refuse("audio_required")
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise _refuse("audio_unreadable") from None
    if not data:
        raise _refuse("audio_required")
    if len(data) > AUDIO_MAX_BYTES:
        raise _refuse("audio_too_large")
    declared = (raw_media_type or "").split(";", 1)[0].strip().lower()
    if declared in UNKNOWN_TYPES:
        return AudioUpload(data, DEFAULT_TYPE)
    media_type = MEDIA_TYPES.get(declared)
    if media_type is None:
        raise _refuse("audio_unsupported")
    return AudioUpload(data, media_type)
