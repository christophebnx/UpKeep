"""Canonical integers ↔ user text (D-020, D-055). Storage stays in grams, seconds, metres and
scaled integers; display and input use French conventions (decimal comma).

No unit symbol and no French word here: a unit is a catalog key (`unit.kg`, `unit.km`, `unit.m`)
rendered by `web/`. L4 reuses `parse` and `format` for steppers and set display.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from upkeep.domain.errors import DomainError

INT = "int"
DECIMAL = "decimal"
WEIGHT = "weight"
DURATION = "duration"
DISTANCE = "distance"
NUMERIC_KINDS: tuple[str, ...] = (INT, DECIMAL, WEIGHT, DURATION, DISTANCE)
"""Kinds whose values are canonical integers typed as numbers (variable types and core quantities)."""
PACE = "pace"
SPEED = "speed"
DENSITY = "density"
"""Display kinds of computed values (L5): seconds per km, metres per hour, reps per hour. `PACE`
is also typed (a goal target, C1): m:ss per km, read like a duration."""
PERCENT = "percent"
LENGTH = "length"
ENERGY = "energy"
NUTRIENT = "nutrient"
"""Kinds of the metric catalogue (C1, D-101): tenths of a percent, millimetres (typed in cm),
whole kcal, milligrams (typed in g)."""
GRAMS = "grams"
"""Whole grams of food typed and shown in g (N1, D-122): a portion, later a logged quantity.
`WEIGHT` is grams shown in kg and `NUTRIENT` is mg, so neither fits."""

MAX_VALUE = 10**9
WEIGHT_DECIMALS = 3
DISTANCE_DECIMALS = 3
KILO = 1000
PERCENT_DECIMALS = 1
LENGTH_DECIMALS = 1
NUTRIENT_DECIMALS = 3

UNIT_KG = "unit.kg"
UNIT_KM = "unit.km"
UNIT_M = "unit.m"
UNIT_DURATION = "unit.duration"
UNIT_PACE = "unit.pace"
UNIT_SPEED = "unit.speed"
UNIT_DENSITY = "unit.density"
UNIT_PERCENT = "unit.percent"
"""Keys of computed values: texts holding the number (« {value} /km », « {value} % »), not unit words."""
UNIT_CM = "unit.cm"
UNIT_KCAL = "unit.kcal"
UNIT_G = "unit.g"

THOUSANDS_SEPARATOR = "\u202f"
DECIMAL_MARK = ","
MINUS_SIGN = "\u2212"
GROUP_INPUT_SEPARATORS: tuple[str, ...] = (" ", "\u00a0", "\u202f")
"""Narrow no-break space written between thousands (D-200), the decimal comma, the minus sign
written before a negative number (U+2212, D-390), and the separators a typed or pasted number
may carry (U+0020, U+00A0, U+202F)."""

_SEPARATOR_CLASS = "[" + "".join(re.escape(sep) for sep in GROUP_INPUT_SEPARATORS) + "]"
_PLAIN_NUMBER = re.compile(r"([-+\u2212]?)(\d+)(,\d+)?", re.ASCII)
_GROUPED_RUN = re.compile(
    r"(?<![\d,.])\d{1,3}(?:" + _SEPARATOR_CLASS + r"\d{3})+(?!\d)",
    re.ASCII,
)
_NUMBER = re.compile(r"(\d*)(?:[.,](\d*))?", re.ASCII)
_DISTANCE = re.compile(r"(.*?)\s*(km|m)?", re.IGNORECASE | re.DOTALL)
_DIGITS = re.compile(r"\d+", re.ASCII)
_TWO_DIGITS = re.compile(r"\d{2}", re.ASCII)


class UnitError(DomainError):
    """A typed value could not be read; `code` is stable (`not_a_number`, `too_many_decimals`,
    `negative`, `too_large`, `bad_duration`)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Display:
    """A value as shown: its number text and the catalog key of its unit (None when it has none)."""

    number_text: str
    unit_key: str | None


def kind_of_quantity(core_quantity: str) -> str:
    """Value kind of a core quantity: `reps` is an `int`, the others share their name."""
    return INT if core_quantity == "reps" else core_quantity


