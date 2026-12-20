# R6 — Data folder out of the clone (design note)

Status: APPROVED FOR AUTONOMOUS MODE (bug fix, scope set by the coordinator; decisions D-360 to D-364)

## Context

Bug: `install.sh` clones into `~/upkeep` (`TARGET_DIR`) and writes `data_dir: "~/Upkeep"` (`DATA_DIR` default) into a new `config.yaml`. On macOS (case-insensitive APFS) both names are one folder, so `upkeep.sqlite`, `-wal` / `-shm`, `backups/`, `logs/`, `supervise.lock`, `supervise.pid` and, after a restore, `upkeep.sqlite.before-restore-*` land in the clone as untracked files. `upkeep update` (`ops/update._check_clone`, `git status --porcelain`) then refuses with the generic `NOT_CLEAN` message, which does not say why nor how to get out. The plist, the unit and the CLI are not at fault: they read the data folder from `config.yaml`.

Fix in three parts: never create the collision (installer), explain it when it already exists (`upkeep update`), and document the way out (guide). Nothing is moved or ignored automatically.

## Chosen design

### 1. `install.sh` (D-360, D-361)

- Default data folder becomes `$HOME/upkeep-data` (header, `--help`, guides). `UPKEEP_DATA_DIR` and `--data-dir` unchanged.
- The clone selection (script folder if it is an upkeep clone, else `TARGET_DIR` if it holds `.git`, else `TARGET_DIR` to be cloned; « exists and is not a clone » refusal) moves from step 3 into step 2 as one block that sets `app_dir` and `NEED_CLONE=0|1` without writing anything. Step 3 keeps the system, git and uv checks and runs `git clone` only when `NEED_CLONE=1`. One implementation of the selection.
- Still in step 2, unless `$app_dir/config.yaml` exists (then the data folder given is ignored, D-192, and an existing install keeps working): refuse with exit 1 when the data folder equals the clone or lies inside it. Message: `the data folder <DATA_DIR> is the clone folder <app_dir> or inside it (folder names differing only by case are one folder on macOS); choose another with --data-dir, e.g. $HOME/upkeep-data`.
- Comparison, a small function `physical_path PATH` in the script: take the longest existing ancestor, `cd "$it" && pwd -P` (symlinks resolved), append the remaining components lexically (`.` dropped, `..` removes the previous component, empty components and trailing slashes dropped). Both paths are compared lowercased (`sed y/…/` with the 26 letters: BSD and GNU, and the test sandbox has no `tr`); a relative path is first made absolute against the current folder, on every system: `a == b` or `a` starts with `b/`. Default, to confirm: lowercasing also on Linux (one portable rule; the only cost is refusing `~/Upkeep` beside `~/upkeep` on a case-sensitive disk, where a clearer name is better anyway).
- The data folder being a parent of the clone (e.g. `$HOME`) is not refused: the data files do not land in the clone then.

### 2. `upkeep update` (D-362)

`ops/update._check_clone` keeps the branch check and the generic `NOT_CLEAN`, and adds a diagnosis before raising when the status is not empty:

- The status query becomes `git status --porcelain -z --untracked-files=all` (NUL-separated: no quoting to undo; every untracked file listed, not a collapsed folder, so `x/` holding the data folder and other files is not misjudged). A rename record (`R`/`C`) is followed by its source path, which is skipped.
- New pure-ish helpers in `ops/update.py` (ops may do I/O; no new module):
  - `_status_entries(output) -> list[tuple[str, str]]` (code, path) — the one parser of that output.
  - `_inside(path: Path, folder: Path, repo: Path) -> bool`: True when `path` or one of its ancestors up to `repo` is `os.path.samefile` with `folder` (a data folder above the clone, e.g. the home folder, never matches); a missing `folder` → False; an `OSError` on one ancestor (file removed meanwhile) → that ancestor is skipped. Filesystem identity, not strings: covers case-insensitive disks and symlinks.
- Rule: when the branch is `main`, the status is not empty, and **every** entry is untracked (`??`) and `_inside(repo / path, data_dir)`, raise `OpsError(DATA_IN_CLONE.format(data_dir=…, repo=…))`:
  `the data folder {data_dir} is inside the clone {repo}, so its files show as local changes; move it out of the clone first (docs/deployment/mac.md, section « Move the data folder out of the clone »)`.
  Any tracked change, or an untracked entry outside the data folder → the generic `NOT_CLEAN` (the user has something else to look at). Amendment to the proposal: only untracked entries qualify, because when the data folder *is* the clone every path is « inside » it, and an edited tracked file must not be reported as data.
- A data folder inside the clone but gitignored (`.local/dev-data`) gives a clean status: the update proceeds, unchanged.
- Never adds an ignore rule, never moves a file. `cli.run_update` is unchanged (it already passes `settings.storage.data_dir`).

