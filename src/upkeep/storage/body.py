"""Body measurement queries (SQLAlchemy Core) on a caller's `Connection`, no rule decided here
(B1, D-110): `domain/body` validates, `services/body` orchestrates. Measurements are soft-deleted
(`deleted_at`); every read and write is scoped to the user and to live rows."""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from upkeep.domain.body import MeasurementDraft
from upkeep.storage import provenance
from upkeep.storage.schema import body_measurement as table


def insert(connection: sa.Connection, user_id: int, draft: MeasurementDraft, created_at: str) -> int:
    """Insert a measurement and return its id."""
    values = {
        "user_id": user_id,
        "metric_key": draft.metric_key,
        "value": draft.value,
        "measured_on": draft.measured_on,
        "note": draft.note,
        "created_at": created_at,
        **provenance.values(draft.provenance, table),
    }
    return int(connection.execute(sa.insert(table).values(values)).inserted_primary_key[0])


def _live(user_id: int) -> sa.ColumnElement[bool]:
    return sa.and_(table.c.user_id == user_id, table.c.deleted_at.is_(None))


def update(connection: sa.Connection, measurement_id: int, draft: MeasurementDraft) -> None:
    """Rewrite value, date, provenance and note of a live measurement; never its metric."""
    values = {
        "value": draft.value,
        "measured_on": draft.measured_on,
        "note": draft.note,
        **provenance.values(draft.provenance, table),
    }
    connection.execute(
        sa.update(table).where(table.c.id == measurement_id, table.c.deleted_at.is_(None)).values(values)
    )


def get(connection: sa.Connection, user_id: int, measurement_id: int) -> sa.Row | None:
    """The live measurement `measurement_id` of `user_id`, or None."""
    return connection.execute(sa.select(table).where(table.c.id == measurement_id, _live(user_id))).first()


def readings(connection: sa.Connection, user_id: int, metric_key: str) -> Sequence[sa.Row]:
    """The live readings of one metric, oldest first by `(measured_on, id)`."""
    query = (
        sa.select(table)
        .where(table.c.metric_key == metric_key, _live(user_id))
        .order_by(table.c.measured_on, table.c.id)
    )
    return connection.execute(query).all()


def latest_by_metric(connection: sa.Connection, user_id: int) -> dict[str, sa.Row]:
    """The latest live reading (by `(measured_on, id)`) of each metric the user has."""
    rank = (
        sa.func.row_number()
        .over(partition_by=table.c.metric_key, order_by=(table.c.measured_on.desc(), table.c.id.desc()))
        .label("rank")
    )
    ranked = sa.select(table, rank).where(_live(user_id)).subquery()
    rows = connection.execute(sa.select(ranked).where(ranked.c.rank == 1)).all()
    return {row.metric_key: row for row in rows}


def page(
    connection: sa.Connection,
    user_id: int,
    *,
    limit: int,
    metric_key: str | None = None,
    before_id: int | None = None,
) -> Sequence[sa.Row]:
    """Up to `limit` live measurements, newest first by `(measured_on, id)`, of one metric when
    given, after the measurement `before_id` when given (keyset, stable when a row is deleted
    between pages; an unknown id → empty)."""
    query = (
        sa.select(table)
        .where(_live(user_id))
        .order_by(table.c.measured_on.desc(), table.c.id.desc())
        .limit(limit)
    )
    if metric_key is not None:
        query = query.where(table.c.metric_key == metric_key)
    if before_id is not None:
        anchor = connection.execute(
            sa.select(table.c.measured_on, table.c.id).where(
                table.c.id == before_id, table.c.user_id == user_id
            )
        ).first()
        if anchor is None:
            return []
        query = query.where(
            sa.or_(
                table.c.measured_on < anchor.measured_on,
                sa.and_(table.c.measured_on == anchor.measured_on, table.c.id < anchor.id),
            )
        )
    return connection.execute(query).all()


def soft_delete(connection: sa.Connection, measurement_id: int, deleted_at: str) -> None:
    """Soft delete a live measurement."""
    connection.execute(
        sa.update(table)
        .where(table.c.id == measurement_id, table.c.deleted_at.is_(None))
        .values(deleted_at=deleted_at)
    )
