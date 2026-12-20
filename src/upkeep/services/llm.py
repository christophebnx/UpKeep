"""The AI port (A1, D-162): the messages sent, the answer read, the error codes, and the protocol
an adapter implements. No I/O here; `services/aiport` is the one adapter, tests pass a fake.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

LLM_ERROR_CODES: tuple[str, ...] = (
    "ai_unreachable",
    "ai_timeout",
    "ai_auth",
    "ai_config",
    "ai_busy",
    "ai_unavailable",
    "ai_refused",
    "ai_failed",
)

STT_ERROR_CODES: tuple[str, ...] = (*LLM_ERROR_CODES, "audio_too_large", "audio_unsupported")


@dataclass(frozen=True)
class LlmMessage:
    """One message: role `system`, `user` or `assistant`."""

    role: str
    content: str


@dataclass(frozen=True)
class LlmAnswer:
    """What the AI answered: its text, the model alias used, the run id, and whether it was cut."""

    output: str
    model: str
    run_id: str | None
    truncated: bool


class LlmError(Exception):
    """A call failed; `code` is one of `LLM_ERROR_CODES`, `upstream_code` the gateway's own code.
    Never carries the key or the text sent."""

    def __init__(self, code: str, upstream_code: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.upstream_code = upstream_code


class LlmPort(Protocol):
    """What the application needs from an AI gateway."""

    model: str

    def run(self, messages: Sequence[LlmMessage]) -> LlmAnswer:
        """Send `messages`, return the answer, or raise `LlmError`."""
        ...


@dataclass(frozen=True)
class AudioClip:
    """An audio file held in memory for one request (D-252); its bytes never show in `repr`."""

    data: bytes = field(repr=False)
    media_type: str


@dataclass(frozen=True)
class Transcript:
    """What the speech-to-text returned: the text, the profile and engine, the language, the id."""

    text: str
    profile: str
    engine: str
    language: str | None
    stt_id: str | None


class SttPort(Protocol):
    """What the application needs from a speech-to-text gateway (D-253)."""

    stt_profile: str | None

    def transcribe(self, clip: AudioClip) -> Transcript:
        """Transcribe `clip`, or raise `LlmError` (codes of `STT_ERROR_CODES`)."""
        ...
