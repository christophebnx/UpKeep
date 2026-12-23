"""Progress operations (D-068, D-069), one transaction each, `user_id`, `now` and `today` passed in:
the progression index, an exercise's progress (last performance, RM table, records, chart series
and data table, the evolution of sets, reps and variables, P1), the measured RM entries and the 1RM
formula setting. Every indicator is computed by `domain/indicators` from stored facts on each read
(invariant 9); nothing is cached. Unknown or foreign ids raise `NotFoundError`; refused input
raises `CatalogError`."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import evolution, indicators
from upkeep.domain.errors import NotFoundError
from upkeep.domain.evolution import SettingFact
from upkeep.domain.indicators import (
    MANUAL,
    STRENGTH,
    Bests,
    DayTable,
    LoggedSet,
    RmMeasure,
    RmRow,
    Series,
)
from upkeep.domain.progress import RmDraft, check_rm_exercise, formula_draft, rm_draft
from upkeep.domain.timestamps import to_text
from upkeep.services.sessions import (
    ExerciseInfo,
    FieldInfo,
    SessionInfo,
    SetView,
    exercise_fields,
    logged_set,
    session_info,
    set_views,
)
from upkeep.storage import app_settings, db, rm
from upkeep.storage import exercises as exercise_queries
from upkeep.storage import sessions as queries

RM_FORMULA_KEY = "rm.formula"


@dataclass(frozen=True)
class ProgressItem:
    """An exercise of the progression index."""

    exercise: ExerciseInfo
    last_date: str
    session_count: int


@dataclass(frozen=True)
class LastPerformance:
    """The live sets of the exercise's most recent non-deleted session holding one (D-062)."""

    session: SessionInfo
    sets: tuple[SetView, ...]


@dataclass(frozen=True)
class RmView:
    """The RM section of a strength exercise (D-069): the formula, the table rows and the live
    manual entries newest first; `available` is False for another category."""

    exercise_id: int
    available: bool
    formula: str
    rows: tuple[RmRow, ...]
    measures: tuple[RmMeasure, ...]


@dataclass(frozen=True)
class Evolution:
    """The « Évolution des séances » data of an exercise (P1): its series and, per variable id,
    the live field that labels and formats a variable series; `setting_ids` are the variables
    that are settings."""

    series: tuple[Series, ...]
    variables: Mapping[int, FieldInfo]
    setting_ids: frozenset[int] = frozenset()


@dataclass(frozen=True)
class ProgressView:
    """The progress page of an exercise (D-068)."""

    exercise: ExerciseInfo
    fields: tuple[FieldInfo, ...]
    last: LastPerformance | None
    rm: RmView
    series: tuple[Series, ...]
    table: DayTable
    bests: Bests
    formula: str
    evolution: Evolution


@dataclass(frozen=True)
class ChartData:
    """What the chart's JSON route needs: the exercise's category, formula and series."""

    category: str
    formula: str
    series: tuple[Series, ...]


@dataclass(frozen=True)
class RmSaved:
    """A measured RM just stored, and the RM section after it."""

    view: RmView
    draft: RmDraft


@dataclass(frozen=True)
class _Logged:
    """An exercise, its fields and its logged sets, read inside a transaction."""

    exercise: ExerciseInfo
    fields: tuple[FieldInfo, ...]
    settings: tuple[FieldInfo, ...]
    history: tuple[LoggedSet, ...]

    @property
    def quantities(self) -> set[str]:
        """The exercise's core quantities."""
        return {item.core_quantity for item in self.fields if item.core_quantity is not None}


@dataclass(frozen=True)
class _Facts(_Logged):
    """Every fact of an exercise's page: the logged sets, the 1RM formula and the RM view."""

    formula: str
    rm: RmView

    @property
    def measures(self) -> list[RmMeasure]:
        """Every measured RM: manual entries and RM-test sets (D-033)."""
        return [*self.rm.measures, *indicators.rm_test_measures(self.history)]


# --- formula


def formula_in(connection: sa.Connection, user_id: int) -> str:
    """The 1RM formula in use on the caller's connection (absent or unknown → Epley, D-069)."""
    return indicators.formula_of(app_settings.get(connection, user_id, RM_FORMULA_KEY))


def formula(engine: Engine, user_id: int) -> str:
    """The 1RM formula in use (absent or unknown stored value → Epley, D-069)."""
    with db.read_transaction(engine) as connection:
        return formula_in(connection, user_id)


