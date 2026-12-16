"""Body operations (B1, D-110 to D-113), one transaction each, `user_id`, `today` and `now`
passed in: the Corps page (latest values, trends, composition, coherence, quick form, chart), the
quick-form stepper, create, edit, soft delete, the list by month and the chart series. Trend, lean
mass and coherence are computed from stored readings on each read (invariant 9). Unknown, foreign
or deleted measurements raise `NotFoundError`; refused input raises `CatalogError`."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from upkeep.domain import body, metrics, units
from upkeep.domain.body import Coherence, Composition, Reading
from upkeep.domain.errors import NotFoundError
from upkeep.domain.indicators import LINE, POINTS, Point, Series
from upkeep.domain.metrics import MetricDefinition
from upkeep.domain.progress import MonthGroup, continues_month, group_by_month
from upkeep.domain.provenance import Provenance
from upkeep.domain.timestamps import to_text
from upkeep.services import goals
from upkeep.services.goals import GoalView
from upkeep.storage import body as queries
from upkeep.storage import db
from upkeep.storage import provenance as provenance_rows

PAGE_SIZE = 50
QUICK_METRIC = body.WEIGHT


@dataclass(frozen=True)
class MeasurementForm:
    """A measurement form as typed: value in display units, ISO date, method, confidence, note."""

    value: str | None = None
    measured_on: str | None = None
    method: str | None = None
    confidence: str | None = None
    note: str | None = None


@dataclass(frozen=True)
class MeasurementView:
    """A stored measurement as the pages read it (canonical value; `Display` writes it)."""

    id: int
    metric_key: str
    value: int
    measured_on: str
    provenance: Provenance
    note: str | None
    created_at: str

    @property
    def metric(self) -> MetricDefinition:
        """The measurement's metric definition."""
        return metrics.get(self.metric_key)


@dataclass(frozen=True)
class LatestView:
    """The latest reading of a metric and, for weight and body fat once two days exist, the
    trend at the latest day with a value (`trend_on`)."""

    metric_key: str
    value: int
    measured_on: str
    provenance: Provenance
    trend: int | None
    trend_on: str | None

    @property
    def trend_pending(self) -> bool:
        """True for a trended metric whose trend is not shown yet (fewer than two days)."""
        return self.trend is None and self.metric_key in body.TREND_METRICS


@dataclass(frozen=True)
class QuickForm:
    """The quick weight form: the text prefilled from the last weight (empty when none), that
    weight and its date, and whether a weight was already logged today."""

    metric_key: str
    text: str
    last_value: int | None
    last_on: str | None
    has_today: bool


@dataclass(frozen=True)
class CompositionView:
    """The composition now and the dates of the weight and body fat it comes from."""

    composition: Composition
    weight_on: str
    body_fat_on: str


@dataclass(frozen=True)
class ChartRow:
    """One day of the chart's data table: the day's value and its trend (None before two days)."""

    local_date: str
    value: int
    trend: int | None


@dataclass(frozen=True)
class ChartView:
    """What the page needs of the chart of one metric: the days, the first and last date, the
    unit kind and the data table rows (newest first)."""

    metric_key: str
    kind: str
    days: int
    first: str
    last: str
    rows: tuple[ChartRow, ...]


@dataclass(frozen=True)
class SavedDay:
    """A metric just saved and the value of its latest day (the mean of that day's readings)."""

    metric_key: str
    value: int


@dataclass(frozen=True)
class BodyPage:
    """The Corps page: quick form, latest values (catalogue order), composition (None when the
    weight or the body fat is missing), the goal pair and its coherence, the chart of one metric
    (None without reading) and the metrics whose chart can be shown."""

    quick: QuickForm
    latest: tuple[LatestView, ...]
    composition: CompositionView | None
    coherence: Coherence
    weight_goal: GoalView | None
    body_fat_goal: GoalView | None
    chart: ChartView | None
    chart_choices: tuple[str, ...]
    saved: SavedDay | None = None

    @property
    def is_empty(self) -> bool:
        """True when the user has no measurement at all."""
        return not self.latest

    def has(self, metric_key: str) -> bool:
        """True when a reading of `metric_key` exists."""
        return any(item.metric_key == metric_key for item in self.latest)


@dataclass(frozen=True)
class MeasurementPage:
    """One page of the list: month groups, whether the first continues the previous page's last
    month, the id to load the next page after (None on the last page)."""

    months: tuple[MonthGroup[MeasurementView], ...]
    continues_month: bool
    next_before: int | None

    @property
    def count(self) -> int:
        """Number of measurements on the page."""
        return sum(len(group.items) for group in self.months)


def _view(row: sa.Row) -> MeasurementView:
    return MeasurementView(
        row.id,
        row.metric_key,
        row.value,
        row.measured_on,
        provenance_rows.of(row),
        row.note,
        row.created_at,
    )


def _readings(rows: Sequence[sa.Row]) -> list[Reading]:
    return [Reading(row.measured_on, row.value, row.id) for row in rows]


