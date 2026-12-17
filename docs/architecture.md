# Architecture

How the system is built. Why it is built that way: `docs/decisions.md`. Design notes of each change: `docs/architecture/`.

## Overview

Upkeep, a training, body and nutrition tracker (D-080), is one FastAPI server and one SQLite database on the same host (Synology NAS, or an Infomaniak Jelastic Linux node, D-076), used from Safari on the iPhone and from a desktop browser (D-015, D-024). The database starts empty: no seed data (D-083). Scope and order of the build: `docs/release-2.0.0-brief.md` (1.0.0, training only: `docs/release-1.0.0-brief.md`) and `docs/roadmap.md`.

```
browser (iPhone / desktop)
   │  HTML pages; htmx requests sent as JSON, answered with HTML fragments
   ▼
web/        FastAPI routes, Jinja2 templates, security middleware, device auth
   ▼
services/   business operations, one transaction each (reused later by a JSON API / AI)
   ▼
domain/     pure rules: units, records, e1RM, prefill, validation
storage/    SQLAlchemy Core queries, Alembic migrations, backups, atomic file writes
   ▼
SQLite (WAL) in the data folder  ──  daily VACUUM INTO backups

ops/        upkeep supervise (restarts upkeep serve, rotating logs), upkeep update, the server-stopped guard of upkeep restore (host side, beside the stack)
```

