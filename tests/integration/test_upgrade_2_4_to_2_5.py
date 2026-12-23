"""Upgrade of a 2.4.0 database (head 0013) to 2.5.0 (R7): 2.5.0 adds no revision, so `upkeep
migrate` is a no-op (no snapshot, every row unchanged) and `upkeep restore` of a 2.4 snapshot
needs no upgrade; the pages of 2.5.0 read the 2.4 data as it is (the « Évolution des séances » of
an exercise, P1, and the « Bilan de la semaine » of the Macros week, N11), and the JSON export
re-reads without loss.

The 2.4.0 database is the populated head database (`support.populated`): sessions with set
variables and a setting, a past session, a plan, quick entries and a saved set logged with a
count."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from support.export_loader import load
from support.populated import NOW, USER, populate

from upkeep import cli
from upkeep.cli import main
from upkeep.config import load_settings
from upkeep.domain import export as rules
from upkeep.ops import restore as restore_guard
from upkeep.services import exercises, export, macros
from upkeep.storage import backup, db, migrate
from upkeep.storage import export as contents

TWO_FOUR_HEAD = "0013"
MONDAY = date(2026, 11, 2)
TUESDAY = date(2026, 11, 3)
PRESS = "Presse « test »; maison"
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


def _build_2_4(path: Path) -> None:
    """A populated database at revision 0013 (2.4.0)."""
    engine = db.create_engine(path)
    try:
        migrate.upgrade_to_head(engine)
        populate(engine)
    finally:
        engine.dispose()
    assert migrate.revision_of_file(path) == TWO_FOUR_HEAD


def _rows(path: Path) -> dict[str, list[tuple[object, ...]]]:
    """Every row of every table, by table, ordered by rowid (`alembic_version` included)."""
    connection = sqlite3.connect(path)
    try:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        return {name: connection.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall() for name in names}
    finally:
        connection.close()


def test_2_5_adds_no_revision() -> None:
    assert migrate.head_revision() == TWO_FOUR_HEAD


def test_migrate_of_a_2_4_database_is_a_no_op(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = _settings_file(tmp_path / "instance")
    database = load_settings(config).database_path
    database.parent.mkdir()
    _build_2_4(database)
    before = _rows(database)
    assert before["macro_set"] and before["quick_entry"]
    capsys.readouterr()

    assert main(["migrate", "--config", str(config)]) == 0

    assert capsys.readouterr().out == f"database {database} at revision {TWO_FOUR_HEAD}\n"  # no snapshot
    assert not (database.parent / "backups").exists() or not any((database.parent / "backups").iterdir())
    assert _rows(database) == before


def test_restore_of_a_2_4_snapshot_needs_no_upgrade(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = tmp_path / "old.sqlite"
    _build_2_4(old)
    before = _rows(old)
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    target = _settings_file(tmp_path / "target")
    capsys.readouterr()

    assert main(["restore", str(snapshot), "--config", str(target)]) == 0

    restored = load_settings(target).database_path
    assert capsys.readouterr().out == f"restored {snapshot} as {restored} at revision {TWO_FOUR_HEAD}\n"
    assert _rows(restored) == before


def _press(engine: sa.Engine) -> int:
    return next(item.id for item in exercises.list_exercises(engine, USER) if item.draft.name == PRESS)


def test_the_2_5_pages_read_2_4_data(client: TestClient, migrated_engine: sa.Engine) -> None:
    """P1: the press's sets, reps, load, decimal set variable and setting over its two counted
    days; N11: the week of 2026-11-02 counts the one complete day with entries, its gap the macros
    day's eaten minus target."""
    populate(migrated_engine)
    press = _press(migrated_engine)
    page = client.get(f"/progression/{press}", headers={"accept": "text/html"})
    assert page.status_code == 200 and 'id="evolution-seances"' in page.text

    def values(serie: str) -> list[float]:
        response = client.get(f"/api/progression/{press}/seances", params={"serie": serie})
        assert response.status_code == 200, serie
        data = response.json()
        assert data["labels"] and len(data["series"]) == 1
        return data["series"][0]["values"]

    assert values("sets") == [2, 2]
    assert values("total_reps") == [17, 17]
    assert values("best_reps") == [9, 9]
    assert values("top_load") == [65.0, 60.0]
    keys = {href.split("serie=")[1].split("#")[0] for href in page.text.split('href="') if "?serie=" in href}
    variables = sorted(key for key in keys if key.startswith("var_"))
    assert len(variables) == 2  # Tempo (decimal, set) and Siège (int, setting); enum and text left out
    assert {tuple(values(key)) for key in variables} >= {(4.0, 4.0)}  # the seat setting on both days

    week = client.get(f"/macros/semaine/{MONDAY.isoformat()}", headers={"accept": "text/html"})
    assert week.status_code == 200 and 'id="bilan-semaine"' in week.text
    chart = client.get(f"/api/macros/semaine/{MONDAY.isoformat()}/bilan")
    assert chart.status_code == 200
    bars, line = chart.json()["series"]
    judged = macros.day_macros(migrated_engine, USER, TUESDAY).day.judgements["energy"]
    gap = float(judged.eaten - judged.target)
    assert bars["values"] == [None, gap, None, None, None, None, None]
    assert line["values"] == [None, gap, None, None, None, None, None]


def test_a_2_4_database_round_trips_through_the_json_export(tmp_path: Path) -> None:
    database = tmp_path / "old.sqlite"
    _build_2_4(database)
    engine = db.create_engine(database)
    fresh = db.create_engine(tmp_path / "fresh.sqlite")
    try:
        data = export.export(engine, "json", NOW, "2.5.0").data
        header, tables = rules.read_json(data)
        assert header.schema_revision == TWO_FOUR_HEAD and header.format_version == 2
        assert tables["macro_set"] and tables["exercise_setting"]
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, tables)
        with engine.begin() as source, fresh.begin() as copy:
            assert contents.dump(copy) == contents.dump(source)
    finally:
        engine.dispose()
        fresh.dispose()
