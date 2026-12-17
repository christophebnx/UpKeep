"""Migration 0011 (N5, D-214): the default plan flag. The backfill marks the latest-start live plan
of each user, the partial index allows one live default per user, the downgrade is refused while
live plans overlap."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.storage import migrate, schema

CREATED = "2026-12-17T10:00:00Z"


def _plan(**changes: object) -> dict[str, object]:
    return {
        "user_id": 1, "name": None, "start_date": "2026-01-01", "end_date": None, "energy": 2000,
        "created_at": CREATED, "deleted_at": None, **changes,
    }  # fmt: skip


def _downgrade(engine: Engine) -> None:
    with engine.connect() as connection, connection.begin():
        migrate.command.downgrade(migrate._config(connection), "0010")


def _insert_0010(engine: Engine, *plans: dict[str, object]) -> None:
    columns = ", ".join(plans[0])
    marks = ", ".join(f":{key}" for key in plans[0])
    with engine.begin() as connection:
        for plan in plans:
            connection.execute(sa.text(f"INSERT INTO nutrition_plan ({columns}) VALUES ({marks})"), plan)


def _defaults(engine: Engine) -> list[tuple[int, int, bool]]:
    query = sa.select(
        schema.nutrition_plan.c.id, schema.nutrition_plan.c.user_id, schema.nutrition_plan.c.is_default
    )
    with engine.connect() as connection:
        return [(r.id, r.user_id, r.is_default) for r in connection.execute(query.order_by("id"))]


def test_the_backfill_marks_the_latest_start_live_plan_of_each_user(migrated_engine: Engine) -> None:
    _downgrade(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0010"
    _insert_0010(
        migrated_engine,
        _plan(start_date="2026-01-01", end_date="2026-02-28"),
        _plan(start_date="2026-03-01", end_date="2026-04-30"),
        _plan(start_date="2026-05-01"),
        _plan(start_date="2026-06-01", end_date="2026-06-30", deleted_at=CREATED),  # latest, but deleted
        _plan(user_id=2, start_date="2026-02-01"),
    )
    migrate.upgrade_to_head(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0011"
    assert _defaults(migrated_engine) == [
        (1, 1, False), (2, 1, False), (3, 1, True), (4, 1, False), (5, 2, True),
    ]  # fmt: skip


def test_the_database_refuses_a_second_live_default_but_not_a_deleted_one(migrated_engine: Engine) -> None:
    insert = sa.insert(schema.nutrition_plan)
    with migrated_engine.begin() as connection:
        connection.execute(insert.values(_plan(is_default=True)))
        connection.execute(insert.values(_plan(is_default=True, deleted_at=CREATED)))
        connection.execute(insert.values(_plan(user_id=2, is_default=True)))
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(insert.values(_plan(is_default=True, start_date="2026-05-01")))


def test_the_downgrade_is_refused_while_live_plans_overlap_else_keeps_the_rows(
    migrated_engine: Engine,
) -> None:
    insert = sa.insert(schema.nutrition_plan)
    with migrated_engine.begin() as connection:
        connection.execute(insert.values(_plan(end_date="2026-03-31", is_default=True)))
        connection.execute(insert.values(_plan(start_date="2026-03-31")))
    with pytest.raises(RuntimeError, match="cannot downgrade 0011"):
        _downgrade(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0011"
    with migrated_engine.begin() as connection:
        connection.execute(
            sa.update(schema.nutrition_plan)
            .where(schema.nutrition_plan.c.id == 2)
            .values(start_date="2026-04-01")
        )
    _downgrade(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0010"
    columns = {c["name"] for c in sa.inspect(migrated_engine).get_columns("nutrition_plan")}
    assert "is_default" not in columns
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.text("SELECT COUNT(*) FROM nutrition_plan")).scalar_one() == 2


def test_an_overlap_with_a_deleted_plan_does_not_block_the_downgrade(migrated_engine: Engine) -> None:
    insert = sa.insert(schema.nutrition_plan)
    with migrated_engine.begin() as connection:
        connection.execute(insert.values(_plan(is_default=True)))
        connection.execute(insert.values(_plan(deleted_at=CREATED)))
    _downgrade(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0010"
