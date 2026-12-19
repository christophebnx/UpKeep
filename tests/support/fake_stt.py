"""A scripted aiport adapter with a transcription side for tests (S1): no network, calls recorded."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from upkeep.services.llm import LlmAnswer, LlmError, LlmMessage, LlmPort
from upkeep.services.stt import SttProfiles, Transcript

AUDIO_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "audio" / "memo.m4a"
LIMITS = SttProfiles(25 * 1024 * 1024, 3600, 300, ("audio/mp4", "audio/mpeg", "audio/wav"), ("stt-fr",))


class FakeAiport:
    """`LlmPort` and `SttPort` in one: `transcript` (or an `LlmError`) answers `transcribe`."""

    def __init__(
        self,
        transcript: str | LlmError = "bonjour le monde",
        limits: SttProfiles = LIMITS,
        model: str = "fast",
        llm: LlmPort | None = None,
    ) -> None:
        self.model = model
        self.llm = llm
        self.transcript = transcript
        self.limits = limits
        self.limits_calls = 0
        self.transcriptions: list[tuple[int, str, str, str | None, int]] = []

    def run(self, messages: Sequence[LlmMessage]) -> LlmAnswer:
        if self.llm is not None:
            return self.llm.run(messages)
        raise LlmError("ai_failed")

    def models(self) -> tuple[str, ...]:
        return (self.model,)

    def stt_profiles(self) -> SttProfiles:
        self.limits_calls += 1
        return self.limits

    def transcribe(
        self, data: bytes, media_type: str, profile: str, language: str | None, timeout_seconds: int
    ) -> Transcript:
        self.transcriptions.append((len(data), media_type, profile, language, timeout_seconds))
        if isinstance(self.transcript, LlmError):
            raise self.transcript
        return Transcript(self.transcript, language, f"tr-{len(self.transcriptions)}")