### 3. Guides (D-363)

`docs/deployment/mac.md` gains « Move the data folder out of the clone » (referenced from section 8 and from the update paragraphs of `nas.md` and `jelastic.md`). Steps:

1. Check: `ls -id ~/upkeep ~/Upkeep` (same inode number: affected) or `git -C ~/upkeep status --porcelain` listing `upkeep.sqlite`, `backups/`, `logs/`.
2. Stop the server: `launchctl bootout gui/$(id -u)/dev.upkeep` (a plain kill is restarted by `KeepAlive`), or Ctrl-C on `upkeep serve`.
3. `cd ~/upkeep && uv run upkeep backup --config config.yaml`.
4. `mkdir ~/upkeep-data`, then explicit moves of the data entries only, in `bash -c` with `nullglob` from inside the old folder (the default macOS shell, zsh, aborts on an unmatched glob): `upkeep.sqlite*` (`-wal`, `-shm`, `-journal`, `.before-restore-*`), the `.tmp-upkeep.sqlite-*`, `.tmp-supervise.pid-*`, `.tmp-restore-*` leftovers, `backups`, `logs`, `supervise.lock`, `supervise.pid` (the guide holds the exact command). Safe whether or not `~/Upkeep` is `~/upkeep`: only named entries move, never the folder.
5. Edit `storage: data_dir: "~/upkeep-data"` in `config.yaml` (after the move, so nothing creates an empty database first).
6. `uv run upkeep migrate --config config.yaml` must report the existing revision; if it creates a database, stop and check step 4.
7. Restart (`launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.upkeep.plist` or `uv run upkeep serve`), check the app shows your data, `git status --porcelain` is empty, `uv run upkeep update` runs.

Until moved, the existing install keeps working (serve, supervise, backups); only `upkeep update` refuses, now with the specific message.

### launchd plist, systemd unit

Nothing to change (D-364): both point at the clone's `.venv`, the clone as working folder and `config.yaml`; the data folder, the lock and the PID file follow `storage.data_dir`. `~/Library/Logs/upkeep-launchd.log` is outside both folders.

## Rejected options

- Ignoring the data files in `.gitignore` or `git status` filters: hides the problem, keeps a live database inside a folder `git pull` and `uv sync` rewrite, and `--untracked-files=no` would also hide real local changes.
- Moving the data automatically in `upkeep update` or `install.sh`: risks data loss while the server runs, and `config.yaml` is the user's file (never rewritten).
- Renaming the clone default instead (`~/upkeep-app`): breaks every guide, path and existing service file; the data default is only written into new settings files.
- String-only comparison in `upkeep update`: wrong on case-insensitive disks and through symlinks; the folder exists there, so the filesystem answers.
- Specific message when only *some* entries are data: the user still has other changes to deal with; the generic message plus `git status` covers it.

## Impacts

- Decisions D-360 to D-364 (refine D-192, D-051 / D-052, D-194, D-196). No data format, schema or migration change; no new module.
- Docs: `install.sh` header and `--help`, `mac.md` (quick install default, section 3 example, section 8, new section), `nas.md` and `jelastic.md` (reference next to the update refusal), `src/upkeep/ops/CLAUDE.md` (`update.py` row), `CHANGELOG.md`.
- Compatibility: existing installs untouched; a rerun of `install.sh` on them keeps the existing `config.yaml` and skips the check.

## Test plan

- `tests/unit/test_update.py` (FakeRunner answers for the new status argv, real `tmp_path` folders):
  data folder == repo with `?? upkeep.sqlite`, `?? backups/…`, `?? logs/…` → specific message naming both paths; data folder == `repo/data` → specific; data folder reached through a symlink to the repo → specific; `?? upkeep.sqlite` plus ` M install.sh` → `NOT_CLEAN`; untracked file outside the data folder → `NOT_CLEAN`; missing data folder → `NOT_CLEAN`; rename record parsed (source skipped); off `main` → `NOT_CLEAN` whatever the status; clean status with data inside the clone (ignored) → update runs. Existing tests updated to the new argv. A case-insensitive case runs only where `tmp_path` is case-insensitive (skip otherwise).
- `tests/integration/test_install_script.py`: new settings file gets `$HOME/upkeep-data`; `UPKEEP_DIR=$HOME/upkeep` (no clone) with `--data-dir $HOME/Upkeep` → exit 1, message names both, no `git clone` call, nothing written (`snapshot()` unchanged); data folder == clone copy and `<clone>/data` → exit 1; data folder reached through a symlink into the clone → exit 1; `.`/`..` and trailing slash variants; existing `config.yaml` → no refusal, data folder ignored message; `$HOME` as data folder → accepted; « exists and is not a clone » still refused before any write; `shellcheck` clean.
