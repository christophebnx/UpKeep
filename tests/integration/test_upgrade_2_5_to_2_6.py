"""Upgrade of a 2.5.0 database (head 0013) to 2.6.0 (R8): 2.6.0 adds no revision, so `upkeep
migrate` is a no-op (no snapshot, every row unchanged) and `upkeep restore` of a 2.5 snapshot
needs no upgrade; the pages of 2.6.0 read the 2.5 data as it is (the Macros day, week and week
balance against the maintenance level, N13, `?reference=maintenance` included), and the JSON
export re-reads without loss.

The 2.5.0 database is the populated head database (`support.populated`): a profile and weights
(so Tuesday 2026-11-03 has an estimated expenditure), a plan, entries, quick entries and a saved
set logged with a count."""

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
from upkeep.services import export, macros
from upkeep.storage import backup, db, migrate
from upkeep.storage import export as contents

TWO_FIVE_HEAD = "0013"
MONDAY = date(2026, 11, 2)
TUESDAY = date(2026, 11, 3)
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


def _build_2_5(path: Path) -> None:
    """A populated database at revision 0013 (2.5.0)."""
    engine = db.create_engine(path)
    try:
        migrate.upgrade_to_head(engine)
        populate(engine)
    finally:
        engine.dispose()
    assert migrate.revision_of_file(path) == TWO_FIVE_HEAD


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


def test_2_6_adds_no_revision() -> None:
    assert migrate.head_revision() == TWO_FIVE_HEAD


def test_migrate_of_a_2_5_database_is_a_no_op(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = _settings_file(tmp_path / "instance")
    database = load_settings(config).database_path
    database.parent.mkdir()
    _build_2_5(database)
    before = _rows(database)
    assert before["macro_set"] and before["quick_entry"]
    capsys.readouterr()

    assert main(["migrate", "--config", str(config)]) == 0

    assert capsys.readouterr().out == f"database {database} at revision {TWO_FIVE_HEAD}\n"  # no snapshot
    assert not (database.parent / "backups").exists() or not any((database.parent / "backups").iterdir())
    assert _rows(database) == before


def test_restore_of_a_2_5_snapshot_needs_no_upgrade(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = tmp_path / "old.sqlite"
    _build_2_5(old)
    before = _rows(old)
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    target = _settings_file(tmp_path / "target")
    capsys.readouterr()

    assert main(["restore", str(snapshot), "--config", str(target)]) == 0

    restored = load_settings(target).database_path
    assert capsys.readouterr().out == f"restored {snapshot} as {restored} at revision {TWO_FIVE_HEAD}\n"
    assert _rows(restored) == before


def test_the_2_6_pages_read_2_5_data(client: TestClient, migrated_engine: sa.Engine) -> None:
    """N13: Tuesday 2026-11-03 has entries, a target and an expenditure from the 2.5 profile and
    weight; the day chart marks the maintenance, the week energy chart has a maintenance point on
    Tuesday, and the balance against maintenance is eaten minus that expenditure, the same as the
    Macros day read."""
    populate(migrated_engine)
    day = macros.day_macros(migrated_engine, USER, TUESDAY).day
    assert day.eaten is not None and day.expenditure is not None and "energy" in day.judgements
    eaten = day.eaten.values["energy"]
    gap = float(eaten - day.expenditure)

    page = client.get(f"/macros/{TUESDAY.isoformat()}", headers={"accept": "text/html"})
    assert page.status_code == 200
    kinds = [item["kind"] for item in client.get(f"/api/macros/jour/{TUESDAY.isoformat()}").json()["series"]]
    assert kinds == ["bars", "target", "points", "points"]  # eaten, target, (no expected), maintenance

    for reference in ("cible", "maintenance"):
        week = client.get(
            f"/macros/semaine/{MONDAY.isoformat()}",
            params={"reference": reference},
            headers={"accept": "text/html"},
        )
        assert week.status_code == 200 and 'id="bilan-semaine"' in week.text, reference
    energy = client.get(f"/api/macros/semaine/{MONDAY.isoformat()}", params={"nutriment": "energy"})
    assert energy.status_code == 200
    maintenance = energy.json()["series"][3]
    assert maintenance["values"][1] == float(day.expenditure)

    chart = client.get(f"/api/macros/semaine/{MONDAY.isoformat()}/bilan", params={"reference": "maintenance"})
    assert chart.status_code == 200
    bars, line = chart.json()["series"]
    assert bars["values"][1] == gap and line["values"][1] == gap
    assert client.get(f"/api/macros/semaine/{MONDAY.isoformat()}/avancement").status_code == 200


def test_a_2_5_database_round_trips_through_the_json_export(tmp_path: Path) -> None:
    database = tmp_path / "old.sqlite"
    _build_2_5(database)
    engine = db.create_engine(database)
    fresh = db.create_engine(tmp_path / "fresh.sqlite")
    try:
        data = export.export(engine, "json", NOW, "2.6.0").data
        header, tables = rules.read_json(data)
        assert header.schema_revision == TWO_FIVE_HEAD and header.format_version == 2
        assert tables["macro_set"] and tables["exercise_setting"]
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, tables)
        with engine.begin() as source, fresh.begin() as copy:
            assert contents.dump(copy) == contents.dump(source)
    finally:
        engine.dispose()
        fresh.dispose()
