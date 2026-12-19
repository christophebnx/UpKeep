"""Body measurement rules (D-110 to D-113): the typed draft, the day's value, the smoothed trend,
lean mass and the coherence of a weight and body-fat goal pair. Pure: dates and `today` come in.

Values are canonical integers (grams, tenths of a percent, millimetres). The trend, lean mass and
coherence are computed from stored readings, never stored (invariant 9).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date

from upkeep.domain import metrics, units
from upkeep.domain.catalog import (
    CatalogError,
    FieldParams,
    Problem,
    date_input,
    raise_if,
    text_input,
    unit_input,
)
from upkeep.domain.indicators import Point, rounded_ratio
from upkeep.domain.metrics import MetricDefinition, MetricError
from upkeep.domain.provenance import Provenance, provenance_draft
from upkeep.domain.sessions import stepped
from upkeep.domain.timestamps import parse_day
from upkeep.domain.vocabulary import PROVENANCE_CONFIDENCES

NOTE_MAX = 200
WEIGHT = "body.weight"
BODY_FAT = "body.body_fat"
TREND_METRICS: tuple[str, ...] = (WEIGHT, BODY_FAT)
TREND_DAILY_ALPHA = 0.10
"""Daily smoothing factor of the trend (D-111, default to confirm): about a 7-day half-life."""
MIN_TREND_DAYS = 2
STEP_BY_KIND: dict[str, int] = {units.WEIGHT: 100, units.PERCENT: 1, units.LENGTH: 5}
"""Stepper increments in canonical units: 0,1 kg, 0,1 %, 0,5 cm (D-113). They are also the display
step of a derived value (trend, lean and fat mass, changes), applied at presentation only through
`rounded_to_step`: the domain computes exact values and rounding never feeds back."""
PLAUSIBLE_LEAN_GAIN_G_PER_MONTH = 500
LEAN_LOSS_TOLERANCE_PERMILLE = 30
DAYS_PER_MONTH = 30.4375
_MONTH_NUMERATOR = 487
_MONTH_DENOMINATOR = 16
"""`DAYS_PER_MONTH` as an exact fraction, so a rate compares with the plausible one without drift."""

COHERENT = "coherent"
LEAN_GAIN_TOO_FAST = "lean_gain_too_fast"
LEAN_GAIN_NEEDS_TIME = "lean_gain_needs_time"
LEAN_LOSS_LARGE = "lean_loss_large"
MISSING_GOAL = "missing_goal"
MISSING_MEASUREMENT = "missing_measurement"
FLAGS: tuple[str, ...] = (LEAN_GAIN_TOO_FAST, LEAN_LOSS_LARGE)


def body_metric(key: str) -> MetricDefinition:
    """The body metric `key`; unknown or of another family → `CatalogError` on `metric`."""
    try:
        metric = metrics.get(key)
    except MetricError:
        metric = None
    if metric is None or metric.family != metrics.BODY:
        raise CatalogError([Problem("metric", "unknown_metric")])
    return metric


@dataclass(frozen=True)
class MeasurementDraft:
    """A valid measurement: metric, canonical value, local date, provenance, optional note."""

    metric_key: str
    value: int
    measured_on: str
    provenance: Provenance
    note: str | None


def _value(problems: list[Problem], metric: MetricDefinition, raw: str | None) -> int | None:
    value = unit_input(problems, "value", metric.kind, raw, required=True)
    if value is None:
        return None
    try:
        metrics.check_value(metric, value)
    except MetricError as error:
        problems.append(Problem("value", error.code, error.params))
        return None
    return value


def measurement_draft(
    metric: MetricDefinition,
    raw_value: str | None,
    raw_date: str | None,
    raw_method: str | None,
    raw_confidence: str | None,
    raw_note: str | None,
    *,
    today: str,
) -> MeasurementDraft:
    """The measurement typed in a form, for `metric`: a value in display units within the
    metric's bounds, a date not after `today`, a method among the metric's, a confidence, a note
    of at most 200 characters. Every problem at once (`CatalogError`)."""
    problems: list[Problem] = []
    value = _value(problems, metric, raw_value)
    measured_on = date_input(problems, "measured_on", raw_date, today)
    provenance = provenance_draft(
        problems,
        None,
        raw_method,
        raw_confidence,
        sources=(),
        methods=metric.methods,
        confidences=PROVENANCE_CONFIDENCES,
    )
    note = text_input(problems, "note", raw_note, NOTE_MAX, required=False)
    raise_if(problems)
    assert value is not None and measured_on is not None
    return MeasurementDraft(metric.key, value, measured_on, provenance, note)


@dataclass(frozen=True)
class Reading:
    """A stored live reading: its local date, canonical value and row id."""

    measured_on: str
    value: int
    id: int = 0


def _mean(values: Sequence[int]) -> int:
    """The mean of `values` rounded half up, in integers."""
    return rounded_ratio(sum(values), len(values))


def daily_values(readings: Sequence[Reading]) -> tuple[Point, ...]:
    """One point per local date, ascending: the mean of the day's readings (D-110)."""
    days: dict[str, list[int]] = {}
    for reading in readings:
        days.setdefault(reading.measured_on, []).append(reading.value)
    return tuple(Point(day, _mean(values)) for day, values in sorted(days.items()))


