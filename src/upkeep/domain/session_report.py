"""Session reports, the pure part (V1, D-212): the schema the AI answers with (Pydantic), the English
prompt `session-v1`, the reading of an answer and the capture form rules. No call is made here:
`services/session_text` talks to the AI through `services/llm`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from upkeep.domain.ai_answer import (
    AUDIO_MAX_BYTES,
    SYSTEM,
    USER,
    Message,
    Strict,
    captured_text,
    read_model,
    schema_text,
)
from upkeep.domain.catalog import Problem, date_input, raise_if

PROMPT_VERSION = "session-v1"
REPORT_TEXT_MAX = 6000
"""The longest session report, typed or transcribed (D-256)."""
EXERCISES_MAX = 20
LINES_MAX = 20
COUNT_MAX = 20
SETS_PER_EXERCISE_MAX = 99
SETS_MAX = 100

_Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class ReportedSets(Strict):
    """One line of identical sets, as the text says it."""

    count: Annotated[int, Field(ge=1, le=COUNT_MAX)] = 1
    type: Literal["work", "warmup"] | None = None
    reps: Annotated[int, Field(ge=1, le=1000)] | None = None
    weight_kg: Annotated[float, Field(gt=0, le=1000)] | None = None
    duration_s: Annotated[int, Field(ge=1, le=86_400)] | None = None
    distance_m: Annotated[int, Field(ge=1, le=1_000_000)] | None = None


class ReportedExercise(Strict):
    """An exercise of the report with its sets, in text order."""

    name: _Name
    sets: Annotated[list[ReportedSets], Field(min_length=1, max_length=LINES_MAX)]

    @property
    def set_count(self) -> int:
        """The number of sets once every line is expanded by its `count`."""
        return sum(line.count for line in self.sets)


class SessionReport(Strict):
    """What the AI found in the text, in text order."""

    exercises: Annotated[list[ReportedExercise], Field(max_length=EXERCISES_MAX)]

    @model_validator(mode="after")
    def _totals(self) -> Self:
        counts = [exercise.set_count for exercise in self.exercises]
        if any(count > SETS_PER_EXERCISE_MAX for count in counts):
            raise ValueError(f"more than {SETS_PER_EXERCISE_MAX} sets for one exercise")
        if sum(counts) > SETS_MAX:
            raise ValueError(f"more than {SETS_MAX} sets in the report")
        return self


def system_prompt() -> str:
    """The system message of `PROMPT_VERSION`: the generated schema and the rules."""
    return (
        "You split a training session report into exercises and their sets.\n"
        "Answer with one JSON object only: no prose, no code fence.\n"
        f"The JSON Schema of the object:\n{schema_text(SessionReport)}\n"
        "Rules:\n"
        "- Keep each exercise name in the language and words of the text.\n"
        "- Give one `sets` line per group of identical sets, with `count`: "
        '"3 sets of 8 at 80 kg" is count 3, reps 8, weight_kg 80; "3 times 10" is count 3, reps 10.\n'
        '- A pyramid ("8, 6, 4 at 80, 85, 90") is one line per set.\n'
        '- `weight_kg` is the load lifted, in kilograms (convert grams, "500 g" is 0.5). For a bodyweight '
        "exercise give only an added load, never the person's body weight.\n"
        '- Durations are in seconds ("1 min 30" is 90). Distances are in metres ("5 km" is 5000).\n'
        '- `type` is "warmup" only when the text says so, else null.\n'
        "- Never invent a value the text does not give: use null. Ignore anything that is not training.\n"
        "Examples:\n"
        'Text: "bench press 3 sets of 8 at 80 kg, then pull-ups 3 times 10" -> {"exercises": ['
        '{"name": "bench press", "sets": [{"count": 3, "reps": 8, "weight_kg": 80}]}, '
        '{"name": "pull-ups", "sets": [{"count": 3, "reps": 10}]}]}\n'
        'Text: "rowing 5 km in 20 minutes" -> {"exercises": [{"name": "rowing", "sets": '
        '[{"count": 1, "duration_s": 1200, "distance_m": 5000}]}]}'
    )


def report_messages(text: str) -> list[Message]:
    """The two messages that ask for the report of `text` (verbatim between delimiters)."""
    return [(SYSTEM, system_prompt()), (USER, f"Session report:\n<<<\n{text}\n>>>")]


def read_report(output: str) -> SessionReport:
    """The validated report of the AI's `output`, else `AnswerError`."""
    return read_model(SessionReport, output)


@dataclass(frozen=True)
class ReportCapture:
    """A validated capture form."""

    text: str
    local_date: str


def capture_draft(raw_text: str | None, raw_date: str | None, today: str) -> ReportCapture:
    """Validate the capture form: text 1 to `REPORT_TEXT_MAX` characters, a date not in the future."""
    problems: list[Problem] = []
    text = captured_text(problems, raw_text, REPORT_TEXT_MAX, "report_too_long")
    local_date = date_input(problems, "local_date", raw_date, today)
    raise_if(problems)
    assert text is not None and local_date is not None
    return ReportCapture(text, local_date)


@dataclass(frozen=True)
class AudioCapture:
    """A validated audio upload form: the media type to forward and the day."""

    media_type: str
    local_date: str


def capture_audio(media_type: str | None, size: int, raw_date: str | None, today: str) -> AudioCapture:
    """Validate the audio form before any call: a non-empty file of at most `AUDIO_MAX_BYTES`, typed
    `audio/*` or `application/octet-stream` (empty reads as octet-stream), a date not in the future."""
    problems: list[Problem] = []
    kind = (media_type or "").split(";")[0].strip().lower() or "application/octet-stream"
    if size <= 0:
        problems.append(Problem("audio", "audio_required"))
    elif size > AUDIO_MAX_BYTES:
        problems.append(Problem("audio", "audio_too_large"))
    elif not (kind.startswith("audio/") or kind == "application/octet-stream"):
        problems.append(Problem("audio", "audio_unsupported"))
    local_date = date_input(problems, "local_date", raw_date, today)
    raise_if(problems)
    assert local_date is not None
    return AudioCapture(kind, local_date)
