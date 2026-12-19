"""The speech-to-text port (A2, S1 seam): what aiport reports about its transcription profiles,
and the protocol an adapter implements. No I/O here; `services/aiport` is the one adapter and
tests pass a fake.

`SttPort.transcribe` (S1, D-292) sends one audio file and returns a `Transcript`; every failure is
an `LlmError` whose code is in `LLM_ERROR_CODES` or `STT_ERROR_CODES`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from upkeep.domain import stt as stt_codes
from upkeep.services.llm import LlmPort

STT_ERROR_CODES = (stt_codes.TOO_LARGE, stt_codes.UNSUPPORTED, stt_codes.PROFILE, stt_codes.REJECTED)
"""The transcription-only error codes, beside `llm.LLM_ERROR_CODES`."""


@dataclass(frozen=True)
class Transcript:
    """What aiport heard: the text (empty for silence), the language, its transcription id."""

    text: str
    language: str | None
    transcription_id: str | None


@dataclass(frozen=True)
class SttProfiles:
    """The granted profile names and aiport's limits for an audio file."""

    max_file_bytes: int
    max_audio_seconds: int
    timeout_seconds: int
    media_types: tuple[str, ...]
    profiles: tuple[str, ...]


class SttPort(Protocol):
    """What the application needs from the transcription side of an AI gateway."""

    def stt_profiles(self) -> SttProfiles:
        """The profiles granted to the key, or raise `LlmError`."""
        ...

    def transcribe(
        self, data: bytes, media_type: str, profile: str, language: str | None, timeout_seconds: int
    ) -> Transcript:
        """Transcribe one audio file, or raise `LlmError`. Nothing is kept."""
        ...


class AiportPort(LlmPort, SttPort, Protocol):
    """What the adapter factory returns: text analysis, transcription, and the model list."""

    def models(self) -> tuple[str, ...]:
        """The model aliases granted to the key, or raise `LlmError`."""
        ...