def input_unit_key(kind: str) -> str | None:
    """Unit key shown in an input label: kg, km, m:ss; None for kinds with a free or no unit."""
    return {
        WEIGHT: UNIT_KG,
        DISTANCE: UNIT_KM,
        DURATION: UNIT_DURATION,
        PACE: UNIT_DURATION,
        LENGTH: UNIT_CM,
        ENERGY: UNIT_KCAL,
        NUTRIENT: UNIT_G,
        GRAMS: UNIT_G,
    }.get(kind)


def parse(kind: str, raw: str, *, scale: int | None = None) -> int:
    """The canonical integer of `raw` typed in display units for `kind` (see D-055)."""
    text = ungrouped(raw.strip())
    if text.startswith("-"):
        raise UnitError("negative")
    if kind == PACE and ":" not in text:
        raise UnitError("bad_pace")
    if kind in (DURATION, PACE):
        value = _parse_duration(text)
    elif kind == DISTANCE:
        value = _parse_distance(text)
    elif kind == WEIGHT:
        value = _scaled(text, WEIGHT_DECIMALS)
    elif kind == DECIMAL:
        value = _scaled(text, scale if scale is not None else 0)
    elif kind in (PERCENT, LENGTH):
        value = _scaled(text, PERCENT_DECIMALS if kind == PERCENT else LENGTH_DECIMALS)
    elif kind == NUTRIENT:
        value = _scaled(text, NUTRIENT_DECIMALS)
    else:
        value = _scaled(text, 0)
    if value > MAX_VALUE:
        raise UnitError("too_large")
    return value


def _scaled(text: str, decimals: int) -> int:
    """`text` times 10^decimals as an integer; more decimals than allowed are refused."""
    match = _NUMBER.fullmatch(text)
    if match is None or not (match.group(1) or match.group(2)):
        raise UnitError("not_a_number")
    whole, fraction = match.group(1) or "0", (match.group(2) or "").rstrip("0")
    if len(fraction) > decimals:
        raise UnitError("too_many_decimals")
    if len(whole) > len(str(MAX_VALUE)):
        raise UnitError("too_large")
    return int(whole) * 10**decimals + int(fraction.ljust(decimals, "0") or "0")


def _parse_distance(text: str) -> int:
    match = _DISTANCE.fullmatch(text)
    number, suffix = (match.group(1), match.group(2)) if match else (text, None)
    if suffix is not None and suffix.lower() == "m":
        return _scaled(number, 0)
    return _scaled(number, DISTANCE_DECIMALS)


def _parse_duration(text: str) -> int:
    parts = text.split(":")
    if len(parts) == 1:
        if not _DIGITS.fullmatch(text):
            raise UnitError("bad_duration")
        return int(text) if len(text) <= len(str(MAX_VALUE)) else MAX_VALUE + 1
    if len(parts) > 3 or not all(_DIGITS.fullmatch(part) for part in parts):
        raise UnitError("bad_duration")
    lead, *rest = parts
    if not all(_TWO_DIGITS.fullmatch(part) and int(part) < 60 for part in rest):
        raise UnitError("bad_duration")
    if len(lead) > len(str(MAX_VALUE)):
        raise UnitError("too_large")
    total = int(lead)
    for part in rest:
        total = total * 60 + int(part)
    return total


def format(kind: str, value: int, *, scale: int | None = None) -> Display:
    """`value` (canonical integer) as shown for `kind`: decimal comma, thousands grouped (D-200),
    unit key apart."""
    shown = _format(kind, value, scale)
    if kind in (DURATION, PACE):
        return shown
    return Display(grouped(shown.number_text), shown.unit_key)