def set_formula(engine: Engine, user_id: int, raw: str | None) -> str:
    """Store the chosen formula (`invalid_choice` otherwise) and return it; measured RMs are
    never touched, estimates follow on the next read."""
    chosen = formula_draft(raw)
    with engine.begin() as connection:
        app_settings.put(connection, user_id, RM_FORMULA_KEY, chosen)
    return chosen


# --- reading helpers


def _exercise(connection: sa.Connection, user_id: int, exercise_id: int) -> ExerciseInfo:
    row = exercise_queries.get(connection, user_id, exercise_id)
    if row is None:
        raise NotFoundError(f"no exercise {exercise_id}")
    return ExerciseInfo(row.id, row.name, row.category, row.equipment, row.archived_at is not None)


def history_in(connection: sa.Connection, user_id: int, exercise_id: int) -> tuple[LoggedSet, ...]:
    """The work and RM-test sets of the exercise's live sessions on the caller's connection (one
    query), in history order."""
    rows = queries.record_history(connection, user_id, exercise_id)
    return tuple(logged_set(row, row.session_id, row.local_date) for row in rows)


def _manual(row: sa.Row) -> RmMeasure:
    return RmMeasure(row.n, row.weight_g, row.measured_on, MANUAL, row.id)


def _table(formula: str, manual: Sequence[RmMeasure], history: Sequence[LoggedSet]) -> tuple[RmRow, ...]:
    return indicators.rm_table(formula, [*manual, *indicators.rm_test_measures(history)], history)


def rm_rows_in(
    connection: sa.Connection,
    user_id: int,
    exercise_id: int,
    history: Sequence[LoggedSet],
    formula: str,
) -> tuple[RmRow, ...]:
    """The RM table of a strength exercise (D-069) on the caller's connection: one `measured_of`
    query, the manual entries and the RM-test sets of `history` as measures."""
    manual = [_manual(row) for row in rm.measured_of(connection, user_id, exercise_id)]
    return _table(formula, manual, history)


def _rm_view(
    connection: sa.Connection,
    user_id: int,
    exercise: ExerciseInfo,
    history: Sequence[LoggedSet],
    formula: str,
) -> RmView:
    if exercise.category != STRENGTH:
        return RmView(exercise.id, False, formula, (), ())
    manual = [_manual(row) for row in rm.measured_of(connection, user_id, exercise.id)]
    rows = _table(formula, manual, history)
    newest_first = sorted(manual, key=lambda item: (item.local_date, item.measured_id), reverse=True)
    return RmView(exercise.id, True, formula, rows, tuple(newest_first))


def _logged(connection: sa.Connection, user_id: int, exercise_id: int) -> _Logged:
    exercise = _exercise(connection, user_id, exercise_id)
    history = history_in(connection, user_id, exercise_id)
    fields, settings = exercise_fields(connection, exercise_id)
    return _Logged(exercise, fields, settings, history)


def _facts(connection: sa.Connection, user_id: int, exercise_id: int) -> _Facts:
    found = _logged(connection, user_id, exercise_id)
    chosen = formula_in(connection, user_id)
    view = _rm_view(connection, user_id, found.exercise, found.history, chosen)
    return _Facts(found.exercise, found.fields, found.settings, found.history, chosen, view)


def _series(facts: _Facts) -> tuple[Series, ...]:
    category = facts.exercise.category
    return indicators.main_series(category, facts.history, facts.formula, facts.quantities, facts.measures)


def _evolution_in(connection: sa.Connection, user_id: int, facts: _Logged) -> Evolution:
    """The set values and settings of the history (two queries), then `domain.evolution`."""
    set_values = queries.values_of(connection, [item.set_id for item in facts.history])
    stored = queries.settings_history(connection, user_id, facts.exercise.id)
    series = evolution.evolution_series(
        facts.history,
        facts.quantities,
        [item.field for item in facts.fields],
        [item.field for item in facts.settings],
        set_values,
        [SettingFact(*row) for row in stored],
    )
    variables = {
        item.field.variable_id: item
        for item in (*facts.fields, *facts.settings)
        if item.field.variable_id is not None
    }
    setting_ids = frozenset(
        item.field.variable_id for item in facts.settings if item.field.variable_id is not None
    )
    return Evolution(series, variables, setting_ids)


