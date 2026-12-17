# Changelog

All notable changes are listed here, newest first. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow semantic versioning.

## [Unreleased]

### 2.1.0

- Thousands separator (U1, D-200, D-201): every number shown with 4 or more integer digits groups them with a narrow no-break space (« 2 200 kcal », « 12 345 kg », « 1 234,5 »), in pages, stepper and prefilled input values, error messages and chart ticks and tooltips. Inputs accept digits with or without a separator (space, U+00A0 or U+202F) and store the same integer; the measured kcal field no longer refuses a grouped value. In the discrete-values list a regular space still separates values. Exports and the CLI stay plain digits. No migration.

- Text meal parsing: the « Repas ajouté » page now shows the day, the meal and the number of entries actually added (it showed the captured day and meal and the number of parsed items, so « Voir la journée » could open the wrong day after « Changer »); the raw input keeps the day and meal of the commit (D-169).
- Text meal parsing: a recognised food whose quantity the text does not give now starts at 100 g (1 serving for a recipe), « À vérifier » and ticked, instead of a disabled line that dropped the quantity you typed; typing a quantity refreshes the line, and the default is never remembered as a portion (D-168).
- The day view no longer answers an error on 9999-12-31 and 0001-01-01: the link past the calendar is hidden.

## [2.0.0] - 2026-12-16

- Pre-release audit (R2, `docs/architecture/2026-12-16-audit.md`): one half-up rounding of an exact fraction (`indicators.half_up`) instead of four, goal deadlines and birth dates parsed through `catalog.date_input`, and tests asserting a time limit (`timing` marker) skipped inside parallel workers and run alone (D-197), so the parallel run no longer fails on a busy machine.
- Goal progress and forecast (G1): every active goal on « Objectifs » shows its current value and how it was obtained (weight and body fat by trend, 1RM measured or estimated with the formula, best qualifying run, longest set), what remains or « Cible atteinte », and, for weight goals, an ETA as a date range from the 7 700 kcal per kg rule (plan deficit, or the mean balance of the complete days when there are at least 7 of the last 14) with « peu fiable » when days are missing. The plan row shows the days on target (± 10 %). The goal page gains a « Progression » section with the calculation, refreshed after an edit or a status change; `/` gains a summary of goals, today and the weight ETA below the session block. Nothing is stored, no migration (D-180 to D-185).
- Browser tests of the food search no longer flake (about one run in two on a busy machine): they typed into a freshly opened add panel once the browser had autofocused its heading, which can happen before htmx binds the search trigger in its settle step, so the search request never left. A shared `settled` helper in `tests/e2e/conftest.py` now waits for the swap to settle before typing or tapping in swapped content (N4).

