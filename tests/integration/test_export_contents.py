"""The export holds every stored fact and re-reads without loss (roadmap L6; D-072, D-073)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy.engine import Engine
from support.export_loader import load, read_csv_zip
from support.populated import NOW, populate

from upkeep.domain import export as rules
from upkeep.domain.export import ExportError
from upkeep.services import export
from upkeep.storage import db, migrate
from upkeep.storage import export as contents
from upkeep.storage.export import SECRET_COLUMNS

VERSION = "1.0.0"
# Columns that can never be set (reason each). Expected empty.
ALWAYS_NULL: set[str] = set()


@pytest.fixture
def populated(migrated_engine: Engine) -> Engine:
    populate(migrated_engine)
    return migrated_engine


def _dump(engine: Engine) -> dict[str, list[dict[str, object]]]:
    with engine.begin() as connection:
        return contents.dump(connection)


def _database_columns(engine: Engine) -> dict[str, list[str]]:
    """Tables and columns of the migrated database itself (not of `schema.py`)."""
    with engine.connect() as connection:
        names = [
            row[0]
            for row in connection.exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                "AND name != 'alembic_version'"
            )
        ]
        return {
            name: [row[1] for row in connection.exec_driver_sql(f"PRAGMA table_info({name})")]
            for name in names
        }


def test_every_table_and_column_is_exported_except_the_secrets(migrated_engine: Engine) -> None:
    columns = contents.exported_columns()
    stored = _database_columns(migrated_engine)
    assert set(columns) == set(stored)
    for name, names in stored.items():
        expected = [column for column in names if (name, column) not in SECRET_COLUMNS]
        assert columns[name] == expected, name
    assert "token_hash" not in columns["device"]
    assert "code_hash" not in columns["pairing_code"]


def test_tables_come_parents_first() -> None:
    order = list(contents.exported_columns())
    assert order.index("session") < order.index("session_exercise") < order.index("set_entry")
    assert order.index("set_entry") < order.index("set_value")
    assert order.index("device") < order.index("pairing_code")


def test_population_fills_every_table(populated: Engine) -> None:
    assert all(_dump(populated).values())


def test_population_fills_every_column(populated: Engine) -> None:
    dump = _dump(populated)
    empty = [
        f"{table}.{column}"
        for table, names in contents.exported_columns().items()
        for column in names
        if all(row[column] is None for row in dump[table])
    ]
    assert sorted(set(empty) - ALWAYS_NULL) == []
    assert set(empty) >= ALWAYS_NULL, "an allowlisted column is now filled: drop it from ALWAYS_NULL"


def test_json_export_reads_back_as_the_dump(populated: Engine) -> None:
    file = export.export(populated, "json", NOW, VERSION)
    meta, tables = rules.read_json(file.data)
    assert meta == rules.ExportMeta(2, VERSION, migrate.head_revision(), NOW)
    assert tables == _dump(populated)
    assert file.rows == sum(len(rows) for rows in tables.values())
    assert file.file_name == "upkeep-20261103T184200Z.json"
    assert file.media_type == "application/json; charset=utf-8"


def test_json_export_holds_no_secret(populated: Engine) -> None:
    with populated.connect() as connection:
        hashes = [
            row[0]
            for row in connection.exec_driver_sql(
                "SELECT token_hash FROM device WHERE token_hash IS NOT NULL "
                "UNION SELECT code_hash FROM pairing_code"
            )
        ]
    data = export.export(populated, "json", NOW, VERSION).data.decode()
    assert hashes
    assert not any(value in data for value in hashes)


def test_soft_deleted_and_archived_rows_are_exported(populated: Engine) -> None:
    tables = rules.read_json(export.export(populated, "json", NOW, VERSION).data)[1]
    for name in ("session", "set_entry", "template_slot", "rm_measured"):
        assert any(row["deleted_at"] for row in tables[name]), name
    for name in ("exercise", "variable", "template"):
        assert any(row["archived_at"] for row in tables[name]), name
    assert any(row["revoked_at"] for row in tables["device"])


def test_json_export_loads_into_a_fresh_database_without_loss(populated: Engine, tmp_path: Path) -> None:
    tables = rules.read_json(export.export(populated, "json", NOW, VERSION).data)[1]
    fresh = db.create_engine(tmp_path / "fresh.sqlite")
    try:
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, tables)
        assert _dump(fresh) == _dump(populated)
    finally:
        fresh.dispose()


def test_csv_export_reads_back_as_the_dump(populated: Engine) -> None:
    file = export.export(populated, "csv", NOW, VERSION)
    header, tables = read_csv_zip(file.data)
    assert header["format"] == rules.FORMAT
    assert header["schema_revision"] == migrate.head_revision()
    assert list(tables) == list(contents.exported_columns())
    assert tables == _dump(populated)
    assert file.file_name == "upkeep-20261103T184200Z-csv.zip"
    assert file.media_type == "application/zip"


def test_empty_database_exports(migrated_engine: Engine) -> None:
    tables = rules.read_json(export.export(migrated_engine, "json", NOW, VERSION).data)[1]
    assert set(tables) == set(contents.exported_columns())
    assert not any(tables.values())


def test_export_is_deterministic(populated: Engine) -> None:
    first = export.export(populated, "json", NOW, VERSION).data
    assert first == export.export(populated, "json", NOW, VERSION).data
    assert json.loads(first)["app_version"] == VERSION


def test_unknown_format_is_refused(migrated_engine: Engine) -> None:
    with pytest.raises(ExportError) as caught:
        export.export(migrated_engine, "xml", NOW, VERSION)
    assert caught.value.code == "unknown_format"


def test_export_neither_waits_for_nor_sees_a_pending_write(
    populated: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db, "BUSY_TIMEOUT_MS", 0)  # a wait for the write lock would fail at once
    before = rules.read_json(export.export(populated, "json", NOW, VERSION).data)[1]
    populated.dispose()  # new connections take the patched timeout
    with populated.begin() as writer:  # holds the write lock (BEGIN IMMEDIATE)
        writer.exec_driver_sql("INSERT INTO app_setting (user_id, key, value) VALUES (1, 'pending', 'x')")
        during = export.export(populated, "json", NOW, VERSION)
    assert rules.read_json(during.data)[1] == before
    assert json.loads(during.data)["schema_revision"] == migrate.head_revision()


def test_read_transaction_begins_deferred_and_writes_stay_immediate(migrated_engine: Engine) -> None:
    with db.read_transaction(migrated_engine) as reader:
        assert reader.exec_driver_sql("SELECT count(*) FROM app_setting").scalar_one() >= 0
        with migrated_engine.begin() as writer:  # the reader holds no write lock
            writer.exec_driver_sql("INSERT INTO app_setting (user_id, key, value) VALUES (1, 'w', 'x')")
        assert reader.exec_driver_sql("SELECT count(*) FROM app_setting WHERE key = 'w'").scalar_one() == 0


def test_the_food_log_tables_are_exported_with_their_removed_rows(populated: Engine) -> None:
    """N3: recipe, recipe_item, food_entry and food_day, soft-deleted rows and the unmarked day included."""
    meta, tables = rules.read_json(export.export(populated, "json", NOW, VERSION).data)
    order = list(tables)
    assert order.index("food") < order.index("recipe") < order.index("recipe_item")
    assert order.index("food_portion") < order.index("food_entry")
    assert len(tables["recipe"]) == 1 and tables["recipe"][0]["cooked_grams"] == 900
    assert sorted(bool(row["deleted_at"]) for row in tables["recipe_item"]) == [False, False, False, True]
    assert sum(bool(row["deleted_at"]) for row in tables["food_entry"]) == 1
    assert {row["grams"] is None for row in tables["food_entry"]} == {
        True,
        False,
    }  # servings and grams entries
    assert any(row["portion_id"] for row in tables["food_entry"])
    assert sorted(bool(row["completed_at"]) for row in tables["food_day"]) == [False, True]
    assert meta.schema_revision == migrate.head_revision()


def test_session_logged_after_the_fact_is_exported(populated: Engine) -> None:
    dump = _dump(populated)
    past = next(r for r in dump["session"] if r["local_date"] == "2026-11-02")
    assert past["status"] == "closed" and past["ended_at"] > past["started_at"]
    rows = {r["id"] for r in dump["session_exercise"] if r["session_id"] == past["id"]}
    sets = [r for r in dump["set_entry"] if r["session_exercise_id"] in rows]
    assert len(sets) == 2 and {r["completed_at"] for r in sets} == {past["started_at"]}


def test_past_session_times_survive_the_json_and_csv_round_trips(populated: Engine, tmp_path: Path) -> None:
    def past(tables: dict[str, list[dict[str, object]]]) -> tuple[object, ...]:
        row = next(r for r in tables["session"] if r["local_date"] == "2026-11-02")
        rows = {r["id"] for r in tables["session_exercise"] if r["session_id"] == row["id"]}
        done = sorted(str(r["completed_at"]) for r in tables["set_entry"] if r["session_exercise_id"] in rows)
        return row["started_at"], row["ended_at"], row["status"], tuple(done)

    expected = ("2026-11-02T17:00:00Z", "2026-11-02T18:15:00Z", "closed", ("2026-11-02T17:00:00Z",) * 2)
    from_json = rules.read_json(export.export(populated, "json", NOW, VERSION).data)[1]
    from_csv = read_csv_zip(export.export(populated, "csv", NOW, VERSION).data)[1]
    assert past(from_json) == past(from_csv) == expected
    fresh = db.create_engine(tmp_path / "fresh.sqlite")
    try:
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, from_json)
        assert past(_dump(fresh)) == expected
    finally:
        fresh.dispose()