Main flows:
- **Every request**: security checks (`Host`, `Origin`, JSON-only, body size) → device cookie (`web/auth`; unpaired: navigation `303` to `/appairage`, otherwise `401 not_paired`). Only `/appairage` and `/static/` are public (D-049).
- **Page**: GET → route → service reads → Jinja2 page with strings from `locales/fr.json`.
- **Action** (e.g. confirm a set): htmx POST/PATCH with a JSON body → Pydantic validation → service (one transaction, domain rules) → HTML fragment swapped in place; a refused user input re-renders the form with `200` (D-050).
- **Session logging**: home (`GET /`) resumes the open session or starts one (`POST /seances` → `HX-Redirect`) → session page (`GET /seances/{id}`, whole state read from the database) → « − » / « + » are GETs re-rendering the set form (no write) → ✓ (`POST /seances/{id}/series`) writes the set and missing settings in one transaction, then returns the block with ⭐ and the next prefill, both recomputed from stored facts → close (`POST …/cloture`) → summary. Rules: `domain/sessions`, `domain/indicators`; design note `docs/architecture/2026-11-03-l4-session-logging.md` (D-061 to D-066).
- **History**: `GET /historique` (sessions per week, then month groups of 20 sessions by keyset, « Plus anciennes » appends the next page) → a closed `GET /seances/{id}` is the detail: sets and settings corrected through the L4 paths with `require_open=False`, answer the exercise section and the totals out of band; `DELETE /seances/{id}` sets `session.deleted_at` only, every reader filters it out (D-067, D-070).
- **Progress**: `GET /progression` (exercises with history) → `GET /progression/{id}` (last performance, RM table for strength, chart caption and data table, records) → `progress-chart.js` fetches `GET /api/progression/{id}` (display numbers and French labels from the server) and draws it with vendored Chart.js; `POST /rm/{id}` and `DELETE /rm/mesures/{id}` re-render the RM section; `PATCH /reglages` stores the 1RM formula (`app_setting` `rm.formula`). Every indicator is recomputed from stored facts on each request (D-068, D-069). Design note `docs/architecture/2026-11-03-l5-tracking.md`.
- **Goals** (C1): `GET /objectifs` (goals by family, active then reached / abandoned) → `GET /objectifs/nouveau` (choose a metric of `domain/metrics`, then `?metrique=` the form) → `POST /objectifs` (`HX-Redirect`) → `GET` / `PATCH /objectifs/{id}` (edit; the metric never changes), `PATCH …/statut` (reached, abandoned, reopened), `DELETE` (soft). A performance goal's exercise must record what the metric needs (`storage/exercises.core_quantities`). G1: the list, the goal page (`goal_progress.goal_page`) and `GET /` read progress through `services/goal_progress` in one snapshot; the « Progression » section is also swapped out of band after an edit or a status change. Current values, gaps, ETA (7 700 kcal/kg, ± 25 %) and adherence are computed on each read, never stored. Design note `docs/architecture/2026-12-16-g1-goal-progress.md` (D-180 to D-185).
- **Body** (B1): `GET /corps` (quick weight form prefilled with the last weight, latest values with trend and provenance, composition, goal coherence, chart) → « − » / « + » are `GET /corps/saisie` (no write) → `POST /corps/mesures` writes one reading (`HX-Redirect` to `/corps`, so the page and the chart are re-read) → `GET /corps/mesures` (list by date, keyset pages grouped by month, metric filter), `GET /corps/mesures/nouvelle` (full form), `GET` / `PATCH /corps/mesures/{id}` (the metric never changes), `DELETE` (soft) → `progress-chart.js` fetches `GET /api/corps/graphique` (weight and body fat: readings as points, trend as a line). Trend, lean mass and coherence are computed on each read from the stored readings, never stored (D-085, D-110 to D-113). Design note `docs/architecture/2026-12-16-b1-body.md`.
- **Foods** (N1): `GET /aliments` (personal foods by name, or ranked results for `?q=`; `?archives=1` lists active and archived) → `GET /aliments/recherche?q=` (results fragment) → `GET /aliments/nouveau` → `POST /aliments` (`HX-Redirect`) → `GET` / `PATCH /aliments/{id}` (a CIQUAL or archived food is not editable), `POST` / `DELETE …/archive`, aliases `…/alias`, portions `…/portions` (soft delete). Per-100 g nutrients are integers, `NULL` is unknown. Design note `docs/architecture/2026-12-16-n1-food-reference.md` (D-120 to D-124).
- **Food log and recipes** (N3): `GET /nutrition[/{date}]` (the day in four meals, totals per meal and per day, « partiel » when a nutrient is unknown) → `GET …/ajout`, `…/recherche`, `…/saisie` (panel, search with recent foods, quantity form; no write) → `POST /nutrition/{date}/entrees` (one portion chip = one tap), `PATCH` / `DELETE /nutrition/entrees/{id}` (soft), `POST` / `DELETE …/complet`; each write answers the meal section, the day panels and `#annonce`. `GET /recettes`, `/recettes/{id}`: a recipe is a `food` row with a `recipe` row and ingredients; its nutrients are computed from the ingredients on every read (exact fraction through `domain/foods.amounts`), so a recipe edit changes past days (D-140, D-141). Totals are never stored (D-145); `services/food_log.day`, `day_totals` and `add_entries` are what N4, E1, G1 and A1 reuse. Design note `docs/architecture/2026-12-16-n3-recipes-and-food-log.md` (D-140 to D-146).
- **Nutrition plans and exclusions** (N4): `GET /plans` (plans by period, the one active today first) → `GET /plans/nouveau` (`?debut=`) → `POST /plans` (`HX-Redirect`; plans may overlap since N5, D-213: the optional `close_previous` ends the plan judging the new start the day before, `make_default` makes the new plan the default plan) → `GET` / `PATCH /plans/{id}`, `POST /plans/{id}/defaut` (the one default plan, D-214), `DELETE` (soft after a confirmation step; the default passes to `next_default`). Data: `nutrition_plan.is_default` (revision `0011`) with the partial unique index `uq_nutrition_plan_one_default (user_id) WHERE is_default AND deleted_at IS NULL`; the services keep one live default while live plans exist. The plan's targets are the nutrition goals (D-151); the day view's plan panel judges the eaten totals against the judging plan of that day (the default plan when it covers the day, else the latest start, D-215; remaining, over, cap, minimum), recomputed on every read, with a progress bar per nutrient (D-217) and, when several plans cover the day, a select (`?plan=`, `GET /nutrition/{date}/plan`, view only, kept after a write through `HX-Current-URL`, D-216). `GET /exclusions` (+ `/recherche`), `POST` / `PATCH` / `DELETE`: a food or a term, kind refused or limited; a logged or about-to-be-logged excluded food shows a warning and is never blocked (D-153). Design note `docs/architecture/2026-12-16-n4-nutrition-plans.md` (D-150 to D-154).
- **AI ingestion** (A1, only with an `aiport:` section): `GET /repas-texte` (capture: text, day, meal) → `POST /repas-texte` stores the raw input `pending`, calls aiport through `LlmPort` (outside any database transaction), validates the JSON answer (one retry if invalid) and stores `parsed` or `failed`, then `HX-Redirect` to `GET /repas-texte/{id}`. The draft is recomputed on every read from the stored parse and the user's foods, aliases and portions (`domain/meal_resolution`); picks, steppers and portion chips are GETs that write nothing; nutrients come only from the reference, an unknown item is searched or estimated on demand (`low` confidence, `llm_estimate`). `POST …/validation` writes the entries, the remembered aliases and portions and the `committed` status in one transaction. Without the section every route is 404 and the day view is unchanged. Design note `docs/architecture/2026-12-16-a1-text-meal-parsing.md` (D-160 to D-167).
- **Settings** (C1): `GET /reglages` (Profil, 1RM formula, Données) → `PATCH /reglages/profil` (saved with a button, an emptied field is cleared), `PATCH /reglages` (formula, on change), plain links to `GET /api/export`.
- **Pairing**: `upkeep device add NAME` prints a one-time code → the browser posts it to `/appairage` → hashed token stored, `upkeep_device` cookie set (D-040, D-049).
- **Operations**: `upkeep migrate` (upgrade only, no seed data; an unknown revision is refused before any snapshot or write, D-082, D-083), `upkeep backup`, `upkeep export` (JSON or CSV to a new file, one read transaction; the same bytes as the « Réglages » download `GET /api/export`, D-074), `upkeep restore` (server stopped: supervisor lock and port probe; the current database kept aside, an older snapshot migrated, D-075), `upkeep device …`, `upkeep serve` (CLI calls the same services and storage); `upkeep supervise` runs `upkeep serve` as a child; `upkeep update` pulls `main`, syncs, migrates in a new process, then sends SIGHUP to the supervisor, which re-executes itself (D-051, D-052); on Jelastic, systemd runs `upkeep serve` instead of `upkeep supervise` (D-076). The export is `format_version` 2; `read_json` reads 1 and 2 (D-190). `install.sh` (repository root, bash, tested with stubbed tools) installs on macOS or Linux: uv, clone, `uv sync`, settings, `migrate`, optional CIQUAL import (`UPKEEP_CIQUAL_FILE`), optional start-at-boot (`--service`: systemd user unit running `upkeep serve`, or launchd agent `dev.upkeep` running `upkeep supervise`) and pairing (`--pair NAME`); it never overwrites settings, data or a service file (D-192 to D-196). Install guides: `docs/deployment/mac.md`, `docs/deployment/nas.md`, `docs/deployment/jelastic.md`; moving between them: `docs/deployment/migration.md`.

