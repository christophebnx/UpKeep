"""Text meal parsing, the pure part (A1, D-160, D-163, D-165): the extraction and estimate schemas
(Pydantic), the English prompts and their versions, the reading of an answer, and the capture form
rules. No call is made here: `services/meal_text` talks to the AI through `services/llm`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import time
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from upkeep.domain import units
from upkeep.domain.catalog import Problem, choice_input, date_input, raise_if, text_input
from upkeep.domain.errors import DomainError
from upkeep.domain.vocabulary import FOOD_STATES, MEALS

PROMPT_VERSION = "meal-v1"
ESTIMATE_PROMPT_VERSION = "estimate-v1"
TEXT_MAX = 2000
PROBLEM_MAX = 500
PROBLEM_ERRORS = 3
ITEMS_MAX = 30
PARTS_MAX = 12
SYSTEM, USER, ASSISTANT = "system", "user", "assistant"
MASS_UNITS = {"g": 1, "kg": 1000}
VOLUME_UNITS = {"ml": 1, "cl": 10, "l": 1000}

_Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
_Unit = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
_FENCE = re.compile(r"^```[A-Za-z]*\s*\n?(.*?)\n?```$", re.DOTALL)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ExtractedPart(_Strict):
    """A component of a composite dish, as the text says it."""

    name: _Name
    quantity: Annotated[float, Field(gt=0, le=10_000)] | None
    unit: _Unit | None


class ExtractedItem(ExtractedPart):
    """A food of the meal; `parts` only for a composite dish."""

    parts: Annotated[list[ExtractedPart], Field(min_length=1, max_length=PARTS_MAX)] | None = None


class MealExtraction(_Strict):
    """What the AI found in the text, in text order."""

    items: Annotated[list[ExtractedItem], Field(max_length=ITEMS_MAX)]


class NutrientEstimate(_Strict):
    """An estimate of one food, per 100 g (D-165)."""

    state: str | None
    energy_kcal: Annotated[int, Field(ge=0, le=900)]
    protein_g: Annotated[float, Field(ge=0, le=100)] | None
    carbohydrate_g: Annotated[float, Field(ge=0, le=100)] | None
    sugars_g: Annotated[float, Field(ge=0, le=100)] | None
    fat_g: Annotated[float, Field(ge=0, le=100)] | None
    saturated_fat_g: Annotated[float, Field(ge=0, le=100)] | None
    fibre_g: Annotated[float, Field(ge=0, le=100)] | None
    salt_g: Annotated[float, Field(ge=0, le=100)] | None


class AnswerError(DomainError):
    """The AI's answer cannot be used; `problem` is a short English summary for the retry."""

    def __init__(self, problem: str) -> None:
        super().__init__(problem)
        self.problem = problem


Message = tuple[str, str]


def _schema_text(model: type[BaseModel]) -> str:
    return json.dumps(model.model_json_schema(), sort_keys=True, ensure_ascii=False)


def system_prompt() -> str:
    """The system message of `PROMPT_VERSION`: the generated schema and the rules."""
    return (
        "You split a meal description into the foods eaten.\n"
        "Answer with one JSON object only: no prose, no code fence.\n"
        f"The JSON Schema of the object:\n{_schema_text(MealExtraction)}\n"
        "Rules:\n"
        "- Keep each name in the language and words of the text, singular, without a brand unless written.\n"
        "- Never give calories, nutrients or any nutritional value.\n"
        '- Give `quantity` and `unit` as stated. A mass or volume unit is its symbol: "g", "kg", "ml", '
        '"cl", "l". A count without unit ("two eggs") gives quantity 2 and unit null.\n'
        "- When the text gives no quantity, `quantity` is null: do not invent one for a top-level item.\n"
        '- A composite dish ("pasta bolognese plate") is one item with its name and stated quantity, '
        "plus `parts` listing its main ingredients with an estimated quantity in grams for the stated "
        "serving.\n"
        "- Drinks count as items. Ignore anything that is not food.\n"
        "Examples:\n"
        'Text: "two eggs and 200 g of rice" -> {"items": [{"name": "egg", "quantity": 2, "unit": null}, '
        '{"name": "rice", "quantity": 200, "unit": "g"}]}\n'
        'Text: "a bowl of soup" -> {"items": [{"name": "soup", "quantity": 1, "unit": "bowl"}]}'
    )


def _user_message(text: str) -> str:
    return f"Meal description:\n<<<\n{text}\n>>>"


def extraction_messages(text: str) -> list[Message]:
    """The two messages that ask for the extraction of `text` (verbatim between delimiters)."""
    return [(SYSTEM, system_prompt()), (USER, _user_message(text))]


