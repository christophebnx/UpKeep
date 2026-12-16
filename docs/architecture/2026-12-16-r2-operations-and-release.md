# R2 — Operations and release 2.0.0 (design note)

Status: APPROVED FOR AUTONOMOUS MODE (implements `docs/roadmap.md` R2; reversible choices recorded as « default, to confirm », brief §10). Decisions D-190 to D-196.

## Context

R2 closes release 2.0.0: `install.sh` completed for any macOS or Linux host, the export at `format_version` 2 holding every 2.0 table, restore tested on the 2.0 schema, deployment guides that start with `install.sh`, WebKit run, `CHANGELOG.md` 2.0.0 entry, local tag `v2.0.0` (`/release`), `/audit` clean. No page changes, no migration (head stays `0008`).

State of the code:

- Export: `storage/export.dump` walks `schema.metadata.sorted_tables`, so every 2.0 table (goal, body_measurement, food, food_alias, food_portion, recipe, recipe_item, food_entry, food_day, raw_input, nutrition_plan, food_exclusion, app_setting) and the E1 columns are already exported. `domain/export.FORMAT_VERSION = 1`; `read_json` accepts only 1. D-090 item 2 already announces the R2 bump.
- Tests: `tests/support/populated.py` already writes every 2.0 table (goals, body, foods, CIQUAL food and copy, recipe, food log, food days, plans, exclusions, raw inputs, profile, energy columns); `test_export_contents.test_population_fills_every_table` checks each table has a row; `test_restore.test_restore_on_a_blank_instance_yields_identical_data` compares `iterdump()` of source and restored databases; `test_json_export_loads_into_a_fresh_database_without_loss` round-trips the JSON export. The gap: nothing guarantees that every *column* holds a value, so a new nullable column could stay `NULL` everywhere and its export never be exercised.
- `install.sh` (96 lines): uv, clone, `uv sync --frozen`, settings from `config.example.yaml` (only `data_dir` rewritten, so the `aiport:` section already stays commented out), `upkeep migrate`. No options, no tests, one DSM-specific message.

## Chosen design

### Export and restore (D-190, D-191)

- `domain/export.py`: `FORMAT_VERSION = 2` (written), new `READABLE_VERSIONS = (1, 2)`; `_meta` accepts any of them (bool still refused) and returns the version read in `ExportMeta.format_version`. No other change: the tables and columns are those of the schema, `schema_revision` says which. `services/export.py` unchanged (it already passes `FORMAT_VERSION`). Update `domain/CLAUDE.md` row.
- Restore: no code change (D-075 is schema-agnostic). Tests only (see test plan).

### `install.sh` (D-192 to D-195)

One script, still in the repository root, used in place from a clone or piped from curl (`curl … | bash -s -- --service`). Steps in order; every check that can fail without side effect runs before the first write:

