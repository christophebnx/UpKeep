# F0 — Upkeep foundation (design note)

Status: APPROVED FOR AUTONOMOUS MODE (applies D-080 to D-083, approved by the user with the 2.0.0 brief on 2026-12-16; the derived choices are recorded in D-090, one of them a default, confirmed by the user on 2026-12-16; no released data format changes in use, no user-visible behaviour beyond what the brief describes). One user action, not blocking: see "Impacts", `.claude/settings.json`.

## Context

Request: rename the product to Upkeep, move the settings file to YAML, squash the Alembic chain into one fresh `0001` and remove the seed, so that the 2.0.0 milestones start from a clean base (roadmap F0, brief §2 and §10).

Current state:
- Package `src/rack_overflow/`, distribution `rack-overflow` 1.0.0, CLI `rack` (`pyproject.toml` `[project.scripts]`), `python -m rack_overflow` used by `ops/commands.self_command`.
- Names derived from the old one: `config.DATABASE_FILE_NAME = "rack.sqlite"`, `domain/backups.PREFIX = "rack-"`, `ops/supervise.LOG_FILE_NAME = "rack.log"`, `web/auth.COOKIE_NAME = "rack_device"`, `domain/export.FORMAT = "rack-overflow-export"` and file names `rack-overflow-<ts>.json`, `cli.PROG = "rack"`, `fr.json` `app.name` / `layout.title` / `pairing.intro`, `RACK_REQUIRE_BROWSER` (e2e), `RACK_DIR` / `RACK_DATA_DIR` / `RACK_REPO` (`install.sh`), systemd user and unit `rack` (Jelastic guide).
- `config.py` reads TOML with `tomllib` and validates by hand (`_SECTIONS`, `_check_shape`, `_check_section`, range and zone checks); there is no Pydantic settings model (D-081's « same Pydantic settings model » means this validator).
- `storage/migrations/versions/0001`–`0004`; `storage/migrate` already classifies a revision as `head`, `older` or `unknown` (`revision_order`), but `upgrade_to_head` on an unknown revision fails inside Alembic (« Can't locate revision … », wrapped as `migration failed: …`), and `rack migrate` snapshots the database *before* failing. `storage/backup._check_staged` refuses an unknown snapshot revision with « update the code first », wrong advice for a 1.0.0 file.
- Seed: `storage/seed.py` + `storage/seed_data/{exercises,templates}.json`, `services/seed.py`, `cli._upgrade_and_seed`, `exercise.seed_key` (+ `uq_exercise_user_id_seed_key`), `storage/exercises` `seed_key` / `set_seed_key` / `ids_by_seed_key` / `unkeyed_by_name`, `app_setting` `seed.version`. About 24 test files use the seeded catalog (`seed.seed_catalog`, or `rack migrate` then seeded names such as « Squat au rack (barre) » and the template « Salle A »), including `tests/support/populated.py`, `tests/support/history.py` and `tests/e2e/conftest.py`.

## Chosen design

### 1. Rename (D-080, D-090)

Mechanical: same code, new names. Mapping (D-090 records it):

| Old | New |
|---|---|
| `src/rack_overflow/` (`git mv`) | `src/upkeep/` |
| distribution `rack-overflow` | `upkeep` (version stays `1.0.0` until R2's `/release`) |
| script `rack = "rack_overflow.cli:main"` | `upkeep = "upkeep.cli:main"` |
| `python -m rack_overflow` | `python -m upkeep` |
| `cli.PROG = "rack"`, description | `"upkeep"`, « Upkeep: training, body and nutrition tracker. » |
| `rack.sqlite` | `upkeep.sqlite` |
| snapshots `rack-<ts>.sqlite`; aside `rack.sqlite.before-restore-<ts>` | `upkeep-<ts>.sqlite`; `upkeep.sqlite.before-restore-<ts>` |
| `<data_dir>/logs/rack.log`; logger `rack_overflow.supervise` | `upkeep.log`; `upkeep.supervise` (`supervise.lock`, `supervise.pid` unchanged) |
| cookie `rack_device` | `upkeep_device` |
| export `format = "rack-overflow-export"`, files `rack-overflow-<ts>.json` / `-csv.zip` | `upkeep-export` (`format_version` stays 1, D-090), `upkeep-<ts>.json` / `upkeep-<ts>-csv.zip` |
| `RACK_REQUIRE_BROWSER` | `UPKEEP_REQUIRE_BROWSER` |
| `install.sh` `RACK_DIR` (`~/rack_overflow`), `RACK_DATA_DIR` (`~/RackOverflow`), `RACK_REPO` (`…/rack_overflow.git`) | `UPKEEP_DIR` (`~/upkeep`), `UPKEEP_DATA_DIR` (`~/Upkeep`), `UPKEEP_REPO` (`https://github.com/christophebnx/upkeep.git`) |
| Jelastic user / unit `rack`, `/home/rack/rack_overflow` | `upkeep`, `upkeep.service`, `/home/upkeep/upkeep` |
| `fr.json` « Rack Overflow », « rack device add » | « Upkeep », « upkeep device add » |
| `storage/backup` « not a Rack Overflow database » | « not an Upkeep database » |
| `[tool.coverage.run] source`, `[tool.hatch…] packages`, pytest marker text, `.gitattributes` | `upkeep` |

Every `CLAUDE.md` (root and the five package ones), `.claude/agents/*.md`, `.claude/skills/*/SKILL.md`, `tools/`, `README.md`, `docs/architecture.md`, `docs/ui-spec.md` (brand, file names, pairing text; seeded exercise names in wireframes are examples and stay), and the user-facing CLI messages that name a command (`run rack migrate` → `run upkeep migrate`, `another rack supervise is running`, …) follow. Test host names such as `rack.example.net` may become `upkeep.example.net` (cosmetic). Historic text keeps the old name: `CHANGELOG.md` past entries, `docs/release-1.0.0-*.md`, the 1.0.0 part of `docs/roadmap.md`, superseded decision texts (D-026, D-057, D-060, and the name parts of the entries amended by D-090), dated design notes `docs/architecture/2026-11-*.md`, the 1.0.0 rows of `docs/progress.md`, the approved `docs/release-2.0.0-brief.md`.

`uv lock` regenerates `uv.lock` for `upkeep`; `uv sync` removes the old `rack` script from `.venv`. The development database `.local/dev-data/rack.sqlite` (revision 0004) is simply no longer used (new file name); leave it.

### 2. YAML settings (D-081, D-090)

- `git mv config.example.toml config.example.yaml`, rewritten in YAML with the same keys and comments; `cli.DEFAULT_CONFIG = Path("config.yaml")`.
- `config.py`: `_read_toml` becomes `_read_yaml(config_path) -> dict[str, Any]`, PyYAML through a `SafeLoader` subclass whose mapping constructor refuses duplicate keys (TOML refused them; PyYAML would silently keep the last one). Errors, all `ConfigError` (exit 1): file not found; `yaml.YAMLError` → `"{path}: malformed YAML: {error}"`; `UnicodeDecodeError` → not UTF-8; `OSError` → cannot read; empty file or a top level that is not a mapping → `"{path}: the settings must be a mapping of sections"`. Open the file in binary and pass the bytes to the loader (PyYAML detects UTF-8 / UTF-16 by BOM; anything else must be valid UTF-8 or it raises a `YAMLError` whose message is kept).
- `_check_shape` / `_check_section` unchanged in logic; wording without TOML syntax: `unknown section 'x'`, `server must be a mapping`, `missing section 'server'`; key paths stay `server.port`. A non-string section or key is reported with `repr` (never crashes). `bool` vs `int` rule unchanged; YAML 1.1 booleans (`yes` / `no`) are accepted as booleans for `server.https` only because they load as `bool` (documented: write `true` / `false`).
- No Pydantic model is added; no other module reads the file. `.env` unchanged.
- Protection: `config.yaml` added beside `config.toml` (both kept) in `.claude/hooks/guard_paths.py` (`SECRET_FILES` and `SECRET_IN_COMMAND`), `tests/isolation.py` (`SECRET_NAMES`, docstring), `.gitignore`, and their tests (`tests/unit/test_guard_paths.py`, `tests/unit/test_isolation.py`). `.env.example` points to `config.yaml`.
- `install.sh`: settings file `config.yaml`, copied from `config.example.yaml`, the data folder written by replacing the indented `data_dir:` line (`sed "s|^\(  *\)data_dir:.*|\1data_dir: \"$DATA_DIR\"|"`), the « is it our clone » check reads `name = "upkeep"` in `pyproject.toml`.
- `upkeep update` is path-agnostic (it passes `--config` through to `self_command`); only docs and help texts change: `upkeep update --config config.yaml`.
- Dependency: `uv add pyyaml` (allowed by brief §10).

### 3. Squashed migration and unknown revisions (D-082, D-090)

- `storage/schema.py`: drop `exercise.seed_key` and `uq_exercise_user_id_seed_key`; nothing else changes.
- Delete `versions/0001`–`0004`; write a new `versions/0001_initial_schema.py` (`revision = "0001"`, `down_revision = None`) by autogenerate against `schema.metadata` on an empty database, then review it to the rules of `storage/CLAUDE.md`: literal value lists in `CHECK`s (the strict decimal-scale condition of the old 0002), naming convention names, partial indexes with both `sqlite_where` and `postgresql_where`, `uq_template_user_id_name`, `template_slot.deleted_at`, `ix_session_exercise_exercise_id`, no import of `schema` or `domain`. Downgrade drops everything in reverse order.
- One-off equivalence check before deleting the old files (not committed): build one database with the old chain 0001→0004 and one with the new 0001, then compare an inspector dump (tables; columns with type, nullability, default; indexes with columns, uniqueness and the `sqlite_master.sql` of partial indexes; unique constraints; foreign keys; check constraints with normalised text). The only allowed difference is `seed_key` and its index. Say in the commit body that it was run.
- `storage/migrate` gains:
  - `check_known(revision: str, subject: str) -> None`: `MigrationError` when `revision_order(revision) == UNKNOWN`, message `"{subject} is at revision {revision}, unknown to this version (head {head}): it needs newer code, or it comes from release 1.0.0, which cannot be upgraded (D-082)"`. The one message for a database and a snapshot.
  - `pending(engine) -> bool`: reads the current revision, `check_known(…, "database")` when there is one, returns `current != head`.
  - `upgrade_to_head` calls `check_known` on the revision read on its own connection before `command.upgrade` (defence for callers other than the CLI).
- `cli.run_migrate`: `if existed and migrate.pending(engine): backup` — an unknown revision is refused *before* any snapshot or write. `_upgrade_and_seed` becomes `_upgrade(settings, engine)` (upgrade, print `database … at revision …`), still the one path of `migrate` and of a restored older snapshot.
- `storage/backup._check_staged` uses `migrate.check_known(revision, "snapshot")`.
- Restore rule « head or an older shipped revision » (D-075) is kept as code: with one revision only `0001` is accepted, and the `older` path comes back with revision 0002 in C1 or later. It stays tested (see test plan) with a temporary extra revision.
- `serve`, `export`, `device` keep `_open_current_database` (« database is not up to date; run upkeep migrate »); `upkeep migrate` then gives the clear refusal.
- A database written by 1.0.0 code while its head was the *old* `0001` (L1a development only) would read as head; none exists outside discarded dev folders, accepted (D-090).

### 4. Seed removal (D-083) and the test catalog

- Delete `services/seed.py`, `storage/seed.py`, `storage/seed_data/` (the two JSON files move to tests, below). `storage/exercises`: remove the `seed_key` parameter of `insert`, `set_seed_key`, `ids_by_seed_key`, `unkeyed_by_name`. Docstrings that mention the seed: `domain/users.py`, `storage/app_settings.py` (`seed.version` gone; `rm.formula` stays).
- Responsibility to add: **a catalog of exercises and templates for tests**, `tests/support/catalog.py` (no existing helper fits: `populated.py` writes one row per table for exports, `history.py` writes a year of sets on top of a catalog):
  - Data: `git mv src/rack_overflow/storage/seed_data/*.json tests/fixtures/catalog/` (history follows; content unchanged, `key` kept as a fixture-local identifier).
  - `build_catalog(engine, user_id=SINGLE_USER_ID, *, with_templates=True) -> dict[str, int]` (fixture key → exercise id), one transaction, on an empty catalog: the port of the former seed steps through the same domain validators and storage queries (`catalog.exercise_draft`, `check_field`, `check_measures`, `with_known_spellings`, `alias_draft`; `templates.template_draft`, `menu_label`, `check_target`, `check_option_added`; `storage.exercises.insert` / `insert_field` / `insert_alias`, `storage.templates.insert` / `insert_slot` / `insert_option`), without versioning, adoption, keys in the database or skip-if-exists (a fresh database is the only use).
  - Callers: `tests/support/populated.py`, `tests/support/history.py`, `tests/e2e/conftest.py` (`seeded_live_app` → `catalog_live_app` or keep the name, built with `build_catalog`), and every test that relied on `seed.seed_catalog` or on `rack migrate` seeding (replace by `build_catalog(engine)` after the migration; through the CLI, open an engine on `settings.database_path` after `main(["migrate", …])`).
  - Tests of the seed itself are deleted: `tests/integration/test_seed.py`, `test_seed_edges.py`, `test_template_seed.py`, `tests/unit/test_seed_data.py`; the seed criteria inside `test_l2_done_when.py` / `test_l3_done_when.py` (41 exercises, four templates, idempotent seed, adoption) are removed, their other criteria kept on `build_catalog`.

### 5. CHANGELOG

The current `## [Unreleased]` heading becomes `## [Unreleased] (2.0.0)`; its post-1.0.0 entries stay; F0 adds: rename to Upkeep (D-080), YAML settings (D-081), squashed migration and refusal of unknown revisions (D-082), no seed data (D-083), derived names (D-090).

### Error handling summary

| Case | What the user sees | Disk |
|---|---|---|
| `config.yaml` invalid YAML, unknown key, wrong type, duplicate key, empty, top level not a mapping | `upkeep: error: <path>: …`, exit 1 | nothing written |
| `upkeep migrate` on a database at 0002–0004 (1.0.0) or a newer revision | `upkeep: error: database is at revision 0004, unknown to this version (head 0001): …`, exit 1 | untouched, no snapshot taken |
| `upkeep restore` of a 1.0.0 snapshot | `upkeep: error: snapshot is at revision 0004, unknown …`, exit 1 | staged copy removed, current database untouched (as today) |
| `upkeep serve` / `export` / `device` on such a database | « database is not up to date; run upkeep migrate » (then migrate refuses clearly) | untouched |

## Rejected options

- **Keep `format_version` 2 for the renamed export right away**: R2 bumps it when the new tables land (roadmap R2); doing it in F0 would announce a layout change that has not happened. The new format name already separates the series.
- **A fresh random revision id for the squash** (to tell an old-`0001` database apart): the roadmap criterion names revision `0001`, and no database at the old `0001` exists.
- **Keep the seed JSON as packaged data used only by tests**: shipping French test data in the wheel contradicts D-083; tests own their fixtures.
- **Rewrite every test to create only the exercises it needs**: large, risky churn of about 24 files for no behavioural gain; the shared builder keeps the existing assertions valid. Individual tests may be trimmed later.
- **Test the older-revision restore path by monkeypatching `revision_order`**: it would not run a real upgrade; a temporary migrations folder with a no-op 0002 does.
- **Accept TOML as a fallback**: rejected by D-081.
- **Pydantic settings model**: not needed for the same validation; no new dependency beyond PyYAML (brief §10).

## Impacts

- Decisions: D-090 added (derived names, export version, YAML validation details, unknown-revision message, test catalog); headings of D-045, D-049, D-051, D-072, D-074, D-075, D-076 marked « (names amended by D-090) ». D-044 (amended by D-081), D-057 and D-060 (superseded by D-083) are already marked.
- Docs: root and package `CLAUDE.md` (commands with `--config config.example.yaml`, `upkeep …`, no seed in `upkeep migrate`, `UPKEEP_REQUIRE_BROWSER`, `calendar.time_zone` wording, invariant 4 names `config.yaml`), `docs/architecture.md` (overview, layers, responsibility map: remove the two seed rows and `cli._upgrade_and_seed`; add `cli._upgrade`, `storage/migrate.check_known` / `pending` (unknown revision refused before any write), `tests/support/catalog.build_catalog`; Configuration section in YAML), `storage/CLAUDE.md` (module table: `migrate`, `migrations/` with the single 0001, `exercises`, `app_settings`, `seed.py` row removed), `services/CLAUDE.md` (`seed.py` row removed, `export.py` text), `ops/CLAUDE.md`, `web/CLAUDE.md`, `domain/CLAUDE.md` (`users.py` row), `docs/ui-spec.md`, `docs/deployment/{nas,jelastic,mac,migration}.md` (from-scratch Upkeep install: user / unit `upkeep`, `config.yaml` with a YAML example, `upkeep migrate` output `database …/upkeep.sqlite at revision 0001` with no seeded lines, then « create your exercises and templates in the app »), `README.md`, `CHANGELOG.md`. `docs/progress.md` and `docs/roadmap.md` are the main session's (do not edit).
- `.claude/settings.json` (user action, not blocking): its permission entries still say `Bash(uv run rack:*)` and deny only `Read/Edit(./config.toml)`. Changing permission settings is the user's call, so the developer leaves the file alone and the final report asks the user to replace the allow entry by `Bash(uv run upkeep:*)` and add `Read(./config.yaml)` / `Edit(./config.yaml)` to `deny`. The hook (`guard_paths.py`) protects `config.yaml` in the meantime, so the F0 criterion holds. The file has no `rack_overflow` string, so the grep criterion holds too.
- Compatibility: nothing is installed (D-082). A 1.0.0 database, snapshot or export is not readable by 2.0 (refused with a message); the dev database under `.local/dev-data/` is recreated by `upkeep migrate --config config.example.yaml` as `upkeep.sqlite`.
- Dependencies: `pyyaml` added; `tomllib` no longer imported.

## Commit plan

Branch `claude/upkeep-f0`. Each commit leaves `uv run pytest -q -n auto -m "not live"`, `ruff check`, `ruff format --check` and the pylint duplicate-code check green. Footer `Milestone: F0`.

1. `refactor(core): rename the package, CLI and derived names to upkeep` — `git mv src/rack_overflow src/upkeep`, then the name changes of section 1 in code, tests, `pyproject.toml`, `uv.lock` (`uv lock`), `fr.json`, `install.sh` (names only), `.gitattributes`, `.claude/agents`, `.claude/skills`, `.claude/hooks` (names only), `tools/`, every `CLAUDE.md` (names and commands), `docs/architecture.md` and `docs/ui-spec.md` names. Still TOML and still seeded.
2. `feat(config): read the settings file as YAML` — section 2, with `config.example.yaml` (`git mv`), tests, hook, isolation guard, `.gitignore`, `.env.example`, `install.sh`, the Configuration section of `docs/architecture.md`, the `CLAUDE.md` commands, `pyproject.toml` / `uv.lock` (`pyyaml`).
3. `feat(storage): squash migrations into 0001 and remove the seed` — sections 3 and 4 together (the new 0001 has no `seed_key`, so the seed cannot outlive it): schema, new 0001, `migrate.check_known` / `pending`, `backup._check_staged`, `cli._upgrade`, removal of the seed modules, `git mv` of the seed JSON to `tests/fixtures/catalog/`, `tests/support/catalog.py`, test rewrites, `storage/` `services/` `domain/` `CLAUDE.md`, responsibility map rows.
4. `docs(docs): describe the Upkeep install from scratch` — deployment guides, `README.md`, root `CLAUDE.md` "What this is" (Upkeep: training, body, nutrition), `docs/architecture.md` overview, `CHANGELOG.md` « Unreleased (2.0.0) ».

## Developer checklist

- [ ] `git mv src/rack_overflow src/upkeep`; replace `rack_overflow` → `upkeep` in imports, `-m`, `importlib`, logger names; `rack-overflow` → `upkeep` in `pyproject.toml` and `__init__.__version__`; `uv lock && uv sync`.
- [ ] Constants: `PROG`, `DATABASE_FILE_NAME`, `backups.PREFIX`, `LOG_FILE_NAME`, `COOKIE_NAME`, `export.FORMAT` and `file_name`, `REQUIRE_BROWSER`; messages naming `rack <command>`.
- [ ] `fr.json`: `app.name`, `layout.title`, `pairing.intro`; tests asserting titles use `TEXT("app.name")` where they hard-code the brand.
- [ ] `config.example.yaml`, `config.py` YAML loader (duplicate keys refused, empty / non-mapping refused), `DEFAULT_CONFIG`, `tests/conftest.py` `SETTINGS_TEMPLATE` in YAML and `settings.yaml` file names in every test that writes one.
- [ ] `config.yaml` protected in `guard_paths.py`, `tests/isolation.py`, `.gitignore`, with tests; `config.toml` stays protected. Do not edit `.claude/settings.json`.
- [ ] New `0001`, old revisions deleted, one-off equivalence check run; `check_known`, `pending`, `upgrade_to_head` guard, `_check_staged`, `cli._upgrade`, `run_migrate` order.
- [ ] Seed modules, data and `seed_key` code removed; `tests/support/catalog.py` + `tests/fixtures/catalog/`; callers switched; seed tests deleted.
- [ ] Docs and `CLAUDE.md` files of section "Impacts"; `CHANGELOG.md`.
- [ ] Criteria commands, all from the repository root:
  ```bash
  grep -rniE "rack.overflow|rack_overflow" . \
    --exclude-dir=.git --exclude-dir=.venv --exclude-dir=.local --exclude-dir=.pytest_cache \
    --exclude=CHANGELOG.md --exclude='release-1.0.0-*.md' --exclude=release-2.0.0-brief.md \
    --exclude='2026-11-*.md' --exclude='*.pyc'
  ```
  must print only: `docs/decisions.md` (D-026, the name parts of D-072 / D-074 marked amended by D-090, D-080, D-090), `docs/roadmap.md` (the F0 criterion line and the 1.0.0 part), `docs/progress.md` (1.0.0 rows). Anything else is a miss. Also `grep -rnwE "rack" src tests tools install.sh config.example.yaml .claude/hooks .claude/agents .claude/skills` should only show exercise names (« Squat au rack », « rowing barre au rack » in the fixture JSON and in tests that use them).
  ```bash
  uv run upkeep --version                      # upkeep 1.0.0
  uv run rack --version                        # must fail: no such command
  uv run upkeep migrate --config config.example.yaml   # database …/upkeep.sqlite at revision 0001, no "seeded" line
  uv run upkeep migrate --config config.example.yaml   # same line, no backup line (idempotent)
  ```

## Test plan

- **Config (unit, `tests/unit/test_config.py`)**: valid YAML loads every field; relative / `~` / absolute `data_dir`; refusals, each exit 1 through `cli.main` once and as `ConfigError` elsewhere: malformed YAML, two documents, empty file, a list or a scalar at top level, unknown section, unknown key, section not a mapping, missing section / key, wrong types (`port: "8765"`, `port: true`, `https: 1`, `data_dir: null`), duplicate key (top level and inside a section), non-UTF-8 bytes, out-of-range port, retention < 1, unknown time zone, non-string key. Secrets tests unchanged.
- **Guard and isolation**: `config.yaml` blocked for Read / Edit / Bash in `test_guard_paths.py`; open of `<repo>/config.yaml` refused in `test_isolation.py`; `config.toml` still refused.
- **Migrations (integration, `test_migrations.py`, `test_database.py`)**: head is `0001`, only `0001_initial_schema.py` shipped; upgrade from empty creates every table of `schema.metadata`; the migrated schema equals `metadata.create_all` on another empty file (tables, columns, types, nullability, indexes with uniqueness and partial `WHERE`, foreign keys, check constraints) — this replaces the per-revision tests; downgrade to base then upgrade again; foreign keys on after an upgrade; rollback tests kept; a database at `0002`, `0003`, `0004` or `9999` is refused by `upgrade_to_head` and by `upkeep migrate` with the D-090 message, no file added to `backups/`, revision unchanged.
- **CLI (`test_cli.py`, `test_entry_points.py`)**: `upkeep --version`; `migrate` on a new folder prints only the revision line; a second run prints the same line and takes no backup; the database holds no exercise, template or `app_setting` row; the `upkeep` console script runs in a subprocess.
- **Restore (`test_restore.py`, `test_l6_edges.py`)**: every existing case on the renamed files; a 1.0.0-like snapshot (revision `0004` written into `alembic_version`) is refused with the D-090 message and changes nothing; the older-snapshot path via `tests/support/migrations.with_extra_revision(tmp_path, monkeypatch)` (copies `migrate.MIGRATIONS` into `tmp_path`, adds a no-op revision `0002` revising `0001`, points `migrate.MIGRATIONS` at the copy): a snapshot at `0001` is restored then upgraded to `0002`, data kept; a failing upgrade after restore names the restored revision. `known_revisions()` is `["0001"]` and `revision_order` maps `0001` → head, `0004` → unknown.
- **Export (`test_export.py`, `test_export_contents.py`, `test_web_export.py`, e2e)**: `format == "upkeep-export"`, `format_version == 1`, file names `upkeep-<ts>.json` / `upkeep-<ts>-csv.zip`, `exercise` columns without `seed_key`, every column of `schema.metadata` present (existing test), `read_json` refuses `rack-overflow-export`; JSON and CSV round trip on `populated.py` (now built on `build_catalog`) still lossless; restore round trip unchanged.
- **Names**: cookie `upkeep_device` (auth tests), log `upkeep.log` (supervise tests), snapshot prefix `upkeep-` and aside name (backup tests), page titles « … · Upkeep », pairing intro text.
- **Seeded-catalog users**: the whole suite passes with `build_catalog`; performance tests (`test_session_performance.py`, `test_progress_performance.py`) keep their thresholds on `history.py` built over `build_catalog`; e2e flows that used the seeded app run on the catalog-built app (Chromium; WebKit skipped where not installed).
- **Layering**: `tests/unit/test_layering.py` runs on `upkeep` (package name in its constants).

## Implementation notes

Where the build differs from or refines the design above (recorded in D-090):

- `config._read_yaml` reads the file as bytes and decodes it as UTF-8 before handing the text to PyYAML (the design said to pass the bytes). This keeps the « not UTF-8 » message; UTF-16 is not accepted. A BOM is tolerated.
- An optional section present but empty (`backup:` or `calendar:` with every key commented out, which YAML loads as `null`) is read as empty and the defaults apply. `server` and `storage` stay required.
- `storage/migrate._known_current_revision(engine)` is the one helper that reads the current revision and refuses an unknown one through `check_known`; `pending` and `upgrade_to_head` both use it.
- The boolean server default (`required`) in the new `0001` is `sa.false()` (portable), as in `schema.py`.
- E2E: the fixtures are `catalog_built` (builds the catalog in the live app's database) and `catalog_live_app` (a live app on it); they replace `seeded_live_app`.
- `tests/support/migrations.with_extra_revision(tmp_path, monkeypatch)` replaced the planned `upgrade_to`: it adds a no-op revision `0002` in a temporary copy of the migrations folder, to test the older-revision paths.
