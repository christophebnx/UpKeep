"""A training session dictated aloud, the pure part (A2b, D-208): the strict answer schema
(Pydantic), the catalog given to the AI, the prompt `session-v1` assembly and the reading of an
answer. The prompt text is package data (`src/upkeep/prompts/session-v1.txt`), read by the service
and passed in; nothing is called or read here. `domain/session_resolution` turns an answer into a draft.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictInt, StrictStr, StringConstraints, model_validator

from upkeep.domain.catalog import EnumValue, sort_key
from upkeep.domain.llm_answers import SYSTEM, USER, Message, Strict, read_answer, retry_request, schema_text
from upkeep.domain.sessions import SessionField

PROMPT_VERSION = "session-v1"
TRANSCRIPT_MAX = 30_000
ITEMS_MAX = 40
SETS_MAX = 50
VALUES_MAX = 20
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
ANSWER_FIELDS: dict[str, str] = {
    "reps": "reps",
    "weight": "weight_g",
    "duration": "duration_s",
    "distance": "distance_m",
}
"""Core quantity → the field name of a dictated set."""
SET_SCOPE, SETTING_SCOPE = "set", "setting"

_Key = Annotated[str, StringConstraints(min_length=1, max_length=60)]
_Said = Annotated[str, StringConstraints(min_length=1, max_length=200)]
_Text = Annotated[StrictStr, StringConstraints(max_length=200)]
_Order = Annotated[StrictInt, Field(ge=0, le=ITEMS_MAX * 2 - 1)]
_Time = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_Day = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class DictatedValue(Strict):
    """A variable of the chosen exercise: its catalog key and a value (integer, boolean or text)."""

    key: _Key
    value: StrictInt | StrictBool | _Text


class DictatedSet(Strict):
    """One set as said: canonical integers (grams, seconds, metres), null for what was not said."""

    type: Literal["warmup", "work", "rm_test"] | None
    reps: Annotated[StrictInt, Field(ge=0, le=1000)] | None
    weight_g: Annotated[StrictInt, Field(ge=0, le=1_000_000)] | None
    duration_s: Annotated[StrictInt, Field(ge=0, le=86_400)] | None
    distance_m: Annotated[StrictInt, Field(ge=0, le=1_000_000)] | None
    measures: Annotated[list[DictatedValue], Field(max_length=VALUES_MAX)]


class DictatedExercise(Strict):
    """An item matched to a catalog exercise by its key."""

    order: _Order
    exercise: Annotated[str, StringConstraints(pattern=r"^e[0-9]{1,12}$")]
    said: _Said
    settings: Annotated[list[DictatedValue], Field(max_length=VALUES_MAX)]
    sets: Annotated[list[DictatedSet], Field(max_length=SETS_MAX)]
    notes: Annotated[str, StringConstraints(max_length=1000)] | None


class UnmatchedItem(Strict):
    """An item said but not found in the catalog: the words and the core values of its sets."""

    order: _Order
    said: _Said
    sets: Annotated[list[DictatedSet], Field(max_length=SETS_MAX)]

    @model_validator(mode="after")
    def _core_only(self) -> UnmatchedItem:
        if any(item.measures for item in self.sets):
            raise ValueError("an unmatched item has no measures")
        return self


class SessionDictation(Strict):
    """What the AI found in the dictation."""

    date: str | None
    start_time: str | None
    duration_s: Annotated[StrictInt, Field(ge=60, le=43_200)] | None
    location: Literal["gym", "home"] | None
    exercises: Annotated[list[DictatedExercise], Field(max_length=ITEMS_MAX)]
    unmatched: Annotated[list[UnmatchedItem], Field(max_length=ITEMS_MAX)]
    notes: Annotated[str, StringConstraints(max_length=2000)] | None

    @model_validator(mode="after")
    def _checked(self) -> SessionDictation:
        if self.date is not None and not (_Day.match(self.date) and _is_day(self.date)):
            raise ValueError("date must be a real YYYY-MM-DD date")
        if self.start_time is not None and not _Time.match(self.start_time):
            raise ValueError("start_time must be HH:MM on 24 hours")
        if len(self.exercises) + len(self.unmatched) > ITEMS_MAX:
            raise ValueError(f"at most {ITEMS_MAX} items in total")
        return self

    @property
    def said_date(self) -> date | None:
        """The dictated day."""
        return date.fromisoformat(self.date) if self.date else None

    @property
    def said_time(self) -> time | None:
        """The dictated start time."""
        return time.fromisoformat(self.start_time) if self.start_time else None


def _is_day(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


# --- the catalog given to the AI


@dataclass(frozen=True)
class CatalogVariable:
    """A variable of a catalog exercise: its key (the variable's code), what the prompt shows and the
    session field (`field`) that validates and displays its values."""

    key: str
    label: str
    kind: str
    scale: int | None
    scope: str
    unit: str | None
    values: tuple[EnumValue, ...]
    field: SessionField


@dataclass(frozen=True)
class CatalogExercise:
    """A live exercise as the AI and the resolution see it: `core` are the session fields of its
    core quantities, `variables` its live variables (set measures and settings)."""

    id: int
    name: str
    aliases: tuple[str, ...]
    category: str
    core: tuple[SessionField, ...]
    variables: tuple[CatalogVariable, ...]

    @property
    def key(self) -> str:
        """The catalog key `e<id>` (a string: never confused with a number)."""
        return f"e{self.id}"

    def variable(self, key: str) -> CatalogVariable | None:
        """The variable with this key, None when the exercise does not link it."""
        return next((v for v in self.variables if v.key == key), None)

    @property
    def set_fields(self) -> tuple[SessionField, ...]:
        """The fields of a set: core quantities then set-scope variables."""
        return (*self.core, *(v.field for v in self.variables if v.scope == SET_SCOPE))

    @property
    def setting_fields(self) -> tuple[SessionField, ...]:
        """The equipment settings."""
        return tuple(v.field for v in self.variables if v.scope == SETTING_SCOPE)


def _variable_json(variable: CatalogVariable) -> dict[str, object]:
    data: dict[str, object] = {
        "key": variable.key,
        "label": variable.label,
        "kind": variable.kind,
        "scope": variable.scope,
    }
    if variable.scale is not None:
        data["scale"] = variable.scale
    if variable.unit:
        data["unit"] = variable.unit
    if variable.values:
        data["values"] = [{"key": v.key, "label": v.label} for v in variable.values]
    return data


def catalog_json(exercises: list[CatalogExercise]) -> str:
    """The catalog as the user message carries it: sorted by name, `e<id>` keys, the core
    quantities as answer field names, live variables and live enum values only."""
    ordered = sorted(exercises, key=lambda e: (sort_key(e.name), e.id))
    items = [
        {
            "key": e.key,
            "name": e.name,
            "aliases": list(e.aliases),
            "category": e.category,
            "core": [ANSWER_FIELDS[f.core_quantity] for f in e.core if f.core_quantity],
            "variables": [_variable_json(v) for v in e.variables],
        }
        for e in ordered
    ]
    return json.dumps({"exercises": items}, ensure_ascii=False)


# --- prompt and answer


def system_prompt(prompt_text: str) -> str:
    """The system message: the prompt file with `{schema}` replaced by the generated schema."""
    return prompt_text.replace("{schema}", schema_text(SessionDictation))


def user_message(catalog_text: str, transcript: str, recorded_at: datetime) -> str:
    """The user message: recording date, weekday and time, the catalog and the transcript."""
    weekday = WEEKDAYS[recorded_at.weekday()]
    return (
        f"Recording date: {recorded_at:%Y-%m-%d} ({weekday}), local time {recorded_at:%H:%M}\n"
        f"Catalog:\n<<<\n{catalog_text}\n>>>\n"
        f"Transcript:\n<<<\n{transcript}\n>>>"
    )


def extraction_messages(
    prompt_text: str, catalog: list[CatalogExercise], transcript: str, recorded_at_local: datetime
) -> list[Message]:
    """The two messages that ask for the extraction of `transcript`."""
    user = user_message(catalog_json(catalog), transcript, recorded_at_local)
    return [(SYSTEM, system_prompt(prompt_text)), (USER, user)]


def retry_messages(messages: list[Message], bad_output: str, problem: str) -> list[Message]:
    """The request, the unusable answer and the request to fix it."""
    return retry_request(messages, bad_output, problem)


def read_dictation(output: str) -> SessionDictation:
    """The validated dictation of the AI's `output`, else `AnswerError`."""
    return read_answer(SessionDictation, output)