- Energy and daily balance (E1): each exercise burns by a method you set (1 kcal per kg and km for running, a MET value, or not counted; by default a MET per category, for instance 7,0 for cardio), and a session burns its gross estimate minus the resting share, from the body weight of that day. The basal metabolism is Katch-McArdle when a body fat is known, else Mifflin-St Jeor from the profile, and the formula and inputs are shown. A kcal value read on a watch can be typed on a session and replaces the estimate, with its source. The day view gains an energy panel (target, eaten, burned, remaining, expenditure and balance, with « Comment c'est calculé »), and the day's target is the plan base plus the net exercise kcal. Nothing is stored but the method, the MET and the typed value. New revision `0008` (columns on `exercise` and `session`); the export gains them (D-170 to D-177).

- Text meal parsing (A1, `/repas-texte`): describe a meal in French, your aiport gateway splits it into foods and quantities, and a draft shows what was understood beside what you wrote, with uncertain lines highlighted. Nutrients come only from your reference; an unknown food is searched or, as a last resort, estimated by the AI at low confidence. Picks, portions and steppers write nothing until « Ajouter au journal », which adds the entries (precision estimated) and the aliases and portions you chose to remember, in one transaction. An invalid answer is retried once; an aiport failure keeps the text, which can be retried. Optional `aiport:` settings section with the API key in the `.env`; without it the feature is absent. New revision `0007` (`raw_input` table); the export gains the table; httpx becomes a runtime dependency (D-160 to D-167).

- Shared core of 2.0.0 (C1): a provenance value type (`source`, `method`, `confidence`, optional) with `schema.provenance_columns` for the tables that follow; a closed catalogue of metrics (body, performance, nutrition) with canonical units, and the percent, length, energy and nutrient unit kinds; a pace is typed as m:ss per km, a bare number such as « 6 » is refused (D-100, D-101). Form fields share `catalog.unit_input` and `choice_input`.
- Profile in « Réglages »: height, birth date, sex and activity factor, all optional, kept as app settings for the energy estimate (D-102).
- Goals (`/objectifs`): body, performance and nutrition targets with an optional deadline and name, edited, marked reached or abandoned, reopened or soft-deleted; a performance goal only takes an exercise that records what the metric needs, and the form shows only an explanation when none does. New revision `0002` (`goal` table); the export gains the `goal` table (D-103).
- Body (`/corps`, B1): dated measurements of weight, body fat and girths with optional method, confidence and note, listed, edited and soft-deleted; a quick weight log prefilled from the last weight with steppers; the smoothed trend of weight and body fat, the lean mass computed from them, a chart, and a check that the weight and body-fat goals are coherent. New revision `0003` (`body_measurement` table); the export gains the table (D-110 to D-113).
- Body measurements and body goals refuse implausible values: weight 20–400 kg, body fat 2–75 %, girths 20–250 cm, with a message naming the range (999 999 kg was accepted) (D-114) (B1).
- Food reference (`/aliments`, N1): foods with a state (raw, cooked, as sold), eight nutrients per 100 g (empty means unknown, not zero), provenance and confidence; created, edited and archived by hand, found by name or alias with the exercise fuzzy search, with personal portions (« un bol » = 200 g, shown with its kcal). New revision `0004` (`food`, `food_alias`, `food_portion`); the export gains the three tables; new unit kind `GRAMS` (D-120 to D-124).
- CIQUAL import (N2): `upkeep food import-ciqual PATH` reads the extracted ANSES XML release (folder or file), maps eight constituents to the nutrients (`-`, traces and `< x` stay unknown), and creates or updates the CIQUAL foods by code, idempotently, after a snapshot; personal foods and absent foods are never touched. A CIQUAL food can be copied into a personal food from its page (`/aliments/{id}/copie`, portions copied, original unchanged). Etalab 2.0 attribution shown on CIQUAL foods and their copies. No schema change (D-130 to D-136).
- Recipes and daily food log (`/recettes`, `/nutrition`, N3): recipes of ingredients with servings and an optional cooked weight, found by search like foods, nutrients computed from the ingredients (editing a recipe updates past days); a day view per local date with four meals, entries in grams, a portion or servings with a weighed or estimated precision, one tap per portion chip, totals per meal and per day in place, a day marked complete; header with a « Catalogue » disclosure on the phone. New revision `0005` (`recipe`, `recipe_item`, `food_entry`, `food_day`); the export gains the four tables (D-140 to D-146).
- Nutrition plans and exclusions (`/plans`, `/exclusions`, N4): a plan over a period with base kcal, macro targets, caps on sugars, saturated fat and salt and a fibre minimum; its targets are the nutrition goals (no new standalone nutrition goal), plans never overlap and a new plan closes an open-ended predecessor the day before; the day view shows target, eaten and remaining, over cap or under minimum, judged against the plan active that day. Refused or limited foods, by food or by word, warn in the day view and in search but never block a log. Nutrition targets get plausible ranges (D-152). New revision `0006` (`nutrition_plan`, `food_exclusion`); the export gains the two tables (D-150 to D-154).

- The product is renamed Upkeep: package, distribution and CLI `upkeep` (was `rack`), database `upkeep.sqlite`, snapshots `upkeep-<ts>.sqlite`, log `upkeep.log`, cookie `upkeep_device`, export format `upkeep-export` (still `format_version` 1) with `upkeep-<ts>.json` / `-csv.zip` files, `UPKEEP_REQUIRE_BROWSER`, install variables `UPKEEP_DIR` / `UPKEEP_DATA_DIR` / `UPKEEP_REPO`, user and unit `upkeep` on Jelastic (D-080, D-090) (F0).
- The settings file is YAML (`config.example.yaml`, default `config.yaml`): duplicate keys, an empty file, a top level that is not a mapping and non-UTF-8 content are refused; `config.yaml` is protected like `config.toml`; PyYAML added (D-081) (F0).
- The Alembic chain is squashed into one fresh revision `0001` (schema of 1.0.0 without `exercise.seed_key`). A database or snapshot at another revision, a 1.0.0 one included, is refused by `upkeep migrate` and `upkeep restore` before any snapshot or write; 1.0.0 data cannot be upgraded (D-082, D-090) (F0).
- No seed data: `upkeep migrate` creates an empty database, the exercises and templates are created in the app; tests build their catalog from `tests/fixtures/catalog/` (D-083) (F0).
- Deployment guides and README rewritten for a from-scratch Upkeep install (F0).
- GitHub CI paused: the workflow runs only on manual dispatch, checks run locally before pull requests (D-079, supersedes D-077).
- Claude Code framework updated from `template_claude_core`: a model per agent, new `/fix` and `/audit` skills, decision supersede convention, stricter reviewer and tester on ignore comments and CI changes (D-078).
- `install.sh`: one-command install on a Mac or Linux machine (uv, clone, dependencies, settings file, database), safe to run again.
- `install.sh` completed (R2): `--help`, `--data-dir PATH`, `--service` (systemd user unit with lingering, or launchd agent `dev.upkeep` running `upkeep supervise`; on a host with neither, the command to register is printed), `--pair NAME` (one-time pairing code), `UPKEEP_CIQUAL_FILE` (folder, XML or `.7z`, imported after the migration), `UPKEEP_SERVICE_MANAGER`, `UPKEEP_NO_START`; inputs checked before any write, exit codes 0, 1, 2, never overwrites settings, data or a service file (D-192 to D-195). Tested from a copy of the clone with stubbed tools, and with `shellcheck` when installed (D-196).
- Export `format_version` 2: the JSON export now announces version 2 and `read_json` reads versions 1 and 2; a test checks that the populated fixture gives every exported column a value, and the restore test asserts the 2.0 fact tables hold rows (D-190, D-191).
- Deployment guides (`mac.md`, `nas.md`, `jelastic.md`, `migration.md`) start with « Quick install » built on `install.sh`; the numbered sections stay as what the script does (D-196).
- Mac install guide `docs/deployment/mac.md` (iPhone access on the same Wi-Fi, start at login with launchd).
- CI on pull requests and pushes to `main`: pytest, ruff and gitleaks in one Ubuntu job (D-077, supersedes D-012).

## [1.0.0] - 2026-11-04

- Export of every stored fact: `rack export PATH [--format json|csv]` and « Exporter en JSON » / « Exporter en CSV » in « Réglages » → « Données » (`GET /api/export?format=json|csv`); JSON format version 1 in canonical units, CSV a zip of one `;`-separated UTF-8 file per table; credential hashes excluded (D-072 to D-074) (L6).
- The export reads the database in one read-only transaction (consistent, never blocks a write) and publishes a new file atomically, never replacing an existing one (L6).
- `rack restore SNAPSHOT` with the server stopped (supervisor lock and port probe): the snapshot is checked and staged as one file holding its WAL contents, the current database and its side files are kept aside as `.before-restore-<ts>`, an older snapshot is migrated; a blank instance is restored as is (D-075) (L6).
- Guides: Infomaniak Jelastic install on a Linux node with the database on local disk (`docs/deployment/jelastic.md`, D-076), NAS ↔ Jelastic migration (`docs/deployment/migration.md`), export and restore in `docs/deployment/nas.md` (L6).
- Fixed: older forms disable every button during a request, not only the first (L6).
- Fixed: « Réessayer » on a server-error page keeps the query string (L6).

- History (`/historique`): sessions newest first, grouped by month, 20 per page with « Plus anciennes »; a 12-week chart of sessions per week with the average above (D-067, D-070) (L5).
- Closed session detail: sets and settings corrected in place, every indicator recomputed; a session (open or closed) soft-deleted after confirmation, kept in the database (D-067) (L5).
- Progress (`/progression`, `/progression/{id}`): per exercise the last performance, records by category, a chart of the main indicator drawn by vendored Chart.js 4.6.1 from `GET /api/progression/{id}`, and its data table (D-068) (L5).
- RM measured or estimated: Epley, Brzycki, Lombardi, O'Conner or Wathan chosen in « Réglages » (`/reglages`); measured RMs entered or read from RM-test sets win on display, an estimate above an older test is flagged (D-069) (L5).
- Navigation « Historique » / « Progression »; the phone header takes three rows (brand, tracking, catalog) (D-070) (L5).
- Performance test: progress page plus chart JSON and history pages on one year of simulated history, median < 1 s (D-071) (L5).
- Fixed: numbers in requests are read as ASCII digits only, so « ² » in an id, a count or `Content-Length` is refused (413 for the header) instead of a server error (L5).

- Home page starts a session (place preselected from the last one, templates of that place, « Séance libre ») or resumes the open one; one open session at a time, a double start lands on the same session (D-061) (L4).
- Session page (`/seances/{id}`): the template's plan in order, one current exercise expanded, menus picked in one tap, exercises added by search with recent ones first, a pick changed while it has no set (D-061) (L4).
- Set logging: sets and settings prefilled from today's previous set, the last performance, the target or the field default; server-side « − » / « + » steppers, choice chips for discrete, yes / no and enum values, optional values collapsed under « Autres valeurs »; set types warm-up / work / RM test; one tap per unchanged set (D-062, D-063) (L4).
- Settings saved on each change; sets edited and soft-deleted during the session (D-062, D-066) (L4).
- Records (⭐) computed on every render from stored sets, never on the first session of an exercise; volume per category; close with confirmation, then a summary (duration, sets, volume, records) (D-064) (L4).
- Configuration: optional `[calendar] time_zone` (IANA, default `Europe/Brussels`) fixes each session's local date and zone; new dependency `tzdata` (D-065) (L4).
- Migration `0004`: index on `session_exercise (exercise_id)` (D-066) (L4).
- Performance test: set confirmation on one year of simulated history, median ≈ 15–20 ms (limit 100 ms) (D-066) (L4).
- A failed ✓ keeps focus on the ✓ and its message in view (D-053 refinement) (L4).

- Session templates (`/seances-types`): name unique after case and accent folding, location, order with « Monter » / « Descendre »; archive and restore, no delete (D-058) (L3).
- Template blocs: a fixed exercise or a menu (user label + up to 12 proposed exercises), at most 30 per template, reordered, removed by soft delete; archived exercises stay listed and tagged (D-058) (L3).
- Indicative targets per bloc (sets, reps or range, duration, distance, note), shown as « 4 × 6–8 », « 3 × 30 s / 12 · par côté »; compact target durations (D-059, D-055) (L3).
- Migration `0003`: `template_slot.deleted_at`, `exercise.seed_key` and unique indexes on `(user_id, seed_key)` and template `(user_id, name)` (L3).
- `rack migrate` seeds the four templates of the brief (Salle A, Salle B, Maison, Cardio); seed exercises carry stable keys, same-name user exercises are adopted (D-060) (L3).
- Navigation « Séances types »; below 40rem the nav takes its own row under the brand (L3).
- Ids beyond the database integer range return 404 on every route instead of a server error (L3).
- Variables: shared measures and settings created in the UI (`/variables`), code and enum keys derived once from labels and never reused, type / scope / scale frozen once values exist, archive always, delete only without stored values (D-054) (L2).
- Exercises (`/exercices`): name unique after case and accent folding, category, free-text movement pattern and equipment with suggestions, location; archive and restore, no delete (D-054) (L2).
- Exercise fields: core quantities or variables, required flag, step or proposed values, default, order with « Monter » / « Descendre »; values typed and shown in display units (kg, m / km, m:ss) (D-055) (L2).
- Aliases per exercise and accent-insensitive fuzzy search over names and aliases (« DC », « bench », « developpe ») (D-056) (L2).
- `rack migrate` seeds the 41 exercises of the brief in versioned, idempotent steps; names the user already has are skipped (D-057) (L2).
- Header navigation « Exercices » / « Variables » on every protected page; brand and content share a left edge (L2).
- Failed htmx requests (error status, network failure, 10 s timeout) keep the form and show « Non enregistré, réessayer » in it, announced, focus returned (D-053) (L2).
- Per-device access: `rack device add | list | revoke NAME`; `add` prints a one-time 8-digit code, valid 10 minutes, blocked after 5 wrong attempts; codes and tokens stored only as SHA-256 hashes (D-049) (L1b).
- Pairing page `/appairage`; every other route except `/static/` requires a paired device (unpaired navigation redirected, other requests `401 not_paired`); refusals re-render the form in place (D-050) (L1b).
- Device cookie `rack_device`: `HttpOnly`, `SameSite=Strict`, 400 days renewed by use, `Secure` only when `[server] https = true`; a revoked device loses access on its next request (D-040) (L1b).
- `rack supervise`: runs `rack serve`, restarts it after a crash (1 s doubling to 300 s), rotating logs in `<data_dir>/logs/`, one instance per data folder (D-038, D-051) (L1b).
- `rack update`: on a clean `main` clone, pull, `uv sync --frozen`, `rack migrate`, then restart through the supervisor; it still syncs, migrates and restarts when nothing new was pulled, so a rerun completes a failed update (D-052) (L1b).
- NAS install and update guide, LAN only: `docs/deployment/nas.md` (L1b).
- Configuration: one TOML settings file passed with `--config` (default `config.toml`), secrets in the `.env` beside it; committed `config.example.toml` for development; a missing or invalid file is an error (D-044) (L1a).
- `rack migrate`: creates or upgrades the SQLite database (full V1 schema, Alembic revisions shipped in the package), idempotent, snapshots an existing database before pending revisions (D-046) (L1a).
- `rack backup` and a daily backup in the server: `rack-<UTC timestamp>.sqlite` snapshots by `VACUUM INTO`, integrity checked, 30-day retention keeping the newest; a corrupt database is refused, never moved or deleted (D-045) (L1a).
- `rack serve`: web app with the base layout, home page and French error pages, vendored htmx and `json-enc`, light and dark themes; refuses to start on a database that is not up to date (L1a).
- Security middleware on every response: `Host`, `Origin` / `Sec-Fetch-Site` and JSON-only checks, 64 KiB body limit, CSP and security headers, `no-store` on pages and error responses (D-047, D-048) (L1a).
- Tests: isolation guard ported from Equinox (D-043); Playwright browser tests on Chromium and WebKit, marker `browser` (D-042) (L1a).
- Removed: the template `hello` command (L1a).
- Project initialised from the Python template: package `rack_overflow`, CLI `rack` (B0).
- Approved V1 brief, roadmap (L1a to L6), decisions D-012 to D-043, architecture overview and UI rules (B0).
- CI runs on manual dispatch only until V1 is done (D-012).
- From the template: `src/` layout managed with uv, pure `domain/` layer with a layering test, atomic file writer, Claude Code agents, skills and hooks, commit-msg check, pre-commit (ruff, duplicate code, gitleaks).
