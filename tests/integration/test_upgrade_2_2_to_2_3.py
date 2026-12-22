"""Upgrade of a 2.2.0 database (head 0011) to 2.3.0 (head 0012, R5): `upkeep migrate` and
`upkeep restore` keep every 2.2 row (entries logged with a portion get the count 1, D-310), the
upgraded database takes the 2.3 rows (a day entry and a recipe ingredient by portion count), the
macros day reads them, a snapshot restores them all and the JSON export re-reads without loss.

The 2.2.0 database is the populated head database downgraded to 0011 by the shipped downgrade
(`test_migration_0012` checks what it clears); it holds entries with a portion (a chip, 1 portion)."""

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
from upkeep.services import export, food_log, foods, macros, recipes
from upkeep.services.food_log import EntryInput
from upkeep.services.recipes import RecipeForm
from upkeep.storage import backup, db, migrate
from upkeep.storage import export as contents

TWO_TWO_HEAD = "0011"
TWO_THREE_HEAD = "0013"
DAY = date(2026, 11, 1)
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


def _build_2_2(path: Path) -> None:
    """A populated database at revision 0011 (2.2.0), entries with a portion included."""
    engine = db.create_engine(path)
    try:
        migrate.upgrade_to_head(engine)
        populate(engine)
        with engine.begin() as connection:
            migrate.command.downgrade(migrate._config(connection), TWO_TWO_HEAD)
    finally:
        engine.dispose()
    assert migrate.revision_of_file(path) == TWO_TWO_HEAD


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


def _assert_2_2_rows_kept(before: dict[str, list[tuple[object, ...]]], path: Path) -> None:
    """Every 2.2 row is kept; 0012 appends `portion_count` (100 where a portion is stored) to
    `food_entry`, and `portion_id`, `portion_count` (NULL) to `recipe_item` (D-310)."""
    after = _rows(path)
    assert set(after) == set(before) | {"macro_set"} and after["macro_set"] == []
    portion = _columns(path, "food_entry").index("portion_id")
    with_portion = [row for row in before["food_entry"] if row[portion] is not None]
    assert with_portion  # the 2.2 database holds chip entries
    for name, rows in before.items():
        if name == "food_entry":
            expected = [(*row, 100 if row[portion] is not None else None) for row in rows]
        elif name in ("recipe_item", "quick_entry"):  # 0012 and 0013 append two NULL columns
            expected = [(*row, None, None) for row in rows]
        else:
            expected = rows
        assert after[name] == expected, name


def test_migrate_upgrades_a_2_2_database_and_keeps_its_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _settings_file(tmp_path / "instance")
    database = load_settings(config).database_path
    database.parent.mkdir()
    _build_2_2(database)
    before = _rows(database)
    assert "portion_count" not in _columns(database, "food_entry")
    capsys.readouterr()

    assert main(["migrate", "--config", str(config)]) == 0

    out = capsys.readouterr().out
    assert out.startswith("backup ")
    snapshot = Path(out.splitlines()[0].removeprefix("backup "))
    assert migrate.revision_of_file(snapshot) == TWO_TWO_HEAD  # the pre-upgrade snapshot
    assert migrate.revision_of_file(database) == TWO_THREE_HEAD == migrate.head_revision()
    _assert_2_2_rows_kept(before, database)


def test_restore_of_a_2_2_snapshot_upgrades_it_and_keeps_its_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = tmp_path / "old.sqlite"
    _build_2_2(old)
    before = _rows(old)
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    target = _settings_file(tmp_path / "target")
    capsys.readouterr()

    assert main(["restore", str(snapshot), "--config", str(target)]) == 0

    restored = load_settings(target).database_path
    assert capsys.readouterr().out == (
        f"restored {snapshot} as {restored} at revision {TWO_TWO_HEAD}\n"
        f"database {restored} at revision {TWO_THREE_HEAD}\n"
    )
    _assert_2_2_rows_kept(before, restored)


def _write_2_3_rows(engine: sa.Engine) -> tuple[int, int]:
    """A day entry of three egg portions and an ingredient of 1,5 egg portions in a new recipe."""
    egg = next(f.id for f in foods.list_foods(engine, USER) if f.name == "Oeuf dur")
    portion = next(p.id for p in foods.get_detail(engine, USER, egg).portions)
    entry = EntryInput("breakfast", egg, portion_id=portion, count="3")
    (entry_id,) = food_log.add_entries(engine, USER, DAY, [entry], NOW, date(2026, 11, 3))
    recipe = recipes.create(engine, USER, RecipeForm("Omelette 2.3", "1", None), NOW)
    item_id = recipes.add_item(engine, USER, recipe, egg, None, portion_id=portion, raw_count="1,5")
    return entry_id, item_id


def _assert_2_3_rows(path: Path, entry_id: int, item_id: int) -> None:
    connection = sqlite3.connect(path)
    try:
        assert connection.execute(
            "SELECT grams, portion_count FROM food_entry WHERE id = ?", (entry_id,)
        ).fetchall() == [(150, 300)]
        assert connection.execute(
            "SELECT grams, portion_count FROM recipe_item WHERE id = ?", (item_id,)
        ).fetchall() == [(75, 150)]
    finally:
        connection.close()


def test_an_upgraded_database_takes_2_3_rows_and_restores_and_exports_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _settings_file(tmp_path / "instance")
    database = load_settings(config).database_path
    database.parent.mkdir()
    _build_2_2(database)
    assert main(["migrate", "--config", str(config)]) == 0
    engine = db.create_engine(database)
    fresh = db.create_engine(tmp_path / "fresh.sqlite")
    try:

        def eaten_kcal() -> int:
            eaten = macros.day_macros(engine, USER, DAY).day.eaten
            return 0 if eaten is None else eaten.values["energy"]

        before = eaten_kcal()
        entry_id, item_id = _write_2_3_rows(engine)
        _assert_2_3_rows(database, entry_id, item_id)
        # the macros day (N7) counts the 150 g of egg (140 kcal / 100 g: 210 kcal)
        assert eaten_kcal() - before == 210

        snapshot = backup.take_snapshot(database, tmp_path / "snaps", NOW)
        target = _settings_file(tmp_path / "target")
        capsys.readouterr()
        assert main(["restore", str(snapshot), "--config", str(target)]) == 0
        restored = load_settings(target).database_path
        assert _rows(restored) == _rows(database)
        _assert_2_3_rows(restored, entry_id, item_id)

        data = export.export(engine, "json", NOW, "2.3.0").data
        header, tables = rules.read_json(data)
        assert header.schema_revision == TWO_THREE_HEAD
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, tables)
        with engine.begin() as source, fresh.begin() as copy:
            assert contents.dump(copy) == contents.dump(source)
    finally:
        engine.dispose()
        fresh.dispose()
