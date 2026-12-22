"""Upgrade of a 2.0.0 database (head 0008) to 2.1.0 (head 0010, R3): `upkeep migrate` and
`upkeep restore` keep every 2.0 row, the new quick entries and session reports can be written
afterwards, and the upgraded database exports and re-reads without loss.

The 2.0.0 database is the populated head database with its 2.1 rows removed (quick entries and
session reports), downgraded to 0008 by the shipped downgrades: the schema those produce is the
2.0.0 schema (`test_migrations.test_the_migrated_schema_equals_the_metadata` and the per-revision
round trips check each step)."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine
from support.export_loader import load
from support.fake_llm import FakeLlm
from support.populated import NOW, USER, populate

from upkeep import cli
from upkeep.cli import main
from upkeep.config import load_settings
from upkeep.domain import export as rules
from upkeep.domain.report_resolution import CommitBody, ExercisePick, SetPick
from upkeep.ops import restore as restore_guard
from upkeep.services import exercises, export, food_log, session_text
from upkeep.services.food_log import QuickInput
from upkeep.storage import backup, db, migrate, schema
from upkeep.storage import export as contents

TWO_ZERO_HEAD = "0008"
TWO_ONE_HEAD = "0013"  # the head the upgrade reaches (0011 adds aiport_setting, 0012 portion counts)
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


def _build_2_0(path: Path) -> None:
    """A populated database at revision 0008 holding only 2.0 rows."""
    engine = db.create_engine(path)
    try:
        migrate.upgrade_to_head(engine)
        populate(engine)
        with engine.begin() as connection:
            connection.execute(sa.delete(schema.quick_entry))
            connection.execute(sa.delete(schema.raw_input).where(schema.raw_input.c.subject == "session"))
            migrate.command.downgrade(migrate._config(connection), TWO_ZERO_HEAD)
    finally:
        engine.dispose()
    assert migrate.revision_of_file(path) == TWO_ZERO_HEAD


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


def _with_0012(name: str, rows: list[tuple[object, ...]]) -> list[tuple[object, ...]]:
    """The rows revision 0012 appends columns to: `portion_count` is 100 where a portion is stored
    (D-310), `recipe_item` gains `portion_id` and `portion_count`, both NULL."""
    if name == "food_entry":
        return [(*row, 100 if row[7] is not None else None) for row in rows]
    if name == "recipe_item":
        return [(*row, None, None) for row in rows]
    if name == "quick_entry":  # 0013 appends the set link, NULL on every older row
        return [(*row, None, None) for row in rows]
    return rows


def _assert_2_0_rows_kept(before: dict[str, list[tuple[object, ...]]], after_path: Path) -> None:
    after = _rows(after_path)
    assert set(after) == set(before) | {"quick_entry", "aiport_setting", "macro_set"}
    assert after["quick_entry"] == [] and after["aiport_setting"] == [] and after["macro_set"] == []
    for name, rows in before.items():
        if name == "raw_input":  # 0010 appends `session_id`, NULL on every 2.0 (meal) row
            assert after[name] == [(*row, None) for row in rows]
        else:
            assert after[name] == _with_0012(name, rows), name
    assert before["raw_input"], "the 2.0 database holds meal raw inputs"


def _write_2_1_rows(engine: Engine) -> None:
    """One quick entry and one committed session report, through the services."""
    today = date(2026, 11, 3)
    food_log.add_quick(
        engine, USER, date(2026, 11, 2), QuickInput("lunch", "Resto", {"energy": "850"}), NOW, today
    )
    form = session_text.ReportForm("développé couché 1 fois 8 à 60 kg", "2026-10-21")
    report = session_text.submit(engine, FakeLlm(), USER, form, NOW, today)
    press = next(
        e.id for e in exercises.list_exercises(engine, USER) if e.draft.name.startswith("Développé couché")
    )
    sets = (SetPick("0.0", "work", {"reps": "8", "weight": "60"}),)
    body = CommitBody("new", "2026-10-21", "gym", (ExercisePick("0", press, False, sets),))
    session_text.commit(engine, USER, report, body, NOW, today, ZoneInfo("Europe/Brussels"))


def test_migrate_upgrades_a_2_0_database_and_keeps_its_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _settings_file(tmp_path / "instance")
    database = load_settings(config).database_path
    database.parent.mkdir()
    _build_2_0(database)
    before = _rows(database)
    capsys.readouterr()

    assert main(["migrate", "--config", str(config)]) == 0

    out = capsys.readouterr().out
    assert out.startswith("backup ")
    snapshot = Path(out.splitlines()[0].removeprefix("backup "))
    assert migrate.revision_of_file(snapshot) == TWO_ZERO_HEAD  # the pre-upgrade snapshot
    assert migrate.revision_of_file(database) == TWO_ONE_HEAD == migrate.head_revision()
    _assert_2_0_rows_kept(before, database)


def test_restore_of_a_2_0_snapshot_upgrades_it_and_keeps_its_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = tmp_path / "old.sqlite"
    _build_2_0(old)
    before = _rows(old)
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    target = _settings_file(tmp_path / "target")
    capsys.readouterr()

    assert main(["restore", str(snapshot), "--config", str(target)]) == 0

    restored = load_settings(target).database_path
    assert capsys.readouterr().out == (
        f"restored {snapshot} as {restored} at revision {TWO_ZERO_HEAD}\n"
        f"database {restored} at revision {TWO_ONE_HEAD}\n"
    )
    _assert_2_0_rows_kept(before, restored)


def test_an_upgraded_database_takes_2_1_rows_and_exports_them_without_loss(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _settings_file(tmp_path / "instance")
    database = load_settings(config).database_path
    database.parent.mkdir()
    _build_2_0(database)
    assert main(["migrate", "--config", str(config)]) == 0
    capsys.readouterr()
    engine = db.create_engine(database)
    fresh = db.create_engine(tmp_path / "fresh.sqlite")
    try:
        _write_2_1_rows(engine)
        tables = rules.read_json(export.export(engine, "json", NOW, "2.1.0").data)[1]
        assert len(tables["quick_entry"]) == 1
        reports = [row for row in tables["raw_input"] if row["subject"] == "session"]
        assert len(reports) == 1
        assert reports[0]["status"] == "committed"
        assert reports[0]["session_id"] is not None
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, tables)
        with engine.begin() as source, fresh.begin() as copy:
            assert contents.dump(copy) == contents.dump(source)
    finally:
        engine.dispose()
        fresh.dispose()