def _format(kind: str, value: int, scale: int | None) -> Display:
    if kind == WEIGHT:
        return Display(_plain_decimal(value, WEIGHT_DECIMALS), UNIT_KG)
    if kind == DISTANCE:
        if value < KILO:
            return Display(str(value), UNIT_M)
        return Display(_plain_decimal(value, DISTANCE_DECIMALS), UNIT_KM)
    if kind == DURATION:
        return Display(_duration_text(value), None)
    if kind == DECIMAL:
        return Display(_plain_decimal(value, scale or 0, keep_zeros=True), None)
    if kind == PACE:
        return Display(_duration_text(value), UNIT_PACE)
    if kind == PERCENT:
        return Display(_plain_decimal(value, PERCENT_DECIMALS), UNIT_PERCENT)
    if kind == LENGTH:
        return Display(_plain_decimal(value, LENGTH_DECIMALS), UNIT_CM)
    if kind == ENERGY:
        return Display(str(value), UNIT_KCAL)
    if kind == NUTRIENT:
        return Display(_plain_decimal(value, NUTRIENT_DECIMALS), UNIT_G)
    if kind == GRAMS:
        return Display(str(value), UNIT_G)
    if kind == SPEED:
        return Display(_one_decimal(value, KILO), UNIT_SPEED)
    if kind == DENSITY:
        return Display(_one_decimal(value, 60), UNIT_DENSITY)
    return Display(str(value), None)


def _one_decimal(value: int, divisor: int) -> str:
    """`value / divisor` with one decimal, rounded half up: metres per hour → « 11,3 » km/h."""
    tenths = (value * 20 + divisor) // (divisor * 2)
    return _plain_decimal(tenths, 1, keep_zeros=True)


def column_number(kind: str, value: int, *, scale: int | None = None) -> str:
    """`value` as a number in its kind's one column unit, the unit left to the column header:
    kg, km (never m), m:ss per km for a pace; other kinds as `format` writes them (a `decimal`
    with its `scale`)."""
    if kind == DISTANCE:
        return decimal_text(value, DISTANCE_DECIMALS)
    return format(kind, value, scale=scale).number_text


CHART_DECIMALS = 3


def chart_number(kind: str, value: int, *, scale: int | None = None) -> float:
    """A canonical integer as a chart axis reads it (L5, D-068): kg for a weight, km for a
    distance, percent for tenths of a percent, cm for millimetres (B1), grams for a nutrient's
    milligrams (N7), a `decimal` divided by its `scale`, the count otherwise; a
    duration stays in seconds, the chart writes it m:ss / h:mm:ss (D-029)."""
    if kind in (WEIGHT, DISTANCE):
        return round(value / KILO, CHART_DECIMALS)
    if kind in (PERCENT, LENGTH):
        return round(value / 10, 1)
    if kind == NUTRIENT:
        return round(value / KILO, 1)
    if kind == DECIMAL and scale:
        return round(value / 10**scale, scale)
    return float(value)


CHART_DURATION_STEPS_S: tuple[int, ...] = (
    1,
    2,
    5,
    10,
    15,
    30,
    60,
    120,
    300,
    600,
    900,
    1800,
    3600,
    7200,
    10800,
    21600,
    43200,
    86400,
)
"""Clock-round steps between the ticks of a duration axis, in seconds (« 0:15 », « 1:00 »…)."""
CHART_DURATION_INTERVALS = 6
"""At most this many intervals between the lowest and highest value of a duration axis."""


def chart_duration_step(low_s: int, high_s: int) -> int:
    """Seconds between the ticks of a duration axis spanning `low_s` to `high_s`: the smallest
    clock-round step giving at most `CHART_DURATION_INTERVALS` intervals (D-029: ticks read
    m:ss / h:mm:ss). Equal values span a tenth of the value, as the chart pads a flat line."""
    span = high_s - low_s or high_s // 10
    return next(
        (step for step in CHART_DURATION_STEPS_S if step * CHART_DURATION_INTERVALS >= span),
        CHART_DURATION_STEPS_S[-1],
    )


def input_text(kind: str, value: int, *, scale: int | None = None) -> str:
    """`value` as text that `parse(kind, ...)` reads back: an input prefilled in display units
    (a distance under 1 km carries its `m`, since a bare number is read as km)."""
    shown = format(kind, value, scale=scale)
    if kind == DISTANCE and shown.unit_key == UNIT_M:
        return f"{shown.number_text} m"
    return shown.number_text


