# upkeep — project rules

Read this file at the start of every session. It is the source of truth for how to work on this repository. When a rule here conflicts with your own habit, the rule wins. When a request conflicts with a rule, say so before doing anything.

## What this is

Upkeep is a personal tracker for a single user: training (strength, kettlebell, bodyweight, cardio), body, nutrition, goals, energy and forecasts. It is one responsive web app, rendered on the server with FastAPI, Jinja2 and htmx, backed by SQLite, and deployed natively (no Docker) on a Synology NAS; the user logs sessions from Safari on an iPhone at the gym or at home, and manages the catalog and reviews progress from a desktop browser. No offline mode in V1. Its main capabilities:

1. Create exercises and shared variables (measures and equipment settings).
2. Create session templates as menus by movement pattern.
3. Log a session fast: prefilled sets and settings, steppers, one tap per unchanged set.
4. Track progress: history, records, RM measured or estimated, charts.

Release 2.6.0 (current) shows the nutrition against the estimated maintenance level wherever « Macros » charts it against the target (N13): a « Maintenance » marker on the day's energy row and on each day of the week energy chart, « Bilan de la semaine » read against the target or the maintenance (`/macros/semaine/{monday}?reference=cible|maintenance`) with both balances in its figures, and the week's maintenance on the kcal row of « Avancement de la semaine »; maintenance is the day's estimated expenditure of E1, days without one are named; no migration; its milestones and criteria are in `docs/roadmap.md` (section « Release 2.6.0 »). Release 2.5.0 (done) charts how the sets, reps, load and numeric variables of an exercise evolve, one series at a time, on its progress page (P1, « Évolution des séances », `/progression/{id}?serie=`) and opens the « Macros » week with the week's energy balance against the target, a bar per counted day and the running sum (N11, « Bilan de la semaine »), then the share of the week's planned energy and macros already eaten (N12, « Avancement de la semaine »). Release 2.4.0 (done) keeps named sets of macros for one particular thing and logs them on a day as a quick entry (N9, « Plats enregistrés », `/plats`), shows the day log by day, week and month (N10, `/nutrition/semaine`, `/nutrition/mois`) and installs the data folder outside the clone by default (`~/upkeep-data`, D-360). Release 2.3.0 (done) logs quantities by portion count in recipes and in the day log (N6, « 3 × une tranche », grams stay the fact), adds a « Macros » page charting the energy, protein, carbohydrate and fat eaten against the day's targets (N7, `/macros`) and a logged energy balance on the page of a weight or body-fat goal (N8). Release 2.2.0 (done) grouped the header into four dropdown menus (U2), put the aiport connection on a settings page stored in the database (A2, `/reglages/aiport`), logged a session after the fact (L7, `/seance-passee`) and imported a voice memo into the meal and session text pages through aiport speech-to-text (S1, `POST /memo-vocal`). Release 2.1.0 (done) added the thousands separator (U1), quick macro entry (N5) and voice input by iOS keyboard dictation (V1). Release 2.0.0 (done) extended the training module with body, nutrition, goals, energy and forecast modules: scope and settled questions in `docs/release-2.0.0-brief.md` (approved 2026-12-16). The product was renamed Upkeep in milestone F0 (D-080); the app starts with no seed data (D-083). Release 1.0.0 (training only, done): `docs/release-1.0.0-brief.md`. Read next: `docs/architecture.md` (how), `docs/decisions.md` (why), `docs/roadmap.md` (what to build, in order), `docs/progress.md` (where the build stands).

## Commands

