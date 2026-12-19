"""Transcription of a voice memo (S1, D-291, D-293): the checks, the aiport call, nothing stored.

No database, no transaction, nothing written: the audio lives in memory for the call and is never
logged. Every refusal is a `TranscriptionError` whose code is the message key suffix
`ai_input.error.<code>`.
"""

from __future__ import annotations

from dataclasses import dataclass

from upkeep.domain import stt as rules
from upkeep.services.aiport_settings import AiportRuntime
from upkeep.services.llm import LlmError
from upkeep.services.stt import STT_ERROR_CODES, SttProfiles, Transcript

NOT_CONFIGURED = "stt_not_configured"
EMPTY = "stt_empty"
LIMIT_CODES = frozenset(STT_ERROR_CODES)
"""The failures after which the cached limits may be stale."""


@dataclass(frozen=True)
class VoiceMemo:
    """An uploaded audio file as received; its `repr` shows the size only."""

    data: bytes
    content_type: str | None
    file_name: str | None

    def __repr__(self) -> str:
        return f"VoiceMemo(size={len(self.data)})"


class TranscriptionError(Exception):
    """A refused or failed transcription; `max_bytes` is set when the limit is known."""

    def __init__(self, code: str, max_bytes: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.max_bytes = max_bytes


def limits(runtime: AiportRuntime, user_id: int) -> SttProfiles | None:
    """The cached limits for page rendering; None when they cannot be read."""
    try:
        return runtime.stt_limits(user_id)
    except LlmError:
        return None


def transcribe(runtime: AiportRuntime, user_id: int, memo: VoiceMemo) -> Transcript:
    """Check the memo against the limits, forward it to aiport, return its transcript."""
    settings = runtime.stt(user_id)
    if settings is None:
        raise TranscriptionError(NOT_CONFIGURED)
    try:
        found = runtime.stt_limits(user_id)
    except LlmError as error:
        raise TranscriptionError(error.code) from None
    kind = rules.media_type(memo.content_type, memo.file_name)
    max_bytes = rules.effective_max_bytes(found.max_file_bytes)
    problem = rules.upload_problem(
        len(memo.data), kind, max_bytes, found.media_types, settings.profile, found.profiles
    )
    if problem is not None:
        raise TranscriptionError(problem, max_bytes)
    try:
        transcript = settings.client.transcribe(
            memo.data, kind, settings.profile, settings.language, found.timeout_seconds
        )
    except LlmError as error:
        if error.code in LIMIT_CODES:
            runtime.forget_stt_limits(user_id)
        raise TranscriptionError(error.code, max_bytes) from None
    if not transcript.text.strip():
        raise TranscriptionError(EMPTY, max_bytes)
    return transcript
