"""Rules of a voice memo upload (S1, D-290 to D-293): media types and aliases, size, the page's
`accept` hint and the merge of a transcript into the text field. Pure: no I/O, nothing stored.
"""

from __future__ import annotations

from collections.abc import Collection

FILE_MAX_BYTES = 25 * 1024 * 1024
"""Upkeep's own upper bound of an audio file (aiport's default limit)."""
OCTET_STREAM = "application/octet-stream"
DEFAULT_MEDIA_TYPES = (
    "audio/flac",
    "audio/mpeg",
    "audio/mp4",
    "audio/ogg",
    "audio/wav",
    "audio/webm",
)
MEDIA_TYPE_ALIASES = {
    "audio/x-m4a": "audio/mp4",
    "audio/m4a": "audio/mp4",
    "audio/mp3": "audio/mpeg",
    "audio/x-wav": "audio/wav",
    "audio/wave": "audio/wav",
    "audio/x-flac": "audio/flac",
}
EXTENSION_TYPES = {
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".webm": "audio/webm",
    ".flac": "audio/flac",
}
NO_FILE = "stt_no_file"
TOO_LARGE = "stt_too_large"
UNSUPPORTED = "stt_unsupported"
PROFILE = "stt_profile"
REJECTED = "stt_rejected"


def _normalised(media_type: str) -> str:
    """A type without parameters, lower-cased, alias-normalised."""
    base = media_type.split(";", 1)[0].strip().lower()
    return MEDIA_TYPE_ALIASES.get(base, base)


def media_type(content_type: str | None, file_name: str | None) -> str:
    """The media type to forward: the part's own type, else the type of the file name's extension,
    else `application/octet-stream`. The file name is used for this only."""
    found = _normalised(content_type or "")
    if found and found != OCTET_STREAM:
        return found
    name = (file_name or "").lower()
    dot = name.rfind(".")
    return EXTENSION_TYPES.get(name[dot:], OCTET_STREAM) if dot >= 0 else OCTET_STREAM


def effective_max_bytes(aiport_max: int) -> int:
    """The size limit in force: aiport's, never above Upkeep's own bound."""
    return min(aiport_max, FILE_MAX_BYTES)


def upload_problem(
    size: int,
    kind: str,
    max_bytes: int,
    media_types: Collection[str],
    profile: str,
    profiles: Collection[str],
) -> str | None:
    """The first problem of an upload (a code), or None: empty, too large, a known type that
    aiport does not accept (`application/octet-stream` passes: aiport sniffs it), profile not granted."""
    if size <= 0:
        return NO_FILE
    if size > max_bytes:
        return TOO_LARGE
    accepted = {_normalised(item) for item in media_types}
    if kind != OCTET_STREAM and kind not in accepted:
        return UNSUPPORTED
    if profile not in profiles:
        return PROFILE
    return None


def accept_attribute(media_types: Collection[str]) -> str:
    """The `accept` value of the file input: types, their aliases and extensions, sorted (a hint)."""
    kinds = {_normalised(item) for item in media_types}
    hints = set(kinds)
    hints.update(alias for alias, target in MEDIA_TYPE_ALIASES.items() if target in kinds)
    hints.update(ext for ext, target in EXTENSION_TYPES.items() if target in kinds)
    return ",".join(sorted(hints))


def appended(existing: str, transcript: str) -> str:
    """The text field after a transcription: the transcript alone, or after the existing text."""
    added = transcript.strip()
    if not existing.strip():
        return added
    return existing.rstrip() + "\n" + added