```bash
uv sync                                   # install (creates .venv and uv.lock)
uv run pre-commit install                 # pre-commit and commit-msg hooks
uv run pytest -q -n auto -m "not live"    # tests in parallel (timing tests skipped there, D-197); drop -n auto to debug one test
uv run pytest -q -n auto -m "not live and not browser"   # skip the Playwright browser tests
uv run pytest -q tests/e2e                # browser tests only; an engine not installed is skipped
UPKEEP_REQUIRE_BROWSER=1 uv run pytest -q tests/e2e        # fail instead of skip (Chromium and WebKit)
uv run pytest -q tests/integration/test_session_performance.py   # time the set confirmation alone (median < 100 ms, D-066)
uv run pytest -q tests/integration/test_progress_performance.py  # time progress page + chart JSON and history pages alone (median < 1 s, D-071)
uv run pytest -q tests/integration/test_exercise_evolution_performance.py   # time the evolution page and chart JSON over three years alone (median < 1 s, P1)
uv run pytest -q tests/integration/test_food_search_performance.py   # time the food search at CIQUAL size alone (median < 200 ms, D-123)
uv run pytest -q tests/integration/test_ciqual_import_performance.py   # time the import of a generated release of the real size alone (< 60 s, D-136)
uv run pytest -q tests/integration/test_food_log_performance.py   # time the day view and one-year day_totals alone (median < 1 s, N3)
uv run pytest -q tests/integration/test_meal_text_performance.py   # time the 10-item draft page at CIQUAL size alone (median < 1 s, A1)
UPKEEP_LIVE_AIPORT_URL=… UPKEEP_LIVE_AIPORT_MODEL=… UPKEEP_LIVE_AIPORT_KEY=… uv run pytest -q -m live tests/live/test_aiport_live.py   # real aiport, your shell's env only (skipped when absent)
UPKEEP_LIVE_AIPORT_URL=… UPKEEP_LIVE_AIPORT_MODEL=… UPKEEP_LIVE_AIPORT_KEY=… UPKEEP_LIVE_AIPORT_STT_PROFILE=… [UPKEEP_LIVE_AIPORT_STT_AUDIO=PATH] uv run pytest -q -m live tests/live/test_aiport_live.py   # real speech-to-text (S1); without an audio path a silent WAV is sent
uv run pytest -q tests/integration/test_energy_performance.py   # time days_energy over a year and the day view alone
uv run pytest -q tests/integration/test_goals_performance.py   # time the goals pages and home alone (median < 1 s)
uv run pytest -q tests/integration/test_goal_balance_performance.py   # time the goal page and its balance chart JSON over a year alone (median < 1 s, N8)
uv run pytest -q tests/integration/test_body_performance.py   # time the « Corps » page and its chart JSON on three years alone (median < 1 s, D-071)
uv run pytest -q tests/integration/test_macros_performance.py   # time the macros day and week pages and chart JSON, week balance (both references) and progress included, over a year alone (median < 1 s, N7, N11, N12, N13)
uv run pytest -q tests/integration/test_food_log_periods_performance.py   # time the day log month and week pages over a year alone (median < 1 s, N10)
uv run ruff check . && uv run ruff format --check .
uv run pylint --disable=all --enable=duplicate-code src
uv run upkeep --version                                  # the CLI
uv run upkeep migrate --config config.example.yaml       # create / upgrade the dev database (.local/dev-data/); no seed data, the catalog is created in the app (D-083)
uv run upkeep backup --config config.example.yaml        # snapshot the dev database now, prune expired snapshots
uv run upkeep export PATH --config config.example.yaml   # JSON export to a new file (--format csv: a zip); never overwrites
uv run upkeep restore SNAPSHOT --config config.example.yaml   # server stopped: snapshot path or bare name in <data_dir>/backups/; current db kept aside
uv run upkeep serve --config config.example.yaml         # dev server on http://127.0.0.1:8765 (run migrate first)
uv run upkeep device add NAME --config config.example.yaml     # print a one-time pairing code (also: list, revoke NAME)
uv run upkeep supervise --config config.example.yaml     # run serve, restart on crash, logs in <data_dir>/logs/ (POSIX)
uv run upkeep food import-ciqual PATH --config config.example.yaml   # import the extracted CIQUAL XML release (folder or file), idempotent, snapshot first (D-130, D-133)
./install.sh --help                                      # first install on a host (D-192); tested by tests/integration/test_install_script.py, never run against this clone (it writes config.yaml)
uv run upkeep update --config config.yaml                # deployed clone only: pull main, sync, migrate, restart (D-052)
```

Always pass `--config config.example.yaml` in development: the default `config.yaml` is the machine's real settings file (invariant 4). For `upkeep device`, `--config` comes after the action (`upkeep device list --config …`, `upkeep food import-ciqual PATH --config …`); for `upkeep export` and `upkeep restore`, after the command (`upkeep restore NAME --config …`). Session dates and times use `calendar.time_zone` of the settings file (default `Europe/Brussels`, D-065). Every page except `/appairage` needs a paired device: pair the dev browser with `upkeep device add`. NAS install: `docs/deployment/nas.md`.

## Invariants — never violate

1. **Layering.** `domain/` is pure business logic: it imports nothing from other packages of `upkeep`, does no I/O, reads no clock or environment implicitly (pass `now`, paths and values in). Everything else may depend on `domain/`. `tests/unit/test_layering.py` enforces this.
2. **One responsibility, one implementation.** Before writing a function, check the responsibility map in `docs/architecture.md` and search the codebase. Reuse or extend; write new code only when nothing fits, and say why in your summary. Similar-looking code with a different responsibility is fine.
3. **File writes are atomic.** Every write of a user or state file goes through `storage/files.atomic_write` (temp file + fsync + rename). No partial state on failure.
4. **Never read secrets.** Never read `.env`, `config.yaml`, `config.toml`, `.local/credentials/`, or any real user data. Work only with `.local/dev-data/` and `tests/fixtures/`. A hook enforces this.
5. **Tests never call paid or remote services by default.** Such tests carry `@pytest.mark.live` and are excluded by `addopts`.
6. **Decisions are recorded.** A decision that changes how the system behaves goes into `docs/decisions.md`. A decision is never reversed silently: add an entry that supersedes it.
7. **Canonical integer units.** Weights in grams, durations in seconds, distances in metres, stored as integers; conversion to kg and km only on display (D-020). A `decimal` variable is an integer with the variable's scale; an `enum` value is stored by its stable key, never its label (D-032).
8. **History is never physically deleted.** Exercises, variables and templates are archived; sessions and sets are soft-deleted with `deleted_at` (D-021). A variable linked to exercises with history cannot be deleted.
9. **Facts are stored, indicators computed.** Last performance, e1RM, records and volume are computed from stored facts, never stored themselves; one write per fact (D-021, D-033). Provenance on a fact is optional; lean mass, trends, energy and forecasts are computed too (D-085).
10. **Schema changes go through Alembic migrations**, SQL kept Postgres-compatible, `user_id` on root tables (D-016, D-017).
11. **Every non-GET request is JSON** and passes the security middleware, except the one voice memo upload (`POST /memo-vocal`, multipart, D-290); no form-encoded body, no inline script or style, no external resource in pages (D-034).
12. **No French text in code.** User-facing strings come from `locales/fr.json` (D-036).