- **Session from an audio dictation** (A2b, only with an effective connection that has an STT profile): `GET /seance-audio` (upload form, recent dictations) → `audio-upload.js` reads the chosen file and the form sends `{audio_base64, media_type}` as JSON to `POST /seance-audio`, the one route with a larger body cap (base64 of 20 MiB), granted only to a paired device checked read-only by `services/devices.is_paired` after the Host, Origin and media type checks, one large upload at a time (`429 busy`) (D-206, D-221) → `domain/audio.audio_upload` → `SpeechPort.transcribe` (aiport STT, outside any transaction; the audio lives in memory only; a failure, silence or a refused upload stores nothing) → the `raw_input` row (kind `voice`, subject `session`, transcript, recording date, STT and prompt versions; revision `0010`) → `LlmPort.run` with `session-v1` and the catalog (one retry on an invalid answer) → `parsed` or `failed`, then `HX-Redirect` to `GET /seance-audio/{id}`. The draft is recomputed on every read from the stored answer and the current catalog (`domain/session_resolution`); row picks, search and re-renders are GETs that write nothing; a set is committed only if its row and the set are both checked (D-220). `POST …/validation` writes one closed session through `sessions.record_closed_session_in` and marks the raw input `committed` with `committed_session_id` (the « Dictée » tag of the session page) in one transaction. Without an STT profile every route is 404. Design note `docs/architecture/2026-12-17-a2-audio-session.md` (D-205 to D-212, D-220 to D-225).

## Layers

| Package | Role | May import (project packages) |
|---|---|---|
| `domain/` | Pure business logic: models, rules, validation. No I/O, no clock, no environment (D-003). | nothing |
| `storage/` | File system and persistence; the single atomic writer. | `domain` |
| `services/` | Business operations, one use case each, shared by the CLI and the web layer. | `domain`, `storage` |
| `web/` | FastAPI app factory, routes, Jinja2 templates, CSS, vendored htmx and Chart.js (`static/vendor/manifest.json`), string catalog, security middleware, daily backup task. | `domain`, `services`, `config` |
| `ops/` | Host process management: `upkeep supervise` (restart, rotating logs, single instance), `upkeep update` and the server-stopped guard of `upkeep restore`. POSIX only. | `domain`, `storage` |
| `config.py` | Load and validate the settings file and the secrets file beside it, once (D-044). | `domain` |
| `cli.py` | Command-line entry point: parses arguments, calls the layers, maps errors to exit codes (D-004). | everything |

Add a row when adding a package, and the matching entry in `ALLOWED` of `tests/unit/test_layering.py` (`MODULE_ALLOWED` for a top-level module). Each package has a `CLAUDE.md` with its rules and module table.

## Responsibility map

One responsibility, one implementation (CLAUDE.md invariant 2). Check here before writing code; update this table when adding a cross-cutting responsibility.

