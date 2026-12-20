"""`upkeep update` (D-051): update a deployed clone of `main` and restart the supervised server.

Sequence: preconditions (clone on `main`, no local changes, `uv` found), `git pull --ff-only`,
`uv sync --frozen`, `upkeep migrate` in a new process (the pulled code's migrations, with its own
pre-migration backup), then SIGHUP to the running supervisor. Sync, migrate and restart run even
when HEAD is unchanged (D-052): both steps are idempotent, so rerunning `upkeep update` completes an
update whose pull succeeded but whose sync or migration failed. A failing step stops the sequence
with its output and requests no restart. Commands run through an injected `run`, so tests never
run git or uv.
"""

from __future__ import annotations

import os
import signal
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from upkeep.ops.commands import self_command
from upkeep.ops.errors import OpsError

DEPLOYED_BRANCH = "main"
ALREADY_UP_TO_DATE = "already up to date; checking dependencies and database"
NOT_CLEAN = f"the deployed clone must be on {DEPLOYED_BRANCH} with no local changes"
DATA_IN_CLONE = (
    "the data folder {data_dir} is inside the clone {repo}, so its files show as local changes; "
    "move it out of the clone first (docs/deployment/mac.md, section "
    "\u00ab Move the data folder out of the clone \u00bb)"
)
STATUS_ARGV = ["git", "status", "--porcelain", "-z", "--untracked-files=all"]
UNTRACKED = "??"

Runner = Callable[[Sequence[str], Path], subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class UpdateTools:
    """What `update` runs and signals (injected: tests pass fakes)."""

    run: Runner
    find_supervisor: Callable[[Path], int | None]
    send_signal: Callable[[int, int], None]
    out: Callable[[str], None]
    python: str
    uv: str | None


def run_command(argv: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """The real runner: no shell, output captured, exit code returned (never raises on failure)."""
    try:
        return subprocess.run(list(argv), cwd=cwd, capture_output=True, text=True, check=False)
    except OSError as error:
        return subprocess.CompletedProcess(list(argv), 127, "", f"{error.strerror}\n")


def _step(tools: UpdateTools, argv: Sequence[str], repo: Path) -> str:
    """Run one step; echo its output; a non-zero exit stops the update."""
    result = tools.run(argv, repo)
    output = (result.stdout or "") + (result.stderr or "")
    if output.strip():
        tools.out(output.rstrip("\n"))
    if result.returncode != 0:
        raise OpsError(f"step failed: {' '.join(argv)} (exit {result.returncode})")
    return result.stdout.strip()


def _check_clone(tools: UpdateTools, repo: Path, data_dir: Path) -> None:
    if not (repo / ".git").exists() or not (repo / "pyproject.toml").is_file():
        raise OpsError(f"{repo} is not a clone of upkeep; {NOT_CLEAN}")
    branch = _quiet(tools, ["git", "rev-parse", "--abbrev-ref", "HEAD"], repo)
    entries = _status_entries(_query(tools, STATUS_ARGV, repo))
    if branch != DEPLOYED_BRANCH:
        raise OpsError(NOT_CLEAN)
    if entries:
        if all(code == UNTRACKED and _inside(repo / path, data_dir, repo) for code, path in entries):
            raise OpsError(DATA_IN_CLONE.format(data_dir=data_dir, repo=repo))
        raise OpsError(NOT_CLEAN)
    if tools.uv is None:
        raise OpsError("uv not found on PATH")


def _status_entries(output: str) -> list[tuple[str, str]]:
    """Parse `git status --porcelain -z` into (code, path); a rename's source path is skipped."""
    entries: list[tuple[str, str]] = []
    fields = iter(output.split("\0"))
    for field in fields:
        if len(field) < 4:
            continue
        code, path = field[:2], field[3:]
        if "R" in code or "C" in code:
            next(fields, None)
        entries.append((code, path))
    return entries


def _inside(path: Path, folder: Path, repo: Path) -> bool:
    """True when `path` or one of its ancestors up to `repo` is the same file as `folder`
    (filesystem identity); a data folder above the clone (e.g. the home folder) never matches."""
    for candidate in (path, *path.parents):
        try:
            if os.path.samefile(candidate, folder):
                return True
        except OSError:
            pass
        if candidate == repo:
            return False
    return False


def _query(tools: UpdateTools, argv: Sequence[str], repo: Path) -> str:
    """A read-only git query: raw output returned, not echoed."""
    result = tools.run(argv, repo)
    if result.returncode != 0:
        raise OpsError(f"step failed: {' '.join(argv)} (exit {result.returncode}): {result.stderr.strip()}")
    return result.stdout


def _quiet(tools: UpdateTools, argv: Sequence[str], repo: Path) -> str:
    """A read-only git query: output stripped."""
    return _query(tools, argv, repo).strip()


def update(repo: Path, config_path: Path, data_dir: Path, tools: UpdateTools) -> None:
    """Pull, sync, migrate and restart; see the module docstring."""
    _check_clone(tools, repo, data_dir)
    before = _quiet(tools, ["git", "rev-parse", "HEAD"], repo)
    _step(tools, ["git", "pull", "--ff-only"], repo)
    if _quiet(tools, ["git", "rev-parse", "HEAD"], repo) == before:
        tools.out(ALREADY_UP_TO_DATE)
    _step(tools, [str(tools.uv), "sync", "--frozen"], repo)
    _step(tools, self_command(tools.python, "migrate", config_path), repo)
    _request_restart(tools, data_dir)


def _request_restart(tools: UpdateTools, data_dir: Path) -> None:
    """SIGHUP to the running supervisor; a signal that cannot be delivered is an `OpsError`."""
    pid = tools.find_supervisor(data_dir)
    if pid is None:
        tools.out("no upkeep supervise running; restart the server yourself")
        return
    try:
        tools.send_signal(pid, signal.SIGHUP)
    except OSError as error:
        raise OpsError(
            f"the update and migration were applied, but the restart signal to supervisor pid {pid} "
            f"failed: {error.strerror}; restart upkeep supervise yourself"
        ) from error
    tools.out(f"restart requested (supervisor pid {pid})")
