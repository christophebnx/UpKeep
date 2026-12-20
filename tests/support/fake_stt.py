"""A scripted speech-to-text port for tests (V2): transcripts are queued, each clip's size and media
type is recorded (never its bytes), nothing leaves."""

from __future__ import annotations

from upkeep.services.llm import AudioClip, LlmError, Transcript


class FakeStt:
    """Returns the queued transcripts in order (a `LlmError` instance is raised instead); the last
    queued item repeats once the queue holds one."""

    def __init__(self, *answers: str | LlmError, profile: str = "fake-stt") -> None:
        self.stt_profile = profile
        self.calls: list[tuple[int, str]] = []
        self._answers = list(answers)

    def script(self, *answers: str | LlmError) -> None:
        """Replace the queue."""
        self._answers = list(answers)

    def transcribe(self, clip: AudioClip) -> Transcript:
        """Record the clip's size and media type, then answer the next queued item."""
        self.calls.append((len(clip.data), clip.media_type))
        if not self._answers:
            raise AssertionError("FakeStt has no scripted answer")
        answer = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        if isinstance(answer, LlmError):
            raise answer
        return Transcript(answer, self.stt_profile, "fake", "fr", f"stt-{len(self.calls)}")
