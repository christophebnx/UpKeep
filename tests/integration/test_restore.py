"""`upkeep restore` (D-075): restoring a backup on a blank instance yields identical data (roadmap
L6), the current database is kept aside with its side files, refusals change nothing, an older
snapshot is migrated, an interrupted swap completes on a rerun. In-process CLI, temporary folders,
the server probe replaced (no real port)."""

from __future__ import annotations

import hashlib
import os
import socket
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from support.catalog import build_catalog
from support.migrations import with_extra_revision
from support.populated import AIPORT_KEY_SENTINEL, populate

from upkeep import cli
from upkeep.cli import main
from upkeep.config import Settings, load_settings
from upkeep.ops import restore as restore_guard
from upkeep.ops import supervise
from upkeep.storage import backup, db, migrate, schema
from upkeep.storage.errors import BackupError, MigrationError

NOW = datetime(2026, 11, 3, 18, 42, tzinfo=UTC)
ASIDE = "upkeep.sqlite.before-restore-20261103T184200Z"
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


def _refused(address: tuple[str, int], timeout: float) -> socket.socket:
    del address, timeout
    raise ConnectionRefusedError


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fixed CLI clock; no server answers (the probe never opens a real connection)."""
    monkeypatch.setattr(cli, "_now", lambda: NOW)
    monkeypatch.setattr(restore_guard, "_connect", _refused)


@pytest.fixture
def source(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Settings:
    """A migrated, populated instance."""
    path = _settings_file(tmp_path / "source")
    assert main(["migrate", "--config", str(path)]) == 0
    settings = load_settings(path)
    engine = db.create_engine(settings.database_path)
    try:
        populate(engine)
    finally:
        engine.dispose()
    capsys.readouterr()
    return settings


@pytest.fixture
def snapshot(source: Settings, capsys: pytest.CaptureFixture[str]) -> Path:
    """`upkeep backup` of the source."""
    assert main(["backup", "--config", str(source.storage.data_dir.parent / "settings.yaml")]) == 0
    return Path(capsys.readouterr().out.strip())


@pytest.fixture
def target(tmp_path: Path) -> Iterator[Path]:
    """The settings file of a blank instance (its data folder does not exist)."""
    yield _settings_file(tmp_path / "target")


def dump(path: Path) -> list[str]:
    """Every statement of the database: tables, indexes, rows, `alembic_version`, secrets."""
    connection = sqlite3.connect(path)
    try:
        return list(connection.iterdump())
    finally:
        connection.close()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def names(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.iterdir())


def restore(config: Path, snapshot: Path | str) -> int:
    return main(["restore", str(snapshot), "--config", str(config)])


# --- the roadmap criterion

FACT_TABLES = (
    "food_entry",
    "quick_entry",
    "macro_set",
    "food_day",
    "body_measurement",
    "recipe_item",
    "nutrition_plan",
    "raw_input",
    "goal",
)


def test_restore_on_a_blank_instance_yields_identical_data(
    source: Settings, snapshot: Path, target: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = sha(snapshot)
    assert restore(target, snapshot) == 0
    restored = load_settings(target).database_path
    assert capsys.readouterr().out == (
        f"restored {snapshot} as {restored} at revision {migrate.head_revision()}\n"
    )
    assert dump(restored) == dump(source.database_path)
    connection = sqlite3.connect(restored)
    try:  # the 2.0 fact tables are populated, so the comparison above is not vacuous
        for table in FACT_TABLES:
            assert connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] > 0, table
        # the 2.1 rows (R3): live quick entries and a committed session report with its session
        assert (
            connection.execute("SELECT count(*) FROM quick_entry WHERE deleted_at IS NULL").fetchone()[0] > 0
        )
        assert connection.execute(
            "SELECT count(*) FROM raw_input WHERE subject = 'session' AND status = 'committed' "
            "AND session_id IN (SELECT id FROM session)"
        ).fetchone() == (1,)
        # L7: the session logged after the fact keeps its times and its sets' completion time
        past = connection.execute(
            "SELECT id, started_at, ended_at, status FROM session WHERE local_date = '2026-11-02'"
        ).fetchone()
        assert past[1:] == ("2026-11-02T17:00:00Z", "2026-11-02T18:15:00Z", "closed")
        completed = connection.execute(
            "SELECT DISTINCT completed_at FROM set_entry WHERE session_exercise_id IN "
            "(SELECT id FROM session_exercise WHERE session_id = ?)",
            (past[0],),
        ).fetchall()
        assert completed == [("2026-11-02T17:00:00Z",)]
        # A2: the aiport setting comes back with its key (the export drops it, the snapshot keeps it)
        assert connection.execute("SELECT base_url, api_key FROM aiport_setting").fetchall() == [
            ("http://aiport.test:8080", AIPORT_KEY_SENTINEL)
        ]
    finally:
        connection.close()
    connection = sqlite3.connect(restored)
    try:  # backups keep the credential hashes (unlike the export): paired devices stay paired
        assert connection.execute("SELECT count(*) FROM device WHERE token_hash IS NOT NULL").fetchone() == (
            1,
        )
    finally:
        connection.close()
    assert sha(snapshot) == before
    assert names(restored.parent) == ["supervise.lock", "upkeep.sqlite"]


def test_a_bare_name_is_found_in_the_backups_folder(
    source: Settings, snapshot: Path, target: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    backups_dir = load_settings(target).backups_dir
    backups_dir.mkdir(parents=True)
    (backups_dir / snapshot.name).write_bytes(snapshot.read_bytes())
    assert restore(target, snapshot.name) == 0
    assert f"restored {backups_dir / snapshot.name} as" in capsys.readouterr().out
    assert dump(load_settings(target).database_path) == dump(source.database_path)


def test_the_current_database_is_kept_aside(
    source: Settings, snapshot: Path, target: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["migrate", "--config", str(target)]) == 0
    current = load_settings(target).database_path
    fresh = dump(current)
    capsys.readouterr()
    assert restore(target, snapshot) == 0
    aside = current.parent / ASIDE
    assert capsys.readouterr().out.splitlines()[0] == f"kept {aside}"
    assert dump(current) == dump(source.database_path)
    assert dump(aside) == fresh
    assert backup.list_snapshots(current.parent / "backups") == []  # never mistaken for a snapshot


def test_side_files_move_aside_with_the_latest_rows(
    snapshot: Path, target: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["migrate", "--config", str(target)]) == 0
    current = load_settings(target).database_path
    engine = db.create_engine(current)
    connection = engine.raw_connection()
    try:
        connection.driver_connection.execute("PRAGMA wal_autocheckpoint = 0")
        connection.driver_connection.execute(
            "INSERT INTO app_setting (user_id, key, value) VALUES (1, 'latest', 'in the wal')"
        )
        assert (current.parent / "upkeep.sqlite-wal").stat().st_size > 0
        capsys.readouterr()
        assert restore(target, snapshot) == 0
    finally:
        connection.close()
        engine.dispose()
    out = capsys.readouterr().out
    assert f"kept {current.parent / ASIDE}-wal" in out
    aside = sqlite3.connect(current.parent / ASIDE)
    try:
        assert aside.execute("SELECT value FROM app_setting WHERE key = 'latest'").fetchone() == (
            "in the wal",
        )
    finally:
        aside.close()


def test_restored_database_serves(snapshot: Path, target: Path) -> None:
    assert restore(target, snapshot) == 0
    engine = cli._open_current_database(load_settings(target))
    engine.dispose()


# --- an older snapshot


def test_an_older_snapshot_is_migrated_and_keeps_its_data(
    tmp_path: Path, target: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    old = tmp_path / "old.sqlite"
    engine = db.create_engine(old)
    try:
        migrate.upgrade_to_head(engine)
        build_catalog(engine)
        with engine.begin() as connection:
            connection.execute(sa.insert(schema.app_setting).values(user_id=1, key="kept", value="yes"))
            count = connection.execute(sa.select(sa.func.count()).select_from(schema.exercise)).scalar_one()
    finally:
        engine.dispose()
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    with_extra_revision(tmp_path, monkeypatch)
    capsys.readouterr()
    assert restore(target, snapshot) == 0
    restored = load_settings(target).database_path
    assert capsys.readouterr().out == (
        f"restored {snapshot} as {restored} at revision 0013\n"
        f"database {restored} at revision {migrate.head_revision()}\n"
    )
    engine = db.create_engine(restored)
    try:
        assert migrate.is_up_to_date(engine)
        with engine.connect() as connection:
            assert (
                connection.execute(
                    sa.select(schema.app_setting.c.value).where(schema.app_setting.c.key == "kept")
                ).scalar_one()
                == "yes"
            )
            assert (
                connection.execute(sa.select(sa.func.count()).select_from(schema.exercise)).scalar_one()
                == count
            )
    finally:
        engine.dispose()


def test_a_0004_snapshot_is_migrated_to_the_food_log_and_keeps_its_foods(
    tmp_path: Path, target: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Data written by the version before N3: no recipe or food log table yet (D-072)."""
    old = tmp_path / "old.sqlite"
    engine = db.create_engine(old)
    try:
        with engine.begin() as connection:
            migrate.command.upgrade(migrate._config(connection), "0004")
            connection.execute(
                sa.insert(schema.food).values(
                    user_id=1,
                    name="Lentilles",
                    created_at="2026-12-16T00:00:00Z",
                    source="manual",
                    energy=116,
                )
            )
    finally:
        engine.dispose()
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    assert migrate.revision_of_file(snapshot) == "0004"
    capsys.readouterr()
    assert restore(target, snapshot) == 0
    restored = load_settings(target).database_path
    engine = db.create_engine(restored)
    try:
        assert migrate.is_up_to_date(engine)
        with engine.connect() as connection:
            for table in (
                schema.recipe,
                schema.recipe_item,
                schema.food_entry,
                schema.quick_entry,
                schema.food_day,
            ):
                assert connection.execute(sa.select(sa.func.count()).select_from(table)).scalar_one() == 0
            assert connection.execute(sa.select(schema.food.c.name)).scalar_one() == "Lentilles"
    finally:
        engine.dispose()


