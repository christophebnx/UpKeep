"""A scripted AI port for tests (A1): answers are queued, calls are recorded, nothing leaves."""

from __future__ import annotations

from collections.abc import Sequence

from upkeep.domain.ai_connection import AiConnection
from upkeep.services.ai_connection import AiClients, ProbeFactory, default_probe
from upkeep.services.llm import LlmAnswer, LlmError, LlmMessage
from upkeep.services.speech import Transcript

FAKE_URL = "http://aiport.test"


class FakeLlm:
    """Returns the queued outputs in order (a `LlmError` instance is raised instead); the last
    queued answer repeats once the queue holds one item."""

    def __init__(self, *answers: str | LlmError, model: str = "fake", truncated: bool = False) -> None:
        self.model = model
        self.calls: list[list[LlmMessage]] = []
        self._answers = list(answers)
        self._truncated = truncated

    def script(self, *answers: str | LlmError) -> None:
        """Replace the queue."""
        self._answers = list(answers)

    def push(self, *answers: str | LlmError) -> None:
        """Queue more answers."""
        self._answers.extend(answers)

    def run(self, messages: Sequence[LlmMessage]) -> LlmAnswer:
        self.calls.append(list(messages))
        answer = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        if isinstance(answer, LlmError):
            raise answer
        return LlmAnswer(answer, self.model, f"run-{len(self.calls)}", self._truncated)


class FakeSpeech:
    """A scripted speech-to-text port (A2b): returns the queued transcripts (a `LlmError` instance
    is raised instead; the last one repeats) and records the call (size and type, never kept)."""

    def __init__(self, *answers: str | LlmError, profile: str = "dictation") -> None:
        self.profile = profile
        self.calls: list[tuple[int, str, str | None]] = []
        self._answers = list(answers) or [""]

    def script(self, *answers: str | LlmError) -> None:
        """Replace the queue."""
        self._answers = list(answers)

    def transcribe(self, audio: bytes, media_type: str, language: str | None) -> Transcript:
        self.calls.append((len(audio), media_type, language))
        answer = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        if isinstance(answer, LlmError):
            raise answer
        return Transcript(answer, self.profile, "fake@1/tiny", language or "fr", f"stt-{len(self.calls)}")


class StaticGateway:
    """A gateway that always answers with one fake client (A2a): `create_app(..., ai=StaticGateway(llm))`."""

    def __init__(
        self,
        llm: FakeLlm | None = None,
        stt: FakeSpeech | None = None,
        connection: AiConnection | None = None,
        probe_factory: ProbeFactory | None = None,
    ) -> None:
        self.file_connection: AiConnection | None = connection
        self.probe_factory: ProbeFactory = probe_factory or default_probe
        self._clients = AiClients(
            llm or FakeLlm("{}"),
            connection or AiConnection(FAKE_URL, "fake", 60, "k", "dictation" if stt else None),
            stt,
        )
        self.reloads: list[int] = []

    def clients(self, user_id: int) -> AiClients | None:
        del user_id
        return self._clients

    def reload(self, user_id: int) -> None:
        self.reloads.append(user_id)
