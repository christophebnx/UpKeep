"""Upgrade of a 2.3.0 database (head 0012) to 2.4.0 (head 0013, R6): `upkeep migrate` and
`upkeep restore` keep every 2.3 row (quick entries get two NULL link columns, portion counts
stay), the upgraded database takes the 2.4 rows (saved sets, one archived, and quick entries
logged from a set with a count of 2 and 0,5), the macros day counts them, a snapshot restores them
all and the JSON export re-reads without loss.

The 2.3.0 database is the populated head database downgraded to 0012 by the shipped downgrade
(`test_migration_0013` checks what it clears); it holds quick entries and entries by portion
count."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest
import sqlalchemy as sa
from support.export_loader import load
from support.populated import NOW, USER, populate

from upkeep import cli
from upkeep.cli import main
from upkeep.config import load_settings
from upkeep.domain import export as rules
from upkeep.ops import restore as restore_guard
from upkeep.services import export, food_log, macro_sets, macros
from upkeep.services.macro_sets import MacroSetForm
from upkeep.storage import backup, db, migrate
from upkeep.storage import export as contents

TWO_THREE_HEAD = "0012"
TWO_FOUR_HEAD = "0013"
DAY = date(2026, 11, 1)
TODAY = date(2026, 11, 3)
SETTINGS = """\
server:
  host: "0.0.0.0"
  port: 8765
  public_host: "testserver"

storage:
  data_dir: "data"
"""


def _settings_file(folder: Path) -> Path:
    folder.mkdir()
    path = folder / "settings.yaml"
    path.write_text(SETTINGS, encoding="utf-8")
    return path


def _refused(address: tuple[str, int], timeout: float) -> None:
    del address, timeout
    raise ConnectionRefusedError


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fixed CLI clock; no server answers the restore probe."""
    monkeypatch.setattr(cli, "_now", lambda: NOW)
    monkeypatch.setattr(restore_guard, "_connect", _refused)


def _build_2_3(path: Path) -> None:
    """A populated database at revision 0012 (2.3.0): quick entries and portion counts included."""
    engine = db.create_engine(path)
    try:
        migrate.upgrade_to_head(engine)
        populate(engine)
        with engine.begin() as connection:
            migrate.command.downgrade(migrate._config(connection), TWO_THREE_HEAD)
    finally:
        engine.dispose()
    assert migrate.revision_of_file(path) == TWO_THREE_HEAD


def _rows(path: Path) -> dict[str, list[tuple[object, ...]]]:
    """Every row of every table, by table, ordered by rowid (`alembic_version` excluded)."""
    connection = sqlite3.connect(path)
    try:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                "AND name != 'alembic_version' ORDER BY name"
            )
        ]
        return {name: connection.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall() for name in names}
    finally:
        connection.close()


def _columns(path: Path, table: str) -> list[str]:
    connection = sqlite3.connect(path)
    try:
        return [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]
    finally:
        connection.close()


def _assert_2_3_rows_kept(before: dict[str, list[tuple[object, ...]]], path: Path) -> None:
    """Every 2.3 row is kept; 0013 adds the empty `macro_set` table and appends `macro_set_id`,
    `macro_set_count` (NULL) to `quick_entry` (D-350)."""
    assert before["quick_entry"]  # the 2.3 database holds quick entries
    count = _columns(path, "food_entry").index("portion_count")
    assert any(row[count] not in (None, 100) for row in before["food_entry"])  # a count of 1,5
    after = _rows(path)
    assert set(after) == set(before) | {"macro_set"} and after["macro_set"] == []
    for name, rows in before.items():
        expected = [(*row, None, None) for row in rows] if name == "quick_entry" else rows
        assert after[name] == expected, name


def test_migrate_upgrades_a_2_3_database_and_keeps_its_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _settings_file(tmp_path / "instance")
    database = load_settings(config).database_path
    database.parent.mkdir()
    _build_2_3(database)
    before = _rows(database)
    assert "macro_set" not in before and "macro_set_id" not in _columns(database, "quick_entry")
    capsys.readouterr()

    assert main(["migrate", "--config", str(config)]) == 0

    out = capsys.readouterr().out
    assert out.startswith("backup ")
    snapshot = Path(out.splitlines()[0].removeprefix("backup "))
    assert migrate.revision_of_file(snapshot) == TWO_THREE_HEAD  # the pre-upgrade snapshot
    assert migrate.revision_of_file(database) == TWO_FOUR_HEAD == migrate.head_revision()
    _assert_2_3_rows_kept(before, database)


