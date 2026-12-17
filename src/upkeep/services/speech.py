"""The speech-to-text port (A2b, D-205): what a transcription returns and the protocol an adapter
implements. No I/O here; `services/aiport.AiportSttClient` is the one adapter, tests pass a fake.
The audio bytes live in memory for the call only: never written, never logged.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Transcript:
    """What the speech-to-text service answered: the text and where it came from."""

    text: str
    profile: str
    engine: str
    language: str | None
    transcription_id: str | None


class SpeechPort(Protocol):
    """What the application needs from a speech-to-text gateway."""

    profile: str

    def transcribe(self, audio: bytes, media_type: str, language: str | None) -> Transcript:
        """Transcribe `audio`, or raise `services.llm.LlmError`."""
        ...