# --- refusals change nothing


@pytest.fixture
def current(target: Path, capsys: pytest.CaptureFixture[str]) -> Path:
    """The target with a migrated database."""
    assert main(["migrate", "--config", str(target)]) == 0
    capsys.readouterr()
    return load_settings(target).database_path


def assert_untouched(database: Path, statements: list[str], digest: str) -> None:
    assert sha(database) == digest
    assert dump(database) == statements
    assert [
        name for name in names(database.parent) if "before-restore" in name or name.startswith(".tmp-")
    ] == []


def _foreign(path: Path) -> Path:
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)")
    connection.commit()
    connection.close()
    return path


def _unknown_revision(snapshot: Path, folder: Path, revision: str = "9999") -> Path:
    path = folder / "newer.sqlite"
    path.write_bytes(snapshot.read_bytes())
    connection = sqlite3.connect(path)
    connection.execute("UPDATE alembic_version SET version_num = ?", (revision,))
    connection.commit()
    connection.close()
    return path


def _unknown_message(revision: str) -> str:
    return (
        f"snapshot is at revision {revision}, unknown to this version (head {migrate.head_revision()}): "
        "it needs newer code, or it comes from release 1.0.0, which cannot be upgraded (D-082)"
    )


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda snapshot, folder: folder / "missing.sqlite", "snapshot not found"),
        (lambda snapshot, folder: _garbage(folder), "snapshot failed the integrity check"),
        (lambda snapshot, folder: _truncated(snapshot, folder), "snapshot failed the integrity check"),
        (lambda snapshot, folder: _foreign(folder / "foreign.sqlite"), "not an Upkeep database"),
        (
            lambda snapshot, folder: _unknown_revision(snapshot, folder),
            _unknown_message("9999"),
        ),
        (
            lambda snapshot, folder: _unknown_revision(snapshot, folder, "0014"),  # a newer snapshot
            _unknown_message("0014"),
        ),
    ],
)
def test_bad_snapshots_are_refused(
    snapshot: Path,
    current: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    make: object,
    message: str,
) -> None:
    bad = make(snapshot, tmp_path)  # type: ignore[operator]
    statements, digest = dump(current), sha(current)
    bad_digest = sha(bad) if bad.exists() else None
    assert restore(current.parent.parent / "settings.yaml", bad) == 1
    assert message in capsys.readouterr().err
    assert_untouched(current, statements, digest)
    if bad_digest is not None:
        assert sha(bad) == bad_digest