1. Parse options: `-h` / `--help` (usage on stdout, exit 0, nothing else done), `--data-dir PATH` / `--data-dir=PATH`, `--service`, `--pair NAME` / `--pair=NAME`. Unknown option or missing value → usage on stderr, exit 2.
2. Validate inputs: data dir = `--data-dir`, else `UPKEEP_DATA_DIR`, else `~/Upkeep`; must be absolute and free of `"`, `\`, `|`, `&` and newlines (sed / YAML safety), else exit 1 before anything is written. `UPKEEP_CIQUAL_FILE`, when set, must exist. `UPKEEP_SERVICE_MANAGER`, when set, must be `systemd`, `launchd` or `none`. Running as root (uid 0) is refused.
3. System (Darwin / Linux), git (host-agnostic message: « install it with your system's package manager »), uv, clone: unchanged.
4. With `--service`: the clone path must match `^[A-Za-z0-9/._-]+$` (unit and plist written without quoting or escaping), else exit 1 before `uv sync`.
5. `uv sync --frozen`.
6. Settings: unchanged rule (created once from `config.example.yaml`, `data_dir` rewritten, temp file + `mv`, `aiport:` left commented). When the file exists and a data dir was given explicitly, print that the existing settings are kept and the given folder is ignored.
7. `uv run upkeep migrate --config config.yaml`.
8. CIQUAL (only when `UPKEEP_CIQUAL_FILE` is set, D-193): a folder or a file other than `*.7z` is passed as is; a `*.7z` is extracted into `mktemp -d` (removed by an `EXIT` trap) with the first of `7zz x -o<dir>`, `7z x -o<dir>`, `7za x -o<dir>`, `bsdtar -xf <file> -C <dir>`; none found → exit 1 with « extract the archive and set UPKEEP_CIQUAL_FILE to the extracted folder ». Then `uv run upkeep food import-ciqual PATH --config config.yaml`; non-zero → exit 1. The import itself validates the release, snapshots first and is idempotent (D-130 to D-133).
9. Service (only with `--service`, D-194): manager = `UPKEEP_SERVICE_MANAGER`, else `launchd` on Darwin, else `systemd` when `systemctl` exists and `systemctl --user show-environment` succeeds, else `none`.
   - `systemd`: user unit `${XDG_CONFIG_HOME:-~/.config}/systemd/user/upkeep.service` — `WorkingDirectory=<clone>`, `ExecStart=<clone>/.venv/bin/upkeep serve --config <clone>/config.yaml`, `Restart=on-failure`, `RestartSec=5`, `WantedBy=default.target`. systemd restarts the server, so `serve`, not `supervise` (as D-076). Started by `systemctl --user daemon-reload`, `systemctl --user enable --now upkeep.service`, then `loginctl enable-linger <user>` (start at boot without a login); a linger failure is a warning with the command to run as an administrator, not an error.
   - `launchd`: agent `~/Library/LaunchAgents/dev.upkeep.plist` (label `dev.upkeep`, as `docs/deployment/mac.md`) — `ProgramArguments` `<clone>/.venv/bin/upkeep supervise --config <clone>/config.yaml`, `WorkingDirectory`, `RunAtLoad`, `KeepAlive`, `StandardErrorPath ~/Library/Logs/upkeep-launchd.log`. Started by `launchctl bootstrap gui/<uid> <plist>` unless `launchctl print gui/<uid>/dev.upkeep` succeeds (already loaded).
   - `none` (e.g. Synology DSM): nothing written; prints `cd <clone> && .venv/bin/upkeep supervise --config config.yaml` to register with the host's own boot mechanism. Exit 0.
   - An existing unit or agent file is never overwritten (« keeping »); the start step still runs (both are idempotent). Files are written as temp file + `mv` in the same folder.
   - `UPKEEP_NO_START=1`: the file is written, nothing is started (no `systemctl`, `loginctl` or `launchctl` call); the summary prints the start commands.
10. Pairing (only with `--pair NAME`, D-195): `uv run upkeep device add NAME --config config.yaml`, its output shown as is; non-zero (name taken by an active device, invalid name) → exit 1 with « revoke it or choose another name ». Not idempotent by nature: a code is an explicit request.
11. Summary: next steps adapted to what was done (service started or not, pairing code given or not).

Idempotency: a second run with the same options and no `--pair` changes no file (settings, unit, agent, data untouched; `uv sync` and `migrate` are no-ops). Exit codes: 0 done, 1 error, 2 usage.

### Docs (D-196)

- `docs/deployment/nas.md`, `jelastic.md`, `mac.md`: first section « Quick install » = `install.sh` with the relevant options (NAS: no `--service`, the printed command goes into DSM Task Scheduler; Jelastic: as user `upkeep`, `--service` → user unit with linger, the root system unit of D-076 kept as the manual alternative; Mac: `--service` → launchd agent). The existing numbered sections stay as « What the script does, step by step », updated where the script's choices differ (mac.md plist uses `.venv/bin/upkeep supervise` and `~/Library/Logs`). CIQUAL: `UPKEEP_CIQUAL_FILE` in nas.md's CIQUAL section. `migration.md`: prepare the target with `install.sh`.
- `docs/architecture.md` Operations bullet: `install.sh` and its service modes; `CLAUDE.md` unchanged except a test command line if useful; `CHANGELOG.md` 2.0.0.

No Python module is added; no responsibility is duplicated (CIQUAL validation, pairing and migration stay in the CLI the script calls).

## Rejected options

- System systemd unit written by the script: needs root; the script runs as the data owner. Kept as the manual alternative in jelastic.md.
- `upkeep supervise` under systemd: rejected by D-076 (two supervisors).
- Overwriting or diffing an existing unit file: the user may have edited it; never overwrite, like the settings file.
- Reading only `format_version` 2: v1 `upkeep-export` files from 2.0 dev builds are a strict subset of v2 (no key changed meaning since F0); refusing them gains nothing.
- Reading the extractor from a fixed host tool (DSM `7z`): the roadmap requires no host-specific tool.
- Probing for an interactive prompt when no extractor exists: the script must work piped from curl; it stops with a message instead.
- Testing `install.sh` against the real clone: it would write `config.yaml` into the repository (invariant 4).

## Impacts

- Decisions: D-190 (export v2, reads 1 and 2; applies D-090 item 2, refines D-072), D-191 (every column covered by the populated fixture), D-192 (`install.sh` interface), D-193 (CIQUAL step), D-194 (`--service`, refines D-076 and D-051), D-195 (`--pair`), D-196 (guides and test harness). No decision is superseded.
- Compatibility: no migration; existing settings, data, unit files untouched by a rerun. Export consumers reading `format_version` 1 only would refuse v2 files: none exists outside `domain/export.read_json`.
- Docs: the three guides, `migration.md`, `docs/architecture.md`, `src/upkeep/domain/CLAUDE.md`, `CHANGELOG.md`, `README.md` install line if it describes options.

## Test plan

Unit (`tests/unit/test_export.py`): written document has `format_version` 2; a v1 document reads back with `format_version` 1; 3, `"2"` and `true` are `unsupported_version`.

Integration, export / restore:
- `test_export_contents.py`: new `test_population_fills_every_column` — every exported column has at least one non-`NULL` value in `populate`'s dump (an explicit, commented allowlist only for columns that can never be set; expected empty); extend `populate` where a column is missing. Existing round-trip tests stay the "re-reads without loss" criterion; the header test checks `format_version == 2`.
- `test_restore.py`: the blank-instance test additionally asserts that `food_entry`, `food_day`, `body_measurement`, `recipe_item`, `nutrition_plan`, `raw_input` and `goal` have rows in the restored database (guards against a fixture regression silently weakening the `iterdump` comparison).

Integration, `install.sh` (`tests/integration/test_install_script.py`, helper in `tests/support/install_script.py`):
- Harness: copy `install.sh`, `pyproject.toml` and `config.example.yaml` into `tmp_path/clone` (the script recognises a clone by `pyproject.toml`); `HOME=tmp_path/home`; stub `uv` in `home/.local/bin` (the script prepends it) appending its arguments to a log outside both trees, printing a fake code for `device add`, listing the path for `food import-ciqual`, failing on demand through an env variable; stub `git`, `systemctl`, `loginctl`, `launchctl`, `7zz` recording calls; `PATH` = the stub folder + a folder of symlinks to the real tools the script needs (`bash`, `sed`, `grep`, `mktemp`, `mv`, `rm`, `mkdir`, `cat`, `uname`, `dirname`, `id`, …, resolved with `shutil.which`), so no real `curl`, `7z` or `systemctl` is reachable. Run with `subprocess.run(["bash", clone/"install.sh", …], env=…, timeout=…)`. Skip on Windows.
- Cases: `--help` exits 0 and calls nothing; unknown option exits 2; first run creates `config.yaml` with the given absolute data dir and a commented `# aiport:` section and calls `uv sync --frozen` then `uv run upkeep migrate --config config.yaml`; second run leaves every file of `clone` and `home` byte- and mtime-identical; a pre-existing `config.yaml` is kept byte for byte; `--data-dir relative/path` and a path with `"` exit 1 before any `uv` call and without creating `config.yaml`; `UPKEEP_DATA_DIR` used when no flag, the flag wins over it; `UPKEEP_CIQUAL_FILE` folder → `food import-ciqual <folder>`; `.7z` with stub `7zz` → import of an extracted temp folder that is removed afterwards; `.7z` with no extractor → exit 1 with the message, no import; import failure → exit 1; missing CIQUAL path → exit 1 before `uv`; `--service` with `UPKEEP_SERVICE_MANAGER=systemd` and `UPKEEP_NO_START=1` writes `home/.config/systemd/user/upkeep.service` with absolute `ExecStart … serve --config <clone>/config.yaml` and calls no `systemctl` / `loginctl`; same with `launchd` writes a `plistlib`-readable `home/Library/LaunchAgents/dev.upkeep.plist` (`supervise`) and calls no `launchctl`; an edited unit file is kept on rerun; `none` prints the start command and writes nothing; without `UPKEEP_NO_START`, the stub `systemctl` receives `--user daemon-reload` and `--user enable --now upkeep.service`; `--pair iPhone` calls `device add iPhone --config config.yaml` and shows the code; a failing `device add` → exit 1.
- `shellcheck install.sh` clean, skipped when `shellcheck` is not on the PATH.

Release checks (not code): WebKit run of `tests/e2e`, `/audit`, `CHANGELOG.md` 2.0.0, version 2.0.0 in `pyproject.toml`, local annotated tag `v2.0.0` through `/release`.