def retry_request(messages: list[Message], bad_output: str, problem: str) -> list[Message]:
    """`messages` (the first request), the unusable answer (left out when blank: aiport refuses a
    blank message) and the request to fix it: the one retry builder of every prompt."""
    retry = list(messages)
    if bad_output.strip():
        retry.append((ASSISTANT, bad_output))
    retry.append(
        (
            USER,
            f"Your previous answer could not be used: {problem}. "
            "Reply again with only one JSON object that follows the schema.",
        )
    )
    return retry


def retry_messages(text: str, bad_output: str, problem: str) -> list[Message]:
    """The extraction request, the unusable answer and the request to fix it."""
    return retry_request(extraction_messages(text), bad_output, problem)


def _json_of(output: str) -> object:
    body = output.strip()
    fenced = _FENCE.match(body)
    if fenced:
        body = fenced.group(1).strip()
    try:
        return json.loads(body)
    except json.JSONDecodeError as error:
        raise AnswerError(f"not valid JSON ({error.msg})") from None


def _read[M: BaseModel](model: type[M], output: str) -> M:
    data = _json_of(output)
    try:
        return model.model_validate(data)
    except ValidationError as error:
        parts = [
            f"{'.'.join(str(p) for p in e['loc']) or 'root'}: {e['msg']}"
            for e in error.errors()[:PROBLEM_ERRORS]
        ]
        raise AnswerError("; ".join(parts)[:PROBLEM_MAX]) from None


def read_extraction(output: str) -> MealExtraction:
    """The validated extraction of the AI's `output`, else `AnswerError`."""
    return _read(MealExtraction, output)


def estimate_system_prompt() -> str:
    """The system message of `ESTIMATE_PROMPT_VERSION`."""
    return (
        "You estimate the nutrients of one food, per 100 g.\n"
        "Answer with one JSON object only: no prose, no code fence.\n"
        f"The JSON Schema of the object:\n{_schema_text(NutrientEstimate)}\n"
        "Rules: `state` is one of "
        f"{', '.join(FOOD_STATES)} or null; energy in kcal; masses in grams; null when unknown."
    )


def estimate_messages(name: str) -> list[Message]:
    """The two messages that ask for the estimate of the food `name`."""
    return [(SYSTEM, estimate_system_prompt()), (USER, f"Food:\n<<<\n{name}\n>>>")]


def read_estimate(output: str) -> NutrientEstimate:
    """The validated estimate of the AI's `output`, else `AnswerError`."""
    estimate = _read(NutrientEstimate, output)
    if estimate.state is not None and estimate.state not in FOOD_STATES:
        raise AnswerError("state: unknown state")
    return estimate


_ESTIMATE_KEYS = {
    "protein_g": "protein",
    "carbohydrate_g": "carbohydrate",
    "sugars_g": "sugars",
    "fat_g": "fat",
    "saturated_fat_g": "saturated_fat",
    "fibre_g": "fibre",
    "salt_g": "salt",
}


def estimate_form_texts(estimate: NutrientEstimate) -> dict[str, str | None]:
    """The estimate as the N1 food form texts (display units; unknown → None)."""
    texts: dict[str, str | None] = {
        "state": estimate.state,
        "energy": units.input_text(units.ENERGY, estimate.energy_kcal),
    }
    for field_name, key in _ESTIMATE_KEYS.items():
        grams = getattr(estimate, field_name)
        texts[key] = None if grams is None else units.input_text(units.NUTRIENT, round(grams * 1000))
    return texts


@dataclass(frozen=True)
class CaptureDraft:
    """A validated capture form."""

    text: str
    local_date: str
    meal: str


def capture_draft(
    raw_text: str | None, raw_date: str | None, raw_meal: str | None, today: str
) -> CaptureDraft:
    """Validate the capture form: text 1 to 2 000 characters, a date not in the future, a meal."""
    problems: list[Problem] = []
    text = text_input(problems, "text", raw_text, TEXT_MAX, required=True)
    renamed = {"required": "text_required", "too_long": "text_too_long"}
    problems = [Problem(p.field, renamed.get(p.code, p.code), p.params) for p in problems]
    local_date = date_input(problems, "local_date", raw_date, today)
    meal = choice_input(problems, "meal", raw_meal, MEALS)
    raise_if(problems)
    assert text is not None and local_date is not None and meal is not None
    return CaptureDraft(text, local_date, meal)


def default_meal(at: time) -> str:
    """The meal preselected at a local time (D-166): before 10:30 breakfast, 15:00 lunch, 18:00 snack."""
    if at < time(10, 30):
        return "breakfast"
    if at < time(15, 0):
        return "lunch"
    if at < time(18, 0):
        return "snack"
    return "dinner"
