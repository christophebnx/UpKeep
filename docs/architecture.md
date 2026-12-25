# Architecture

How the system is built. Why it is built that way: `docs/decisions.md`. Design notes of each change: `docs/architecture/`.

## Overview

Upkeep, a training, body and nutrition tracker (D-080), is one FastAPI server and one SQLite database on the same host (Synology NAS, or an Infomaniak Jelastic Linux node, D-076), used from Safari on the iPhone and from a desktop browser (D-015, D-024). The database starts empty: no seed data (D-083). Scope and order of the build: `docs/release-2.0.0-brief.md` (1.0.0, training only: `docs/release-1.0.0-brief.md`) and `docs/roadmap.md`.

```
browser (iPhone / desktop)
   │  HTML pages; htmx requests sent as JSON (one multipart upload, POST /memo-vocal), answered with HTML fragments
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
- **Every request**: security checks (`Host`, `Origin`, JSON-only, body size; the one multipart exception is `POST /memo-vocal`, D-290) → device cookie (`web/auth`; unpaired: navigation `303` to `/appairage`, otherwise `401 not_paired`). Only `/appairage` and `/static/` are public (D-049).
- **Page**: GET → route → service reads → Jinja2 page with strings from `locales/fr.json`.
- **Action** (e.g. confirm a set): htmx POST/PATCH with a JSON body → Pydantic validation → service (one transaction, domain rules) → HTML fragment swapped in place; a refused user input re-renders the form with `200` (D-050).
- **Session logging**: home (`GET /`) resumes the open session or starts one (`POST /seances` → `HX-Redirect`) → session page (`GET /seances/{id}`, whole state read from the database) → « − » / « + » are GETs re-rendering the set form (no write) → ✓ (`POST /seances/{id}/series`) writes the set and missing settings in one transaction, then returns the block with ⭐ and the next prefill, both recomputed from stored facts → close (`POST …/cloture`) → summary. Rules: `domain/sessions`, `domain/indicators`; design note `docs/architecture/2026-11-03-l4-session-logging.md` (D-061 to D-066).
- **History**: `GET /historique` (sessions per week, then month groups of 20 sessions by keyset, « Plus anciennes » appends the next page) → a closed `GET /seances/{id}` is the detail: sets and settings corrected through the L4 paths with `require_open=False`, answer the exercise section and the totals out of band; `DELETE /seances/{id}` sets `session.deleted_at` only, every reader filters it out (D-067, D-070).
- **Progress**: `GET /progression` (exercises with history) → `GET /progression/{id}` (last performance, RM table for strength, chart caption and data table, records) → `progress-chart.js` fetches `GET /api/progression/{id}` (display numbers and French labels from the server) and draws it with vendored Chart.js; `POST /rm/{id}` and `DELETE /rm/mesures/{id}` re-render the RM section; `PATCH /reglages` stores the 1RM formula (`app_setting` `rm.formula`). Every indicator is recomputed from stored facts on each request (D-068, D-069). Design note `docs/architecture/2026-11-03-l5-tracking.md`. P1: the page also shows one evolution series (`?serie=`), drawn from `GET /api/progression/{id}/seances`.
- **Goals** (C1): `GET /objectifs` (goals by family, active then reached / abandoned) → `GET /objectifs/nouveau` (choose a metric of `domain/metrics`, then `?metrique=` the form) → `POST /objectifs` (`HX-Redirect`) → `GET` / `PATCH /objectifs/{id}` (edit; the metric never changes), `PATCH …/statut` (reached, abandoned, reopened), `DELETE` (soft). A performance goal's exercise must record what the metric needs (`storage/exercises.core_quantities`). G1: the list, the goal page (`goal_progress.goal_page`) and `GET /` read progress through `services/goal_progress` in one snapshot; the « Progression » section is also swapped out of band after an edit or a status change. Current values, gaps, ETA (7 700 kcal/kg, ± 25 %) and adherence are computed on each read, never stored. Design note `docs/architecture/2026-12-16-g1-goal-progress.md` (D-180 to D-185).
- **Body** (B1): `GET /corps` (quick weight form prefilled with the last weight, latest values with trend and provenance, composition, goal coherence, chart) → « − » / « + » are `GET /corps/saisie` (no write) → `POST /corps/mesures` writes one reading (`HX-Redirect` to `/corps`, so the page and the chart are re-read) → `GET /corps/mesures` (list by date, keyset pages grouped by month, metric filter), `GET /corps/mesures/nouvelle` (full form), `GET` / `PATCH /corps/mesures/{id}` (the metric never changes), `DELETE` (soft) → `progress-chart.js` fetches `GET /api/corps/graphique` (weight and body fat: readings as points, trend as a line). Trend, lean mass and coherence are computed on each read from the stored readings, never stored (D-085, D-110 to D-113). Design note `docs/architecture/2026-12-16-b1-body.md`.
- **Foods** (N1): `GET /aliments` (personal foods by name, or ranked results for `?q=`; `?archives=1` lists active and archived) → `GET /aliments/recherche?q=` (results fragment) → `GET /aliments/nouveau` → `POST /aliments` (`HX-Redirect`) → `GET` / `PATCH /aliments/{id}` (a CIQUAL or archived food is not editable), `POST` / `DELETE …/archive`, aliases `…/alias`, portions `…/portions` (soft delete). Per-100 g nutrients are integers, `NULL` is unknown. Design note `docs/architecture/2026-12-16-n1-food-reference.md` (D-120 to D-124).
- **Food log and recipes** (N3): `GET /nutrition[/{date}]` (the day in four meals, totals per meal and per day, « partiel » when a nutrient is unknown) → `GET …/ajout`, `…/recherche`, `…/saisie` (panel, search with recent foods, quantity form; no write) → `POST /nutrition/{date}/entrees` (one portion chip = one tap), `PATCH` / `DELETE /nutrition/entrees/{id}` (soft), `POST` / `DELETE …/complet`; N5 quick entries (a meal by its overall nutrients, stored in `quick_entry`, counted in the same totals): `GET …/rapide` (form, no write), `POST …/rapides`, `PATCH` / `DELETE /nutrition/rapides/{id}` (soft); each write answers the meal section, the day panels and `#annonce`. `GET /recettes`, `/recettes/{id}`: a recipe is a `food` row with a `recipe` row and ingredients; its nutrients are computed from the ingredients on every read (exact fraction through `domain/foods.amounts`), so a recipe edit changes past days (D-140, D-141). Totals are never stored (D-145); `services/food_log.day`, `day_totals` and `add_entries` are what N4, E1, G1 and A1 reuse. Design note `docs/architecture/2026-12-16-n3-recipes-and-food-log.md` (D-140 to D-146).
- **Nutrition plans and exclusions** (N4): `GET /plans` (plans by period, the one active today first) → `GET /plans/nouveau` (`?debut=`) → `POST /plans` (`HX-Redirect`; a plan starting after the start of an open-ended one closes it the day before, in the same transaction; other overlaps are refused) → `GET` / `PATCH /plans/{id}`, `DELETE` (soft after a confirmation step). The plan's targets are the nutrition goals (D-151); the day view's plan panel judges the eaten totals against the plan active on that day (remaining, over, cap, minimum), recomputed on every read. `GET /exclusions` (+ `/recherche`), `POST` / `PATCH` / `DELETE`: a food or a term, kind refused or limited; a logged or about-to-be-logged excluded food shows a warning and is never blocked (D-153). Design note `docs/architecture/2026-12-16-n4-nutrition-plans.md` (D-150 to D-154).
- **Portion counts** (N6): in the day log quantity form and the recipe ingredient form, a checked portion chip shows a count stepper (step 0,5) and the grams it makes; « Au poids » switches to grams. `GET …/saisie` (day) and `GET /recettes/{id}/ingredients/saisie` re-render the form without writing; `POST` / `PATCH` carry `portion_id` and `count`. `domain/foods.resolve_quantity` turns a count into grams once at write time (the stored fact, D-311); `food_entry.portion_count` and `recipe_item.portion_id` / `portion_count` (revision 0012) keep the count for display and editing.
- **Macros** (N7): `GET /macros[/{date}]` (the day: each macro eaten against its target, energy target raised by the day's exercise) and `GET /macros/semaine[/{date}]` (Monday to Sunday, one chart per macro, the week total against the sum of the counted days' targets; first « Bilan de la semaine », the daily energy gap to target and its running sum, N11, from `GET /api/macros/semaine/{monday}/bilan`; then « Avancement de la semaine », the share of the whole week's plan already eaten, N12, from `GET /api/macros/semaine/{monday}/avancement`) → `progress-chart.js` fetches `GET /api/macros/jour/{date}` or `/api/macros/semaine/{monday}?nutriment=`. Every number is read through `services/nutrition_days` (D-331), as the day view's plan panel (D-320).
- **Journal periods** (N10): `GET /nutrition/semaine[/{date}]` and `/nutrition/mois[/{YYYY-MM}]` render `services/macros.week_macros` / `month_macros` (one `nutrition_days_in` read, same totals as the Macros week) with a day / week / month switch under the h1; read only.
- **Logged energy balance** (N8): the page of a weight or body-fat goal adds « Bilan énergétique »: `services/goal_progress.goal_balance` reads the goal's days through `nutrition_days`, counts the complete days with `domain/forecast.day_reason`, sums their balance and converts it at 7 700 kcal/kg next to the measured trend; `progress-chart.js` fetches `GET /api/objectifs/{id}/bilan`. A status change re-renders the section out of band and the chart is drawn again (D-321).
- **aiport settings** (A2): `GET /reglages/aiport` (form: URL, model alias, API key as a write-only field, dictation profile and language, timeout) → `PATCH /reglages/aiport` (saved or refused `200`, nothing written on a refusal) → `POST /reglages/aiport/verification` (« Tester la connexion » on the saved settings: `GET /api/models` for the alias, `GET /api/stt/profiles` for the profile; no paid run). Effective settings = database value field by field, else the `aiport:` file section, else the `.env` key; `services/aiport_settings.AiportRuntime` caches them per user and rebuilds the adapter only when they change, so a save takes effect without a restart. The key is stored in `aiport_setting.api_key`, never rendered, logged or exported (`SECRET_COLUMNS`), but present in snapshot backups. Design note `docs/architecture/2026-12-19-a2-aiport-settings.md` (D-270 to D-275).
- **AI ingestion** (A1, only when aiport is configured, from the file or the settings page): `GET /repas-texte` (capture: text, day, meal) → `POST /repas-texte` stores the raw input `pending`, calls aiport through `LlmPort` (outside any database transaction), validates the JSON answer (one retry if invalid) and stores `parsed` or `failed`, then `HX-Redirect` to `GET /repas-texte/{id}`. The draft is recomputed on every read from the stored parse and the user's foods, aliases and portions (`domain/meal_resolution`); picks, steppers and portion chips are GETs that write nothing; nutrients come only from the reference, an unknown item is searched or estimated on demand (`low` confidence, `llm_estimate`). `POST …/validation` writes the entries, the remembered aliases and portions and the `committed` status in one transaction. Without usable aiport settings (URL, model and key) every route is 404 and the day view is unchanged. Design note `docs/architecture/2026-12-16-a1-text-meal-parsing.md` (D-160 to D-167).
- **Session report dictation** (V1, same aiport condition): the user dictates with the keyboard microphone into a textarea (no audio, D-210). `GET /seance-texte` (capture) → `POST /seance-texte` stores the raw input (`subject session`) through `services/ai_inputs` and parses it with the shared retry, then `HX-Redirect` to `GET /seance-texte/{id}`. The draft (`domain/report_resolution`) is recomputed on each read; picks and steppers are GETs that write nothing. `POST …/validation` writes the included sets through `services/sessions.record_set_in` into the open session or a new session on the chosen day, the remembered aliases and the `committed` status with `session_id`, in one transaction. Records, e1RM and energy are computed on read. Entry points « Dicter une séance » (home) and « Dicter des séries » (open session) only when `ai_enabled`. Design note `docs/architecture/2026-12-17-v1-voice-dictation.md` (D-210 to D-218).
- **Settings** (C1): `GET /reglages` (Profil, 1RM formula, Données, aiport) → `PATCH /reglages/profil` (saved with a button, an emptied field is cleared), `PATCH /reglages` (formula, on change), plain links to `GET /api/export`. A2: `GET` / `PATCH /reglages/aiport` stores the aiport connection in `aiport_setting` (key write-only), `POST /reglages/aiport/verification` checks it; `services/aiport_settings.AiportRuntime` gives the effective settings and adapters per request, no restart (D-270 to D-275).
- **Past session** (L7): `GET /seance-passee` (date, start, optional end, place, template) → `POST /seance-passee` creates the session closed at those times → the session page in past mode (`?saisie=1`, sets completed at the start), « Terminer la saisie » keeps the times (D-280 to D-286).
- **Voice memo** (S1, when an STT profile is set): on `/repas-texte` and `/seance-texte`, choosing an audio file posts it multipart to `POST /memo-vocal` (the one non-JSON write, D-290) → `services/voice_memo.transcribe` checks it against aiport's limits and forwards it to `POST /api/stt/transcriptions` → the transcription is appended to the text field; the audio is never stored or logged (D-290 to D-295).
- **Pairing**: `upkeep device add NAME` prints a one-time code → the browser posts it to `/appairage` → hashed token stored, `upkeep_device` cookie set (D-040, D-049).
- **Operations**: `upkeep migrate` (upgrade only, no seed data; an unknown revision is refused before any snapshot or write, D-082, D-083), `upkeep backup`, `upkeep export` (JSON or CSV to a new file, one read transaction; the same bytes as the « Réglages » download `GET /api/export`, D-074), `upkeep restore` (server stopped: supervisor lock and port probe; the current database kept aside, an older snapshot migrated, D-075), `upkeep device …`, `upkeep serve` (CLI calls the same services and storage); `upkeep supervise` runs `upkeep serve` as a child; `upkeep update` pulls `main`, syncs, migrates in a new process, then sends SIGHUP to the supervisor, which re-executes itself (D-051, D-052); on Jelastic, systemd runs `upkeep serve` instead of `upkeep supervise` (D-076). The export is `format_version` 2; `read_json` reads 1 and 2 (D-190). `install.sh` (repository root, bash, tested with stubbed tools) installs on macOS or Linux: uv, clone, `uv sync`, settings, `migrate`, optional CIQUAL import (`UPKEEP_CIQUAL_FILE`), optional start-at-boot (`--service`: systemd user unit running `upkeep serve`, or launchd agent `dev.upkeep` running `upkeep supervise`) and pairing (`--pair NAME`); it never overwrites settings, data or a service file (D-192 to D-196). Install guides: `docs/deployment/mac.md`, `docs/deployment/nas.md`, `docs/deployment/jelastic.md`; moving between them: `docs/deployment/migration.md`.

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
| Time zone of session local dates and times | `config.Settings.calendar` (`calendar: time_zone`, D-065, D-081) |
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
| Canonical integers ↔ display and input text (thousands grouping `grouped` with U+202F and its reading back `ungrouped`, D-200; kg, whole grams `GRAMS`, km / m, m:ss; compact target durations; pace, speed, density, chart numbers `chart_number`, duration tick steps `chart_duration_step`, data-table numbers `column_number`, L5; both numbers take a `decimal` scale, P1) | `domain/units` |
| Catalog rules (variables, exercises, fields, aliases) | `domain/catalog` |
| Movement pattern and equipment of an exercise in their first-seen spelling | `domain/catalog.with_known_spellings` |
| At least one measure per exercise (field removal, variable delete or scope change) | `domain/catalog.check_measures`, `check_linked_measures` |
| Name uniqueness after normalisation (exercises, templates; error code as a parameter) | `domain/catalog.check_name` |
| Template, menu, target and slot / option limit rules | `domain/templates` |
| Fuzzy ranking of exercises and foods; tier scores (`ranked`, one ranking, `rank` built on it); a candidate set normalised once (`prepare`, `Prepared`, for speed) | `domain/search` |
| Strict AI answer reading (one fence stripped, `AnswerError`), retry request, schema text, name match confidence (`match_name`), draft states, alias to offer, row key pattern, exact decimal of a model float (V1, D-211; moved out of A1); the capture text rule `captured_text` and `TEXT_MAX` (R3) | `domain/ai_answer` |
| Meal extraction and estimate schemas, prompts and their versions (A1, D-163) | `domain/meal_text` (on `ai_answer`) |
| Resolution of parsed items (food, quantity, state), corrections to remember, commit plan (A1, D-163, D-164) | `domain/meal_resolution` (`match_food` calls `ai_answer.match_name`) |
| Session report schema, prompt `session-v1`, capture rules (V1, D-212) | `domain/session_report` |
| Report resolution: exercise match, quantities → measure fields, states, commit plan (V1, D-213, D-214) | `domain/report_resolution` |
| 12:00 local of a day as UTC (a reported past session, D-216) | `domain/sessions.noon_on` |
| Readable text of a quantity in grams or servings | `domain/food_log.readable_quantity` |
| aiport file defaults and the API key reference (`aiport:` section, key read from the `.env`, optional; `as_defaults()`) | `config.AiportSettings` (`Settings.aiport`) |
| aiport settings rules: URL, alias, timeout range, `AiportConfig`, `effective` (database over file, field by field), `aiport_draft`, `check_outcome` / `profile_outcome` | `domain/aiport_settings` |
| aiport settings row queries (`aiport_setting`, one per user) | `storage/aiport_settings` |
| Effective aiport settings per user (cached), adapter per effective config, settings page data, save, connection check | `services/aiport_settings.AiportRuntime` |
| The AI port (messages, answer, error codes) | `services/llm` (`LlmPort`, `LlmMessage`, `LlmAnswer`, `LlmError`) |
| The speech-to-text port, its profile limits, transcript and transcription-only error codes (`AiportPort` = LLM + STT) | `services/stt` (`SttPort.transcribe`, `SttProfiles`, `Transcript`, `STT_ERROR_CODES`) |
| The HTTP calls to aiport (`POST /api/runs`, `GET /api/models`, `GET /api/stt/profiles`, `POST /api/stt/transcriptions` multipart) and their error mapping; the only importer of httpx | `services/aiport.AiportClient` (`from_config`) |
| Audio upload rules: media type and aliases, size bound, `accept` value, text merge (S1, D-293) | `domain/stt` |
| Transcription of a voice memo: checks, aiport call, nothing stored (S1, D-293) | `services/voice_memo` (`transcribe`, `limits`) |
| STT profile and limits of the user's effective config, cached per user, dropped by `save` or a limits-related failure | `services/aiport_settings.AiportRuntime.stt_limits` / `forget_stt_limits` |
| In-memory multipart parsing of the upload, no temporary file (D-291) | `web/uploads` (`read_voice_memo`) |
| Voice memo route (`POST /memo-vocal`, 404 without an STT profile) | `web/routes/voice_memo` |
| The one exception to JSON-only non-GET requests: exact path `/memo-vocal`, multipart, `HX-Request`, own cap (D-290) | `web/security` (`UPLOAD_PATH`, `MAX_UPLOAD_BYTES`) |
| aiport settings routes (not gated by `require_llm`) | `web/routes/aiport_settings` |
| Raw input queries, filtered by subject (`meal`, `session`; pending, parsed, failed, committed; `session_id` link) | `storage/raw_inputs` |
| Raw input life cycle for any subject: store, `ask` with one retry, outcome, reprocess, discard, `live` by subject, skippable correction, commit precondition `check_committable` (V1, D-211; R3) | `services/ai_inputs` (`AiInputError`) |
| Text meal operations (submit, reprocess, draft, row, search, estimate, commit, discard) | `services/meal_text` |
| Session report operations (submit, reprocess, draft, search, commit in one transaction) | `services/session_text` |
| One set written on a caller's connection (the body of `confirm_set`); the row of an exercise; a session recorded on a day (`ended_at` given: closed at creation; optional `template_id`); the open session | `services/sessions.record_set_in`, `row_for_exercise_in`, `record_session_in`, `open_session_in` |
| Time of day typed in a form (ASCII `HH:MM`; the one time field parser, L7) | `domain/catalog.time_input` |
| Times of a session logged after the fact (date, start, optional end; every problem at once; `PastTimes`, L7, D-281) | `domain/sessions.past_times` |
| Completion time of a set: now on an open session, the session's start on a closed one (D-283) | `domain/sessions.set_time` (used by `confirm_set` and `session_text._target_session`) |
| A session logged after the fact: inserted closed at creation, a live open session untouched (D-280); the start choices shared with `start_page`; the plan rows shared with `start` | `services/sessions.start_past`, `past_page`, `_start_choices`, `_insert_plan` |
| Past mode: a closed session logged like a live one (`?saisie=1`, header `X-Upkeep-Past`, `past=` keyword of the logging services, D-282) | `services/sessions` (`past=`), `web/routes/sessions._past` |
| Past session form (`/seance-passee`) | `web/routes/session_past`, `session_past.html`, `session_past_form.html`, `_start_choices.html` macro (shared with the home start form) |
| Exercise alias on a caller's connection | `services/exercises.add_alias_in` |
| AI route dependencies (404 without usable aiport settings: `require_llm`; without an STT profile: `require_stt`), the memo form context (`voice_memo`), long htmx timeout, shared form helpers (`text`, `first_message`, `FIELD_MAX`, `CAPTURE_BODY_MAX`) | `web/ai` |
| Text meal routes (404 without aiport) | `web/routes/meal_text` |
| Session report routes (404 without aiport) | `web/routes/session_text` |
| Dictation-friendly textarea (meal and report) | `_fields.html` `dictation_textarea` |
| A fake LLM for tests | `tests/support/fake_llm.py` |
| Food, nutrient, portion rules; nutrients of a quantity (D-124) | `domain/foods` (`food_draft`, `nutrients_draft`, `NutrientLimits`, `check_editable`, `portion_key`, `portion_draft`, `amounts`; exact fractional grams, D-140) |
| Recipe rules; a recipe's composition, yield and the parts of a fraction of it | `domain/recipes` (`recipe_draft`, `check_ingredient`, `Composition`, `parts`, `fraction_of`; `item_quantity`, a thin caller of `foods.resolve_quantity`, N6) |
| Quantity by portion count: the one branch order (count needs a portion and excludes grams; a portion alone is one portion; typed grams keep the portion only when equal), count to grams (`PortionRef`, `Counted`, `resolve_quantity`, `by_portion`, `counted_grams`, D-311 to D-313) | `domain/foods`; `domain/food_log.entry_draft` and `domain/recipes.item_quantity` call it |
| Load a portion of a food for a quantity (live, or the stored one even if removed) | `services/food_log.portion_ref(live=)` |
| Portion chip builders, stored quantity as `Counted`, texts of a portion / count quantity form | `services/food_log` (`portion_chip`, `row_chip`, `stored_chip`, `counted_of`, `quantity_texts`); `services/recipes.add_form` / `item_form` call them |
| Portions by id, soft-deleted included | `storage/foods.portions_any` |
| Quantity fields of a form (stepper, portion chips), shared by the day log and the ingredient form | `web/templates/_quantity_fields.html`; focus kept on the tapped control: `web/forms.tapped_control` |
| Text of a quantity (« 2 × un bol · 400 g ») and of a count (« 1,5 ») | `web/display.Display.entry_quantity`, `Display.count` |
| Portion count columns (`food_entry.portion_count`, `recipe_item.portion_id` / `portion_count`, revision `0012`) | `storage/schema`, `storage/migrations/versions/0012_portion_count.py` |
| One ingredient's quantity form re-render, no write (`GET /recettes/{id}/ingredients/saisie`) | `web/routes/recipes`, `services/recipes.item_form` |
| Food log rules (entry draft, entry parts, quick entry draft and parts (`quick_draft`, `quick_parts`), meal and day totals, steppers of the entry form, incl. the count stepper) | `domain/food_log` |
| What a food id contains (nutrients per 100 g or a recipe composition), many ids at once | `services/foods.sources` (through `storage/foods.by_ids`, `storage/recipes.compositions`) |
| Recipe and ingredient queries | `storage/recipes` |
| Food entry, quick entry, recent foods and completed-day queries | `storage/food_log` |
| Recipe operations | `services/recipes` |
| Food log operations; the day view and range totals read by N4, E1, G1; entry commit used by A1 | `services/food_log` (quick entries counted in `day` / `day_totals`; `add_quick`, `update_quick`, `delete_quick`; `day`, `day_totals`, `add_entries`; `add_entries_in` on a caller's connection, refusal `EntriesRefusedError`) |
| Saved macro set rules (draft, live-name uniqueness, set × count, log draft; D-350 to D-353) | `domain/macro_sets` |
| Saved macro set schema and queries (revision `0013`) | `storage/schema.macro_set`, `storage/macro_sets`, `storage/migrations/versions/0013_macro_set.py` |
| Saved macro set operations (list, create, edit, archive, restore, loggable sets) | `services/macro_sets` |
| Logging a saved set as a quick entry; set count form | `services/food_log` (`log_set`, `set_form`) |
| Saved set routes (`/plats`); set rows of the add panel | `web/routes/macro_sets`; `food_log_results.html`, `food_log_set_form.html` |
| Nutrients scaled to a whole count (`within` limits, `counted` for set × count) | `domain/foods.within`, `domain/foods.counted`; `domain/food_log.whole_nutrients` (shared by `quick_draft` and the set log draft) |
| Count text input read (shared by `by_portion` and the set count) | `domain/foods.count_input` |
| Alias and portion writes on a caller's connection (one transaction with the entries, A1) | `services/foods.add_alias_in`, `add_portion_in`, `update_portion_in` |
| Food log and recipe routes; the day view's panel list | `web/routes/food_log` (`day_panels`, adds the `food_log_plan.html` panel when a plan is active), `web/routes/recipes` |
| Local date typed in a form (optional or `required=`; the one date field parser) | `domain/catalog.date_input` (over `timestamps.parse_day`) |
| Nutrition plan rules (draft, plausible ranges, period overlap, successor closing, plan of a day, target judgement: target, cap, minimum) | `domain/nutrition_plans` (`plan_draft`, `check_no_overlap`, `to_close`, `plan_on`, `judge`; D-150 to D-152) |
| Exclusion rules (kind check, draft, term matching, match of a food: refused before limited) | `domain/exclusions` (`exclusion_kind`, `exclusion_draft`, `term_matches`, `match`; D-153) |
| Nutrition plan queries; row ↔ `Nutrients` | `storage/nutrition_plans` |
| Exclusion queries | `storage/exclusions` |
| Nutrition plan operations; the plans covering a range (read by E1, G1) | `services/nutrition_plans` (`active_on`, `plans_between`) |
| Whether foods are excluded (the one reader; never blocks a log) | `services/exclusions.matches` |
| Plan and exclusion routes | `web/routes/nutrition_plans` (`/plans`), `web/routes/exclusions` (`/exclusions`) |
| Energy rules: exercise setting and category default METs, basal (Katch-McArdle, Mifflin-St Jeor), exercise durations in a session, gross and net kcal, measured override draft, day expenditure, target and balance (D-170 to D-175) | `domain/energy` (`energy_setting_draft`, `basal`, `session_energy`, `day_energy`, `balance`; `round_kcal`, `met_text` are the one rounding and MET text) |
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
| Per-day evolution series of an exercise's counted sets and numeric variables, the chosen series (P1) | `domain/evolution` (`evolution_series`, `chosen`, `SettingFact`) |
| Per-day combination of set values (max or sum per local date) | `domain/indicators.daily` |
| Every stored setting of an exercise's rows across live sessions | `storage/sessions.settings_history` |
| Evolution labels, values, axis and unit texts | `web/display.Display.evolution_*` |
| Evolution chart JSON route (`GET /api/progression/{id}/seances`) | `web/routes/progress` |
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
| Integer division rounded half up; an exact `Fraction` rounded half up (the one such rounding: `energy`, `foods`, `forecast`, `meal_resolution`, `report_resolution`) | `domain/indicators.rounded_ratio`, `domain/indicators.half_up` |
| Body measurement schema (`body_measurement`, revision `0003`) | `storage/schema.body_measurement`, `storage/migrations/versions/0003_body_measurement.py` |
| Body measurement queries (soft delete, latest per metric, keyset page) | `storage/body` |
| Active goals of given metrics, in goal order | `services/goals.active_goals` (`active_goals_in` on a caller's connection) |
| Body operations (page, quick form, create, edit, delete, list, chart data) | `services/body` |
| Body routes (page, stepper, list, form, delete, chart JSON) | `web/routes/body` |
| Derived values (lean mass, trend) at their display step; coherence reason text; lean-mass formula text | `web/display.Display.mass`, `derived_metric_value`, `derived_cell`, `coherence_text`, `lean_formula` |
| Goal current value, gap, nutrition adherence (`on_target`, `adherence`), body / 1RM / pace / distance progress (G1, D-180, D-183) | `domain/goal_progress` |
| 7 700 kcal/kg rule, reliability (complete days of the last 14), rate (`Rate.rounded_kcal_per_day`), ETA range (`Eta.weeks_min` / `weeks_max`) (G1, D-181, D-182) | `domain/forecast` |
| Counted day (complete, intake and expenditure known), its reason, day balance, cumulative logged balance, kcal → estimated fat at 7 700 kcal/kg (N8, D-342, D-343) | `domain/forecast.day_reason`, `day_balance` (also G1's recent rate), `cumulative_balance`, `estimated_fat_g` |
| Measured weight and fat-mass change since a date, its chart series (N8, D-344) | `domain/body.weight_changes`, `fat_mass_changes`, `Change` (`Change.series`) |
| Goal energy balance since the goal started: range, rows, estimate and measured changes (N8, D-340, D-341) | `services/goal_progress.goal_balance` |
| Goal balance section and chart JSON (`GET /api/objectifs/{id}/bilan`) | `web/routes/goals` (`goal_balance.html`) |
| Signed mass and kcal texts, balance summary, uncounted note (N8) | `web/display.Display.signed_mass`, `signed_kcal`, `balance_summary`, `balance_uncounted` |
| Best qualifying pace set (distance at least the minimum), longest set | `domain/indicators.best_pace_set`, `longest_set` |
| Goal progress, goals overview, goal page data, home summary (one read snapshot, batched window reads; D-184) | `services/goal_progress` |
| Each day of a range with totals, energy, plan and judgement, in one read on a caller's connection (N7, G1, the day view panels; D-331, D-320) | `services/nutrition_days.nutrition_days_in`, `nutrition_day` (one day, own read transaction) |
| Macro rules: the four macros, percent of a target, total over the counted days of any period (`period_total`, D-332, D-372), its daily average (`daily_average`), the week of a day (`week_of`), the month calendar (`month_of`, `month_weeks`), the anchor day of a period (`period_anchor`), whether a week fits the calendar (`week_fits`, shared by `services/macros` and `Display.view_switch`), each day's gap to a target and its running sum over the counted days (`running_gaps` / `DayGap`, N11, D-401), eaten against the whole week's plan and the ended days' share (`week_progress` / `WeekProgress`, N12, D-410 to D-412), which days of a week a plan covers (`plan_coverage` / `PlanCoverage`), the gap to maintenance (`running_gaps(reference=MAINTENANCE)`, `maintenance_total`, `week_maintenance`, N13, D-420 to D-427); week start | `domain/macros`; `domain/indicators.monday` |
| Parse and write a local month `YYYY-MM` (N10, D-370) | `domain/timestamps.parse_month`, `month_text` (beside `parse_day`; `domain/progress.month_key` writes through `month_text`) |
| Macro page views (day, week) and the month view of the Journal (`month_macros`, sharing `_period` with `week_macros`, D-375) | `services/macros` |
| Journal week and month pages (`/nutrition/semaine`, `/nutrition/mois`, read only, D-370, D-373, D-374); day / week / month switch; total and daily average summary; basis and exclusion lines | `web/routes/food_log_periods` (included before `food_log.router`); `_food_log_switch.html` (`Display.view_switch`), `_food_log_period_summary.html`, `_macro_basis.html` (shared with `macros_week.html`) |
| Macro routes (day, week, chart JSON; D-330) and menu entry (D-335) | `web/routes/macros`; `web/navigation.MENUS`; week energy balance section and `GET /api/macros/semaine/{monday}/bilan` (`balance_chart`, `_macro_balance.html`, `Display.balance_gap`, N11); week progress section and `GET /api/macros/semaine/{monday}/avancement` (`progress_chart`, `_percent_series` shared with `day_chart`, `_macro_progress.html`, N12) |
| Food totals of a range on a caller's connection | `services/food_log.day_totals_in` |
| Formula, history and RM rows on a caller's connection | `services/progress.formula_in`, `history_in`, `rm_rows_in` |
| Live goals, one goal, goal detail on a caller's connection | `services/goals.live_goals_in`, `goal_in`, `detail_in` |
| Goal progress, ETA, reliability, adherence texts (G1) | `web/display.Display.goal_current`, `goal_gap`, `progress_basis`, `eta_text`, `eta_how`, `rate_text`, `reliability`, `adherence_text` |
| Core quantity keys of a problem as words (`needs` parameter) | `web/display.needs_text` (through `web/forms.problem_text`) |
| An id from a request within the database integer range (path, body), else 404 | `web/forms.RowId`, `row_id`, `select_id` (text from a select or button) |
| A JSON body with one text field per nutrient (foods, plans, N5 quick entries) | `web/forms.nutrient_body` |
| A multi-value JSON field read as a list, a checkbox read as a boolean | `web/forms.as_list`, `web/forms.checked` |
| The failed and pending page of any AI input (meals, session reports, D-211) | `web/templates/_ai_failed.html` |
| Unique-constraint guard of a write (savepoint) | `storage/db.guarded_write` |
| Unknown or foreign row | `domain/errors.NotFoundError` |
| Template, slot and menu-option queries | `storage/templates` |
| Template operations (templates, slots, menus, targets) | `services/templates` |
| Session, row, set and setting queries; last performance, last settings, record history, recent exercises; history pages, session dates, exercises with history, session soft delete (L5) | `storage/sessions` |
| Measured RM queries (`rm_measured`) | `storage/rm` |
| Session logging operations (start, plan, pick, sets, settings, close, summary); closed-session corrections and session delete (L5) | `services/sessions` |
| Number of exercises with a live set in a closed session (« Exercices » total) | `services/sessions.SummaryView.exercise_count` |
| History operations (pages by month, sessions per week) | `services/history` |
| Progress operations (progress page, chart data, evolution data, RM entries, 1RM formula setting) | `services/progress` |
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
| What an export holds (tables, columns, secret columns excluded) and the database dump | `storage/export` (`exported_columns`, `dump`, `SECRET_COLUMNS`: device and pairing hashes, `aiport_setting.api_key`) |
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
| Header menus (the one ordered list of menus and links) and the current menu and link of a path (U2, D-260) | `web/navigation` (`MENUS`, `current`), rendered by `web/templates/_nav.html` |
| Fixed test clock and pairing a test device (`FIXED_NOW`, `pair_device`) | `tests/support/devices.py` (used by `tests/conftest.py`) |
| Values in display units in pages (number + unit text) | `web/display.Display` (`show` in templates) |
| Text of an indicative target (« 4 × 6–8 ») | `web/display.Display.target` |
| An int a template prints directly, grouped (D-200); `int` placeholders of a catalog string are grouped by `web/locale.Catalog.text` | `web/display.Display.number`, `web/locale.Catalog.text` |
| Text of a set, local time / date of a session, volume meta (L4) | `web/display.Display.set_text`, `local_time`, `local_date`, `volume` |
| Short date, weekday, month name, one-decimal number (L5) | `web/display.Display.short_date`, `weekday`, `month`, `decimal1` |
| Set rows and their edit forms (open block, closed detail, last performance) | `web/templates/_set_list.html` |
| « Oui » / « Non » of a `bool` value; chip values of a discrete, `bool` or `enum` field | `web/display.Display.yes_no` (`BOOL_KEYS`), `Display.choices` |
| Focus after a « Monter » / « Descendre » move, and its JSON body | `web/forms.move_focus`, `web/forms.MoveBody` |
| Word of a core quantity (quantity → string key) | `web/display.QUANTITY_KEYS` (`show.quantity` in templates) |
| Refused catalog input → messages per input | `web/forms.form_errors` |
| Show a failed htmx request (« Non enregistré, réessayer », focus back) | `web/static/js/request-errors.js` + `web/templates/_form_status.html` |
| Draw a progress chart from its JSON (no text, no rule, no conversion; line, points, bars and target kinds); value-axis ticks through `number` with the separators of the chart JSON (D-200) | `web/static/js/progress-chart.js` (Chart.js vendored) |
| Chart JSON shape (labels, display numbers, French labels), shared by progress and body | `web/charts.chart_json` (`dates=` fixes the x axis, `gaps=` breaks a series' line, N8; `axis_text=` / `unit_text=`, P1) |
| Category chart JSON: bars and target markers per label, hollow open bars, horizontal option (macros; D-334) | `web/charts.category_json`, `web/charts.CategorySeries`; `CategorySeries.gaps` breaks a line (N11) |
| Computed values, table cells, formula names, series labels, RM origin text (L5) | `web/display.Display.rate`, `cell`, `formula`, `series_label`, `rm_origin` |
| Today's local date in a route; the engine, AI runtime and adapter, catalog text and clock of a request | `web/requests` (`today`, `local_today` through `domain/sessions.local_start`, `local_now`, `now`, `tz`, `engine`, `aiport`, `llm`, `stt`, `ai_enabled`, `text`) |
| HTTP error → error page or JSON code; « Réessayer » link of a 5xx page (path and query kept) | `web/errors` (`_retry_path`) |
| Check a commit message | `tools/check_commit_message.problems` |
| Block secrets, protected folders, commits and pushes on `main` (Claude Code) | `.claude/hooks/guard_paths.py` |
| Format and lint-fix an edited file (Claude Code) | `.claude/hooks/format.py` |
| Isolate tests from the real home, secret files and the network (D-043) | `tests/isolation.py` (wired in `tests/conftest.py`) |

## Configuration

Settings live in a YAML settings file (D-044), given to every command by `--config PATH` (default `config.yaml` in the current folder, git-ignored): `server:` host, port, public host name, `https: false` in V1 (D-013); `storage: data_dir` (relative to the settings file's folder); `backup: retention_days`; `calendar: time_zone` (IANA name, default `Europe/Brussels`, checked at load through `zoneinfo`, which the `tzdata` dependency guarantees on uv's Python and on DSM; `Settings.calendar.tz` is passed to the session services, D-065). The committed `config.example.yaml` documents every key and is the development configuration (`uv run upkeep <command> --config config.example.yaml`, data in `.local/dev-data/`). Secrets go in the `.env` file beside the settings file (git-ignored, template in `.env.example`); the only one is the aiport API key.

Optional `aiport:` section (A1, D-161; defaults since A2, D-270: the page `/reglages/aiport` overrides each field, the database value winning field by field over the file and the `.env` key): `base_url` (http or https, no user info or query), `model` (an aiport model alias), `timeout_seconds` (5–300, default 60), `api_key_secret` (the NAME of the key in the `.env`, default `AIPORT_API_KEY`; the key itself is never in the YAML). Without the section, `Settings.aiport` is `None` and the settings page alone can make AI available (otherwise text meal parsing and report dictation are absent: 404, no link). A section without a key in the `.env` loads (the key may come from the page); the key is never in the YAML. `config.load_settings` reads both once, in `cli.py`, and the frozen `Settings` are passed down explicitly; no other layer reads the environment or these files. A missing or invalid file is an error, never a silent default.

YAML reading (D-081, D-090): the file is decoded as UTF-8 first (a BOM is tolerated; anything else, UTF-16 included, is refused as « not UTF-8 »), then parsed by PyYAML `safe_load` through a loader that refuses duplicate keys. An empty file or a top level that is not a mapping is refused; a non-string or unhashable key is refused and reported, never a crash. The optional sections `backup` and `calendar` may be present and empty (read as empty, defaults apply); `server` and `storage` are required. Write booleans as `true` / `false`.
