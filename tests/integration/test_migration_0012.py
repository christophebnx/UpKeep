"""Revision 0012 (N6, D-310): `portion_count` on `food_entry`, `portion_id` and `portion_count` on
`recipe_item`; upgrade from 0011 keeps every row and backfills count 100 where a portion is stored,
downgrade clears the portion of a counted entry, the checks hold, a 2.2.0 snapshot restores and upgrades."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from support.populated import NOW, USER, populate

from upkeep import cli
from upkeep.config import load_settings
from upkeep.ops import restore as restore_guard
from upkeep.storage import backup, db, migrate, schema

SETTINGS = """\
server:
  host: "0.0.0.0"
  port: 8765
  public_host: "testserver"

storage:
  data_dir: "data"
"""
NEW = {"food_entry": {"portion_count"}, "recipe_item": {"portion_id", "portion_count"}}


def _downgrade(engine: sa.Engine, revision: str) -> None:
    with engine.begin() as connection:
        migrate.command.downgrade(migrate._config(connection), revision)


LATER = {"quick_entry": {"macro_set_id", "macro_set_count"}}
"""Columns of revision 0013, absent after a downgrade below it: never compared here."""


def _dump(
    engine: sa.Engine, *, without: dict[str, set[str]] | None = None
) -> dict[str, list[tuple[Any, ...]]]:
    """Every row of every table, sorted, minus the `without` columns of a table (and the tables
    and columns of later revisions)."""
    out: dict[str, list[tuple[Any, ...]]] = {}
    with engine.connect() as connection:
        for name in sorted(set(sa.inspect(engine).get_table_names()) - {"alembic_version", "macro_set"}):
            result = connection.execute(sa.text(f'SELECT * FROM "{name}"'))
            skip = (without or {}).get(name, set()) | LATER.get(name, set())
            keep = [i for i, key in enumerate(result.keys()) if key not in skip]
            out[name] = sorted(
                (tuple(row[i] for i in keep) for row in result), key=lambda row: [str(v) for v in row]
            )
    return out


def _entries(engine: sa.Engine) -> list[sa.Row[Any]]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.food_entry).order_by(schema.food_entry.c.id)))


def test_head_creates_the_columns_and_checks(migrated_engine: sa.Engine) -> None:
    inspector = sa.inspect(migrated_engine)
    for table, names in NEW.items():
        assert names <= {c["name"] for c in inspector.get_columns(table)}
        checks = {c["name"] for c in inspector.get_check_constraints(table)}
        assert {f"ck_{table}_portion_count", f"ck_{table}_portion_pair"} <= checks
    assert any(
        fk["referred_table"] == "food_portion" and fk["constrained_columns"] == ["portion_id"]
        for fk in inspector.get_foreign_keys("recipe_item")
    )


def test_upgrade_from_0011_keeps_every_row_and_backfills_count_one(migrated_engine: sa.Engine) -> None:
    populate(migrated_engine)
    head_entries = _entries(migrated_engine)
    assert any(row.portion_count == 150 for row in head_entries)
    _downgrade(migrated_engine, "0011")
    assert migrate.current_revision(migrated_engine) == "0011"
    columns = {c["name"] for c in sa.inspect(migrated_engine).get_columns("food_entry")}
    assert "portion_count" not in columns
    assert not NEW["recipe_item"] & {
        c["name"] for c in sa.inspect(migrated_engine).get_columns("recipe_item")
    }
    before = _dump(migrated_engine)
    old_entries = _entries_raw(migrated_engine)
    migrate.upgrade_to_head(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0013"
    assert _dump(migrated_engine, without=NEW) == before  # every other column of every table
    by_id = {row.id: row for row in _entries(migrated_engine)}
    chip = [row for row in old_entries if row.portion_id is not None]
    assert chip
    for row in old_entries:
        expected = 100 if row.portion_id is not None else None
        assert by_id[row.id].portion_count == expected
        assert by_id[row.id].grams == row.grams and by_id[row.id].portion_id == row.portion_id
    with migrated_engine.connect() as connection:
        items = connection.execute(sa.select(schema.recipe_item)).all()
    assert items and all(row.portion_id is None and row.portion_count is None for row in items)


def test_downgrade_clears_the_portion_of_a_counted_entry_and_keeps_the_grams(
    migrated_engine: sa.Engine,
) -> None:
    populate(migrated_engine)
    before = {row.id: row for row in _entries(migrated_engine)}
    counted = [row for row in before.values() if row.portion_count not in (None, 100)]
    one = [row for row in before.values() if row.portion_count == 100]
    plain = [row for row in before.values() if row.portion_count is None]
    assert counted and one and plain
    _downgrade(migrated_engine, "0011")
    after = {row.id: row for row in _entries_raw(migrated_engine)}
    for row in counted:
        assert after[row.id].portion_id is None and after[row.id].grams == row.grams
    for row in one:
        assert after[row.id].portion_id == row.portion_id and after[row.id].grams == row.grams
    for row in plain:
        assert after[row.id].portion_id is None and after[row.id].grams == row.grams
    assert migrate.current_revision(migrated_engine) == "0011"


def test_downgrade_then_upgrade_on_an_empty_database(migrated_engine: sa.Engine) -> None:
    _downgrade(migrated_engine, "0011")
    migrate.upgrade_to_head(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0013"


def _insert_entry(connection: sa.Connection, **values: Any) -> None:
    populated = {
        "user_id": USER,
        "food_id": _food(connection),
        "local_date": "2026-11-03",
        "meal": "lunch",
        "precision": "estimated",
        "created_at": "2026-11-03T10:00:00Z",
    }
    connection.execute(sa.insert(schema.food_entry).values({**populated, **values}))


def _food(connection: sa.Connection) -> int:
    return connection.execute(sa.select(sa.func.min(schema.food.c.id))).scalar_one()


def _portion(connection: sa.Connection) -> int:
    return connection.execute(sa.select(sa.func.min(schema.food_portion.c.id))).scalar_one()


@pytest.mark.parametrize(
    "values",
    [
        {"grams": 100, "portion_count": 100},  # a count without a portion
        {"grams": 100, "portion_count": 0},
        {"grams": 100, "portion_count": -5},
        {"servings": 100, "portion_id": "P", "portion_count": 100},  # a count on servings
        {"grams": 100, "portion_id": "P"},  # a portion without a count
    ],
)
def test_food_entry_checks_refuse_inconsistent_portions(
    migrated_engine: sa.Engine, values: dict[str, Any]
) -> None:
    populate(migrated_engine)
    with (
        pytest.raises(sa.exc.IntegrityError, match="CHECK constraint failed"),
        migrated_engine.begin() as connection,
    ):
        if values.get("portion_id") == "P":
            values = {**values, "portion_id": _portion(connection)}
        _insert_entry(connection, **values)


def test_food_entry_accepts_a_portion_with_a_count(migrated_engine: sa.Engine) -> None:
    populate(migrated_engine)
    with migrated_engine.begin() as connection:
        _insert_entry(connection, grams=10, portion_id=_portion(connection), portion_count=50)
        _insert_entry(connection, grams=10)


@pytest.mark.parametrize(
    "values",
    [
        {"portion_count": 100},
        {"portion_id": "P"},
        {"portion_id": "P", "portion_count": 0},
        {"portion_id": "P", "portion_count": -1},
    ],
)
def test_recipe_item_checks_refuse_inconsistent_portions(
    migrated_engine: sa.Engine, values: dict[str, Any]
) -> None:
    populate(migrated_engine)
    with (
        pytest.raises(sa.exc.IntegrityError, match="CHECK constraint failed"),
        migrated_engine.begin() as connection,
    ):
        source = connection.execute(sa.select(schema.recipe_item).limit(1)).one()
        base = {
            key: getattr(source, key)
            for key in source._mapping
            if key not in ("id", "portion_id", "portion_count")
        }
        if values.get("portion_id") == "P":
            values = {**values, "portion_id": _portion(connection)}
        connection.execute(sa.insert(schema.recipe_item).values({**base, "grams": 1, **values}))


def test_recipe_item_portion_must_exist(migrated_engine: sa.Engine) -> None:
    populate(migrated_engine)
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.text("PRAGMA foreign_keys=ON"))
        connection.execute(
            sa.text(
                "UPDATE recipe_item SET portion_id = 999999, portion_count = 100 "
                "WHERE id = (SELECT MIN(id) FROM recipe_item)"
            )
        )


def _refused(address: tuple[str, int], timeout: float) -> None:
    del address, timeout
    raise ConnectionRefusedError


def test_a_2_2_0_snapshot_restores_and_upgrades_with_the_backfill(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_now", lambda: NOW)
    monkeypatch.setattr(restore_guard, "_connect", _refused)
    old = tmp_path / "old.sqlite"
    engine = db.create_engine(old)
    try:
        migrate.upgrade_to_head(engine)
        populate(engine)
        _downgrade(engine, "0011")
        before = _dump(engine)
        had_portion = {row.id for row in _entries_raw(engine) if row.portion_id is not None}
    finally:
        engine.dispose()
    assert had_portion
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    assert migrate.revision_of_file(snapshot) == "0011"
    target = tmp_path / "target"
    target.mkdir()
    config = target / "settings.yaml"
    config.write_text(SETTINGS, encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["restore", str(snapshot), "--config", str(config)]) == 0
    restored = load_settings(config).database_path
    assert "at revision 0011\n" in capsys.readouterr().out
    reopened = db.create_engine(restored)
    try:
        assert migrate.current_revision(reopened) == "0013"
        assert _dump(reopened, without=NEW) == before
        counts = {row.id: row.portion_count for row in _entries(reopened)}
        assert {i for i, count in counts.items() if count == 100} == had_portion
        assert all(count is None for i, count in counts.items() if i not in had_portion)
    finally:
        reopened.dispose()


def _entries_raw(engine: sa.Engine) -> list[sa.Row[Any]]:
    with engine.connect() as connection:
        return list(connection.execute(sa.text("SELECT * FROM food_entry")))