def _half_up(value: float) -> int:
    return math.floor(value + 0.5)


def rounded_to_step(value: float, step: int) -> int:
    """`value` rounded half up to a multiple of `step`: the one display rounding of a derived value,
    applied at presentation only (an integer is rounded exactly, a float by `floor(x + 0.5)`)."""
    if isinstance(value, int):
        return rounded_ratio(value, step) * step
    return _half_up(value / step) * step


def trend(points: Sequence[Point], alpha: float = TREND_DAILY_ALPHA) -> tuple[Point, ...]:
    """The time-aware EMA of daily `points` (ascending, one per date; D-111): seeded by the first
    day, then `a = 1 - (1 - alpha) ** days` since the previous point. Carried as a float, each
    output rounded half up to the canonical integer only (never to the display step); a missing
    day is a larger gap, never interpolated."""
    out: list[Point] = []
    carried = 0.0
    previous: date | None = None
    for point in points:
        day = date.fromisoformat(point.local_date)
        if previous is None:
            carried = float(point.value)
        else:
            weight = 1 - (1 - alpha) ** (day - previous).days
            carried += weight * (point.value - carried)
        previous = day
        out.append(Point(point.local_date, _half_up(carried)))
    return tuple(out)


def value_on(days: Sequence[Point], trend: Sequence[Point], day: str) -> Point | None:
    """The value « as of » `day` (D-173): the trend point of the last day up to `day` once
    `MIN_TREND_DAYS` days exist up to it (the EMA is causal), else the raw daily value; None
    before the first day. `days` and `trend` ascending; `trend` empty or aligned with `days`."""
    count = sum(1 for point in days if point.local_date <= day)
    if count == 0:
        return None
    if count >= MIN_TREND_DAYS and len(trend) >= count:
        return trend[count - 1]
    return days[count - 1]


def stepped_value(metric: MetricDefinition, value: int | None, direction: str) -> int | None:
    """`value` moved one increment of the metric's kind (0,1 kg, 0,1 %, 0,5 cm) up or down."""
    return stepped(FieldParams(increment=STEP_BY_KIND[metric.kind]), value, direction)


def step_text(metric: MetricDefinition, raw_value: str | None, direction: str | None) -> str:
    """The quick form's text after one stepper tap (no write): the typed value moved one increment
    of the metric's kind (empty + up starts at one increment). Unreadable text is returned
    unchanged."""
    text = (raw_value or "").strip()
    try:
        value = units.parse(metric.kind, text) if text else None
    except units.UnitError:
        return raw_value or ""
    moved = stepped_value(metric, value, direction or "")
    return "" if moved is None else units.input_text(metric.kind, moved)


# --- composition and coherence -------------------------------------------------------------------


@dataclass(frozen=True)
class Composition:
    """A weight, a body fat and the lean and fat masses they imply (grams)."""

    weight_g: int
    body_fat_tenths: int
    lean_g: int
    fat_g: int


def lean_mass_g(weight_g: int, body_fat_tenths: int) -> int:
    """Lean mass = weight * (1 - body fat), rounded half up to the gram (integers)."""
    return rounded_ratio(weight_g * (1000 - body_fat_tenths), 1000)


def composition(weight_g: int, body_fat_tenths: int) -> Composition:
    """The exact lean and fat masses of `weight_g` at `body_fat_tenths`, to the gram (the coherence
    verdict is computed on them; the page rounds them for display)."""
    lean = lean_mass_g(weight_g, body_fat_tenths)
    return Composition(weight_g, body_fat_tenths, lean, weight_g - lean)


@dataclass(frozen=True)
class Coherence:
    """The verdict on a goal pair (D-112): a state key, the compositions now and at goal, the
    changes, and the rates behind a lean gain (None when not relevant)."""

    state: str
    now: Composition | None = None
    goal: Composition | None = None
    weight_change_g: int = 0
    lean_change_g: int = 0
    fat_change_g: int = 0
    deadline: str | None = None
    required_g_per_month: float | None = None
    plausible_g_per_month: int = PLAUSIBLE_LEAN_GAIN_G_PER_MONTH
    min_months: int | None = None

    @property
    def is_flag(self) -> bool:
        """True for a state the page warns about (not the informative `lean_gain_needs_time`)."""
        return self.state in FLAGS


