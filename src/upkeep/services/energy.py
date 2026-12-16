"""Energy operations (E1, D-170 to D-177): the energy of a day, of a range of days and of one
session, and the measured kcal override of a session.

Nothing is stored but the override (invariant 9): every other number is computed from the stored
facts on each read. `days_energy` is the connection-level API G1 reuses: five queries (profile,
body readings, sessions, their sets, plans) for any range. The module needs no `now`: an open
session ends at its last set.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import body, energy
from upkeep.domain import nutrition_plans as plan_rules
from upkeep.domain.energy import (
    BodyState,
    DayEnergy,
    EnergySetting,
    ExerciseFacts,
    SessionEnergy,
    SessionFacts,
)
from upkeep.domain.errors import NotFoundError
from upkeep.services import body as body_service
from upkeep.services import nutrition_plans, profile
from upkeep.storage import db
from upkeep.storage import sessions as queries


def _exercise_facts(rows: Sequence[sa.Row]) -> tuple[ExerciseFacts, ...]:
    """The sets of one session grouped by exercise (rows of one exercise are summed), in order."""
    grouped: dict[int, list[sa.Row]] = {}
    for row in rows:
        grouped.setdefault(row.exercise_id, []).append(row)
    return tuple(
        ExerciseFacts(
            exercise_id,
            sets[0].exercise_name,
            sets[0].category,
            EnergySetting(sets[0].energy_method, sets[0].met_tenths),
            len(sets),
            sum(row.duration_s or 0 for row in sets),
            sum(row.distance_m or 0 for row in sets),
        )
        for exercise_id, sets in grouped.items()
    )


def _facts(rows: Sequence[sa.Row], set_rows: Sequence[sa.Row]) -> list[SessionFacts]:
    """The sessions and their live sets as `SessionFacts` (`NULL` duration or distance is 0)."""
    by_session: dict[int, list[sa.Row]] = defaultdict(list)
    for row in set_rows:
        by_session[row.session_id].append(row)
    return [
        SessionFacts(
            row.id,
            row.local_date,
            row.started_at,
            row.ended_at,
            max((s.completed_at for s in by_session[row.id] if s.completed_at), default=None),
            row.measured_kcal,
            row.source,
            _exercise_facts(by_session[row.id]),
            row.title,
        )
        for row in rows
    ]


def _state(series: dict[str, body_service.DailySeries], day: date) -> BodyState:
    weight = series[body.WEIGHT].on(day.isoformat())
    fat = series[body.BODY_FAT].on(day.isoformat())
    return BodyState(
        weight.value if weight else None,
        weight.local_date if weight else None,
        fat.value if fat else None,
        fat.local_date if fat else None,
    )


def days_energy(connection: sa.Connection, user_id: int, first: date, last: date) -> dict[date, DayEnergy]:
    """The energy of every day from `first` to `last` (both included), in five queries: the profile,
    the weight and body fat readings, the sessions, their sets and the plans. Each day uses the body
    values as of that day (D-173) and the plan covering it."""
    person = profile.profile_in(connection, user_id)
    series = body_service.series_in(connection, user_id)
    rows = queries.sessions_between(connection, user_id, first.isoformat(), last.isoformat())
    facts = _facts(rows, queries.sets_for_sessions(connection, [row.id for row in rows]))
    plans = nutrition_plans.plans_between(connection, user_id, first, last)
    by_day: dict[str, list[SessionFacts]] = defaultdict(list)
    for session in facts:
        by_day[session.local_date].append(session)
    result: dict[date, DayEnergy] = {}
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        plan = plan_rules.plan_on(plans, day)
        result[day] = energy.day_energy(
            day,
            _state(series, day),
            person,
            by_day.get(day.isoformat(), []),
            plan.targets.of("energy") if plan else None,
        )
    return result


def day_energy(engine: Engine, user_id: int, local_date: date) -> DayEnergy:
    """The energy of one day, read in one snapshot."""
    with db.read_transaction(engine) as connection:
        return days_energy(connection, user_id, local_date, local_date)[local_date]


@dataclass(frozen=True)
class SessionBlock:
    """A session's energy and the energy of its day (what is missing comes from the day)."""

    session: SessionEnergy
    day: DayEnergy


def _block_in(connection: sa.Connection, user_id: int, session_id: int) -> SessionBlock:
    row = queries.get_session(connection, user_id, session_id)
    if row is None:
        raise NotFoundError(f"no session {session_id}")
    day = date.fromisoformat(row.local_date)
    found = days_energy(connection, user_id, day, day)[day]
    return SessionBlock(next(s for s in found.sessions if s.session_id == session_id), found)


def session_block(engine: Engine, user_id: int, session_id: int) -> SessionBlock:
    """The energy of a session with the body values of its day, and that day. Unknown, foreign or
    deleted sessions raise `NotFoundError`."""
    with db.read_transaction(engine) as connection:
        return _block_in(connection, user_id, session_id)


def session_energy(engine: Engine, user_id: int, session_id: int) -> SessionEnergy:
    """The energy of one session (see `session_block`)."""
    return session_block(engine, user_id, session_id).session


def save_measured_energy(
    engine: Engine, user_id: int, session_id: int, raw_kcal: str | None, raw_source: str | None
) -> SessionEnergy:
    """Set (or, with an empty kcal, clear) the measured kcal and source of a session, open or
    closed, in one transaction; returns the recomputed block. A refused input raises `CatalogError`
    and writes nothing; an unknown, foreign or deleted session raises `NotFoundError`."""
    draft = energy.measured_draft(raw_kcal, raw_source)
    with engine.begin() as connection:
        if queries.get_session(connection, user_id, session_id) is None:
            raise NotFoundError(f"no session {session_id}")
        queries.set_measured_energy(connection, session_id, draft.kcal, draft.provenance)
        return _block_in(connection, user_id, session_id).session
