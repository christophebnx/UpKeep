"""A scripted AI port for tests (A1): answers are queued, calls are recorded, nothing leaves."""

from __future__ import annotations

from collections.abc import Sequence

from upkeep.services.llm import LlmAnswer, LlmError, LlmMessage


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
