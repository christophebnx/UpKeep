"""Upgrade of a 2.1.0 database (head 0010) to 2.2.0 (head 0011, R4): `upkeep migrate` and
`upkeep restore` keep every 2.1 row, the upgraded database takes the 2.2 rows (an aiport setting
with its key, a session logged after the fact, texts transcribed from a voice memo), a snapshot
restores them all, key included, and the JSON export re-reads without loss and without the key.

The 2.1.0 database is the populated head database without its aiport setting (the only 2.2 table),
downgraded to 0010 by the shipped downgrade (`test_migrations` checks the schema each step gives)."""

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
from support.fake_stt import FakeAiport
from support.populated import NOW, USER, populate

from upkeep import cli
from upkeep.cli import main
from upkeep.config import load_settings
from upkeep.domain import export as rules
from upkeep.domain.aiport_settings import AiportConfig
from upkeep.domain.report_resolution import CommitBody, ExercisePick, SetPick
from upkeep.ops import restore as restore_guard
from upkeep.services import exercises, export, meal_text, session_text, sessions, templates, voice_memo
from upkeep.services.aiport_settings import AiportForm, AiportRuntime
from upkeep.services.stt import AiportPort
from upkeep.services.templates import TemplateForm
from upkeep.services.voice_memo import VoiceMemo
from upkeep.storage import backup, db, migrate, schema
from upkeep.storage import export as contents

TWO_ONE_HEAD = "0010"
TWO_TWO_HEAD = "0013"  # the head the upgrade reaches (0011 shipped in 2.2.0, 0012 adds portion counts)
KEY = "sk-aiport-r4-sentinel-9876543210"
REPORT = "développé couché 1 fois 5 à 70 kg"
MEAL = "50 g de pain au levain"
TZ = ZoneInfo("Europe/Brussels")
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


def _build_2_1(path: Path) -> None:
    """A populated database at revision 0010 holding only 2.1 rows."""
    engine = db.create_engine(path)
    try:
        migrate.upgrade_to_head(engine)
        populate(engine)
        with engine.begin() as connection:
            connection.execute(sa.delete(schema.aiport_setting))
            migrate.command.downgrade(migrate._config(connection), TWO_ONE_HEAD)
    finally:
        engine.dispose()
    assert migrate.revision_of_file(path) == TWO_ONE_HEAD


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


def _assert_2_1_rows_kept(before: dict[str, list[tuple[object, ...]]], after_path: Path) -> None:
    after = _rows(after_path)
    assert set(after) == set(before) | {"aiport_setting", "macro_set"}
    assert after["aiport_setting"] == [] and after["macro_set"] == []
    for name, rows in before.items():
        assert after[name] == _with_0012(name, rows), name
    assert before["quick_entry"] and before["raw_input"] and before["set_entry"]


def _write_2_2_rows(engine: Engine) -> None:
    """An aiport setting with a key, a past session with one set, and the transcription of a voice
    memo submitted as a session report (committed) and as a meal text (left parsed)."""
    adapter = FakeAiport(REPORT, llm=FakeLlm())

    def factory(config: AiportConfig) -> AiportPort:
        del config
        return adapter

    runtime = AiportRuntime(engine, None, factory)
    runtime.save(
        USER, AiportForm("http://aiport.test:8080", "fast", "60", "stt-fr", "fr", "replace", KEY), NOW
    )
    today = date(2026, 11, 3)
    press = next(
        e.id for e in exercises.list_exercises(engine, USER) if e.draft.name.startswith("Développé couché")
    )

    template = templates.create(engine, USER, TemplateForm(name="Passée 2.2", location="gym"))
    templates.add_slot(engine, USER, template, kind="exercise", exercise_id=press)
    past = sessions.start_past(engine, USER, template, "gym", "2026-11-01", "07:30", "08:10", NOW, TZ)
    row = sessions.show(engine, USER, past, past=True).current.row_id
    sessions.confirm_set(engine, USER, past, row, "work", {"reps": "6", "weight": "72,5"}, NOW, past=True)

    memo = VoiceMemo(b"audio-bytes", "audio/x-m4a", "memo.m4a")
    heard = voice_memo.transcribe(runtime, USER, memo).text
    assert heard == REPORT
    report = session_text.submit(
        engine, runtime.llm(USER), USER, session_text.ReportForm(heard, "2026-10-30"), NOW, today
    )
    sets = (SetPick("0.0", "work", {"reps": "5", "weight": "70"}),)
    body = CommitBody("new", "2026-10-30", "gym", (ExercisePick("0", press, False, sets),))
    session_text.commit(engine, USER, report, body, NOW, today, TZ)

    adapter.transcript = MEAL
    heard = voice_memo.transcribe(runtime, USER, memo).text
    answer = '{"items": [{"name": "pain", "quantity": 50, "unit": "g"}]}'
    meal_text.submit(
        engine, FakeLlm(answer), USER, meal_text.CaptureForm(heard, "2026-11-01", "snack"), NOW, today
    )


