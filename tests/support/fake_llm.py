"""A scripted AI port for tests (A1): answers are queued, calls are recorded, nothing leaves."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

from upkeep.services.llm import LlmAnswer, LlmError, LlmMessage

_SEGMENT = re.compile(
    r"^(?P<name>.+?)\s+(?P<count>\d+)\s+(?:séries?\s+de|fois)\s+(?P<reps>\d+)"
    r"(?:\s+à\s+(?P<kg>\d+(?:[.,]\d+)?)\s*kg)?$"
)


def session_report_answer(text: str) -> str:
    """The JSON answer a good model gives for a dictated report such as « développé couché 3 séries
    de 8 à 80 kg, puis tractions 3 fois 10 » (segments split on « puis » and commas)."""
    exercises = []
    for part in re.split(r",?\s*puis\s+|,\s*", text.strip().rstrip(".")):
        found = _SEGMENT.match(part.strip())
        if found is None:
            continue
        line: dict[str, object] = {"count": int(found["count"]), "reps": int(found["reps"])}
        if found["kg"]:
            line["weight_kg"] = float(found["kg"].replace(",", "."))
        exercises.append({"name": found["name"], "sets": [line]})
    return json.dumps({"exercises": exercises}, ensure_ascii=False)


def _auto_answer(messages: Sequence[LlmMessage]) -> str:
    """With nothing scripted, a session report is read by `session_report_answer`."""
    last = messages[-1].content
    marker = "Session report:\n<<<\n"
    if marker not in last:
        raise AssertionError("FakeLlm has no scripted answer")
    return session_report_answer(last.split(marker, 1)[1].rsplit("\n>>>", 1)[0])


class FakeLlm:
    """Returns the queued outputs in order (a `LlmError` instance is raised instead); the last
    queued answer repeats once the queue holds one item. With nothing queued, a session report
    text gets the answer a good model would give (`session_report_answer`)."""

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
        if not self._answers:
            answer: str | LlmError = _auto_answer(messages)
        else:
            answer = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        if isinstance(answer, LlmError):
            raise answer
        return LlmAnswer(answer, self.model, f"run-{len(self.calls)}", self._truncated)