def _row(connection: sa.Connection, user_id: int, measurement_id: int) -> sa.Row:
    row = queries.get(connection, user_id, measurement_id)
    if row is None:
        raise NotFoundError(f"no measurement {measurement_id}")
    return row


@dataclass(frozen=True)
class DailySeries:
    """The days of a trended metric: the daily values and, from two days on, the trend."""

    days: tuple[Point, ...]
    trend: tuple[Point, ...]

    @property
    def now(self) -> Point | None:
        """The latest day with the value the page treats as « now »: the trend when shown."""
        if not self.days:
            return None
        return body.value_on(self.days, self.trend, self.days[-1].local_date)

    def on(self, day: str) -> Point | None:
        """The value as of `day` (B1 rule, D-173): the trend once two days exist, else the raw day."""
        return body.value_on(self.days, self.trend, day)


def _daily(rows: Sequence[sa.Row], metric_key: str = body.WEIGHT) -> DailySeries:
    days = body.daily_values(_readings(rows))
    trended = metric_key in body.TREND_METRICS and len(days) >= body.MIN_TREND_DAYS
    shown = body.trend(days) if trended else ()
    return DailySeries(days, shown)


def series_in(
    connection: Connection, user_id: int, metric_keys: Sequence[str] = body.TREND_METRICS
) -> dict[str, DailySeries]:
    """The day series of `metric_keys` (default weight and body fat) read on `connection`: the one
    reading path of the Corps page, E1 and G1. The trend is computed for `body.TREND_METRICS`
    only; a girth keeps `trend=()`."""
    return {key: _daily(queries.readings(connection, user_id, key), key) for key in metric_keys}


def _latest(row: sa.Row, daily: DailySeries | None) -> LatestView:
    trend = daily.trend[-1] if daily and daily.trend else None
    return LatestView(
        row.metric_key,
        row.value,
        row.measured_on,
        provenance_rows.of(row),
        trend.value if trend else None,
        trend.local_date if trend else None,
    )


def _composition(weight: DailySeries, fat: DailySeries) -> CompositionView | None:
    now_weight, now_fat = weight.now, fat.now
    if now_weight is None or now_fat is None:
        return None
    composition = body.composition(now_weight.value, now_fat.value)
    return CompositionView(composition, now_weight.local_date, now_fat.local_date)


def _quick(weight_rows: Sequence[sa.Row], today: str) -> QuickForm:
    last = weight_rows[-1] if weight_rows else None
    text = units.input_text(units.WEIGHT, last.value) if last else ""
    return QuickForm(
        QUICK_METRIC,
        text,
        last.value if last else None,
        last.measured_on if last else None,
        any(row.measured_on == today for row in weight_rows),
    )


def _chart(key: str, daily: DailySeries) -> ChartView | None:
    if not daily.days:
        return None
    by_date = {point.local_date: point.value for point in daily.trend}
    rows = tuple(
        ChartRow(point.local_date, point.value, by_date.get(point.local_date)) for point in daily.days
    )
    kind = metrics.get(key).kind
    return ChartView(key, kind, len(rows), rows[0].local_date, rows[-1].local_date, rows[::-1])


def _goal_pair(goals_found: Sequence[GoalView]) -> tuple[GoalView | None, GoalView | None, str | None]:
    weight = next((goal for goal in goals_found if goal.metric_key == body.WEIGHT), None)
    fat = next((goal for goal in goals_found if goal.metric_key == body.BODY_FAT), None)
    deadlines = [goal.deadline for goal in (weight, fat) if goal and goal.deadline]
    return weight, fat, max(deadlines) if deadlines else None


def quick_form(engine: Engine, user_id: int, today: str) -> QuickForm:
    """The quick weight form as of `today` (the stepper fragment re-renders it)."""
    with db.read_transaction(engine) as connection:
        return _quick(queries.readings(connection, user_id, QUICK_METRIC), today)


def _saved_day(
    connection: sa.Connection,
    user_id: int,
    latest: sa.Row | None,
    known: dict[str, Sequence[sa.Row]],
) -> SavedDay | None:
    """The value of the latest day of a just-saved metric (`latest` its newest row), reading its
    readings only when `known` does not hold them."""
    if latest is None:
        return None
    rows = known.get(latest.metric_key) or queries.readings(connection, user_id, latest.metric_key)
    days = body.daily_values(_readings(rows))
    value = next((point.value for point in days if point.local_date == latest.measured_on), latest.value)
    return SavedDay(latest.metric_key, value)