def _assert_2_2_rows(path: Path) -> None:
    connection = sqlite3.connect(path)
    try:
        assert connection.execute("SELECT base_url, api_key, stt_profile FROM aiport_setting").fetchall() == [
            ("http://aiport.test:8080", KEY, "stt-fr")
        ]
        assert connection.execute(
            "SELECT started_at, ended_at, status FROM session WHERE started_at = '2026-11-01T06:30:00Z'"
        ).fetchall() == [("2026-11-01T06:30:00Z", "2026-11-01T07:10:00Z", "closed")]
        texts = connection.execute(
            "SELECT subject, status, session_id IS NOT NULL FROM raw_input WHERE text IN (?, ?) ORDER BY id",
            (REPORT, MEAL),
        ).fetchall()
        assert texts == [("session", "committed", 1), ("meal", "parsed", 0)]
    finally:
        connection.close()


def test_migrate_upgrades_a_2_1_database_and_keeps_its_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _settings_file(tmp_path / "instance")
    database = load_settings(config).database_path
    database.parent.mkdir()
    _build_2_1(database)
    before = _rows(database)
    capsys.readouterr()

    assert main(["migrate", "--config", str(config)]) == 0

    out = capsys.readouterr().out
    assert out.startswith("backup ")
    snapshot = Path(out.splitlines()[0].removeprefix("backup "))
    assert migrate.revision_of_file(snapshot) == TWO_ONE_HEAD  # the pre-upgrade snapshot
    assert migrate.revision_of_file(database) == TWO_TWO_HEAD == migrate.head_revision()
    _assert_2_1_rows_kept(before, database)


def test_restore_of_a_2_1_snapshot_upgrades_it_and_keeps_its_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = tmp_path / "old.sqlite"
    _build_2_1(old)
    before = _rows(old)
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    target = _settings_file(tmp_path / "target")
    capsys.readouterr()

    assert main(["restore", str(snapshot), "--config", str(target)]) == 0

    restored = load_settings(target).database_path
    assert capsys.readouterr().out == (
        f"restored {snapshot} as {restored} at revision {TWO_ONE_HEAD}\n"
        f"database {restored} at revision {TWO_TWO_HEAD}\n"
    )
    _assert_2_1_rows_kept(before, restored)


def test_an_upgraded_database_takes_2_2_rows_and_restores_and_exports_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _settings_file(tmp_path / "instance")
    database = load_settings(config).database_path
    database.parent.mkdir()
    _build_2_1(database)
    assert main(["migrate", "--config", str(config)]) == 0
    engine = db.create_engine(database)
    fresh = db.create_engine(tmp_path / "fresh.sqlite")
    try:
        _write_2_2_rows(engine)
        _assert_2_2_rows(database)

        # a snapshot restores every 2.2 row, the key included (D-086 as amended by A2)
        snapshot = backup.take_snapshot(database, tmp_path / "snaps", NOW)
        target = _settings_file(tmp_path / "target")
        capsys.readouterr()
        assert main(["restore", str(snapshot), "--config", str(target)]) == 0
        restored = load_settings(target).database_path
        assert _rows(restored) == _rows(database)
        _assert_2_2_rows(restored)

        # the JSON export holds the setting without its key and re-reads without loss
        data = export.export(engine, "json", NOW, "2.2.0").data
        assert KEY.encode() not in data
        tables = rules.read_json(data)[1]
        assert [sorted(row) for row in tables["aiport_setting"]] == [
            sorted(c.name for c in schema.aiport_setting.columns if c.name != "api_key")
        ]
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, tables)
        with engine.begin() as source, fresh.begin() as copy:
            assert contents.dump(copy) == contents.dump(source)
        with fresh.connect() as connection:
            assert connection.execute(sa.select(schema.aiport_setting.c.api_key)).scalars().all() == [None]
    finally:
        engine.dispose()
        fresh.dispose()