## Language convention

- English: code, identifiers, JSON keys, file and folder names, every `.md` in the repo, prompts, skills, agents, commit messages.
- Conversation with the user: French. Claude sessions and agents talk to each other in English (D-089).
- User language, French only in V1 (D-027): UI strings, exported content, messages shown to the end user. URL paths seen by the user are in French; route functions stay in English. The CLI is a technical tool and stays in English (D-004).

## How to work

- For any feature or change, use the `/feature` skill: architect → ui-designer (UI changes only) → developer → tester → reviewer (+ ui-designer review for UI changes) → documentation.
- For a small, local fix (no new module, format, interface or decision), use `/fix`: failing test first, then developer → tester → reviewer. It hands over to `/feature` when the change is not small.
- Run `/audit` before a release or after a long autonomous run: whole-tree check for duplicated responsibilities, layering leaks and docs drift.
- Agents run on the model set in their front matter (`model:`, D-078): change it there, not per call.
- To build the roadmap autonomously, or resume it, use `/build-roadmap`. Progress and blocking questions live in `docs/progress.md`.
- Each agent returns at most ten lines. Details go into `docs/`, not into the conversation.
- Definition of done, checked locally before every pull request (GitHub CI is paused, manual dispatch only, D-079): tests green (`not live`), ruff clean, no new duplicate-code finding, docs and the relevant `CLAUDE.md` updated, `CHANGELOG.md` entry added.
- Each package under `src/upkeep/` has its own `CLAUDE.md` (rules and module table). Read it before touching the package; keep it true after.

## Git workflow

- **Never commit on `main`.** Work on a feature branch or on `dev` (in a cloud session, the session's designated branch plays the role of `dev`). The user merges into `main` through a pull request.
- **Clean commits.** One commit per coherent unit of work (a module and its tests, a fix, a docs update), never one commit per agent and never "WIP". Every commit leaves the tree green.
- **Message format** (Conventional Commits, English):
  ```
  <type>(<scope>): <imperative summary, max 72 chars>

  <why and what, wrapped at 72 chars>

  Milestone: <id from docs/roadmap.md, e.g. B0, L1a, L4>
  ```
  Types: `feat`, `fix`, `refactor`, `test`, `docs`, `chore`, `ci`. Scope: the layer or area (`domain`, `storage`, `cli`, `docs`, `claude`, `ci`, `deps`…).
- Code and the docs it changes go in the same commit. Milestone-wide doc updates (roadmap, progress, changelog) go in a final `docs` commit for that milestone.
- To correct the last unpushed commit, use `git commit --amend`. Never rewrite earlier history, never force-push, never delete a branch.
- Stage files explicitly (`git add <paths>`); never commit `.env`, `config.yaml`, `config.toml` or anything under `.local/`.
- Enforced: a Claude Code hook blocks `git commit` and `git push` on `main`; the `commit-msg` hook (`tools/check_commit_message.py`) rejects malformed messages; pre-commit runs ruff, duplicate detection and gitleaks.

## Out of scope (do not build unless asked)

Release 2.6.0 keeps the exclusions of release 2.0.0 (brief `docs/release-2.0.0-brief.md` section 3.2; the thousands separator and voice input by keyboard dictation came out of that list in 2.1.0, the import of an audio file transcribed by aiport in 2.2.0):

- Offline mode, PWA, service worker, separate mobile app (D-015).
- HTTPS and reverse proxy (D-013).
- Rest timer, work / rest ratio of intervals, unit switch (D-028, D-041, D-029).
- Every external integration: Garmin (scale, watch, Connect), Apple Health, Strava, OpenFoodFacts (D-084). Body and energy data are typed by hand.
- Live audio recording in the page (the voice memo is a file recorded elsewhere and imported, D-210, D-294), photo input, OCR, meal generation, adaptive TDEE, AI coaching (2.x or later); text parsing and voice memo transcription through aiport (meals, session reports) are the only AI features (D-086, D-210, D-292).
- AI providers in Upkeep: every AI call goes through aiport; no provider setting, SDK, provider key or provider model name here (D-086). Only aiport's own connection (address, aiport key, model alias, STT profile and language, timeout) is set, on « Réglages » → « aiport » (D-270).
- Excel import, %1RM targets, exercise variants (2.x); actual multi-user; social; auto-progression programs.