def test_restore_of_a_2_3_snapshot_upgrades_it_and_keeps_its_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = tmp_path / "old.sqlite"
    _build_2_3(old)
    before = _rows(old)
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    target = _settings_file(tmp_path / "target")
    capsys.readouterr()

    assert main(["restore", str(snapshot), "--config", str(target)]) == 0

    restored = load_settings(target).database_path
    assert capsys.readouterr().out == (
        f"restored {snapshot} as {restored} at revision {TWO_THREE_HEAD}\n"
        f"database {restored} at revision {TWO_FOUR_HEAD}\n"
    )
    _assert_2_3_rows_kept(before, restored)


def _write_2_4_rows(engine: sa.Engine) -> tuple[int, list[int]]:
    """A set logged twice (2 and 0,5 items) and an archived set; returns the set and entry ids."""
    burger = macro_sets.create(
        engine, USER, MacroSetForm("Burger — Chez Paul", {"energy": "900", "protein": "40"}), NOW
    )
    old = macro_sets.create(engine, USER, MacroSetForm("Plat archivé", {"energy": "500"}), NOW)
    macro_sets.set_archived(engine, USER, old, NOW)
    entries = [
        food_log.log_set(engine, USER, DAY, burger, "lunch", count, NOW, TODAY).entry_id
        for count in ("2", "0,5")
    ]
    return burger, entries


def _assert_2_4_rows(path: Path, set_id: int, entry_ids: list[int]) -> None:
    connection = sqlite3.connect(path)
    try:
        assert connection.execute(
            "SELECT name, energy, protein, archived_at IS NULL FROM macro_set ORDER BY id"
        ).fetchall() == [("Burger — Chez Paul", 900, 40_000, 1), ("Plat archivé", 500, None, 0)]
        rows = connection.execute(
            f"SELECT energy, protein, macro_set_id, macro_set_count FROM quick_entry "
            f"WHERE id IN ({', '.join('?' * len(entry_ids))}) ORDER BY id",
            entry_ids,
        ).fetchall()
        assert rows == [(1800, 80_000, set_id, 200), (450, 20_000, set_id, 50)]
    finally:
        connection.close()


def test_an_upgraded_database_takes_2_4_rows_and_restores_and_exports_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _settings_file(tmp_path / "instance")
    database = load_settings(config).database_path
    database.parent.mkdir()
    _build_2_3(database)
    assert main(["migrate", "--config", str(config)]) == 0
    engine = db.create_engine(database)
    fresh = db.create_engine(tmp_path / "fresh.sqlite")
    try:

        def eaten_kcal() -> int:
            eaten = macros.day_macros(engine, USER, DAY).day.eaten
            return 0 if eaten is None else eaten.values["energy"]

        before = eaten_kcal()
        set_id, entry_ids = _write_2_4_rows(engine)
        _assert_2_4_rows(database, set_id, entry_ids)
        assert eaten_kcal() - before == 1800 + 450  # the macros day (N7) counts both set entries

        snapshot = backup.take_snapshot(database, tmp_path / "snaps", NOW)
        target = _settings_file(tmp_path / "target")
        capsys.readouterr()
        assert main(["restore", str(snapshot), "--config", str(target)]) == 0
        restored = load_settings(target).database_path
        assert _rows(restored) == _rows(database)
        _assert_2_4_rows(restored, set_id, entry_ids)

        data = export.export(engine, "json", NOW, "2.4.0").data
        header, tables = rules.read_json(data)
        assert header.schema_revision == TWO_FOUR_HEAD and header.format_version == 2
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, tables)
        with engine.begin() as source, fresh.begin() as copy:
            assert contents.dump(copy) == contents.dump(source)
    finally:
        engine.dispose()
        fresh.dispose()