def _garbage(folder: Path) -> Path:
    path = folder / "garbage.sqlite"
    path.write_bytes(os.urandom(8192))
    return path


def _truncated(snapshot: Path, folder: Path) -> Path:
    path = folder / "truncated.sqlite"
    path.write_bytes(snapshot.read_bytes()[: snapshot.stat().st_size // 2])
    return path


def test_the_database_itself_is_refused(current: Path, capsys: pytest.CaptureFixture[str]) -> None:
    statements, digest = dump(current), sha(current)
    assert restore(current.parent.parent / "settings.yaml", current) == 1
    assert "the snapshot is the database itself" in capsys.readouterr().err
    assert_untouched(current, statements, digest)


def test_running_supervisor_is_refused(
    snapshot: Path, current: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    statements, digest = dump(current), sha(current)
    held = supervise.acquire_lock(current.parent)
    try:
        assert restore(current.parent.parent / "settings.yaml", snapshot) == 1
    finally:
        os.close(held)
    assert (
        capsys.readouterr().err
        == "upkeep: error: upkeep supervise is running on this data folder; stop it first\n"
    )
    assert_untouched(current, statements, digest)


def test_answering_server_is_refused(
    snapshot: Path, current: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    probed: list[tuple[str, int]] = []

    def answering(address: tuple[str, int], timeout: float) -> socket.socket:
        del timeout
        probed.append(address)
        left, right = socket.socketpair()
        right.close()
        return left

    monkeypatch.setattr(restore_guard, "_connect", answering)
    statements, digest = dump(current), sha(current)
    assert restore(current.parent.parent / "settings.yaml", snapshot) == 1
    assert capsys.readouterr().err == "upkeep: error: a server answers on 127.0.0.1:8765; stop it first\n"
    assert probed == [("127.0.0.1", 8765)]
    assert_untouched(current, statements, digest)


# --- interrupted swap


def test_an_interrupted_swap_completes_on_a_rerun(
    source: Settings,
    snapshot: Path,
    current: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fresh = dump(current)
    config = current.parent.parent / "settings.yaml"

    def power_cut(source_path: object, target_path: object) -> None:
        del source_path, target_path
        raise OSError(5, "Input/output error")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", power_cut)
        assert restore(config, snapshot) == 1
    err = capsys.readouterr().err
    assert "restore interrupted" in err and f"kept aside: {current.parent / ASIDE}" in err
    assert not current.exists()
    assert main(["serve", "--config", str(config)]) == 1
    assert "database is not up to date; run upkeep migrate" in capsys.readouterr().err
    assert not current.exists()
    assert restore(config, snapshot) == 0
    assert dump(current) == dump(source.database_path)
    assert dump(current.parent / ASIDE) == fresh


def test_storage_refuses_a_missing_snapshot_without_side_effects(tmp_path: Path) -> None:
    with pytest.raises(BackupError, match="snapshot not found"):
        backup.restore_snapshot(tmp_path / "none.sqlite", tmp_path / "upkeep.sqlite", NOW)
    assert list(tmp_path.iterdir()) == []


def test_revision_of_file(snapshot: Path, tmp_path: Path) -> None:
    before = sha(snapshot)
    assert migrate.revision_of_file(snapshot) == migrate.head_revision()
    assert sha(snapshot) == before
    assert names(snapshot.parent) == [snapshot.name]  # no -wal / -shm left beside it
    assert migrate.revision_of_file(_foreign(tmp_path / "f.sqlite")) is None
    with pytest.raises(MigrationError):
        migrate.revision_of_file(_garbage(tmp_path))


def test_revision_order() -> None:
    assert migrate.known_revisions() == [
        "0001",
        "0002",
        "0003",
        "0004",
        "0005",
        "0006",
        "0007",
        "0008",
        "0009",
        "0010",
        "0011",
        "0012",
        "0013",
    ]
    assert [
        migrate.revision_order(name)
        for name in (
            "0001",
            "0002",
            "0003",
            "0004",
            "0005",
            "0006",
            "0007",
            "0008",
            "0009",
            "0010",
            "0011",
            "0012",
            "0013",
            "0014",
            "x",
        )
    ] == [
        "older",
        "older",
        "older",
        "older",
        "older",
        "older",
        "older",
        "older",
        "older",
        "older",
        "older",
        "older",
        "head",
        "unknown",
        "unknown",
    ]


def test_a_failed_migration_leaves_the_restored_revision(
    tmp_path: Path, target: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    old = tmp_path / "old.sqlite"
    engine = db.create_engine(old)
    try:
        migrate.upgrade_to_head(engine)
    finally:
        engine.dispose()
    snapshot = backup.take_snapshot(old, tmp_path / "snaps", NOW)
    with_extra_revision(tmp_path, monkeypatch)

    def failing(engine: object) -> str:
        del engine
        raise MigrationError("migration failed: disk full")

    monkeypatch.setattr(migrate, "upgrade_to_head", failing)
    assert restore(target, snapshot) == 1
    assert capsys.readouterr().err == (
        "upkeep: error: migration failed: disk full; "
        "the restored database is at revision 0013; run upkeep migrate\n"
    )
    assert migrate.revision_of_file(load_settings(target).database_path) == "0013"
