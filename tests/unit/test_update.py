"""`upkeep update` with a fake runner: no git, no uv, no signal is ever really sent."""

from __future__ import annotations

import re
import signal
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from upkeep import cli
from upkeep.ops.errors import OpsError
from upkeep.ops.update import UpdateTools, _inside, _status_entries, run_command, update

PYTHON = "/venv/bin/python"
UV = "/bin/uv"


class FakeRunner:
    """Answers each command from a table; records the calls."""

    def __init__(self, answers: dict[str, tuple[int, str]] | None = None, heads: Sequence[str] = ("a", "b")):
        self.calls: list[list[str]] = []
        self.answers = answers or {}
        self.heads = list(heads)

    def __call__(self, argv: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        del cwd
        self.calls.append(list(argv))
        key = " ".join(argv)
        if key == "git rev-parse HEAD":
            return subprocess.CompletedProcess(argv, 0, self.heads.pop(0) + "\n", "")
        default = {"git rev-parse --abbrev-ref HEAD": (0, "main\n")}.get(key, (0, ""))
        code, stdout = self.answers.get(key, default)
        return subprocess.CompletedProcess(argv, code, stdout, "boom\n" if code else "")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / ".git").mkdir()
    (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
    return tmp_path


class Run:
    def __init__(self, runner: FakeRunner, supervisor: int | None = 77, uv: str | None = UV) -> None:
        self.runner = runner
        self.signals: list[tuple[int, int]] = []
        self.lines: list[str] = []
        self.tools = UpdateTools(
            run=runner,
            find_supervisor=lambda data_dir: supervisor,
            send_signal=lambda pid, signum: self.signals.append((pid, signum)),
            out=self.lines.append,
            python=PYTHON,
            uv=uv,
        )

    def __call__(self, repo: Path) -> None:
        update(repo, repo / "settings.yaml", repo / "data", self.tools)


def test_full_sequence_and_restart(repo: Path) -> None:
    run = Run(FakeRunner())
    run(repo)
    config = str((repo / "settings.yaml").resolve())
    assert run.runner.calls == [
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        ["git", "status", "--porcelain", "-z", "--untracked-files=all"],
        ["git", "rev-parse", "HEAD"],
        ["git", "pull", "--ff-only"],
        ["git", "rev-parse", "HEAD"],
        [UV, "sync", "--frozen"],
        [PYTHON, "-m", "upkeep", "migrate", "--config", config],
    ]
    assert run.signals == [(77, signal.SIGHUP)]
    assert run.lines[-1] == "restart requested (supervisor pid 77)"


def test_already_up_to_date_still_syncs_migrates_and_restarts(repo: Path) -> None:
    """D-052: rerunning `upkeep update` completes an update whose sync or migration had failed."""
    run = Run(FakeRunner(heads=("a", "a")))
    run(repo)
    config = str((repo / "settings.yaml").resolve())
    assert run.runner.calls[-2:] == [
        [UV, "sync", "--frozen"],
        [PYTHON, "-m", "upkeep", "migrate", "--config", config],
    ]
    assert run.lines == [
        "already up to date; checking dependencies and database",
        "restart requested (supervisor pid 77)",
    ]
    assert run.signals == [(77, signal.SIGHUP)]


def test_rerun_after_a_failed_sync_completes_the_update(repo: Path) -> None:
    failing = Run(FakeRunner({f"{UV} sync --frozen": (1, "")}, heads=("a", "b")))
    with pytest.raises(OpsError):
        failing(repo)
    rerun = Run(FakeRunner(heads=("b", "b")))
    rerun(repo)
    assert [UV, "sync", "--frozen"] in rerun.runner.calls
    assert rerun.signals == [(77, signal.SIGHUP)]


def test_no_supervisor_is_a_message_not_an_error(repo: Path) -> None:
    run = Run(FakeRunner(), supervisor=None)
    run(repo)
    assert run.lines[-1] == "no upkeep supervise running; restart the server yourself"
    assert run.signals == []


@pytest.mark.parametrize(
    "answers",
    [
        {"git rev-parse --abbrev-ref HEAD": (0, "dev\n")},
        {"git status --porcelain -z --untracked-files=all": (0, " M src/x.py\0")},
    ],
)
def test_refused_off_main_or_with_local_changes(repo: Path, answers: dict[str, tuple[int, str]]) -> None:
    run = Run(FakeRunner(answers))
    with pytest.raises(OpsError, match="the deployed clone must be on main with no local changes"):
        run(repo)
    assert ["git", "pull", "--ff-only"] not in run.runner.calls
    assert run.signals == []


def test_refused_outside_a_clone(tmp_path: Path) -> None:
    run = Run(FakeRunner())
    with pytest.raises(OpsError, match="is not a clone"):
        run(tmp_path)
    assert run.runner.calls == []


def test_missing_uv_is_refused_before_pulling(repo: Path) -> None:
    run = Run(FakeRunner(), uv=None)
    with pytest.raises(OpsError, match="uv not found"):
        run(repo)
    assert ["git", "pull", "--ff-only"] not in run.runner.calls


@pytest.mark.parametrize("failing", ["git pull --ff-only", f"{UV} sync --frozen", "migrate"])
def test_a_failing_step_stops_without_restart(repo: Path, failing: str) -> None:
    config = str((repo / "settings.yaml").resolve())
    key = f"{PYTHON} -m upkeep migrate --config {config}" if failing == "migrate" else failing
    run = Run(FakeRunner({key: (1, "partial output\n")}))
    with pytest.raises(OpsError, match=r"step failed: .* \(exit 1\)"):
        run(repo)
    assert run.runner.calls[-1] == key.split(" ")
    assert run.lines == ["partial output\nboom"]
    assert run.signals == []


def test_failing_git_query_is_an_error(repo: Path) -> None:
    run = Run(FakeRunner({"git status --porcelain -z --untracked-files=all": (128, "")}))
    with pytest.raises(OpsError, match="exit 128"):
        run(repo)


def test_real_runner_never_raises(tmp_path: Path) -> None:
    ok = run_command([sys.executable, "-c", "print('hi')"], tmp_path)
    assert (ok.returncode, ok.stdout) == (0, "hi\n")
    missing = run_command([str(tmp_path / "absent")], tmp_path)
    assert missing.returncode == 127


def test_cli_update_maps_errors_to_exit_1(
    settings_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[tuple[Path, Path]] = []

    def fake_update(repo: Path, config: Path, data_dir: Path, tools: UpdateTools) -> None:
        seen.append((repo, data_dir))
        assert tools.python == sys.executable
        raise OpsError("the deployed clone must be on main with no local changes")

    monkeypatch.setattr(cli.update, "update", fake_update)
    assert cli.main(["update", "--config", str(settings_file)]) == 1
    assert (
        capsys.readouterr().err == "upkeep: error: the deployed clone must be on main with no local changes\n"
    )
    [(repo, data_dir)] = seen
    assert (repo / "src" / "upkeep" / "cli.py").is_file()
    assert data_dir == settings_file.parent / "data"


# --- data folder inside the clone (R6, D-362) -------------------------------------------------------

STATUS = "git status --porcelain -z --untracked-files=all"
GENERIC = "the deployed clone must be on main with no local changes"
SPECIFIC = r"the data folder .* is inside the clone .*Move the data folder out of the clone"


def _refuse(repo: Path, data_dir: Path, status: str, branch: str = "main\n") -> tuple[Run, OpsError]:
    run = Run(FakeRunner({STATUS: (0, status), "git rev-parse --abbrev-ref HEAD": (0, branch)}))
    with pytest.raises(OpsError) as caught:
        update(repo, repo / "settings.yaml", data_dir, run.tools)
    assert ["git", "pull", "--ff-only"] not in run.runner.calls
    assert run.signals == []
    return run, caught.value


DATA_STATUS = "?? upkeep.sqlite\0?? upkeep.sqlite-wal\0?? backups/a.sqlite\0?? logs/upkeep.log\0"


def test_data_folder_equal_to_the_clone_gets_the_specific_message(repo: Path) -> None:
    _, error = _refuse(repo, repo, DATA_STATUS)
    assert re.search(SPECIFIC, str(error))
    assert str(repo) in str(error)
    assert "docs/deployment/mac.md" in str(error)


def test_data_folder_below_the_clone_gets_the_specific_message(repo: Path) -> None:
    (repo / "data" / "backups").mkdir(parents=True)
    status = "?? data/upkeep.sqlite\0?? data/backups/x.sqlite\0"
    _, error = _refuse(repo, repo / "data", status)
    assert re.search(SPECIFIC, str(error))
    assert str(repo / "data") in str(error)


def test_data_folder_reached_through_a_symlink_gets_the_specific_message(repo: Path, tmp_path: Path) -> None:
    link = tmp_path.parent / f"{tmp_path.name}-link"
    link.symlink_to(repo)
    try:
        _, error = _refuse(repo, link, DATA_STATUS)
    finally:
        link.unlink()
    assert re.search(SPECIFIC, str(error))


def test_data_folder_symlinked_inside_the_clone_gets_the_specific_message(repo: Path, tmp_path: Path) -> None:
    real = tmp_path.parent / f"{tmp_path.name}-real"
    real.mkdir()
    (repo / "data").symlink_to(real)
    try:
        # git reports the path as seen in the clone, the folder is the symlink's target
        _, error = _refuse(repo, real, "?? data\0")
    finally:
        (repo / "data").unlink()
        real.rmdir()
    assert re.search(SPECIFIC, str(error))


def test_untracked_data_plus_a_modified_tracked_file_is_generic(repo: Path) -> None:
    _, error = _refuse(repo, repo, " M install.sh\0?? upkeep.sqlite\0")
    assert str(error) == GENERIC


def test_a_staged_or_deleted_tracked_file_is_generic(repo: Path) -> None:
    for code in ("A ", "D ", "UU", "MM"):
        _, error = _refuse(repo, repo, f"{code} src/x.py\0")
        assert str(error) == GENERIC


def test_an_untracked_file_outside_the_data_folder_is_generic(repo: Path) -> None:
    (repo / "data").mkdir()
    _, error = _refuse(repo, repo / "data", "?? data/upkeep.sqlite\0?? stray.txt\0")
    assert str(error) == GENERIC
    _, error = _refuse(repo, repo / "data", "?? stray.txt\0")
    assert str(error) == GENERIC


def test_a_data_folder_outside_the_clone_with_untracked_files_is_generic(repo: Path, tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    try:
        _, error = _refuse(repo, outside, "?? upkeep.sqlite\0")
    finally:
        outside.rmdir()
    assert str(error) == GENERIC


def test_a_data_folder_above_the_clone_is_generic(repo: Path) -> None:
    _, error = _refuse(repo, repo.parent, "?? foo.txt\0")  # e.g. data_dir: $HOME, clone ~/upkeep
    assert str(error) == GENERIC


def test_a_missing_data_folder_is_generic(repo: Path) -> None:
    _, error = _refuse(repo, repo / "absent" / "data", "?? upkeep.sqlite\0")
    assert str(error) == GENERIC


def test_off_main_is_generic_whatever_the_status(repo: Path) -> None:
    for status in ("", DATA_STATUS, " M x\0"):
        _, error = _refuse(repo, repo, status, branch="dev\n")
        assert str(error) == GENERIC


def test_a_clean_status_with_the_data_folder_inside_the_clone_proceeds(repo: Path) -> None:
    (repo / ".local" / "dev-data").mkdir(parents=True)  # gitignored: status is empty
    run = Run(FakeRunner())
    update(repo, repo / "settings.yaml", repo / ".local" / "dev-data", run.tools)
    assert ["git", "pull", "--ff-only"] in run.runner.calls
    assert run.signals == [(77, signal.SIGHUP)]


def test_rename_records_are_parsed_and_the_source_skipped(repo: Path) -> None:
    # the source `upkeep.sqlite` would count as data if it were read as an entry of its own
    assert _status_entries("R  new.py\0upkeep.sqlite\0?? a\0") == [("R ", "new.py"), ("??", "a")]
    assert _status_entries("C  copy.py\0orig.py\0 M b\0") == [("C ", "copy.py"), (" M", "b")]
    assert _status_entries(" R x\0y\0") == [(" R", "x")]


def test_a_rename_into_the_data_folder_is_not_untracked_so_generic(repo: Path) -> None:
    _, error = _refuse(repo, repo, "R  upkeep.sqlite\0old.sqlite\0")
    assert str(error) == GENERIC


def test_status_parser_edge_cases() -> None:
    assert _status_entries("") == []
    assert _status_entries("\0") == []
    assert _status_entries("?? a b.txt\0") == [("??", "a b.txt")]  # spaces, no quoting with -z
    assert _status_entries("?? caf\u00e9\\n\0") == [("??", "caf\u00e9\\n")]
    assert _status_entries("?? a\0?? b") == [("??", "a"), ("??", "b")]  # no trailing NUL
    assert _status_entries("R  only-new\0") == [("R ", "only-new")]  # truncated rename


def test_inside_helper(tmp_path: Path) -> None:
    folder = tmp_path / "d"
    (folder / "sub").mkdir(parents=True)
    assert _inside(folder / "sub" / "gone.txt", folder, tmp_path)
    assert _inside(folder, folder, tmp_path)
    assert not _inside(tmp_path / "other" / "x", folder, tmp_path)
    assert not _inside(tmp_path / "x", tmp_path / "missing", tmp_path)  # missing folder: False


def test_inside_stops_at_the_repo(tmp_path: Path) -> None:
    repo = tmp_path / "upkeep"
    repo.mkdir()
    assert not _inside(repo / "foo.txt", tmp_path, repo)  # a data folder above the clone never matches


def test_inside_is_true_on_a_case_insensitive_disk(tmp_path: Path) -> None:
    (tmp_path / "Folder").mkdir()
    if (tmp_path / "folder").exists():
        assert _inside(tmp_path / "FOLDER" / "x", tmp_path / "folder", tmp_path)
    else:
        pytest.skip("this disk is case-sensitive")


# --- edge cases -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "answers",
    [
        {"git rev-parse --abbrev-ref HEAD": (0, "HEAD\n")},  # detached HEAD
        {"git rev-parse --abbrev-ref HEAD": (0, "main-old\n")},
        {"git status --porcelain -z --untracked-files=all": (0, "?? stray.txt\0")},  # untracked file
    ],
)
def test_refused_on_detached_head_similar_branch_or_untracked_file(
    repo: Path, answers: dict[str, tuple[int, str]]
) -> None:
    run = Run(FakeRunner(answers))
    with pytest.raises(OpsError, match="must be on main"):
        run(repo)
    assert run.runner.calls[-1] == ["git", "status", "--porcelain", "-z", "--untracked-files=all"]


def test_pyproject_missing_is_not_a_clone(repo: Path) -> None:
    (repo / "pyproject.toml").unlink()
    run = Run(FakeRunner())
    with pytest.raises(OpsError, match="is not a clone"):
        run(repo)
    assert run.runner.calls == []


def test_failing_head_query_before_the_pull_stops_everything(repo: Path) -> None:
    class Broken(FakeRunner):
        def __call__(self, argv: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            if list(argv) == ["git", "rev-parse", "HEAD"]:
                self.calls.append(list(argv))
                return subprocess.CompletedProcess(argv, 128, "", "fatal: bad\n")
            return super().__call__(argv, cwd)

    run = Run(Broken())
    with pytest.raises(OpsError, match=r"git rev-parse HEAD \(exit 128\): fatal: bad"):
        run(repo)
    assert ["git", "pull", "--ff-only"] not in run.runner.calls
    assert run.signals == []


def test_failing_head_query_after_the_pull_stops_before_sync(repo: Path) -> None:
    class Broken(FakeRunner):
        def __call__(self, argv: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            if list(argv) == ["git", "rev-parse", "HEAD"] and ["git", "pull", "--ff-only"] in self.calls:
                self.calls.append(list(argv))
                return subprocess.CompletedProcess(argv, 1, "", "")
            return super().__call__(argv, cwd)

    run = Run(Broken())
    with pytest.raises(OpsError, match="exit 1"):
        run(repo)
    assert [UV, "sync", "--frozen"] not in run.runner.calls
    assert run.signals == []


def test_successful_step_output_is_echoed_and_queries_are_not(repo: Path) -> None:
    run = Run(FakeRunner({"git pull --ff-only": (0, "Fast-forward\n"), f"{UV} sync --frozen": (0, "")}))
    run(repo)
    assert run.lines == ["Fast-forward", "restart requested (supervisor pid 77)"]


def test_cli_update_runs_the_sequence_and_reports_no_supervisor(
    settings_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = FakeRunner()
    monkeypatch.setattr(cli.update, "run_command", runner)
    monkeypatch.setattr(cli.shutil, "which", lambda name: UV if name == "uv" else None)
    monkeypatch.setattr(cli.os, "kill", lambda *args: pytest.fail("signal sent"))
    assert cli.main(["update", "--config", str(settings_file)]) == 0
    assert capsys.readouterr().out == "no upkeep supervise running; restart the server yourself\n"
    assert runner.calls[-1] == [
        sys.executable,
        "-m",
        "upkeep",
        "migrate",
        "--config",
        str(settings_file.resolve()),
    ]


def test_cli_update_without_uv_exits_1_before_pulling(
    settings_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    runner = FakeRunner()
    monkeypatch.setattr(cli.update, "run_command", runner)
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    assert cli.main(["update", "--config", str(settings_file)]) == 1
    assert capsys.readouterr().err == "upkeep: error: uv not found on PATH\n"
    assert ["git", "pull", "--ff-only"] not in runner.calls


def test_cli_update_signals_the_running_supervisor(
    settings_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    sent: list[tuple[int, int]] = []
    monkeypatch.setattr(cli.update, "run_command", FakeRunner())
    monkeypatch.setattr(cli.shutil, "which", lambda name: UV)
    monkeypatch.setattr(cli.supervise, "running_supervisor_pid", lambda data_dir: 4242)
    monkeypatch.setattr(cli.os, "kill", lambda pid, signum: sent.append((pid, signum)))
    assert cli.main(["update", "--config", str(settings_file)]) == 0
    assert sent == [(4242, signal.SIGHUP)]
    assert capsys.readouterr().out.endswith("restart requested (supervisor pid 4242)\n")


@pytest.mark.parametrize(
    "error", [PermissionError(1, "Operation not permitted"), ProcessLookupError(3, "No such process")]
)
def test_cli_update_signal_failure_is_a_clean_error(
    settings_file: Path, monkeypatch: pytest.MonkeyPatch, error: OSError
) -> None:
    def refuse(pid: int, signum: int) -> None:
        raise error

    monkeypatch.setattr(cli.update, "run_command", FakeRunner())
    monkeypatch.setattr(cli.shutil, "which", lambda name: UV)
    monkeypatch.setattr(cli.supervise, "running_supervisor_pid", lambda data_dir: 4242)
    monkeypatch.setattr(cli.os, "kill", refuse)
    assert cli.main(["update", "--config", str(settings_file)]) == 1


def test_signal_failure_says_the_migration_was_applied(repo: Path) -> None:
    def refuse(pid: int, signum: int) -> None:
        raise ProcessLookupError(3, "No such process")

    run = Run(FakeRunner())
    run.tools = UpdateTools(**{**run.tools.__dict__, "send_signal": refuse})
    with pytest.raises(OpsError, match=r"migration were applied.*pid 77 failed: No such process"):
        run(repo)
