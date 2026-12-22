"""Revision 0011 (A2): the `aiport_setting` table; upgrade from 0010 (the 2.1.0 head) keeps every
row, a 2.1.0 snapshot restores and upgrades, and no export holds the key."""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine
from support.export_loader import read_csv_zip
from support.populated import AIPORT_KEY_SENTINEL, NOW, USER, populate

from upkeep import __version__, cli
from upkeep.config import load_settings
from upkeep.domain import export as rules
from upkeep.ops import restore as restore_guard
from upkeep.services import export
from upkeep.storage import backup, db, migrate, schema

SETTINGS = """\
server:
  host: "0.0.0.0"
  port: 8765
  public_host: "testserver"

storage:
  data_dir: "data"
"""
ROW = {"user_id": USER, "updated_at": "2026-12-19T10:00:00Z"}


def _counts(engine: Engine) -> dict[str, int]:
    names = sorted(
        set(sa.inspect(engine).get_table_names()) - {"alembic_version", "aiport_setting", "macro_set"}
    )
    with engine.connect() as connection:
        return {
            name: connection.execute(sa.text(f'SELECT COUNT(*) FROM "{name}"')).scalar_one() for name in names
        }


def _downgrade(engine: Engine, revision: str) -> None:
    with engine.begin() as connection:
        migrate.command.downgrade(migrate._config(connection), revision)


def test_upgrade_from_0010_keeps_every_row_and_creates_an_empty_table(migrated_engine: Engine) -> None:
    populate(migrated_engine)
    _downgrade(migrated_engine, "0010")
    assert migrate.current_revision(migrated_engine) == "0010"
    assert "aiport_setting" not in sa.inspect(migrated_engine).get_table_names()
    before = _counts(migrated_engine)
    assert before["raw_input"] and before["exercise"] and before["food"]
    migrate.upgrade_to_head(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0013"
    assert _counts(migrated_engine) == before
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.aiport_setting)).scalar() == 0


def test_the_table_has_one_row_per_user_and_a_timeout_check(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.aiport_setting).values({**ROW, "timeout_seconds": 5}))
        connection.execute(
            sa.insert(schema.aiport_setting).values({**ROW, "user_id": 2, "timeout_seconds": 300})
        )
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.aiport_setting).values(**ROW))
    for bad in (4, 301, 0):
        with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
            connection.execute(
                sa.insert(schema.aiport_setting).values({**ROW, "user_id": 3, "timeout_seconds": bad})
            )
    with migrated_engine.begin() as connection:  # null timeout is allowed
        connection.execute(sa.insert(schema.aiport_setting).values({**ROW, "user_id": 4}))


def test_downgrade_drops_the_table_and_upgrade_restores_it(migrated_engine: Engine) -> None:
    _downgrade(migrated_engine, "0010")
    assert "aiport_setting" not in sa.inspect(migrated_engine).get_table_names()
    migrate.upgrade_to_head(migrated_engine)
    assert {c["name"] for c in sa.inspect(migrated_engine).get_columns("aiport_setting")} == {
        "id",
        "user_id",
        "base_url",
        "model",
        "api_key",
        "timeout_seconds",
        "stt_profile",
        "stt_language",
        "updated_at",
    }


def _refused(address: tuple[str, int], timeout: float) -> None:
    del address, timeout
    raise ConnectionRefusedError


def test_a_2_1_0_snapshot_restores_and_upgrades(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_now", lambda: NOW)
    monkeypatch.setattr(restore_guard, "_connect", _refused)
    old = tmp_path / "old.sqlite"
    engine = db.create_engine(old)
    try:
        migrate.upgrade_to_head(engine)
        populate(engine)
        _downgrade(engine, "0010")
        before = _counts(engine)
    finally:
        engine.dispose()
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    assert migrate.revision_of_file(snapshot) == "0010"
    target = tmp_path / "target"
    target.mkdir()
    config = target / "settings.yaml"
    config.write_text(SETTINGS, encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["restore", str(snapshot), "--config", str(config)]) == 0
    restored = load_settings(config).database_path
    out = capsys.readouterr().out
    assert "at revision 0010\n" in out and f"database {restored} at revision 0013" in out
    reopened = db.create_engine(restored)
    try:
        assert _counts(reopened) == before
        with reopened.connect() as connection:
            assert (
                connection.execute(sa.select(sa.func.count()).select_from(schema.aiport_setting)).scalar()
                == 0
            )
    finally:
        reopened.dispose()


def test_a_snapshot_keeps_the_key_for_restore(migrated_engine: Engine, tmp_path: Path) -> None:
    populate(migrated_engine)
    snapshot = backup.take_snapshot(Path(str(migrated_engine.url.database)), tmp_path / "snaps", NOW)
    assert AIPORT_KEY_SENTINEL.encode() in snapshot.read_bytes()


@pytest.mark.parametrize("kind", ["json", "csv"])
def test_exports_hold_the_table_without_the_key(migrated_engine: Engine, kind: str) -> None:
    populate(migrated_engine)
    data = export.export(migrated_engine, kind, NOW, __version__).data
    assert AIPORT_KEY_SENTINEL.encode() not in data
    tables = rules.read_json(data)[1] if kind == "json" else read_csv_zip(data)[1]
    rows = tables["aiport_setting"]
    assert len(rows) == 1 and "api_key" not in rows[0]
    assert rows[0]["base_url"] == "http://aiport.test:8080" and str(rows[0]["timeout_seconds"]) == "90"