def _gain_state(gain: int, deadline: date | None, today: date) -> tuple[str, float | None, int | None]:
    """State, required g per month and minimum months of a lean gain of `gain` grams."""
    if deadline is None:
        return LEAN_GAIN_NEEDS_TIME, None, math.ceil(gain / PLAUSIBLE_LEAN_GAIN_G_PER_MONTH)
    days = max(1, (deadline - today).days)
    required = gain * _MONTH_NUMERATOR / (_MONTH_DENOMINATOR * days)
    too_fast = gain * _MONTH_NUMERATOR > PLAUSIBLE_LEAN_GAIN_G_PER_MONTH * _MONTH_DENOMINATOR * days
    return (LEAN_GAIN_TOO_FAST if too_fast else COHERENT), required, None


def coherence(
    now_weight_g: int | None,
    now_body_fat: int | None,
    goal_weight_g: int | None,
    goal_body_fat: int | None,
    deadline: str | None,
    today: str,
) -> Coherence:
    """Whether the goal pair is physiologically coherent with the current values (D-112): lean
    mass now against at goal; a gain above 0,5 kg per month by the deadline, or a loss above 3 %
    of the current lean mass, is flagged; a gain without deadline says the months it needs."""
    if goal_weight_g is None or goal_body_fat is None:
        return Coherence(MISSING_GOAL)
    if now_weight_g is None or now_body_fat is None:
        return Coherence(MISSING_MEASUREMENT, goal=composition(goal_weight_g, goal_body_fat))
    now, goal = composition(now_weight_g, now_body_fat), composition(goal_weight_g, goal_body_fat)
    gain = goal.lean_g - now.lean_g
    state, required, months = COHERENT, None, None
    if gain > 0:
        end = parse_day(deadline) if deadline else None
        state, required, months = _gain_state(gain, end, date.fromisoformat(today))
    elif -gain * 1000 > LEAN_LOSS_TOLERANCE_PERMILLE * now.lean_g:
        state = LEAN_LOSS_LARGE
    return Coherence(
        state,
        now,
        goal,
        goal.weight_g - now.weight_g,
        gain,
        goal.fat_g - now.fat_g,
        deadline,
        required,
        PLAUSIBLE_LEAN_GAIN_G_PER_MONTH,
        months,
    )


# --- measured change since a date (N8, D-344)


@dataclass(frozen=True)
class Change:
    """A measured change: the baseline value and, on each later reading day, the signed difference
    to it (grams, as `Point` values)."""

    baseline: Point
    points: tuple[Point, ...]

    @property
    def series(self) -> tuple[Point, ...]:
        """The baseline as a zero change (on its own date), then the points: what a chart draws."""
        return (Point(self.baseline.local_date, 0), *self.points)


def _changes(
    dates: Sequence[str], value_at: Callable[[str], Point | None], first: str, last: str
) -> Change | None:
    """The change over `[first, last]` of a value known by `value_at(day)`: the baseline is the value
    as of `first`, else the first known value inside the range; points on every later date of
    `dates` (ascending) with a known value."""
    baseline = value_at(first)
    if baseline is None:
        inside = (value_at(day) for day in dates if first <= day <= last)
        baseline = next((found for found in inside if found is not None), None)
    if baseline is None:
        return None
    found: list[Point] = []
    for day in dates:
        if baseline.local_date < day <= last:
            current = value_at(day)
            if current is not None:
                found.append(Point(day, current.value - baseline.value))
    return Change(baseline, tuple(found))


def weight_changes(days: Sequence[Point], trend_: Sequence[Point], first: str, last: str) -> Change | None:
    """The weight change since `first` (B1's « now » rule through `value_on`), None without a reading."""
    return _changes(
        [point.local_date for point in days], lambda day: value_on(days, trend_, day), first, last
    )


def fat_mass_changes(
    weight_days: Sequence[Point],
    weight_trend: Sequence[Point],
    fat_days: Sequence[Point],
    fat_trend: Sequence[Point],
    first: str,
    last: str,
) -> Change | None:
    """The fat-mass change since `first`: `composition(weight, body fat).fat_g` as of each day with a
    reading, skipped while either is unknown."""

    def fat_at(day: str) -> Point | None:
        weight = value_on(weight_days, weight_trend, day)
        fat = value_on(fat_days, fat_trend, day)
        if weight is None or fat is None:
            return None
        return Point(max(weight.local_date, fat.local_date), composition(weight.value, fat.value).fat_g)

    dates = sorted({point.local_date for point in (*weight_days, *fat_days)})
    return _changes(dates, fat_at, first, last)