def _last(connection: sa.Connection, user_id: int, exercise: ExerciseInfo) -> LastPerformance | None:
    rows = queries.last_performance(connection, user_id, exercise.id, None)
    if not rows:
        return None
    found = queries.get_session(connection, user_id, rows[0].session_id)
    assert found is not None
    return LastPerformance(session_info(connection, found), set_views(connection, user_id, exercise, rows))


# --- pages


def progress_index(engine: Engine, user_id: int) -> tuple[ProgressItem, ...]:
    """Exercises with a live set in a non-deleted session, most recent first (D-068)."""
    with db.read_transaction(engine) as connection:
        rows = queries.exercises_with_history(connection, user_id)
    return tuple(
        ProgressItem(
            ExerciseInfo(row.id, row.name, row.category, None, row.archived_at is not None),
            row.last_date,
            row.session_count,
        )
        for row in rows
    )


def exercise_progress(engine: Engine, user_id: int, exercise_id: int) -> ProgressView:
    """The progress page of any exercise of the user, archived included (D-068)."""
    with db.read_transaction(engine) as connection:
        facts = _facts(connection, user_id, exercise_id)
        last = _last(connection, user_id, facts.exercise)
        evolved = _evolution_in(connection, user_id, facts)
    category = facts.exercise.category
    return ProgressView(
        exercise=facts.exercise,
        fields=facts.fields,
        last=last,
        rm=facts.rm,
        series=_series(facts),
        table=indicators.day_table(category, facts.history, facts.formula, facts.quantities, facts.measures),
        bests=indicators.bests(category, facts.history),
        formula=facts.formula,
        evolution=evolved,
    )


def evolution_data(engine: Engine, user_id: int, exercise_id: int) -> Evolution:
    """The evolution series of the exercise (the JSON route of P1), one read transaction."""
    with db.read_transaction(engine) as connection:
        return _evolution_in(connection, user_id, _logged(connection, user_id, exercise_id))


def chart_data(engine: Engine, user_id: int, exercise_id: int) -> ChartData:
    """The series of the exercise's chart (the JSON route, D-068)."""
    with db.read_transaction(engine) as connection:
        facts = _facts(connection, user_id, exercise_id)
    return ChartData(facts.exercise.category, facts.formula, _series(facts))


# --- RM entries


def rm_view(engine: Engine, user_id: int, exercise_id: int) -> RmView:
    """The RM section of the exercise as stored."""
    with db.read_transaction(engine) as connection:
        return _facts(connection, user_id, exercise_id).rm


def add_measured_rm(
    engine: Engine,
    user_id: int,
    exercise_id: int,
    raw_n: str | None,
    raw_weight: str | None,
    raw_date: str | None,
    *,
    now: datetime,
    today: str,
) -> RmSaved:
    """Store a measured nRM typed in the RM form (D-069): strength only (`rm_not_strength`),
    `domain.progress.rm_draft` rules; `created_at = now`."""
    with engine.begin() as connection:
        exercise = _exercise(connection, user_id, exercise_id)
        check_rm_exercise(exercise.category)
        draft = rm_draft(raw_n, raw_weight, raw_date, today)
        rm.insert_measured(
            connection,
            user_id,
            exercise_id,
            n=draft.n,
            weight_g=draft.weight_g,
            measured_on=draft.measured_on,
            created_at=to_text(now),
        )
        return RmSaved(_facts(connection, user_id, exercise_id).rm, draft)


@dataclass(frozen=True)
class RmDeleted:
    """The RM section after a manual entry was deleted, and the entry listed after it (newest
    first; None when it was the last)."""

    view: RmView
    next_id: int | None


def delete_measured_rm(engine: Engine, user_id: int, measured_id: int, now: datetime) -> RmDeleted:
    """Soft delete a live manual RM entry of the user; the RM section of its exercise."""
    with engine.begin() as connection:
        found = rm.get_measured(connection, user_id, measured_id)
        if found is None:
            raise NotFoundError(f"no measured RM {measured_id}")
        listed = [item.measured_id for item in _facts(connection, user_id, found.exercise_id).rm.measures]
        position = listed.index(measured_id)
        rm.soft_delete_measured(connection, measured_id, to_text(now))
        following = listed[position + 1] if position + 1 < len(listed) else None
        return RmDeleted(_facts(connection, user_id, found.exercise_id).rm, following)