def decimal_text(value: int, decimals: int, *, keep_zeros: bool = False) -> str:
    """`value` scaled by `decimals` with a decimal comma and grouped thousands (D-200); trailing
    zeros are trimmed unless `keep_zeros`: the one text of a decimal number."""
    return grouped(_plain_decimal(value, decimals, keep_zeros=keep_zeros))


def fraction_text(value: Fraction) -> str:
    """An exact decimal fraction (e.g. `ai_answer.exact_decimal` of a model's float) written in
    full through `decimal_text`, decimal comma and grouped thousands (D-200): never an exponent, and
    exact up to 28 significant digits (a float's repr has at most 17). A fraction without a finite
    decimal expansion (1/3) is a `ValueError`."""
    rest, twos, fives = value.denominator, 0, 0
    while rest % 2 == 0:
        rest, twos = rest // 2, twos + 1
    while rest % 5 == 0:
        rest, fives = rest // 5, fives + 1
    if rest != 1:
        raise ValueError(f"{value} has no finite decimal expansion")
    decimals = max(twos, fives)
    return decimal_text(int(value * 10**decimals), decimals)


def grouped(number_text: str) -> str:
    """Insert U+202F every three integer digits of a plain number text (sign, digits, optional
    comma and decimals) with 4 or more integer digits; anything else comes back unchanged. The one
    implementation of the thousands separator (D-200); idempotent."""
    match = _PLAIN_NUMBER.fullmatch(number_text)
    if match is None or len(match.group(2)) < 4:
        return number_text
    sign, digits, decimals = match.group(1), match.group(2), match.group(3) or ""
    head = len(digits) % 3 or 3
    groups = [digits[:head], *(digits[i : i + 3] for i in range(head, len(digits), 3))]
    return sign + THOUSANDS_SEPARATOR.join(groups) + decimals


def ungrouped(text: str) -> str:
    """Remove the separators of every valid thousands grouping in `text` (single U+0020, U+00A0 or
    U+202F between groups of three digits); anything else is left for the parser to refuse."""
    return _GROUPED_RUN.sub(lambda m: re.sub(_SEPARATOR_CLASS, "", m.group()), text)


def _plain_decimal(value: int, decimals: int, *, keep_zeros: bool = False) -> str:
    """`decimal_text` without grouping."""
    number = Decimal(value).scaleb(-decimals)
    text = f"{number:.{decimals}f}"
    if not keep_zeros and "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


def _duration_text(seconds: int) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


COMPACT_SECONDS = "duration.compact.seconds"
COMPACT_MINUTES = "duration.compact.minutes"
COMPACT_MINUTES_SECONDS = "duration.compact.minutes_seconds"
COMPACT_HOURS = "duration.compact.hours"
COMPACT_HOURS_MINUTES = "duration.compact.hours_minutes"


@dataclass(frozen=True)
class CompactDuration:
    """A duration in the compact form of targets (« 45 s », « 30 min », « 1 h 15 »): a text key
    and its parameters; `key` is None for the rare D-055 form (`text`, « 1:15:30 »)."""

    key: str | None
    params: dict[str, str]


def compact_duration(seconds: int) -> CompactDuration:
    """`seconds` as a target reads it (D-055 refinement, L3): seconds below a minute, whole
    minutes or « min ss » below an hour, whole hours or « h mm », else `h:mm:ss`."""
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if not hours and not minutes:
        return CompactDuration(COMPACT_SECONDS, {"seconds": str(secs)})
    if not hours:
        if not secs:
            return CompactDuration(COMPACT_MINUTES, {"minutes": str(minutes)})
        return CompactDuration(COMPACT_MINUTES_SECONDS, {"minutes": str(minutes), "seconds": f"{secs:02d}"})
    if secs:
        return CompactDuration(None, {"text": _duration_text(seconds)})
    if not minutes:
        return CompactDuration(COMPACT_HOURS, {"hours": str(hours)})
    return CompactDuration(COMPACT_HOURS_MINUTES, {"hours": str(hours), "minutes": f"{minutes:02d}"})
