"""Body measurement queries on a real database (B1, D-110)."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import body
from upkeep.domain.metrics import get as metric
from upkeep.storage import body as queries
from upkeep.storage import provenance

USER = 1
STAMP = "2026-12-16T08:00:00Z"


def add(
    engine: Engine, key: str, value: str, day: str, method: str = "", confidence: str = "", user: int = USER
) -> int:
    draft = body.measurement_draft(metric(key), value, day, method, confidence, "", today="2026-12-16")
    with engine.begin() as connection:
        return queries.insert(connection, user, draft, STAMP)


def test_insert_get_and_provenance_round_trip(migrated_engine: Engine) -> None:
    known = add(migrated_engine, "body.weight", "99,4", "2026-12-15", "scale", "high")
    unknown = add(migrated_engine, "body.body_fat", "31", "2026-12-15")
    with migrated_engine.connect() as connection:
        first = queries.get(connection, USER, known)
        second = queries.get(connection, USER, unknown)
        assert queries.get(connection, 2, known) is None
    assert first is not None and second is not None
    assert (first.value, provenance.of(first).method, provenance.of(first).confidence) == (
        99_400,
        "scale",
        "high",
    )
    assert provenance.of(second).is_unknown


def test_update_keeps_the_metric(migrated_engine: Engine) -> None:
    row_id = add(migrated_engine, "body.weight", "99", "2026-12-14")
    draft = body.measurement_draft(
        metric("body.weight"), "98,5", "2026-12-13", "scale", "", "n", today="2026-12-16"
    )
    with migrated_engine.begin() as connection:
        queries.update(connection, row_id, draft)
        row = queries.get(connection, USER, row_id)
    assert row is not None
    assert (row.metric_key, row.value, row.measured_on, row.method, row.note) == (
        "body.weight",
        98_500,
        "2026-12-13",
        "scale",
        "n",
    )


def test_readings_latest_and_soft_delete(migrated_engine: Engine) -> None:
    first = add(migrated_engine, "body.weight", "100", "2026-12-01")
    second = add(migrated_engine, "body.weight", "99", "2026-12-03")
    third = add(migrated_engine, "body.weight", "98", "2026-12-03")
    add(migrated_engine, "body.waist", "95", "2026-12-02")
    add(migrated_engine, "body.weight", "50", "2026-12-04", user=2)
    with migrated_engine.begin() as connection:
        assert [row.id for row in queries.readings(connection, USER, "body.weight")] == [first, second, third]
        latest = queries.latest_by_metric(connection, USER)
        assert (latest["body.weight"].id, set(latest)) == (third, {"body.weight", "body.waist"})
        queries.soft_delete(connection, third, STAMP)
        assert queries.latest_by_metric(connection, USER)["body.weight"].id == second
        assert queries.get(connection, USER, third) is None
        assert [row.id for row in queries.readings(connection, USER, "body.weight")] == [first, second]
        stored = connection.execute(
            sa.select(queries.table.c.deleted_at).where(queries.table.c.id == third)
        ).scalar_one()
    assert stored == STAMP


def test_page_is_keyset_newest_first_and_filtered(migrated_engine: Engine) -> None:
    ids = [add(migrated_engine, "body.weight", "90", f"2026-12-{day:02d}") for day in (1, 2, 2, 3)]
    waist = add(migrated_engine, "body.waist", "90", "2026-12-02")
    with migrated_engine.connect() as connection:
        everything = [row.id for row in queries.page(connection, USER, limit=10)]
        assert everything == [ids[3], waist, ids[2], ids[1], ids[0]]
        first = queries.page(connection, USER, limit=2)
        rest = queries.page(connection, USER, limit=10, before_id=first[-1].id)
        assert [row.id for row in first] + [row.id for row in rest] == everything
        only = queries.page(connection, USER, limit=10, metric_key="body.waist")
        assert [row.id for row in only] == [waist]
        assert queries.page(connection, USER, limit=10, before_id=9999) == []


def test_empty_user_has_nothing(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        assert queries.latest_by_metric(connection, USER) == {}
        assert queries.page(connection, USER, limit=5) == []