def body_page(
    engine: Engine, user_id: int, today: str, chart_metric: str | None = None, saved: str | None = None
) -> BodyPage:
    """The Corps page as of `today`, read in one snapshot; `chart_metric` picks the chart (weight,
    or body fat when it has readings; an unknown or empty choice falls back to the first metric
    with readings); `saved` is the metric just saved, whose day value the notice shows."""
    with db.read_transaction(engine) as connection:
        latest_rows = queries.latest_by_metric(connection, user_id)
        weight_rows = queries.readings(connection, user_id, body.WEIGHT)
        fat_rows = queries.readings(connection, user_id, body.BODY_FAT)
        found_goals = goals.active_goals_in(connection, user_id, body.TREND_METRICS)
        known = {body.WEIGHT: weight_rows, body.BODY_FAT: fat_rows}
        saved_day = _saved_day(connection, user_id, latest_rows.get(saved or ""), known)
    daily = {body.WEIGHT: _daily(weight_rows), body.BODY_FAT: _daily(fat_rows)}
    latest = tuple(
        _latest(latest_rows[metric.key], daily.get(metric.key))
        for metric in metrics.of_family(metrics.BODY)
        if metric.key in latest_rows
    )
    choices = tuple(key for key in body.TREND_METRICS if daily[key].days)
    shown = chart_metric if chart_metric in choices else (choices[0] if choices else None)
    weight_goal, fat_goal, deadline = _goal_pair(found_goals)
    now_weight, now_fat = daily[body.WEIGHT].now, daily[body.BODY_FAT].now
    verdict = body.coherence(
        now_weight.value if now_weight else None,
        now_fat.value if now_fat else None,
        weight_goal.target_value if weight_goal else None,
        fat_goal.target_value if fat_goal else None,
        deadline,
        today,
    )
    return BodyPage(
        _quick(weight_rows, today),
        latest,
        _composition(daily[body.WEIGHT], daily[body.BODY_FAT]),
        verdict,
        weight_goal,
        fat_goal,
        _chart(shown, daily[shown]) if shown else None,
        choices,
        saved_day,
    )


def create(
    engine: Engine, user_id: int, metric_key: str, form: MeasurementForm, today: str, now: datetime
) -> int:
    """Validate then insert a measurement; returns its id."""
    metric = body.body_metric(metric_key)
    draft = body.measurement_draft(
        metric, form.value, form.measured_on, form.method, form.confidence, form.note, today=today
    )
    with engine.begin() as connection:
        return queries.insert(connection, user_id, draft, to_text(now))


def get_detail(engine: Engine, user_id: int, measurement_id: int) -> MeasurementView:
    """A live measurement of the user."""
    with db.read_transaction(engine) as connection:
        return _view(_row(connection, user_id, measurement_id))


def update(
    engine: Engine, user_id: int, measurement_id: int, form: MeasurementForm, today: str
) -> MeasurementView:
    """Rewrite a measurement (its metric never changes)."""
    with engine.begin() as connection:
        row = _row(connection, user_id, measurement_id)
        draft = body.measurement_draft(
            metrics.get(row.metric_key),
            form.value,
            form.measured_on,
            form.method,
            form.confidence,
            form.note,
            today=today,
        )
        queries.update(connection, measurement_id, draft)
        return _view(_row(connection, user_id, measurement_id))


def delete(engine: Engine, user_id: int, measurement_id: int, now: datetime) -> None:
    """Soft delete a measurement (invariant 8); the row stays in the database."""
    with engine.begin() as connection:
        _row(connection, user_id, measurement_id)
        queries.soft_delete(connection, measurement_id, to_text(now))


def measurements_page(
    engine: Engine, user_id: int, *, metric_key: str | None = None, before_id: int | None = None
) -> MeasurementPage:
    """The live measurements newest first, `PAGE_SIZE` per page after `before_id`, grouped by
    month, of one body metric when `metric_key` is given (an unknown one: `CatalogError`)."""
    if metric_key is not None:
        body.body_metric(metric_key)
    with db.read_transaction(engine) as connection:
        rows = queries.page(
            connection, user_id, limit=PAGE_SIZE + 1, metric_key=metric_key, before_id=before_id
        )
        anchor = queries.get(connection, user_id, before_id) if before_id is not None else None
    shown = [_view(row) for row in rows[:PAGE_SIZE]]
    months = group_by_month(shown, lambda item: item.measured_on)
    continues = continues_month(months, anchor.measured_on if anchor else None)
    return MeasurementPage(months, continues, shown[-1].id if len(rows) > PAGE_SIZE else None)


def chart_data(engine: Engine, user_id: int, metric_key: str) -> tuple[Series, ...]:
    """The chart series of weight or body fat: the day's readings as points and, from two days
    on, the trend as a line; empty without reading. Another metric: `NotFoundError`."""
    if metric_key not in body.TREND_METRICS:
        raise NotFoundError(f"no chart for {metric_key}")
    with db.read_transaction(engine) as connection:
        rows = queries.readings(connection, user_id, metric_key)
    kind = metrics.get(metric_key).kind
    daily = _daily(rows)
    if not daily.days:
        return ()
    series = [Series(f"{metric_key}.reading", kind, daily.days, POINTS)]
    if daily.trend:
        series.append(Series(f"{metric_key}.trend", kind, daily.trend, LINE))
    return tuple(series)
