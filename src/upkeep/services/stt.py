"""The speech-to-text port (A2, S1 seam): what aiport reports about its transcription profiles,
and the protocol an adapter implements. No I/O here; `services/aiport` is the one adapter and
tests pass a fake.

S1 must add: `SttPort.transcribe` and its adapter in `services/aiport.py` (the multipart
`POST /api/stt` call, the timeout from `SttProfiles.timeout_seconds` (aiport's
`limits.timeout_seconds`, not the LLM timeout of the settings), the mapping of 413 / 415 and
the `stt_*` error codes to `LlmError` codes).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from upkeep.services.llm import LlmPort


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


class AiportPort(LlmPort, SttPort, Protocol):
    """What the adapter factory returns: text analysis, transcription, and the model list."""

    def models(self) -> tuple[str, ...]:
        """The model aliases granted to the key, or raise `LlmError`."""
        ...
