"""`upkeep food import-ciqual PATH --config …` in-process (N2, D-133): output line, exit codes,
snapshot before the write, nothing written or snapshotted on a refusal."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine
from support.ciqual_files import FULL, release

from upkeep import cli
from upkeep.cli import main
from upkeep.config import Settings
from upkeep.storage import schema

NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)


def count(engine: Engine) -> int:
    with engine.connect() as connection:
        return int(connection.execute(sa.select(sa.func.count()).select_from(schema.food)).scalar_one())


def snapshots(settings: Settings) -> list[Path]:
    return sorted(settings.backups_dir.glob("*")) if settings.backups_dir.exists() else []


@pytest.fixture(autouse=True)
def _clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_now", lambda: NOW)


def test_the_summary_line_and_the_snapshot_before_the_write(
    settings_file: Path, migrated_engine: Engine, settings: Settings, tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    folder = release(tmp_path / "r")
    assert main(["food", "import-ciqual", str(folder), "--config", str(settings_file)]) == 0
    first, second = capsys.readouterr().out.splitlines()
    assert first.startswith("backup ") and len(snapshots(settings)) == 1
    assert second == (
        f"CIQUAL 2025-11-03 from {folder}: 2 foods read; 2 created, 0 updated, 0 unchanged; "
        "0 kept absent from this release"
    )
    assert count(migrated_engine) == 2


def test_the_snapshot_holds_the_state_before_the_import(
    settings_file: Path, migrated_engine: Engine, settings: Settings, tmp_path: Path
) -> None:
    main(["food", "import-ciqual", str(release(tmp_path / "r")), "--config", str(settings_file)])
    (snapshot,) = snapshots(settings)
    copy = sa.create_engine(f"sqlite:///{snapshot}")
    try:
        assert count(copy) == 0
    finally:
        copy.dispose()


def test_a_release_of_unknown_date(
    settings_file: Path, migrated_engine: Engine, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = release(tmp_path / "r", stamp="latest")
    assert main(["food", "import-ciqual", str(folder), "--config", str(settings_file)]) == 0
    assert "CIQUAL release of unknown date from " in capsys.readouterr().out


def test_the_path_may_be_one_of_the_files(
    settings_file: Path, migrated_engine: Engine, tmp_path: Path
) -> None:
    folder = release(tmp_path / "r")
    path = folder / "compo_2025_11_03.xml"
    assert main(["food", "import-ciqual", str(path), "--config", str(settings_file)]) == 0
    assert count(migrated_engine) == 2


@pytest.mark.parametrize(
    ("kind", "message"),
    [
        ("archive", "extract the 7z archive"),
        ("missing", "not found"),
        ("two-alim", "exactly one alim_*.xml"),
        ("no-compo", "exactly one compo_*.xml"),
        ("malformed", "malformed CIQUAL file"),
        ("bad-value", "unreadable value"),
        ("empty", "no food"),
    ],
)
def test_a_refusal_exits_1_and_writes_nothing(
    kind: str, message: str, settings_file: Path, migrated_engine: Engine, settings: Settings,
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:  # fmt: skip
    folder = release(
        tmp_path / "r", {"1": ("Pain", {**FULL, "328": "beaucoup"} if kind == "bad-value" else FULL)}
    )
    target = folder
    match kind:
        case "archive":
            target = tmp_path / "x.7z"
        case "missing":
            target = tmp_path / "nowhere"
        case "two-alim":
            (folder / "alim_2026_01_01.xml").write_bytes(b"<TABLE/>")
        case "no-compo":
            (folder / "compo_2025_11_03.xml").unlink()
        case "malformed":
            (folder / "compo_2025_11_03.xml").write_bytes(b"<TABLE><COMPO>")
        case "empty":
            (folder / "alim_2025_11_03.xml").write_bytes(b"<TABLE></TABLE>")
    assert main(["food", "import-ciqual", str(target), "--config", str(settings_file)]) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("upkeep: error: ") and message in captured.err
    assert "backup" not in captured.out
    assert count(migrated_engine) == 0 and snapshots(settings) == []


def test_an_outdated_database_exits_1(
    settings_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = release(tmp_path / "r")
    assert main(["food", "import-ciqual", str(folder), "--config", str(settings_file)]) == 1
    assert "run upkeep migrate" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv", [["import-ciqual"], [], ["unknown", "x"]], ids=["no-path", "no-action", "unknown-action"]
)
def test_usage_errors_exit_2(settings_file: Path, argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["food", *argv, "--config", str(settings_file)])
    assert exit_info.value.code == 2
