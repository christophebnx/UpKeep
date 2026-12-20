"""Revision 0013 (N9, D-350): the `macro_set` table and the `macro_set_id` / `macro_set_count`
columns of `quick_entry`: upgrade from 0012 with data keeps every row (links NULL), downgrade keeps
the entries' values, the checks hold, upgrade from empty equals the model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from support.populated import populate

from upkeep.storage import migrate, schema

NEW = {"macro_set_id", "macro_set_count"}


def _downgrade(engine: sa.Engine, revision: str) -> None:
    with engine.begin() as connection:
        migrate.command.downgrade(migrate._config(connection), revision)


def _quick(engine: sa.Engine, columns: str = "*") -> list[tuple[Any, ...]]:
    with engine.connect() as connection:
        rows = connection.execute(sa.text(f"SELECT {columns} FROM quick_entry ORDER BY id"))
        return [tuple(row) for row in rows]


def test_head_has_the_table_columns_checks_and_foreign_key(migrated_engine: sa.Engine) -> None:
    assert migrate.current_revision(migrated_engine) == "0013"
    inspector = sa.inspect(migrated_engine)
    assert "macro_set" in inspector.get_table_names()
    assert {c["name"] for c in inspector.get_columns("quick_entry")} >= NEW
    checks = {c["name"] for c in inspector.get_check_constraints("quick_entry")}
    assert {"ck_quick_entry_macro_set_count", "ck_quick_entry_macro_set_pair"} <= checks
    assert "ck_macro_set_energy_required" in {c["name"] for c in inspector.get_check_constraints("macro_set")}
    assert any(
        fk["referred_table"] == "macro_set" and fk["constrained_columns"] == ["macro_set_id"]
        for fk in inspector.get_foreign_keys("quick_entry")
    )
    assert any(ix["column_names"] == ["user_id"] for ix in inspector.get_indexes("macro_set"))


def test_upgrade_from_0012_with_data_keeps_quick_entries_and_nulls_the_links(
    migrated_engine: sa.Engine,
) -> None:
    populate(migrated_engine)
    names = [c.name for c in schema.quick_entry.columns if c.name not in NEW]
    before = _quick(migrated_engine, ", ".join(names))
    assert any(row for row in _quick(migrated_engine, "macro_set_id") if row[0] is not None)
    _downgrade(migrated_engine, "0012")
    assert migrate.current_revision(migrated_engine) == "0012"
    assert "macro_set" not in sa.inspect(migrated_engine).get_table_names()
    assert not NEW & {c["name"] for c in sa.inspect(migrated_engine).get_columns("quick_entry")}
    assert _quick(migrated_engine, ", ".join(names)) == before  # the facts survive the downgrade
    migrate.upgrade_to_head(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0013"
    assert _quick(migrated_engine, ", ".join(names)) == before
    assert all(row == (None, None) for row in _quick(migrated_engine, "macro_set_id, macro_set_count"))
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.macro_set)).scalar_one() == 0


def test_upgrade_from_empty_equals_the_model(migrated_engine: sa.Engine) -> None:
    inspector = sa.inspect(migrated_engine)
    for table in (schema.macro_set, schema.quick_entry):
        assert [c["name"] for c in inspector.get_columns(table.name)] == [c.name for c in table.columns]


def test_downgrade_then_upgrade_on_an_empty_database(migrated_engine: sa.Engine) -> None:
    _downgrade(migrated_engine, "0012")
    migrate.upgrade_to_head(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0013"


def _set(connection: sa.Connection, **values: Any) -> int:
    base = {"user_id": 1, "name": "Pizza", "energy": 1000, "created_at": "2026-11-03T10:00:00Z"}
    return int(
        connection.execute(sa.insert(schema.macro_set).values({**base, **values})).inserted_primary_key[0]
    )


def _quick_row(connection: sa.Connection, **values: Any) -> None:
    base = {"user_id": 1, "local_date": "2026-11-03", "meal": "lunch", "energy": 500,
            "created_at": "2026-11-03T10:00:00Z"}  # fmt: skip
    connection.execute(sa.insert(schema.quick_entry).values({**base, **values}))


@pytest.mark.parametrize(
    "values",
    [{"energy": None}, {"energy": 0}, {"energy": -1}, {"protein": -1}, {"salt": -5}, {"name": None}],
)
def test_the_database_refuses_an_invalid_set(migrated_engine: sa.Engine, values: dict[str, Any]) -> None:
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        _set(connection, **values)


def test_the_database_accepts_an_energy_only_set(migrated_engine: sa.Engine) -> None:
    with migrated_engine.begin() as connection:
        _set(connection)


@pytest.mark.parametrize(
    "values",
    [
        {"macro_set_count": 100},  # a count without a set
        {"macro_set_id": "S"},  # a set without a count
        {"macro_set_id": "S", "macro_set_count": 0},
        {"macro_set_id": "S", "macro_set_count": -50},
    ],
)
def test_the_database_refuses_inconsistent_links(migrated_engine: sa.Engine, values: dict[str, Any]) -> None:
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        if values.get("macro_set_id") == "S":
            values = {**values, "macro_set_id": _set(connection)}
        _quick_row(connection, **values)


def test_the_database_accepts_a_link_and_refuses_a_dangling_one(migrated_engine: sa.Engine) -> None:
    with migrated_engine.begin() as connection:
        _quick_row(connection, macro_set_id=_set(connection), macro_set_count=150)
        _quick_row(connection)
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.text("PRAGMA foreign_keys=ON"))
        _quick_row(connection, macro_set_id=9999, macro_set_count=100)


def _refused(address: tuple[str, int], timeout: float) -> None:
    del address, timeout
    raise ConnectionRefusedError


def test_a_2_3_0_snapshot_restores_and_upgrades(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from support.populated import NOW

    from upkeep import cli
    from upkeep.config import load_settings
    from upkeep.ops import restore as restore_guard
    from upkeep.storage import backup, db

    monkeypatch.setattr(cli, "_now", lambda: NOW)
    monkeypatch.setattr(restore_guard, "_connect", _refused)
    old = tmp_path / "old.sqlite"
    engine = db.create_engine(old)
    try:
        migrate.upgrade_to_head(engine)
        populate(engine)
        _downgrade(engine, "0012")
        before = _quick(engine)
    finally:
        engine.dispose()
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    assert migrate.revision_of_file(snapshot) == "0012"
    target = tmp_path / "target"
    target.mkdir()
    config = target / "settings.yaml"
    config.write_text(
        'server:\n  host: "0.0.0.0"\n  port: 8765\n  public_host: "testserver"\n\n'
        'storage:\n  data_dir: "data"\n',
        encoding="utf-8",
    )
    assert cli.main(["restore", str(snapshot), "--config", str(config)]) == 0
    assert "at revision 0012\n" in capsys.readouterr().out
    reopened = db.create_engine(load_settings(config).database_path)
    try:
        assert migrate.current_revision(reopened) == "0013"
        names = ", ".join(c.name for c in schema.quick_entry.columns if c.name not in NEW)
        assert len(_quick(reopened)) == len(before)
        assert _quick(reopened, "macro_set_id, macro_set_count") == [(None, None)] * len(before)
        assert names
    finally:
        reopened.dispose()