| Responsibility | Implementation |
|---|---|
| Base class of business errors | `domain/errors.DomainError` |
| Write a file atomically (temp + fsync + rename; `overwrite=False`: never replace an existing name) | `storage/files.atomic_write` (bytes), `storage/files.atomic_produce` (from a writer) |
| Map an error to a CLI exit code and message | `cli.main` |
| Load settings and secrets | `config.load_settings` |
| Time zone of session local dates and times | `config.Settings.calendar` (`[calendar] time_zone`, D-065) |
| Allowed values of enumerated columns | `domain/vocabulary` |
| Parse a form field into `Problem`s: free text, a choice among allowed keys, a number typed in display units (optional or `required=`) | `domain/catalog.text_input`, `choice_input`, `unit_input`; never a private copy in a module |
| A metric's needed core quantities, in canonical order | `domain/metrics.MetricDefinition.needed_quantities` |
| Open the database with the project pragmas | `storage/db.create_engine` |
| A transaction that only reads (deferred: never blocks a writer) | `storage/db.read_transaction` |
| Database schema | `storage/schema.metadata` |
| Apply / inspect migrations | `storage/migrate` |
| Revision of the database inside the caller's transaction | `storage/migrate.revision_in` |
| Restart delay policy of the supervisor | `domain/supervision` |
| Supervise `upkeep serve` (restart, logs, single instance) | `ops/supervise` |
| Self-update of a deployed clone (pull, sync, migrate, restart) | `ops/update` |
| First install on a host (uv, clone, settings, database, CIQUAL, service, pairing code) | `install.sh` (D-192 to D-196) |
| Log line format (UTC) of the server and the supervisor | `ops/logs.utc_formatter` |
| `upkeep <command> --config <path>` run by a given Python in a new process | `ops/commands.self_command` |
| Database timestamp text (UTC `YYYY-MM-DDTHH:MM:SSZ`) | `domain/timestamps` |
| Local date text `YYYY-MM-DD` → date (RM entry, goals, profile) | `domain/timestamps.parse_day` |
| Provenance of a fact (value, draft; D-100) | `domain/provenance` |
| Provenance columns of a table (`source`, `method`, `confidence` and their checks) | `storage/schema.provenance_columns` |
| Provenance row ↔ value mapping | `storage/provenance` (`values`, `of`) |
| Provenance text (« origine inconnue », labels joined by « · ») | `web/display.Display.provenance` |
| Metric catalogue (goal and measurement targets, canonical units, comparators; D-101) | `domain/metrics` |
| A metric's value in display units | `web/display.Display.metric_value` |
| The V1 user id | `domain/users.SINGLE_USER_ID` |
| Device, pairing code and token rules | `domain/devices` |
| Text normalisation (search, aliases, name uniqueness, codes) | `domain/text` |
| Text read as a non-negative integer (ASCII digits only, before `int()`) | `domain/text.is_digits` |
| Canonical integers ↔ display and input text (kg, whole grams `GRAMS`, km / m, m:ss; compact target durations; pace, speed, density, chart numbers `chart_number`, duration tick steps `chart_duration_step`, data-table numbers `column_number`, L5) | `domain/units` |
| Catalog rules (variables, exercises, fields, aliases) | `domain/catalog` |
| Movement pattern and equipment of an exercise in their first-seen spelling | `domain/catalog.with_known_spellings` |
| At least one measure per exercise (field removal, variable delete or scope change) | `domain/catalog.check_measures`, `check_linked_measures` |
| Name uniqueness after normalisation (exercises, templates; error code as a parameter) | `domain/catalog.check_name` |
| Template, menu, target and slot / option limit rules | `domain/templates` |
| Fuzzy ranking of exercises and foods; tier scores (`ranked`, one ranking, `rank` built on it); a candidate set normalised once (`prepare`, `Prepared`, for speed) | `domain/search` |
| Meal extraction and estimate schemas, prompts and their versions, answer reading, retry messages (A1, D-163) | `domain/meal_text` (`retry_request` shared by the two retries) |
| Resolution of parsed items (food, quantity, confidence, state), corrections to remember, commit plan (A1, D-163, D-164) | `domain/meal_resolution` |
| Readable text of a quantity in grams or servings | `domain/food_log.readable_quantity` |
| aiport settings and the API key reference (`aiport:` section, key read from the `.env`) | `config.load_settings` builds a `domain.ai_connection.AiConnection` (`Settings.aiport`) |
| Effective aiport connection (stored row over the file), connection form rules (URL, alias, ranges, key host rule; `config.py` calls them) (A2a, D-201, D-202, D-219) | `domain/ai_connection` (`effective`, `connection_draft`, `resulting`; the key choice and its same-origin rule: `usable_key`) |
| Stored aiport connection queries | `storage/ai_connection` |
| Live AI clients per user, rebuilt on save; connection page operations (A2a, D-203) | `services/ai_connection` (`AiGateway`, `AiClients(llm, stt, connection)`, `save`, `reset`, `view`, `check_connection`) |
| Connection check (models, minimal run, STT profiles) (D-204) | `services/aiport.AiportProbe` |
| Per-request AI visibility | `web/ai` (`require_llm`, `require_audio`, `ai_features`) |
| aiport connection page routes | `web/routes/settings` (`/reglages/aiport`) |
| The AI port (messages, answer, error codes) | `services/llm` (`LlmPort`, `LlmMessage`, `LlmAnswer`, `LlmError`) |
| The one HTTP call to aiport (`POST /api/runs`) and its error mapping, shared by the probe through `_Gateway`; the only importer of httpx | `services/aiport.AiportClient` |
| Raw input queries (text meals and voice sessions, filtered by subject: pending, parsed, failed, committed; `committed_session_id`, `by_session`; revision `0010`) | `storage/raw_inputs` |
| Whether a device token belongs to a paired device, read only (the large upload cap, D-221) | `services/devices.is_paired` |
| Write a whole past (closed) session in one transaction (A2b, D-210) | `services/sessions.record_closed_session_in` |
| Text meal operations (submit, reprocess, draft, row, search, estimate, commit, discard) | `services/meal_text` |
| Text meal routes (404 without aiport) | `web/routes/meal_text` |
| Reading an AI answer (one fence stripped, strict JSON, `AnswerError`, retry request), shared by A1 and A2b (D-211) | `domain/llm_answers` |
| Raw-input pipeline (store, AI call outside a transaction, one retry, `parsed` / `failed`, reprocess, discard), shared by A1 and A2b | `services/raw_inputs` (`RawInputError`) |
| Speech-to-text port and its aiport adapter (multipart upload, contract header, its own status table: 413 / 415 / 422, D-222) | `services/speech` (`SpeechPort`, `Transcript`), `services/aiport.AiportSttClient` |
| Audio upload rules (base64 body, size, media type, body cap) | `domain/audio`; cap applied by `web/security.BODY_LIMITS` on `POST /seance-audio` only |
| Session dictation schema, catalog JSON, prompt `session-v1`, answer reading (A2b) | `domain/session_dictation`, `prompts/session-v1.txt` |
| Resolution of a dictated session (values, plausibility, reasons, include model, session times) (A2b) | `domain/session_resolution` |
| Session dictation operations (submit, reprocess, draft, search, commit in one transaction through `sessions.record_closed_session_in`) | `services/session_dictation` |
| Session dictation routes (404 without LLM and STT) | `web/routes/session_dictation`, `static/js/audio-upload.js` |
| A fake LLM, a fake speech port and a static gateway for tests | `tests/support/fake_llm.py` (`FakeLlm`, `FakeSpeech`, `StaticGateway`) |
| Food, nutrient, portion rules; nutrients of a quantity (D-124) | `domain/foods` (`food_draft`, `nutrients_draft`, `check_editable`, `portion_key`, `portion_draft`, `amounts`; exact fractional grams, D-140) |
| Recipe rules; a recipe's composition, yield and the parts of a fraction of it | `domain/recipes` (`recipe_draft`, `check_ingredient`, `Composition`, `parts`, `fraction_of`) |
| Food log rules (entry draft, entry parts, meal and day totals, steppers of the entry form) | `domain/food_log` |
| What a food id contains (nutrients per 100 g or a recipe composition), many ids at once | `services/foods.sources` (through `storage/foods.by_ids`, `storage/recipes.compositions`) |
| Recipe and ingredient queries | `storage/recipes` |
| Food entry, recent foods and completed-day queries | `storage/food_log` |
| Recipe operations | `services/recipes` |
| Food log operations; the day view and range totals read by N4, E1, G1; entry commit used by A1 | `services/food_log` (`day`, `day_totals`, `add_entries`; `add_entries_in` on a caller's connection, refusal `EntriesRefusedError`) |
| Alias and portion writes on a caller's connection (one transaction with the entries, A1) | `services/foods.add_alias_in`, `add_portion_in`, `update_portion_in` |
| Food log and recipe routes; the day view's panel list | `web/routes/food_log` (`day_panels`, adds the `food_log_plan.html` panel when a plan is active), `web/routes/recipes` |
| Local date typed in a form (optional or `required=`; the one date field parser) | `domain/catalog.date_input` (over `timestamps.parse_day`) |
| Nutrition plan rules (draft, plausible ranges, overlapping periods, the plan judging a day: default first then latest start, the plans of a day, successor close, next default after a delete, target judgement: target, cap, minimum, progress bar step) | `domain/nutrition_plans` (`plan_draft`, `overlapping`, `plan_on`, `plans_on`, `successor_of`, `next_default`, `judge`, `bar`; D-150 to D-152, D-213 to D-217) |
| Exclusion rules (kind check, draft, term matching, match of a food: refused before limited) | `domain/exclusions` (`exclusion_kind`, `exclusion_draft`, `term_matches`, `match`; D-153) |
| Nutrition plan queries; row ↔ `Nutrients` | `storage/nutrition_plans` |
| Exclusion queries | `storage/exclusions` |
| Nutrition plan operations; the shown and judging plans of a day with the judgement (read by the day view, E1, G1) | `services/nutrition_plans` (`day_plan`, `active_on`, `plans_between`, `set_default`, `delete_preview`) |
| The plan shown on the day view (query or current URL), its fragment (N5, D-216) | `web/routes/food_log` (`shown_plan_id`, `show_plan`) |
| Whether foods are excluded (the one reader; never blocks a log) | `services/exclusions.matches` |
| Plan and exclusion routes | `web/routes/nutrition_plans` (`/plans`), `web/routes/exclusions` (`/exclusions`) |
| Energy rules: exercise setting and category default METs, basal (Katch-McArdle, Mifflin-St Jeor), exercise durations in a session, gross and net kcal, measured override draft, day expenditure, target and balance (D-170 to D-175) | `domain/energy` (`energy_setting_draft`, `basal`, `session_energy`, `day_energy`, `target_of` (the one base + exercise net), `balance`; `round_kcal`, `met_text` are the one rounding and MET text) |
| Age at a date | `domain/profile.age_on` |
| Body value as of a day (trend or raw, B1 rule) | `domain/body.value_on` (`services/body.DailySeries.on`) |
| Sessions of a date range; measured kcal write | `storage/sessions.sessions_between`, `set_measured_energy` |
| Energy of a day, a day range (read by G1) or a session; measured kcal save | `services/energy` (`days_energy`, `day_energy`, `session_block`, `session_energy`, `save_measured_energy`) |
| Energy texts (formula, method, origin, session lines, balance) | `web/display.Display.energy_formula`, `energy_method`, `exercise_energy_text`, `session_energy_origin`, `session_row_text`, `kcal` |
| Energy panel of the day; session energy section and override route | `web/routes/food_log.day_panels` (`food_log_energy.html`), `web/routes/sessions` (`PATCH /seances/{id}/energie`, `session_energy.html`) |
| Meal, precision, servings, day title, partial-total text | `web/display.Display.meal`, `precision`, `servings`, `day_title`, `amount` |
| One year of simulated food log for performance tests | `tests/support/food_log.py` |
| Nutrient columns of a table | `storage/schema.nutrient_columns` |
| Food, alias, portion queries; row ↔ `Nutrients` | `storage/foods` |
| Food, alias, portion and food-search operations (recipes found by search, `recent`) | `services/foods` |
| Food routes | `web/routes/foods` |
| CIQUAL constituent mapping, value reading and rounding, upsert plan | `domain/ciqual` (`CONSTITUENTS`, `amount`, `foods_of`, `plan`, `release_date`) |
| Locating and reading the CIQUAL XML files | `storage/ciqual` |
| CIQUAL rows of the food table (read by code, bulk insert, bulk update) | `storage/foods` (`ciqual_foods`, `insert_ciqual`, `update_ciqual`) |
| CIQUAL import operation | `services/ciqual` (`read_release`, `import_release`) |
| CIQUAL import from the CLI | `cli` (`food import-ciqual`) |
| Personal copy of a CIQUAL food | `domain/foods.check_copyable`, `services/foods.copy_form` / `create_copy`, `web/routes/foods` (`/aliments/{id}/copie`) |
| Nutrient value and food state text | `web/display.Display.nutrient`, `food_state` |
| Session logging rules: start plan, plan order and current item, set prefill, steppers, set and settings validation | `domain/sessions` |
| Records (⭐) and volume, computed from set facts (the only place; counted set types `RECORD_TYPES`, read by storage) | `domain/indicators` |
| e1RM, RM table and formula, records by category, chart series, pace / speed / density, sessions per week (computed from facts, D-068 to D-070) | `domain/indicators` |
| RM entry and formula form rules, month grouping of keyset lists (history, body measurements) | `domain/progress` |
| Reorder a list by « Monter » / « Descendre » (fields, templates, slots, options) | `domain/ordering.moved` + `storage/positions.set_positions` |
| Position of a row appended at the end of an ordered list (fields, templates, slots, options) | `storage/positions.next_position` |
| Variable queries | `storage/variables` |
| Exercise, field and alias queries | `storage/exercises` |
| Per-user settings (`app_setting`; `get`, `get_many`, `put`, `delete`) | `storage/app_settings` |
| Profile rules (height, birth date, sex, activity factor; D-102) | `domain/profile` |
| Profile operations (the only reader / writer of the `profile.*` settings) | `services/profile` |
| Settings page and its routes (profile, 1RM formula, export links) | `web/routes/settings` |
| Goal rules (draft, exercise eligibility, status, grouping; D-103) | `domain/goals` |
| Goal queries (soft delete, one goal or the live list with the exercise) | `storage/goals` |
| Core quantities each exercise records (decides the performance metrics it allows) | `storage/exercises.core_quantities` |
| Goal operations (page, form choices, create, edit, status, delete) | `services/goals` |
| Goal routes (list, chooser, form, status, delete) | `web/routes/goals` |
| Goal target, title, subject, status; metric label, family, comparator and target hint texts | `web/display.Display.goal_target`, `goal_title`, `goal_subject`, `goal_status`, `metric_label`, `family`, `comparator`, `target_hint` |
| Body measurement rules: draft, daily mean, trend EMA, display-step rounding `rounded_to_step`, steppers `stepped_value` / `step_text`, lean mass, `composition`, goal `coherence` (B1, D-110 to D-113) | `domain/body` |
| A required ISO date not after today in a form | `domain/catalog.date_input` |
| Integer division rounded half up | `domain/indicators.rounded_ratio` |
| Body measurement schema (`body_measurement`, revision `0003`) | `storage/schema.body_measurement`, `storage/migrations/versions/0003_body_measurement.py` |
| Body measurement queries (soft delete, latest per metric, keyset page) | `storage/body` |
| Active goals of given metrics, in goal order | `services/goals.active_goals` (`active_goals_in` on a caller's connection) |
| Body operations (page, quick form, create, edit, delete, list, chart data) | `services/body` |
| Body routes (page, stepper, list, form, delete, chart JSON) | `web/routes/body` |
| Derived values (lean mass, trend) at their display step; coherence reason text; lean-mass formula text | `web/display.Display.mass`, `derived_metric_value`, `derived_cell`, `coherence_text`, `lean_formula` |
| Goal current value, gap, nutrition adherence (`on_target`, `adherence`), body / 1RM / pace / distance progress (G1, D-180, D-183) | `domain/goal_progress` |
| 7 700 kcal/kg rule, reliability (complete days of the last 14), rate (`Rate.rounded_kcal_per_day`), ETA range (`Eta.weeks_min` / `weeks_max`) (G1, D-181, D-182) | `domain/forecast` |
| Best qualifying pace set (distance at least the minimum), longest set | `domain/indicators.best_pace_set`, `longest_set` |
| Goal progress, goals overview, goal page data, home summary (one read snapshot, batched window reads; D-184) | `services/goal_progress` |
| Food totals of a range on a caller's connection | `services/food_log.day_totals_in` |
| Formula, history and RM rows on a caller's connection | `services/progress.formula_in`, `history_in`, `rm_rows_in` |
| Live goals, one goal, goal detail on a caller's connection | `services/goals.live_goals_in`, `goal_in`, `detail_in` |
| Goal progress, ETA, reliability, adherence texts (G1) | `web/display.Display.goal_current`, `goal_gap`, `progress_basis`, `eta_text`, `eta_how`, `rate_text`, `reliability`, `adherence_text` |
| Core quantity keys of a problem as words (`needs` parameter) | `web/display.needs_text` (through `web/forms.problem_text`) |
| An id from a request within the database integer range (path, body), else 404 | `web/forms.RowId`, `row_id`, `select_id` (text from a select or button) |
| Unique-constraint guard of a write (savepoint) | `storage/db.guarded_write` |
| Unknown or foreign row | `domain/errors.NotFoundError` |
| Template, slot and menu-option queries | `storage/templates` |
| Template operations (templates, slots, menus, targets) | `services/templates` |
| Session, row, set and setting queries; last performance, last settings, record history, recent exercises; history pages, session dates, exercises with history, session soft delete (L5) | `storage/sessions` |
| Measured RM queries (`rm_measured`) | `storage/rm` |
| Session logging operations (start, plan, pick, sets, settings, close, summary); closed-session corrections and session delete (L5) | `services/sessions` |
| Number of exercises with a live set in a closed session (« Exercices » total) | `services/sessions.SummaryView.exercise_count` |
| History operations (pages by month, sessions per week) | `services/history` |
| Progress operations (progress page, chart data, RM entries, 1RM formula setting) | `services/progress` |
| One year of simulated history for performance tests | `tests/support/history.py` |
| Live slots of a template (template pages and sessions) | `services/templates.slots_for_session` |
| Fields of an exercise with kind and parameters (exercise page and session forms) | `services/exercises.field_views` |
| Exercises grouped by movement pattern for selects | `services/templates.exercise_groups` |
| Variable operations | `services/variables` |
| Exercise, field, alias and search operations | `services/exercises` |
| Device and pairing-code queries | `storage/devices` |
| Device operations (add, list, revoke, pair, authenticate) | `services/devices` |
| Open the database only when it is at the head revision (CLI) | `cli._open_current_database` |
| Snapshot naming, ordering, due-ness, retention | `domain/backups` |
| Take, list and prune database snapshots | `storage/backup` |
| Copy a database into a new single file by `VACUUM INTO` (snapshot, restore staging) | `storage/backup._vacuum_copy` |
| Integrity of a rollback-journal copy, read-only (snapshot, staged restore) | `storage/backup.check_copy` |
| Revision of a database file without opening it read-write; order of a revision against the shipped ones | `storage/migrate.revision_of_file`, `revision_order`, `known_revisions` |
| Refuse a revision this version does not ship (database or snapshot; unknown revision refused before any write) and tell whether an upgrade is pending | `storage/migrate.check_known`, `pending` |
| Restore a snapshot as the database (stage a single-file copy of the snapshot set, check, keep the current aside, swap) | `storage/backup.restore_snapshot` (through `services/backups.restore`) |
| Name of a database kept aside by a restore; SQLite side-file suffixes | `domain/backups.aside_name`, `SIDE_SUFFIXES`, `SNAPSHOT_SIDE_SUFFIXES` (the ones a restore copies with a snapshot) |
| Refuse while a server runs on the data folder (supervisor lock, port probe) | `ops/restore.server_stopped` |
| Upgrade the database to the head and print the revision (the `upkeep migrate` step, reused for a restored older snapshot) | `cli._upgrade` |
| Ship a temporary extra revision in a test (older-revision paths) | `tests/support/migrations.with_extra_revision` |
| Exercises and templates for a test database (fixtures `tests/fixtures/catalog/`) | `tests/support/catalog.build_catalog` |
| Backup operation (snapshot then prune, or only when due) | `services/backups` |
| Export format (JSON document, CSV zip, file names, format version; D-072, D-073) | `domain/export` |
| What an export holds (tables, columns, secret columns excluded) and the database dump | `storage/export` (`exported_columns`, `dump`, `SECRET_COLUMNS`) |
| Export operation (one consistent read, JSON or CSV bytes, file name, media type) | `services/export.export` |
| Export to a new file from the CLI (never overwrites) | `cli.run_export` |
| Export download from the settings page | `web/routes/progress.export_data` (`GET /api/export`) |
| A database with a row in every table; test readers of an export (JSON loader, CSV parser) | `tests/support/populated.py`, `tests/support/export_loader.py` |
| Daily backup in the server | `web/scheduler` |
| Build the web app | `web/app.create_app` |
| HTTP request checks and security headers | `web/security.SecurityMiddleware` |
| Request authentication by device and the device cookie | `web/auth` |
| User id of the paired device in a route | `web/auth.device_user` |
| User-facing strings | `web/locale.Catalog` (`web/locales/fr.json`) |
| Render a page or fragment | `web/rendering.render` |
| Values in display units in pages (number + unit text) | `web/display.Display` (`show` in templates) |
| Text of an indicative target (« 4 × 6–8 ») | `web/display.Display.target` |
| Text of a set, local time / date of a session, volume meta (L4) | `web/display.Display.set_text`, `local_time`, `local_date`, `volume` |
| Short date, weekday, month name, one-decimal number (L5) | `web/display.Display.short_date`, `weekday`, `month`, `decimal1` |
| Set rows and their edit forms (open block, closed detail, last performance) | `web/templates/_set_list.html` |
| « Oui » / « Non » of a `bool` value; chip values of a discrete, `bool` or `enum` field | `web/display.Display.yes_no` (`BOOL_KEYS`), `Display.choices` |
| Focus after a « Monter » / « Descendre » move, and its JSON body | `web/forms.move_focus`, `web/forms.MoveBody` |
| Word of a core quantity (quantity → string key) | `web/display.QUANTITY_KEYS` (`show.quantity` in templates) |
| Refused catalog input → messages per input | `web/forms.form_errors` |
| Show a failed htmx request (« Non enregistré, réessayer », focus back) | `web/static/js/request-errors.js` + `web/templates/_form_status.html` |
| Draw a progress chart from its JSON (no text, no rule, no conversion) | `web/static/js/progress-chart.js` (Chart.js vendored) |
| Chart JSON shape (labels, display numbers, French labels), shared by progress and body | `web/charts.chart_json` |
| Computed values, table cells, formula names, series labels, RM origin text (L5) | `web/display.Display.rate`, `cell`, `formula`, `series_label`, `rm_origin` |
| Today's local date in a route | `web/routes/history.local_today` (through `domain/sessions.local_start`) |
| HTTP error → error page or JSON code; « Réessayer » link of a 5xx page (path and query kept) | `web/errors` (`_retry_path`) |
| Check a commit message | `tools/check_commit_message.problems` |
| Block secrets, protected folders, commits and pushes on `main` (Claude Code) | `.claude/hooks/guard_paths.py` |
| Format and lint-fix an edited file (Claude Code) | `.claude/hooks/format.py` |
| Isolate tests from the real home, secret files and the network (D-043) | `tests/isolation.py` (wired in `tests/conftest.py`) |

## Configuration

Settings live in a YAML settings file (D-044), given to every command by `--config PATH` (default `config.yaml` in the current folder, git-ignored): `server:` host, port, public host name, `https: false` in V1 (D-013); `storage: data_dir` (relative to the settings file's folder); `backup: retention_days`; `calendar: time_zone` (IANA name, default `Europe/Brussels`, checked at load through `zoneinfo`, which the `tzdata` dependency guarantees on uv's Python and on DSM; `Settings.calendar.tz` is passed to the session services, D-065). The committed `config.example.yaml` documents every key and is the development configuration (`uv run upkeep <command> --config config.example.yaml`, data in `.local/dev-data/`). Secrets go in the `.env` file beside the settings file (git-ignored, template in `.env.example`); the only one is the aiport API key.

Optional `aiport:` section (A1, D-161): `base_url` (http or https, no user info or query), `model` (an aiport model alias), `timeout_seconds` (5–300, default 60), `api_key_secret` (the NAME of the key in the `.env`, default `AIPORT_API_KEY`; the key itself is never in the YAML). Optional keys `stt_profile`, `stt_language` (2–3 letters, default `fr`) and `stt_timeout_seconds` (10–900, default 180) select the speech-to-text profile, language and timeout of the audio session (A2b). Since A2a the connection can also be edited in the app (`/reglages/aiport`): a stored `aiport_connection` row replaces the section as a whole, only its key falls back to the `.env` key when the stored key is empty and the stored URL has the same origin (scheme, host, port) as the file's URL, else AI stays off (D-201, D-219, `domain/ai_connection.effective` and `usable_key`); `cli.serve` passes an `AiGateway` built on the file's connection, so features appear and disappear on save without a restart. Without the section and without a stored row, `Settings.aiport` is `None`, the gateway builds no adapter and text meal parsing is absent (404, no link). With the section but no key in the `.env`, loading fails naming the key, never its value. `config.load_settings` reads both once, in `cli.py`, and the frozen `Settings` are passed down explicitly; no other layer reads the environment or these files. A missing or invalid file is an error, never a silent default.

YAML reading (D-081, D-090): the file is decoded as UTF-8 first (a BOM is tolerated; anything else, UTF-16 included, is refused as « not UTF-8 »), then parsed by PyYAML `safe_load` through a loader that refuses duplicate keys. An empty file or a top level that is not a mapping is refused; a non-string or unhashable key is refused and reported, never a crash. The optional sections `backup` and `calendar` may be present and empty (read as empty, defaults apply); `server` and `storage` are required. Write booleans as `true` / `false`.
