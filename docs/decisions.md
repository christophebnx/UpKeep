# Decisions

Each entry: the decision, why, and what it rules out. Do not reverse a decision silently: add a new entry that supersedes it (skill `/add-decision`).

## Tooling

**D-001 — Python ≥ 3.12, managed with uv; `uv.lock` is versioned.**
One tool for the interpreter, the virtual environment, dependencies and the lock file. CI runs `uv sync --locked`, so a dependency change without a lock update fails. Rejected: pip + requirements files (no lock of transitive versions), Poetry (slower, second tool).

**D-002 — Lint and format with ruff; duplicate code detected with pylint `duplicate-code`.**
Ruff runs in CI, in pre-commit and after every Claude Code edit (`.claude/hooks/format.py`). Pylint runs only its duplicate-code checker: it is the mechanical half of the one-responsibility rule (D-006); the reviewer agent covers the other half.

## Code structure

**D-003 — Source layout `src/<package>/`, pure `domain/` layer at the centre.**
`domain/` holds business rules and imports nothing else from the project; it reads no file, network, clock or environment (callers pass them in). Outer layers depend on it, never the reverse. Enforced by `tests/unit/test_layering.py`. Why: business rules stay testable in isolation and do not change when storage or interfaces change.

**D-004 — The CLI is a technical tool: English messages, explicit exit codes.**
0 success, 1 error, 2 usage. Errors print `<prog>: error: <message>` on stderr. Tests call `main([...])` in-process.

**D-005 — Atomic file writes only.**
Every user or state file is written by `storage/files.atomic_write` (temp file in the same folder, fsync, rename, folder fsync). A crash leaves the old file or the new one, never a mix.

**D-006 — One responsibility, one implementation.**
Each responsibility has exactly one implementation, listed in the responsibility map of `docs/architecture.md`. Duplication with a different implementation is a blocking review finding. Similar-looking code with a different responsibility is allowed.

## Working with Claude Code

**D-007 — Every change goes through `/feature`: architect → (ui-designer) → developer → tester → reviewer → documentation.**
Each agent has one job, limited tools and a ten-line report; details go into `docs/`. The architect writes a design note in `docs/architecture/` before any code. Why: decisions and designs survive the conversation, and the review checks the change against written rules rather than memory.

**D-008 — Autonomous build from the roadmap, state in `docs/progress.md`.**
`/build-roadmap` runs the milestones of `docs/roadmap.md` in order and stops on documented conditions (repeated failures, a decision to supersede, anything only the user can provide), writing `BLOCKED` and the question in `docs/progress.md`.

**D-009 — Claude Code never reads secrets and never commits or pushes on `main`.**
Enforced by `permissions.deny` in `.claude/settings.json` and by the PreToolUse hook `.claude/hooks/guard_paths.py` (secret files, protected folders, `git commit` and `git push` on `main`). Force-push, hard reset and branch deletion are denied. The user merges into `main` through pull requests.

**D-010 — Conventional Commits with a `Milestone:` footer, checked by a commit-msg hook.**
`tools/check_commit_message.py` (installed by `uv run pre-commit install`) rejects malformed messages. The footer ties every commit to a roadmap item. Git's own merge, revert and fixup messages pass unchecked.

**D-011 — English for code and repository text; the user language for what the end user sees. (conversation language refined by D-089)**
Code, identifiers, docs, prompts, agents, skills and commits in English. UI strings and exported content in the user language, from locale files.

**D-078 — Agents and skills follow the `template_claude_core` framework, adapted by hand (2026-12-16).**
Refines D-007. Each agent runs on the model set in its front matter (`model:`: architect and reviewer on `opus`, the others on `sonnet`); change it there, not per call. `/fix` delivers a small, local change (failing test first, then developer → tester → reviewer, no design note) and hands over to `/feature` when the change is not small. `/audit` checks the whole tree (duplicated responsibilities, layering, docs drift, untested modules) and writes `docs/architecture/<date>-audit.md`. A superseded decision starts with `Superseded by D-NNN (<what changed>).`; a partly changed one gets `(<part> amended by D-NNN)` in its title. Reviewer and tester refuse ignore comments a fix would remove, and no agent changes `.github/workflows/` without an explicit request. The project keeps its own commands, hooks and CI rules: it has no `.claude/template.json`, `.claude/stack.json` or `tools/ci.py`, so `/sync-template` does not apply; a later update is again a hand merge. Status: approved by the user on 2026-12-16.

## Project

**D-012 — No automatic CI until V1 is done; checks run locally.**
GitHub Actions minutes cost money, so the workflow runs only on manual dispatch (`workflow_dispatch`). Until V1 is complete, the definition of done is checked locally: tests (`not live`), ruff and duplicate-code, run by the tester and reviewer agents and by pre-commit. Once V1 is done, a minimal CI is designed (which jobs, which OS) and recorded in a new decision. Refines D-001 and D-002 (the "runs in CI" parts apply only to manual runs). Rules out: automatic runs on push or pull request, the three-OS matrix as a default. Status: approved by the user on 2026-11-03. Superseded by D-077 (2026-11-07).

**D-013 — V1 is served over plain HTTP; transport security is deferred to V2.**
During development the app is reachable on the LAN only, with no WAN exposure. Once in use, the server listens on a high, non-standard port (from configuration) forwarded through the DDNS, without reverse proxy or certificate. Why: single user, unadvertised app, simpler deployment. Accepted risk: data and the session cookie travel in clear. Kept in V1: per-device authentication, `HttpOnly` / `SameSite=Strict` cookie, `Origin` check and JSON-only requests. The cookie `Secure` flag and HSTS depend on a configuration switch, so V2 enables HTTPS without code change. Status: approved by the user on 2026-11-03.

The entries below come from the approved release brief `docs/release-1.0.0-brief.md` (pre-brief D-001 to D-019, renumbered; pre-brief D-002 to D-004 dropped by D-015). Status of each: approved by the user on 2026-11-03.

### Product and stack

**D-014 — Same stack and tooling as Equinox Management: FastAPI, uvicorn, Pydantic v2, uv, ruff, pylint duplicate-code, pre-commit.**
Existing know-how and conventions are reused (appendix of the brief). Rules out: another web framework, Node tooling in the product.

**D-015 — V1 is one responsive web app, rendered on the server with Jinja2 and htmx; no PWA, no offline mode, no separate mobile app.**
The same pages serve the iPhone (360 px) and the desktop (1280 px). The gym network is reliable, so offline brings complexity (pack, outbox, service worker) without need. Offline may return in a later release, possibly as a mobile app using a JSON API added over `services/`. Rules out in V1: service worker, IndexedDB, client-side business logic, a front-end framework or build step. Supersedes pre-brief D-002 to D-004.

**D-016 — SQLite (WAL) through SQLAlchemy Core and Alembic; SQL kept Postgres-compatible.**
Unlike Equinox, the database is the only source of truth and its schema will evolve with real data, so real migrations are needed (Alembic batch mode for SQLite). No ORM: queries are explicit. Rules out: raw `sqlite3` with `PRAGMA user_version`, an ORM, SQLite-only SQL.

**D-017 — `user_id` on root tables from V1.**
Single user in V1, but multi-user later needs no schema migration of history.

**D-018 — Hybrid storage: four fixed columns on `set_entry` plus catalogued variables.**
`reps`, `weight_g`, `duration_s`, `distance_m` drive the computations and stay plain columns; every other measure or setting is a row in a value table referencing the `variable` catalog, so adding a variable needs no migration. Rules out: a wide table with one column per measure, full EAV, a JSON column.

**D-019 — Measures (per set) and settings (per session exercise) are distinct.**
A setting (seat height, grip) is fixed for the exercise within a session and prefilled from last time.

**D-020 — Canonical integer units: grams, seconds, metres.**
Conversion to kg and km happens only on display. No rounding error in storage.

**D-021 — Facts are stored, indicators are computed; history is never physically deleted. (provenance refined by D-085)**
Sessions, sets, settings and measured RMs are stored; last performance, e1RM, records and volume are computed on the fly (low volume, no cache to invalidate). Exercises and variables are archived, sessions and sets soft-deleted (`deleted_at`).

**D-022 — RM: measured or estimated origin is tracked; the estimation formula is a global setting.**
Changing the formula recomputes estimates and never touches measured RMs. A measured RM wins on display; an estimate above an older test is flagged.

**D-023 — Session templates are menus by movement pattern.**
A slot is a specific exercise or a menu of proposed exercises chosen during the session, matching a non-fixed training practice.

**D-024 — Hosting on a Synology NAS or Jelastic, native Python deployment without Docker.**
`git` clone on `main`, `uv sync --frozen`, `rack migrate`, `rack serve`. SQLite on local storage only. The choice of host is reversible (backup, restore, URL change).

**D-025 — AI features are deferred to V2, behind a module of domain tasks with a configurable provider.**
Superseded by D-084 and D-086 (text meal parsing through aiport is in 2.0; other AI features stay 2.x or later). V1 only keeps tracking computations reusable through `services/`.

**D-026 — Name Rack Overflow: distribution `rack-overflow`, package `rack_overflow`, CLI `rack`.**
Superseded by D-080 (renamed Upkeep: distribution, package and CLI `upkeep`).

**D-027 — The user language is French, and only French, in V1.**
Refines D-011: UI strings, messages, seed data and exports in French; code, docs and the CLI in English (D-004).

**D-028 — No rest timer in V1.**

**D-029 — Display units are kg and km only in V1** (metres and seconds where relevant). No unit switch.

### Data model

**D-030 — No variable in the seed; variables are created in the UI and shared across exercises.**
A variable is defined once (code, label, type, unit, scope) and linked to any number of exercises; editing it applies to all of them. The seed holds exercises and templates with core quantities only.

**D-031 — One link table `exercise_field` for core quantities and variables.**
Each row references either a core quantity or a variable (CHECK: exactly one) and carries the per-exercise parameters: required, increment, default, discrete values, display order. One place for parameters and one shared display order. Rules out: parameters of core quantities as columns of `exercise`.

**D-032 — A `decimal` variable is stored as an integer with a scale fixed on the variable; an `enum` value is stored by its stable key, never its label.**
Renaming an enum label never breaks history.

**D-033 — One write per fact for RMs.**
`rm_measured` holds only RMs entered manually outside a session; `rm_test` sets are read directly from `set_entry`.

**D-035 — Integer primary keys generated by the database.**
No client creates rows, so UUIDs bring nothing; integers are Postgres-compatible and readable in URLs.

**D-041 — Intervals: one set is one round, `duration_s` is the work time; no work / rest ratio in V1.**
V1 indicators for intervals: number of rounds and total work duration.

### Web and security

**D-034 — Every request other than GET / HEAD is JSON; htmx sends JSON through the vendored `json-enc` extension. (one exception, the voice memo upload `POST /memo-vocal`: D-290)**
A cross-site page can post a plain form without browser checks, but a cross-origin JSON request needs a CORS preflight, which this server never answers. With the `Origin` / `Sec-Fetch-Site` check and the `SameSite=Strict` cookie, this is the CSRF defence (Equinox `web/security.py`). Other rules kept from Equinox: CSP `default-src 'self'` with no inline script or style (htmx `includeIndicatorStyles: false`), `Referrer-Policy: no-referrer`, `nosniff`, no CORS header, `Host` checked against the configured public host name. Rules out: form-encoded bodies (a file upload later gets its own documented exception).

**D-036 — User-facing strings live in one flat catalog `locales/fr.json`, resolved on the server.**
Templates never hard-code French text; errors carry stable English codes mapped to French strings. A missing key renders the key itself and logs a warning.

**D-039 — Layers: `domain/` (pure rules), `storage/` (database and files), `services/` (business operations, one transaction each), `web/` (HTTP, templates), `cli.py`.**
Routes stay thin: validate, call a service, render. A future JSON API or AI module reuses `services/`.

**D-040 — Per-device authentication with a one-time pairing code and a long-lived cookie.**
`rack device add` issues a code valid 10 minutes, attempt-limited; the pairing page exchanges it for a random token stored hashed, sent as an `HttpOnly`, `SameSite=Strict` cookie (`Secure` when HTTPS is on, D-013), renewed on use, revocable. Rules out: passwords, tokens readable by JavaScript.

### Operations and tests

**D-037 — Daily backup from the first milestone with a database.**
`VACUUM INTO` a dated file, written atomically, integrity check first, 30-day retention; a corrupt database is never backed up nor deleted. Why early: real data exists as soon as logging works.

**D-038 — Supervision without Docker: `rack supervise` on the NAS, systemd on Jelastic.**
A DSM boot-up task does not restart a crashed process, so `rack supervise` restarts `rack serve` with an increasing delay and rotates logs. On Jelastic, a Linux / VPS node with a systemd unit (`Restart=on-failure`); the WSGI-oriented Python node does not fit an ASGI app.

**D-042 — Browser tests with the Python Playwright package, on Chromium and WebKit.**
WebKit is the closest engine to iPhone Safari. Pages are checked at 360 and 1280 px, light and dark. Without installed browsers the tests are skipped locally; `RACK_REQUIRE_BROWSER=1` makes them mandatory.

**D-043 — The Equinox test isolation guard is ported.**
A process-wide audit hook, activated around each test, refuses writes under the real home and `.local/`, reads of the secret and machine config files, and non-loopback network access; refusals fail the test even if caught. Loopback stays allowed for the browser tests.

### Technical foundation (L1a, design note `docs/architecture/2026-11-03-l1a-technical-foundation.md`)

**D-044 — Configuration: one required TOML file passed with `--config`, secrets in the `.env` beside it, loaded once by the CLI. (TOML format amended by D-081)**
`--config` defaults to `config.toml` in the current folder; a missing or invalid file, an unknown key or a wrong type is an error (exit 1), never a silent default. Relative `data_dir` is resolved against the config file's folder; `.env` is read with `dotenv_values` without touching `os.environ`. The committed `config.example.toml` is the development configuration (`.local/dev-data`). Only `cli.py` calls the loader; every other layer receives values. Refines the configuration convention of `docs/architecture.md`. Rules out: environment variables read by inner layers, defaults that could put production data in a development folder.

**D-045 — Backups: `rack-<UTC timestamp>.sqlite` snapshots by `VACUUM INTO` through the atomic writer, age-based retention keeping the newest, snapshot before a migration. (names amended by D-090)**
Refines D-037. The integrity check runs before the copy and on the copy before its rename; a corrupt database is refused and logged, never moved, never deleted, and pruning is skipped. Retention removes snapshots older than `[backup] retention_days` (30) but always keeps the newest one; files whose name does not parse are never touched. `rack migrate` snapshots an existing database before applying pending revisions. The server runs the backup when the last one is at least 24 h old (checked at start-up and hourly). Moving a corrupt database aside and restoring is left to `rack restore` (L6). Rules out: count-based retention, the SQLite backup API, auto-restore by the server.

**D-046 — Database conventions: `BEGIN IMMEDIATE` transactions, frozen migrations shipped in the package, portable column types.**
Refines D-016, D-017, D-035. Every transaction starts with `BEGIN IMMEDIATE` (no `SQLITE_BUSY` on a read-to-write upgrade under WAL). Alembic scripts live in `storage/migrations/` and are configured in code, so an installed clone needs no `alembic.ini`; a committed migration is never edited, changes add a revision; upgrades run with foreign keys off and must pass `PRAGMA foreign_key_check` before commit. Columns: timestamps as UTC ISO 8601 text, `archived_at` / `deleted_at` / `revoked_at` nullable timestamps, `position` for order, JSON only for definition lists (enum values, discrete values), constraint naming convention, no `ON DELETE` actions, enumerated values from `domain/vocabulary.py` as `CHECK`, partial indexes declared for both SQLite and Postgres.

**D-047 — HTTP security details: pure ASGI middleware, loopback host names allowed, stable error codes, 64 KiB body limit. (the 64 KiB limit does not apply to `POST /memo-vocal`: D-290)**
Refines D-034 and D-013. `Host` is checked by hostname (port ignored, since the DDNS forward may change it) against the configured public host plus `localhost`, `127.0.0.1`, `[::1]`, which DNS rebinding cannot use. Rejections answer JSON codes: `400 invalid_host`, `403 forbidden_origin`, `415 unsupported_media_type`, `413 payload_too_large`. `Cache-Control: no-store` on every non-static response; HSTS only when `[server] https = true`. htmx is configured by a `<meta name="htmx-config">` (`includeIndicatorStyles`, `allowEval`, `allowScriptTags` off, `selfRequestsOnly` on, `methodsThatUseUrlParams: ["get"]` so `DELETE` also sends JSON). Rules out: `BaseHTTPMiddleware`, inline htmx configuration script. Refined by D-048 (2026-11-03).

**D-048 — `Cache-Control: no-store` also on `/static/` error responses.**
Refines D-047. Every response with status ≥ 400 carries `no-store`, including under `/static/`, so a browser never caches a missing or failed asset in place of the real file; successful static responses keep default caching. Why: found in the L1a review. Rules out: cacheable error responses.

### Authentication and deployment (L1b, design note `docs/architecture/2026-11-03-l1b-auth-and-deployment.md`)

**D-049 — Device authentication details: 8-digit code, SHA-256 hashes, attempts charged to every live code, deny-by-default middleware. (cookie name amended by D-090)**
Refines D-040 and D-017. `rack device add` issues an 8-digit code (typed on the iPhone numeric keypad), valid 10 minutes; a wrong guess is charged to every live code (unused, unexpired), and the fifth kills it; expired, reused and revoked-device codes get one refusal ("generate a new code"); a malformed entry is not charged. The token is 32 random bytes (`secrets.token_urlsafe`); code and token are stored as unsalted SHA-256 hex: the token's entropy makes a slow hash useless, the code is dead within 10 minutes, and no server secret is needed. Cookie `rack_device`: `Path=/`, `HttpOnly`, `SameSite=Strict`, `Max-Age` 400 days, `Secure` only when `[server] https = true`, no `Domain`. Renewal: when `last_seen_at` is at least 1 hour old, it is updated and the cookie re-sent with a fresh `Max-Age` (same token, no rotation); a token unused for 400 days is refused. A pure ASGI `DeviceAuthMiddleware`, inside the security and unhandled-error middlewares, protects every path except `/appairage` and `/static/`: an unpaired browser navigation gets `303` to `/appairage`, any other request `401 {"error": "not_paired"}` with `HX-Redirect: /appairage` for htmx; an invalid cookie is cleared. V1 devices are created with `domain/users.SINGLE_USER_ID = 1`; routes take `user_id` from the authenticated device. Re-pairing is revoke then add. Rules out: per-router auth dependencies, token rotation, a write per request, per-IP or global attempt counters, a server secret for hashing.

**D-050 — A refusal of user input in an htmx form is answered `200` with the form fragment re-rendered in place.**
The request was understood and processed; its outcome (e.g. a wrong pairing code) is shown next to the field (`aria-invalid`, `aria-describedby`) and announced through the live region. Status codes ≥ 400 stay for protocol, authentication and server errors, which htmx does not swap; how those show « Non enregistré, réessayer » is still decided by L2 (open point of the L1a design note). Why: settles the only error display L1b needs without anticipating L2. Rules out: making 422 swappable through htmx `responseHandling` for this case. Refined by D-053 (2026-11-03).

**D-051 — `rack supervise` runs `rack serve` as a child with a doubling restart delay and rotating logs; `rack update` restarts it through SIGHUP. (names amended by D-090)**
Refines D-038 and D-024. Restart delay 1 s doubling to at most 300 s, back to 1 s after a run of 60 s; logs in `<data_dir>/logs/rack.log`, stdlib `RotatingFileHandler`, 1 MiB × 5. Append-only logs are not user or state files: invariant 3 (atomic writes) does not apply to them. One supervisor per data folder through an `flock` on `supervise.lock` (no stale lock after a reboot) and a PID file written atomically. SIGTERM / SIGINT stop the child (SIGKILL after 10 s) and exit; SIGHUP stops the child and re-executes the supervisor, so both run the updated code. `rack update` requires the clone on `main` with no local changes, then runs `git pull --ff-only` (unchanged HEAD: stop), `uv sync --frozen`, `rack migrate` in a new process, and sends SIGHUP to the running supervisor; a failing step stops with exit 1 and no restart. Commands run through an injected runner, so tests never run git or uv. POSIX only (NAS, Jelastic Linux node). Rules out: a bare PID file as the instance guard, logrotate, stopping the server before the migration (a pause protocol for a seconds-long window). Refined by D-052 (2026-11-03).

**D-052 — `rack update` runs `uv sync` and `rack migrate` and requests a restart even when the pull brings nothing new.**
Refines D-051, whose "unchanged HEAD: stop" left a half-applied update stuck: when the pull succeeded but `uv sync` or the migration failed, a second `rack update` saw HEAD unchanged and stopped, so the next restart ran the new code on old dependencies or an old schema and `rack serve` refused to start in a loop. Now an unchanged HEAD prints `already up to date; checking dependencies and database`, then sync, migrate (both idempotent: nothing to do is a no-op, no backup when no revision is pending) and the SIGHUP run as after a pull; rerunning `rack update` completes an interrupted update. A SIGHUP that cannot be delivered is an error (exit 1) saying the migration was applied. The supervisor also treats a server or re-execution that cannot start (e.g. `.venv` being rebuilt) as a failed run that goes through the restart delay, instead of dying. Cost: an update with nothing new restarts the server (seconds; the user runs it when not logging). Rules out: recording the last completed update in a state file (one more file to keep right for a case that rerunning covers). Status: found in the L1b review, 2026-11-03.

### Catalog (L2, design note `docs/architecture/2026-11-03-l2-catalog.md`)

**D-053 — A failed htmx request (4xx / 5xx, network failure, timeout) is shown by one first-party script: « Non enregistré, réessayer » in the form's status slot, old refusal messages cleared, focus back on the form.**
Refines D-050, which kept refusals of user input as `200` re-rendered forms and left the rest to L2. `web/static/js/request-errors.js` (CSP `script-src 'self'`, no French text, no business logic) handles `htmx:afterRequest` when the request did not succeed and the response carries no `HX-Redirect`: htmx has not swapped, so the form keeps its values and its button is enabled again; the script clears `aria-invalid` and old `.field__error` messages in the form, fills its `[data-request-status]` slot and `#annonce` with the text the server put in `<body data-not-saved>`, and focuses the form's first field (else the trigger). The slot is cleared when the next request starts. `htmx-config` gains `timeout: 10000`. Server answers are unchanged (`{"error": code}` for htmx). Why: network failures and timeouts, the likely gym case, produce no response the server could shape. Rules out: htmx `responseHandling` with HTML error fragments (misses network failures), `hx-on` handlers (need eval), a message per error code (the user's action is the same: retry).
Refinement (2026-11-03, L2 UI design): a slot may carry its own text in `data-message`, used instead of `<body data-not-saved>` (the search form: `error.search_failed`, « Recherche impossible, réessayer », since a search saves nothing); the script also sets `data-kind="error"` on the slot.

Refinement (2026-11-03, L2 fix loop 1): focus goes to the first *visible* field of the form or scope (a field inside a closed `<details>` cannot take focus), else the trigger.

Refinement (2026-11-03, L2 fix loop 2): a trigger outside any `<form>` (row actions: move up / down, remove an alias, delete) keeps focus when it is still in the document, so the user retries in place instead of being sent to an unrelated field; a form trigger, or a trigger no longer in the page, sends focus to the first visible field of the form or scope, else the trigger.

Refinement (2026-11-03, L4 fix loop 2): a form marked `data-request-focus="trigger"` (only the session next-set form) keeps focus on what was tapped: its submit button when the form itself sent the request (a failed ✓), else the trigger (a failed « + » / « − »), so a retry at the gym is one more tap without moving the thumb. Other forms keep the first-visible-field rule. The script also scrolls the shown slot into view (`block: "nearest"`, a `scroll-margin-block` on `.form-status`), since the next-set slot sits under the ✓ near the bottom of the viewport.

**D-054 — Catalog rules: codes and enum keys derived once from labels, type / scope / scale frozen once values exist, delete only without values, at least one measure per exercise, movement pattern and equipment as free text with suggestions.**
Refines D-030, D-031, D-032 and invariant 8. A variable's `code` is `slug(label)` (suffixed on collision), set at creation and never shown or changed; enum keys are slugs of the first label, kept when labels or order change, never reused; a used key cannot be removed. Label, unit and enum labels are always editable and, being stored once, apply to every linked exercise. Type, scope and decimal scale change only while no `set_value` / `exercise_setting` row references the variable. A variable without stored values can be deleted (with its links, after confirmation); with values, only archived. Exercises are only archived. Names are unique per user after case and accent folding. Field parameters live on `exercise_field`: increment and discrete values are exclusive and numeric only; a default must fit the discrete values or, for an enum, be a key. Creating an exercise adds the core fields of its category (strength / kettlebell: reps + weight; bodyweight: reps; cardio: duration + distance; intervals: duration). Movement pattern and equipment are free text, suggested from existing values and stored in their first-seen spelling, because L3 menus carry user-chosen names and list their exercises explicitly. Rules out: a movement-pattern vocabulary (migration per pattern), user-typed codes, physical deletion of history.

**D-055 — Display and input of quantities: decimal comma; kg up to 3 decimals; metres below 1 km, else km; durations `m:ss` / `h:mm:ss`; values typed in display units and parsed by the domain.**
Refines D-020 and D-029 (and brief §4 "metres where relevant"). `domain/units` owns the conversions both ways (L4 reuses them); a bare distance is read as km and a bare duration as seconds; more decimals than the unit allows, negatives and garbage are field errors, never 422. Unit symbols come from `locales/fr.json`. Rules out: a per-exercise distance unit (schema change for no V1 need), a unit switch (D-029).
Refinement (L3 UI design, 2026-11-03): indicative targets show durations in a compact form (« 45 s », « 30 min », « 1 min 30 », « 1 h », « 1 h 15 »; `h:mm:ss` only with seconds above an hour) through `domain/units.compact_duration`, as the brief writes them; every other duration and every input stay `m:ss` / `h:mm:ss`, one parser.

**D-056 — Search: one text normalisation (NFKD, accents removed, casefold, punctuation to spaces) and a tiered fuzzy ranking in pure Python over names and aliases; no dependency, no stored normalised name.**
Tiers: exact, prefix, every token a token prefix, initials (stop-words ignored, « DC »), substring, edit distance 1–2 on token prefixes; ties by recency (L4) then name; 20 results. The catalog is about a hundred strings, so ranking in memory takes under a millisecond. Rules out: rapidfuzz (compiled dependency, not in brief §10), SQLite FTS5 (not Postgres-compatible, no accent folding), a `name_normalised` column (migration and a copy to keep in sync).

**D-057 — The seed is a packaged JSON data file applied by `rack migrate` after the schema upgrade, in versioned steps recorded in `app_setting` `seed.version`.**
Superseded by D-083 (no seed data: the exercises and templates are no longer seeded). Step 1 (L2) creates the 41 exercises of brief §6.1 with core-quantity fields and aliases for `SINGLE_USER_ID`; L3 adds step 2 (templates). Steps above the stored version run in one transaction, then the version is stored, so a second run adds nothing, and a seeded exercise the user renamed or archived never comes back; an exercise whose normalised name already exists is skipped. The data goes through the same domain validators as the UI. Rules out: an Alembic data migration (frozen, cannot be corrected, French data in a migration), a separate `rack seed` command, seeding at server start-up. Refined by D-060 (2026-11-03).

### Templates (L3, design note `docs/architecture/2026-11-03-l3-templates.md`)

**D-058 — Template rules: names unique after normalisation, archive only, ordered by buttons; a slot's kind (exercise or menu) is fixed at creation; a menu always keeps one option; removing a slot is a soft delete; archived exercises stay in slots and are skipped in sessions.**
Refines D-023 and D-021. Template name 1–60 chars, unique per user after case and accent folding (archived included, backstop unique index), location gym / home / both; archive and restore only (restore puts it last), never deleted. Order among non-archived templates, slots and menu options changes by « Monter » / « Descendre » through one rule (`domain/ordering`). A menu's label is free text (suggested from movement patterns) and its options are listed explicitly; it is created with its first exercise and its last option cannot be removed; at most 30 slots per template and 12 options per menu. Removing a slot sets `template_slot.deleted_at` (revision 0003), so `session_exercise.template_slot_id` keeps pointing to it; removing an option deletes the configuration row. Archiving an exercise changes no template; add selects never offer archived exercises; at session start (L4) archived options are not offered, a slot with no available exercise is skipped and a menu with one available option is picked automatically. Rules out: physical slot deletion, nulling history's slot reference, changing a slot's kind in place, drag and drop.

**D-059 — Indicative targets use the existing typed columns: sets, a reps range (single value stored min = max), duration, distance and a short note, all optional and combinable.**
Targets are typed in display units (one reps text « 8–10 », durations and distances through `domain/units`) and shown by one formatter (`web/display.Display.target`, « 3 × 0:30 / 12 · par côté »). A menu may carry parts for different exercises (plank duration and crunch reps); L4 uses the parts matching the chosen exercise's fields. No weight or %1RM target in V1 (V1.x). Rules out: new target columns, a JSON target, separate min / max inputs.

**D-060 — Seed exercises carry a stable `seed_key` (revision 0003); step 2 of the seed creates the four templates of brief §6.1 referencing exercises by key.**
Superseded by D-083 (no seed data; `seed_key` dropped with the squashed revision of D-082). Refines D-057. `exercise.seed_key` (nullable, unique per user) is set by step 1, and on an exercise the user had already created with the same normalised name (adopted). Databases seeded before keys existed get them once, by normalised name, at the start of step 2; from then on references are by key, so renaming a seeded exercise never breaks the template seed. A template whose normalised name exists is skipped; an unresolved key drops the option or slot (a menu left without option is not created). Template names are the brief's titles. Rules out: references by name only, a key map in `app_setting`.

### Session logging (L4, design note `docs/architecture/2026-11-03-l4-session-logging.md`)

**D-061 — Sessions start from the home page, one open at a time; fixed slots become session rows at start, menus on pick; the page follows the template order; closing is confirmed and final in V1. (past mode refined by D-282)**
Refines D-023 and D-058. Home shows « Reprendre la séance » when a session is open, otherwise location radios (preselected from the last session, else `gym`) and one button per non-archived template of that location or `both`, plus « Séance libre »: 1 tap to start nominally, 2 when the location changes. Starting while a session is open (double tap, second device, unique-index race) redirects to the open session instead of failing. At start, fixed slots with a non-archived exercise and menus with exactly one available option get a `session_exercise` row; other menus stay pending (no row: `exercise_id` is NOT NULL) until picked; a pick can be changed while the row holds no set or setting. Exercises outside the template are added by search, recent first (`domain/search` `recent`), empty query listing recent ones. The page shows the template's live slots in order, then the other rows by position; `position` is the order of addition. Rows without sets stay and are ignored by every reader. Close asks an in-place confirmation, sets `ended_at`, shows the summary; any action on a closed session redirects to it; no reopen in V1. Rules out: placeholder exercises for menus, a nullable `exercise_id`, a copy of the slot order on rows.

**D-062 — Last performance is the live sets of the exercise in the most recent other non-deleted session holding one; next-set prefill carries today's same-type previous set first, then last performance set N, then the target, then the field default; settings come per variable from the latest session with the exercise and are written with the first set.**
Refines D-019, D-059. Set N's type: last performance set N's, else today's previous set's, else work. Values: today's set N−1 if of the same type, else last performance set N, else today's set N−1, else the target parts matching the exercise's fields (reps = `target_reps_min`), else the field default, else empty. Settings: latest value per variable for the exercise in the user's other non-deleted sessions, else the field default; written as facts when the row's first set is confirmed (recomputed by the server) or when saved explicitly. L5's « dernière performance » uses the same definition. Rules out: always copying last performance (a change today reverts on the next set), always copying today's previous set (warm-ups leak into work sets), settings taken from hidden inputs.
Refinement (L4 UI design, 2026-11-03): the settings form has no save button; each change is sent at once (`PATCH …/reglages` on `change`) and stored as the row's fact, so a setting changed before the first ✓ is never replaced by the server's prefill. Writing the prefilled settings with the first set stays for the settings the user did not touch (missing variables only). A cleared optional setting removes the row's fact for that variable, and the prefill is shown again.

**D-063 — Steppers are server-rendered GET requests on display text parsed by `domain/units`; discrete values are native radio chips; no logging script.**
Refines D-015, D-055. Each value is one input prefilled in display units; « − » / « + » request `GET …/serie?pas=<field>:<up|down>` with the form's values and get the re-rendered form (`domain/sessions.stepped`: increment, floor 0, empty starts at one increment, off-grid values snap); discrete values are radios needing no request. Optional variables sit in a closed `<details>`; core quantities and required fields are visible. Taps: unchanged set 1, one change 2, two changes 3. The keyboard stays the fallback for a first value with no history. Rules out: a stepper script (duplicated formatting and rules), `type="number"` spinners, hidden canonical inputs.

**D-064 — A set is a record (⭐) when an earlier counted set of the exercise exists and none dominates it; only work and RM-test sets count; records and volume are computed on every render, never stored.**
Refines D-021, D-033 and brief §11 H. Dominates = at least as good on every compared quantity, a tie is not a record; earlier = `(completed_at, id)` across non-deleted sessions. Compared: strength, kettlebell, bodyweight → reps, load, duration, distance, more is better (max load per rep count, reps at a load, holds); cardio → distance and speed when both are set, else the one quantity; intervals → the round that lifts the session's round count above every earlier session's. Variables never count; the first counted set of an exercise is not a record. Volume over work and RM-test sets: Σ reps × load (strength, kettlebell, weighted bodyweight), Σ reps or durations (bodyweight), Σ distance and duration (cardio), rounds and Σ work duration (intervals). One module, `domain/indicators`, which L5 extends. Rules out: an e1RM-based star in L4 (needs the L5 formula setting), a stored record flag, a star on the first session.
Refinement (L4 fix loop 1, 2026-11-03): "the first counted set is not a record" is read as the brief's "no star on the first session": a set is a record only when the exercise has at least one counted set in another, earlier session; within that rule dominance is still checked against every earlier counted set, today's included. A heavier set later in the very first session of an exercise therefore gets no star (intervals already behaved so).

**D-065 — Session local date and time zone come from the configured `[calendar] time_zone` (IANA, default `Europe/Brussels`); timestamps stay UTC; `tzdata` is a dependency.**
Refines D-044 and brief §7.1. The zone is validated once at configuration load (unknown → `ConfigError`), fixed on the session at start (`local_date`, `time_zone`), and local times are shown in the session's stored zone, so changing the setting never rewrites history. `tzdata` (pure data) guarantees `zoneinfo` on uv's standalone Python and on DSM. Rules out: reading the browser's zone (a script and a body field for one user in one country), reading the host's zone (implicit environment, NAS possibly in UTC).

**D-066 — Revision 0004 indexes `session_exercise.exercise_id`; set edit and soft delete are generic services L5 reuses; set confirmation is measured below 100 ms on one year of simulated history.**
Refines D-046 and D-021. Every per-exercise read (last performance, last settings, record history, recent exercises) starts from the exercise id. `update_set` / `delete_set` accept any live set of a non-deleted session of the user; L4 offers them while the session is open, L5 in history. The performance test times the full request (median < 100 ms, each < 250 ms) on about 5 000 sets. Rules out: caches of indicators, a second edit path for history.
Refinement (2026-11-03, L4 fix loop 2): the per-request maximum (each < 250 ms) is dropped; only the median < 100 ms is asserted. The test runs in the default `-n auto` run, where a busy worker or a disk flush can slow any single request; the median of 30 (about 15-20 ms measured under load) keeps the roadmap criterion without that noise.

### Tracking (L5, design note `docs/architecture/2026-11-03-l5-tracking.md`)

**D-067 — History lists non-deleted sessions newest first, 20 per keyset page grouped by month; the closed session page is the detail where sets and settings are corrected; a session is deleted by `session.deleted_at` after confirmation, open or closed, with no restore in V1. (past mode refined by D-282)**
Refines D-061, D-066 and D-021. `GET /historique` pages on `(started_at, id)` (`?avant={id}`), month headings from `local_date`, items with exercises, counted sets and load volume (no records on the list). `GET /seances/{id}` of a closed session shows every live set with ⭐ and its settings; `PATCH` / `DELETE /series/{id}` and `PATCH …/reglages` accept a closed session (`require_open=False`, also on `save_settings`) and answer the detail's exercise section; every other write on a closed session keeps D-061's redirect. Corrections validate against the exercise's current fields; no set is added to a closed session, no date, location or exercise change. `DELETE /seances/{id}` sets only `session.deleted_at`; every reader already ignores deleted sessions, so history, indicators, records, prefill and settings follow. Rules out: a second detail page, reopening, offset pagination, cascading `deleted_at` to sets, physical deletion.

**D-068 — Progress per exercise: last performance (D-062 definition), records and secondary indicators by category, one chart of the main indicator per local date drawn by Chart.js 4.x (vendored, pinned, hashed) from `GET /api/progression/{id}`; one first-party chart script, no conversion in it. (second chart « Évolution des séances » added by D-380 to D-386)**
Refines D-021, D-041, D-064, D-034, D-053. Main indicator: strength best e1RM of the day (plus measured 1RM points), kettlebell max reps per load (one series per load, 6 most used), bodyweight max reps (holds: max duration), cardio Σ distance else Σ duration, intervals counted rounds. Secondary: max load per rep count and volume; reps per load, density and volume; max duration and added load; pace and speed over sets with both; Σ work duration. All computed in `domain/indicators` from counted sets of live sessions; values reach the chart already in display units (`domain/units.chart_number`) with French labels from `fr.json`; category x axis (no date adapter); `progress-chart.js` fetches, draws with `animation: false`, colours from CSS tokens, marks `data-chart-state` / `data-chart-ms`; a server-rendered data table is the accessible and failure fallback. CSP unchanged. Rules out: chart data in page attributes, a time scale adapter, formatting or rules in JavaScript, a CSP exception.
Refinement (2026-11-03, L5 fix loops 1–2): duration series reach the chart in seconds with a clock-round tick step from `units.chart_duration_step`; the script only writes those axis ticks as m:ss / h:mm:ss, and the tooltip value texts come from the server (`units.column_number`), so duration formatting stays in Python.

**D-069 — RM: Epley (default), Brzycki, Lombardi, O'Conner, Wathan in `app_setting` `rm.formula`; estimates from work sets of 1 to 12 reps with a load, a single is its own 1RM, rounded to 100 g; measured nRM is the latest of manual entries and RM-test sets; measured wins; an estimate above an older test is flagged.**
Refines D-022 and D-033. Estimate = best e1RM over the exercise's live history, with its source set and date; nRM estimates by the formula's exact inverse. Warm-ups, RM tests (measurements) and sets above 12 reps never feed the estimate. Measured nRM for each n: the latest by date (heavier on the same day) among live `rm_measured` rows and `rm_test` sets with `reps = n`. The RM table (strength only) shows n = 1 and every measured n; flag when the estimate exceeds the measured value and its source is later than the measurement. Manual entry: n 1 to 12, weight in kg, local date not in the future, soft delete only, no edit. An absent or unknown stored formula reads as Epley. Changing the formula changes only estimates. Rules out: storing estimates, copying RM tests into `rm_measured`, all-time max as the measured value, raw gram precision.

**D-070 — Consistency is sessions per ISO week (Monday) over 12 weeks on the history page, counting non-deleted sessions holding a live set by `local_date`; the nav gains « Historique » and « Progression »; « Réglages » (`/reglages`, the formula) is linked from the RM section and the progression index, not the nav. (« Réglages » reached from the header: amended by D-261, D-263)**
Refines D-065. Weeks are a server-rendered list with class-based bars (no inline style, no chart) and the 12-week average. `GET /progression` lists exercises with history, most recent first. The formula is saved on change (L4 settings pattern). Rules out: a chart script on the history page, a sixth nav link for one setting.

**D-071 — L5 performance: progress page plus its JSON under 1 s (median, TestClient) and chart ready under 1 s in the browser, on the shared one-year history; a revision 0005 index only if measured. (three-year evolution target added by D-386)**
Refines D-066. The L4 one-year history builder moves to `tests/support/history.py` and serves both tests; `GET /historique` is timed too. The browser check reads `data-chart-ms` in Chromium and WebKit. Rules out: caches of indicators, speculative indexes.

### Operations (L6, design note `docs/architecture/2026-11-03-l6-operations.md`)

**D-072 — The JSON export is one versioned document holding every row of every table in canonical units, except the two credential hashes. (format name amended by D-090)**
Refines D-021, D-020 and D-032. Header `format = "rack-overflow-export"`, `format_version = 1`, `app_version`, `schema_revision`, `exported_at` (UTC), `units`; then `tables` in foreign-key order, rows by `id`, columns in schema order, archived and soft-deleted rows included, values as stored (canonical integers, enum keys, UTC text, JSON columns nested, booleans, `null`), no computed value. `device.token_hash` and `pairing_code.code_hash` are left out (`storage/export.SECRET_COLUMNS`); every other column of `schema.metadata` must appear, checked by a test. UTF-8, `ensure_ascii=False`, deterministic for a given database and date. V1 exports the whole database (one user); V2 scopes by `user_id` without a format change. `format_version` is bumped only when an existing key changes meaning or disappears; new tables or columns are announced by `schema_revision`. `domain/export.read_json` is the reference reader; there is no import in V1. Rules out: credentials in exports, computed indicators in exports, an unversioned dump.

Refinement (2026-11-04, L6 fix loop 1): the revision and every row are read in one deferred read transaction (`storage/db.read_transaction`): one consistent WAL snapshot that never blocks or waits for a writer, so an export never delays a set being logged.

**D-073 — The CSV export is a zip of one `<table>.csv` per exported table plus `export.json` (the header), UTF-8 with BOM, `;` separator, CRLF, empty cell for `NULL`, booleans `1` / `0`, JSON columns as JSON text, canonical integer units.**
Same tables, columns and rows as D-072. BOM and `;` because the user's spreadsheet runs in a French locale, where Excel splits only on `;` and reads BOM-less UTF-8 as Latin-1. CSV cannot tell an empty text from `NULL`; the JSON is the lossless format. Rules out: a flat sets-centric file (a second, computed representation), comma separator, kg / km conversion in exports.

**D-074 — Export entry points: `rack export PATH [--format json|csv]` and `GET /api/export?format=json|csv` linked from « Réglages » (`/reglages`), never from the nav. (names amended by D-090)**
Refines D-070 and D-047. The CLI refuses an existing PATH and a database not at head, and writes through `files.atomic_write`. The route answers the file as an attachment (`rack-overflow-<UTC ts>.json` / `-csv.zip`), `no-store`, CSP and `/api/` origin check unchanged; an unknown format is 422. The settings page gains a « Données » section with two plain download links (no script, no htmx). Rules out: an export page or nav link, overwriting a file from the CLI.

Refinement (2026-11-04, L6 fix loop 1): the CLI writes the export with `files.atomic_write(..., overwrite=False)`: the complete temp file is hard-linked as PATH, so a file created at PATH while the export ran is kept and the command fails with the same « already exists » error; where the file system has no hard links, PATH is checked just before the rename.

**D-075 — `rack restore SNAPSHOT` runs with the server stopped, stages and checks a copy of the snapshot, keeps the current database and its side files aside, swaps atomically, then migrates an older revision. (names amended by D-090)**
Refines D-045 and brief §7.3. Refused while `rack supervise` holds the data folder's lock (taken and held by the restore) or while a server answers on the configured port. SNAPSHOT is a path or a snapshot name in `<data_dir>/backups/`; it is never opened read-write. The copy is checked for integrity and its `alembic_version`: head or an older shipped revision is accepted, an unknown or newer one refused. The current `rack.sqlite` and its `-wal` / `-shm` / `-journal` are renamed to `rack.sqlite.before-restore-<UTC ts>` (+ the same suffixes), never deleted and never pruned; the staged copy is renamed in through `files.atomic_produce`. An older revision is then upgraded and seeded by the `rack migrate` path. A blank instance needs no prior `rack migrate`. An interrupted restore is completed by running it again. Rules out: deleting or overwriting the current database, restore by the backup API or `VACUUM INTO` into the live file, a running-server check based on the `-wal` file or SQLite locks, auto-restore by the server.

Refinement (2026-11-04, L6 fix loop 1): the restore stages the snapshot *set*, not only its main file. The snapshot and its `-wal` / `-journal` (never its `-shm`, an index SQLite rebuilds) are copied into a scratch folder beside the database, the copy is integrity-checked, then `VACUUM INTO` writes the staged file: one rollback-journal file holding every committed row, those still in the `-wal` included, so undoing a restore from a `.before-restore-*` set (a WAL database with its side files) keeps every row. The snapshot set itself is never opened (opening a WAL file writes its `-shm`, and the last read-write close checkpoints and removes its `-wal`); the scratch folder is removed, so no stray file is left in the data folder. Cost: free space for two copies of the snapshot during the restore. A failed rename while moving the current database aside moves back what was already renamed, so a database is never split from its `-wal`; the error names what was moved and what is back. The rejected "`VACUUM INTO` from the snapshot" meant writing into the live file; this `VACUUM INTO` writes a new temp file.

**D-076 — On Jelastic, a Linux / VPS node runs `rack serve` under a systemd unit (`Restart=on-failure`), data on the node's local disk, plain HTTP on a high port. (names amended by D-090)**
Refines D-038, D-024 and D-013. The unit runs as user `rack`; logs go to journald; systemd replaces `rack supervise` there, so `rack update` is followed by `systemctl restart rack`, and a restore by `systemctl stop` / `start`. `data_dir` is on the node's own disk, never a Shared Storage container or other network mount. Exposure: a high, non-standard port through the node's public IP or a Jelastic TCP endpoint, `public_host` = the name typed in the browser; no Jelastic SSL in V1. Moving between NAS and Jelastic is backup, copy, restore, then re-pairing each device (the cookie is bound to the host name). Rules out: the WSGI Python node, `rack supervise` stacked under systemd, a network volume for the database.

**D-077 — After V1, CI runs pytest, ruff and gitleaks in one Ubuntu job, on pull requests and pushes to `main`.**
Superseded by D-079 (CI paused: manual dispatch only). Supersedes D-012. `.github/workflows/ci.yml`: `uv sync --locked`, `ruff check` and `ruff format --check`, `pytest -n auto -m "not live"` (Playwright browsers are not installed, so the browser tests skip), and the pinned gitleaks binary (v8.21.2, the pre-commit version, checked by SHA-256) scanning the whole git history. Also runnable by hand (`workflow_dispatch`); a newer run cancels an older one on the same ref. Why: catch a broken tree or a committed secret before a merge, at the cost of one Linux job. Duplicate detection (pylint) and the commit-message check stay local, in pre-commit and the reviewer agent. Rules out: a Windows or macOS matrix, browser tests in CI, runs on every push to feature branches without a pull request. Status: approved by the user on 2026-11-07.

**D-079 — GitHub CI is paused: the workflow runs only on manual dispatch; checks run locally before every pull request (2026-12-16).**
Supersedes D-077. `.github/workflows/ci.yml` keeps its job (ruff, pytest `not live`, gitleaks) but its only trigger is `workflow_dispatch`. Before opening a pull request, run locally: `uv run pytest -q -n auto -m "not live"`, `uv run ruff check . && uv run ruff format --check .`, `uv run pylint --disable=all --enable=duplicate-code src`; pre-commit runs gitleaks on every commit. Why: the user tests here before pull requests, and Actions minutes are not spent twice. Rules out: automatic runs on pull requests or pushes. Status: approved by the user on 2026-12-16.

## Release 2.0.0 (brief `docs/release-2.0.0-brief.md`)

The entries below come from the release 2.0.0 brief. Status of each: user decision, approved on 2026-12-16, unless marked otherwise.

**D-080 — The product is Upkeep: distribution `upkeep`, package `upkeep`, CLI `upkeep`; the name « Rack Overflow » is dropped entirely.**
Supersedes D-026. The repository is already renamed (no redirect needed, nothing is installed). The rename covers the package, the CLI, the export format name (`upkeep-export`), snapshot and log file names, the NAS and Jelastic guides (user and unit `upkeep`), every `CLAUDE.md`, agents, skills and hooks. No internal nickname for the training module. Done in milestone F0. Rejected: keeping `rack` as an alias command, keeping « Rack Overflow » as the training module's name.

**D-081 — The settings file is YAML (`config.example.yaml`, default `config.yaml`); secrets stay in the `.env` beside it.**
Amends the format part of D-044; everything else in D-044 holds (one required file, `--config`, unknown key or wrong type is an error, relative `data_dir` resolved against the file's folder, loaded once by the CLI). PyYAML `safe_load` only, validated by the same Pydantic settings model. The isolation guard and the secret-reading hook protect `config.yaml` as they protected `config.toml`. Why: the user's other services (aiport) use YAML. Done in F0. Rejected: keeping TOML, accepting both formats.

**D-082 — Alembic revisions 0001–0004 are squashed into one fresh revision 0001; no data migration.**
Nothing is installed (the NAS install of 1.0.0 was never validated), so no database at revision 0004 exists to upgrade. The new 0001 creates the schema of 1.0.0 minus `exercise.seed_key`. A database at an old revision is refused by `upkeep migrate` with a clear message. Later 2.0 milestones add revisions 0002 onwards as usual (invariant 10). Done in F0. Rejected: keeping the 1.0.0 chain, a conversion tool.

**D-083 — No seed data: the 41 exercises and the four templates are removed; the user creates everything.**
Supersedes D-057 and D-060. `upkeep migrate` creates the schema only; the seed data file, the seed steps and `seed.version` go. Tests that used seeded exercises build their own fixtures. If a later milestone needs reference data (CIQUAL), it is imported by its own command (D-088), not by `migrate`. Done in F0. Rejected: an optional seed command, keeping the templates without exercises.

**D-084 — Release 2.0.0 adds body, nutrition, goals, energy and forecast modules; no external integration of any kind: body measurements and exercise energy are entered by hand.**
Moves « body metrics » and « nutrition » from out of scope into 2.0 (amends brief 1.0.0 §3, section 3.2). No Garmin scale or watch, no Garmin Connect, no Apple Health, Strava or OpenFoodFacts; manual entry is the only input besides the CIQUAL import and text meal parsing. The 2.0 / 2.x / later cut is in `docs/release-2.0.0-brief.md` §3. Rejected: the unofficial Garmin wrapper (unstable, credentials to store), any scheduled pull.

**D-085 — Provenance (source, method, confidence) is stored with a fact where it applies, each part optional; derived numbers are computed, never stored, and shown with their formula or rule.**
Refines D-021 and D-033 without exception: last performance, records, e1RM, lean mass, trends, basal metabolism, exercise kcal, daily balance and ETA are computed on read. Stored facts that carry provenance: body measurements (method optional: a body-fat value of unknown origin is valid), foods (`ciqual`, `manual`, `llm_estimate`, with confidence), a manually typed measured kcal on a session. Keys are stable (D-032). An adaptive TDEE (2.x) that needs frozen weekly values will need its own decision. Rejected: mandatory provenance, stored `DerivedRecord` / `EnergyEntry` / `TdeeSnapshot` tables.

**D-086 — AI calls go through the user's aiport gateway behind a port in `services/` with an HTTP adapter; calls are synchronous; Upkeep validates the LLM's JSON against its own Pydantic model and retries once; in 2.0 only text meal parsing uses it. (settings and key on the « aiport » page amended by D-270; transcription added by D-292)**
Supersedes D-025 (together with D-084). Upkeep defines no AI provider: no provider setting, no provider SDK or dependency, no provider key, no provider model name; every AI call (LLM now, speech-to-text and OCR in 2.x) goes through aiport, and the only AI settings are the aiport URL, model alias, timeout and API key (user decision, 2026-12-16). The port is a protocol; the adapter calls aiport's native `POST /api/runs` (exact contract read from the aiport repository at design time); a fake adapter serves the tests, a real call carries `@pytest.mark.live` (invariant 5). Settings: `aiport.base_url`, `aiport.model` (an aiport alias), timeout; the API key in `.env`. aiport has no structured-output field in its common request, so the schema goes in the prompt and validation is Upkeep's. Raw inputs are stored with the prompt and model versions for reprocessing. The LLM never supplies nutrients for a food in the reference; a last-resort estimate is saved as a low-confidence `llm_estimate` food. With no aiport configured, the feature is hidden. Rejected: calling providers directly, Pydantic AI in Upkeep, asynchronous jobs in 2.0, streaming.

**D-087 — Energy: basal by Katch-McArdle from the latest lean mass (Mifflin-St Jeor from the profile when no body fat is known), one fixed sedentary factor, exercise kcal per session net of resting kcal; a typed measured value overrides the estimate; the daily target is the plan's base target plus the day's net exercise kcal.**
Exercise estimation methods by exercise: running ≈ 1 kcal per kg per km, METs × kg × hours with a MET value on the exercise, a flat strength MET over the session time. Never an « active » factor on top of logged training. Training and rest days get different targets with one setting. ETA in 2.0 is a range from the plan's deficit or the recent average balance of complete days. Rejected: two configured targets (training / rest day), an activity factor that double-counts training, the static 7 700 kcal rule as a single date (a range is shown).

**D-088 — The CIQUAL food table is imported in bulk by a CLI command from the official ANSES file; no lazy online lookup.**
Default proposed by Claude and accepted with the brief (2026-12-16). The command reads a local file (path argument), is idempotent (stable CIQUAL code per food), and marks foods `source = ciqual`; imported foods are never edited in place, a correction creates a personal food. Attribution (Etalab open licence) in the UI and docs. Rejected: import at `migrate` (D-083), OpenFoodFacts or any online lookup at runtime (D-084).

**D-089 — The conversation with the user is in French; docs, decisions, commits and every exchange between Claude sessions and agents are in English.**
Refines D-011. Agents' prompts and returns, `SendMessage` between sessions and design notes stay English; only Claude's replies to the user switch to French. Rejected: French docs, French agent prompts.

### Foundation (F0, design note `docs/architecture/2026-12-16-f0-upkeep-foundation.md`)

**D-090 — F0 applies D-080 to D-083: names derived from Upkeep, `upkeep-export` keeps `format_version` 1, YAML read with duplicate keys refused, one message for an unknown revision before any write, a test-owned catalog instead of the seed.**
Architect decision, 2026-12-16; item 2 (a default) confirmed by the user on 2026-12-16. Amends the names in D-045, D-049, D-051, D-072, D-074, D-075 and D-076; their rules are unchanged.
1. Names: database `upkeep.sqlite`, snapshots `upkeep-<UTC ts>.sqlite`, aside set `upkeep.sqlite.before-restore-<ts>`, log `<data_dir>/logs/upkeep.log` (`supervise.lock` and `supervise.pid` unchanged), device cookie `upkeep_device`, export files `upkeep-<ts>.json` / `upkeep-<ts>-csv.zip`, `python -m upkeep`, `UPKEEP_REQUIRE_BROWSER`, `install.sh` variables `UPKEEP_DIR` (`~/upkeep`), `UPKEEP_DATA_DIR` (`~/Upkeep`), `UPKEEP_REPO`; on Jelastic the user `upkeep` and the unit `upkeep.service`. Nothing is installed, so no device has to pair again and no file has to be renamed.
2. Export: `format = "upkeep-export"`, `format_version = 1`. The new name starts a new series. Its version 1 is the layout of `rack-overflow-export` 1 without `exercise.seed_key`. `domain/export.read_json` accepts only the new name. No import exists and no 1.0.0 export was ever used, so no reader breaks. R2 bumps the version as the roadmap says.
3. Settings: D-081's « same validation » is the hand-written validator of `config.py` (there is no Pydantic settings model). PyYAML `safe_load` semantics, through a `SafeLoader` subclass that refuses duplicate keys (TOML refused them). An empty file, or a top level that is not a mapping, is refused. Messages say « malformed YAML » and name sections without TOML brackets. `config.toml` stays protected beside `config.yaml`. Two refinements made at build time: an optional section present but empty (`backup:`, `calendar:`) is read as empty, and the file is decoded as UTF-8 before the YAML parser (a BOM is tolerated, UTF-16 is refused as « not UTF-8 »).
4. Migrations: the squashed revision keeps the id `0001`. `storage/migrate.check_known(revision, subject)` gives the one refusal of an unknown revision, for `upkeep migrate` (before any snapshot or write) and `upkeep restore`: « … is at revision X, unknown to this version (head 0001): it needs newer code, or it comes from release 1.0.0, which cannot be upgraded (D-082) ». D-075's « head or an older shipped revision » rule stays as code; tests exercise the older path with a temporary extra revision. A database written while the old 1.0.0 `0001` was the head would read as current. Only discarded L1a development folders ever held one, so this is accepted.
5. Tests build their catalog with `tests/support/catalog.build_catalog` from `tests/fixtures/catalog/*.json` (the former seed data, moved). It is a port of the seed rules without versioning, keys or adoption.
Rejected: `format_version` 2 in F0 (no layout change yet), a random revision id for the squash (the roadmap names `0001`), seed data kept in the package for tests (contradicts D-083), accepting duplicate YAML keys silently.

### Shared core (C1, design note `docs/architecture/2026-12-16-c1-shared-core.md`)

**D-100 — Provenance is one value type `domain/provenance.Provenance(source, method, confidence)`, each part optional, embedded in a fact table as nullable text columns `source`, `method`, `confidence` checked against key subsets of `domain/vocabulary`.**
Architect decision, 2026-12-16. Refines D-085 and D-032. Keys: `PROVENANCE_SOURCES` (`manual`, `ciqual`, `llm_estimate`, `device`: a number read on a device and typed by hand, D-084), `PROVENANCE_METHODS` (`scale`, `impedance`, `caliper`, `dexa`, `tape`), `PROVENANCE_CONFIDENCES` (`low`, `medium`, `high`). `NULL` is « unknown », valid, shown « origine inconnue ». A table embeds only the parts that apply through `storage/schema.provenance_columns(sources=…, methods=…, confidences=…)` (fixed column names, one `CHECK` per part with the table's subset); rows map through `storage/provenance`; forms validate through `provenance_draft`. Keys are appended, never renamed or removed; a table created before a new key needs a migration to accept it. Rejected: a shared `provenance` table (a join and a second row per fact), mandatory provenance (D-085), free-text methods.

**D-101 — Metrics are a closed catalogue in code, `domain/metrics`, keyed `<family>.<name>` and stored by key without a database `CHECK`; each metric names a `domain/units` kind that fixes its canonical integer unit and display.**
Architect decision, 2026-12-16; the millimetre unit of girths and height (a default) confirmed by the user on 2026-12-16. Refines D-020, D-055 and D-046 (enumerated values as `CHECK`: metric keys are exempt because B1, N1 and N4 extend the list in code and a `CHECK` would rebuild every referencing table). Families body, performance, nutrition. Body: `weight` (g, shown kg), `body_fat` (tenths of a percent, shown « 20,5 % »), girths `waist`, `hips`, `chest`, `neck`, `arm`, `thigh` (mm, shown cm with one decimal). Performance: `e1rm` (g; needs the core quantities reps and weight), `best_distance` (m; needs distance), `best_pace` (s per km, shown m:ss /km; needs distance and duration and a minimum distance per set). Nutrition per day: `energy` (whole kcal) and the nutrients `protein`, `carbohydrate`, `sugars`, `fat`, `saturated_fat`, `fibre`, `salt` (mg, shown g with up to 3 decimals; brief §4.4), keys reused by N1 (`metrics.NUTRIENTS`). New `domain/units` kinds `PERCENT`, `LENGTH`, `ENERGY`, `NUTRIENT`, and `PACE` becomes parseable, only as m:ss (a bare number is refused, `bad_pace`: « 6 » would read as 6 s/km). Each metric lists its allowed comparators and, for body metrics, the provenance methods a measurement may carry. Keys are never renamed or removed. Rejected: girths in metres or cm (precision), body fat in whole percent or basis points, nutrient masses in grams (0,5 g of salt), a `metric` table (closed list, no user edits).

**D-102 — The user profile (height, birth date, sex, sedentary factor) is stored as `app_setting` keys `profile.*`, edited in the « Profil » section of « Réglages »; the sedentary factor defaults to 1,20 within 1,00–1,50.**
Architect decision, 2026-12-16; the default and range of the factor (a default) confirmed by the user on 2026-12-16. Keys `profile.height_mm` (1 000–2 500 mm, typed in cm), `profile.birth_date` (`YYYY-MM-DD`, age 10–120), `profile.sex` (`female` / `male`, for Mifflin-St Jeor, D-087), `profile.sedentary_factor` (hundredths); every value optional, an absent key is « not given », the factor reads as 120 when absent. Rules in `domain/profile`, operations in `services/profile`, routes `GET` / `PATCH /reglages` and `PATCH /reglages/profil` in `web/routes/settings` (moved from `routes/progress`; `GET /api/export` stays). Rejected: a `user_profile` table (duplicates the per-user settings store), a profile history (E1 needs current values only).

**D-103 — Goals: one `goal` table (revision 0002) holding metric key, comparator, canonical target, optional exercise and minimum distance (performance), optional deadline and name, status with its change time, soft delete; the type is the metric's family, never stored; the metric is fixed after creation. (nutrition family amended by D-151)**
Architect decision, 2026-12-16. Refines D-021 and brief §4.1. Columns: `user_id`, `metric_key`, `comparator` (`at_most`, `at_least`), `target_value` (> 0), `exercise_id` (FK, performance only), `min_distance_m` (`best_pace` only), `deadline` (local date; not before today when set or changed, an unchanged past deadline is kept on edit), `name` (1–60, else a generated title), `status` (`active`, `reached`, `abandoned`; `status_changed_at` set iff not active; any status may go to any other), `created_at`, `deleted_at`. A performance goal targets a non-archived exercise whose core fields include the metric's needs (pace: distance and duration; 1RM: reps and weight), checked at create and edit only (the current exercise is kept when archived later, as D-058). Performance comparators are fixed (`e1rm`, `best_distance` at least; `best_pace` at most). Pages: `GET /objectifs` lists goals by family (active by deadline, then reached and abandoned), with target and deadline only until G1; create by choosing the metric first (`/objectifs/nouveau?metrique=`), edit, status, soft delete after confirmation; « Objectifs » joins the tracking navigation. Rejected: a `type` column (derived), editing the metric (another goal), blocking an exercise field removal used by a goal, requiring the strength category for a 1RM goal (the roadmap rule is by fields; measured RMs stay strength-only, D-069).

### Body (B1, design note `docs/architecture/2026-12-16-b1-body.md`)

**D-110 — Body measurements: one `body_measurement` table (revision 0003) holding a body metric key, a canonical positive value, a local date, optional method and confidence, an optional note, soft delete; the metric is fixed after creation; a day's value is the mean of its live readings. (value bounds amended by D-114)**
Architect decision, 2026-12-16; the daily mean is a default, to confirm. Refines D-021, D-085, D-100 and D-101. Columns: `user_id`, `metric_key` (family `body`, no `CHECK`, D-101), `value` (> 0, `metrics.check_value`), `measured_on` (local date `YYYY-MM-DD`, D-065; not after today), `method` (the union of the body metrics' methods in the column check; the form narrows it to `MetricDefinition.methods`), `confidence` (all keys), `note` (1–200), `created_at`, `deleted_at`. No `source` column (manual entry only, D-084). Several readings of one metric on one day are kept; readers use their mean, rounded half up to the canonical unit. Rejected: one row per day (a second reading overwritten or refused), a `measured_at` timestamp (everything works per local day), a `source` column with no use.

**D-111 — The trend of weight and body fat is a time-aware exponential moving average over daily values, daily factor α = 0,10, a documented constant; computed on read, never stored.**
Architect decision, 2026-12-16; α is a default, to confirm. Refines D-085 and brief §4.2. Seeded by the first day; after a gap of Δ days, `a = 1 − (1 − α)^Δ`, `t = t_prev + a (x − t_prev)`; carried as a float, each output rounded half up to the canonical unit only (never to the display step: a derived value is shown to 0,1 kg or 0,1 % by one presentation helper, `domain/body.rounded_to_step`, and rounding never feeds back); a missing day needs no interpolation. Shown from the second day with a value. Rejected: a simple moving average (breaks on gaps), an EMA per reading index (ignores dates), interpolated days (invented facts), a setting (one user, no stated need; change the constant on request).

**D-112 — Lean mass = weight × (1 − body fat), computed from the current trends; the goal coherence check compares it with the lean mass implied by the first active weight and body-fat goals, flags a lean gain faster than 0,5 kg per month or a lean loss above 3 % of the current lean mass.**
Architect decision, 2026-12-16; the 0,5 kg per month rate and the 3 % tolerance are defaults, to confirm. Refines D-085, D-103 and brief §4.2. The lean and fat masses and the verdict are computed on exact values (to the gram), never on the display-rounded ones. « Now » uses the latest trend values (the raw latest before a trend exists). The goal pair is the first active `body.weight` and `body.body_fat` goal in goal order (deadline, then creation); its deadline is the later of the two set deadlines. Required rate = lean gain / days to the deadline × 30,4375 (a deadline today or past counts as one day); with no deadline, a gain is shown with the minimum months it needs, not flagged. Comparators are ignored (target values only). States: `coherent`, `lean_gain_too_fast`, `lean_gain_needs_time`, `lean_loss_large`, `missing_goal`, `missing_measurement`. Worked example: 100 kg at 31 % → lean 69 kg; 85 kg at 20 % → 68 kg; −15 kg of weight of which −14 kg of fat: coherent. Rejected: raw latest readings (impedance swings, brief §4.2), a stored lean mass (invariant 9), a `body.lean_mass` goal metric (not asked).

**D-113 — « Corps » page at `/corps` in the tracking navigation: quick weight log prefilled from the last weight with server steppers (0,1 kg, 0,1 %, 0,5 cm), latest values with trend and provenance, composition, coherence and a Chart.js chart of readings and trend; measurements listed at `/corps/mesures`; the chart JSON builder is shared in `web/charts`.**
Architect decision, 2026-12-16; the stepper increments are a default, to confirm. Refines D-063, D-067 and D-068. The quick log saves with `POST /corps/mesures` and `HX-Redirect` to `/corps` (unchanged weight 1 tap, ±0,1 kg 2 taps, ±0,2 kg 3 taps). The list is newest first, keyset pages of 50 grouped by month, filterable by metric; edit and soft delete after confirmation. `GET /api/corps/graphique?metrique=` (weight and body fat) reuses `progress-chart.js` unchanged: readings as points, trend as a line; `units.chart_number` gains percent and centimetres. Rejected: a second chart or stepper script, a fragment swap after a quick save (the chart would not redraw), a chart for girths in 2.0.

**D-114 — Every body metric has a plausible range, both bounds included, held in its `domain/metrics` definition (`MetricDefinition.value_range`, canonical units): weight 20–400 kg (20 000–400 000 g), body fat 2–75 % (20–750 tenths), every girth 20–250 cm (200–2 500 mm); `check_value` refuses a value outside it, for measurements and body goal targets alike.**
User decision, 2026-12-16. Amends D-110 (« a canonical positive value ») and refines D-101 and D-103. Found when 999 999 kg was accepted: C1's `check_value` only required a positive value under `units.MAX_VALUE`. The range is the one check for a metric that has one (it replaces the positive, 100 % and `MAX_VALUE` checks there); the code is `out_of_range_<kind>` (`out_of_range_weight`, `out_of_range_percent`, `out_of_range_length`) with `min` and `max` as display numbers (`units.format`), shown as « Le poids doit être compris entre 20 et 400 kg. » under the field, the form re-rendered with 200 (D-050). Body goals reuse `check_value`, so a target outside the range is refused the same way: a goal cannot aim where no measurement can go. Performance and nutrition metrics keep the old rule (positive, at most `MAX_VALUE`). `percent_too_large` is kept for a future percent metric without a range; no current metric reaches it. Rows stored before the range stay as they are; editing one asks for a value in range. Rejected: a separate check in `domain/body` (a second validation of the same value), bounds in the string catalogue only (numbers copied in two places), a database `CHECK` (D-101: metric rules live in code), different bounds for goals.

### Food reference (N1, design note `docs/architecture/2026-12-16-n1-food-reference.md`)

**D-120 — Foods: one `food` table (revision 0004) with one nullable integer column per `metrics.NUTRIENTS` key, per 100 g (energy in whole kcal, the others in mg); `NULL` is unknown, never zero; state, `source` / `confidence` provenance, a unique CIQUAL code and a copy link; archive only.**
Architect decision, 2026-12-16.
- Refines D-020, D-021, D-085, D-088 and D-100.
- Columns: `user_id`, `name` (1–160), `state` (`raw`, `cooked`, `as_sold`; `NULL` only from an import), `energy`, `protein`, `carbohydrate`, `sugars`, `fat`, `saturated_fat`, `fibre`, `salt` (each `>= 0`, generated by `storage/schema.nutrient_columns` from `metrics.NUTRIENTS`, units = the kind of `nutrition.<key>`), `source` in `manual`, `ciqual`, `llm_estimate` (`vocabulary.FOOD_SOURCES`), `confidence`, `ciqual_code` (text, unique per user, present iff `source = 'ciqual'`), `copied_from_id` (self FK, written by N2), `created_at`, `archived_at`.
- Energy is a whole kcal because labels print whole kcal and the brief allows it; N2 rounds CIQUAL energy half up. CIQUAL « traces » or missing values are stored `NULL`.
- Rejected: a `food_nutrient` row table (8 rows and a pivot per food, « unknown » ambiguous, no per-nutrient check; a new nutrient is rare and needs a metric, a label and an N2 mapping anyway, so a nullable `ADD COLUMN` is fine), a JSON column, tenths of a kcal, a database unique on `name`.

**D-121 — Food rules: personal food names unique after normalisation (CIQUAL names excluded); CIQUAL foods are never edited in place but take personal aliases and portions and can be archived; an archived food is read-only until restored; the source is fixed at creation; an `llm_estimate` food is created at low confidence; the form requires energy and leaves other nutrients optional.**
Architect decision, 2026-12-16. Items 5 (energy required) and 4 (source kept on edit) are defaults, to confirm.
1. Name uniqueness: `catalog.check_name(..., code="food_name_taken")` over the user's non-CIQUAL foods, archived included (D-054 pattern). There is no database backstop, because the normalised name is not stored (D-056); one user means no real race.
2. CIQUAL foods: `update` is refused with `food_read_only` (D-088). N2 adds « edit = personal copy » through `copied_from_id`. Aliases, portions and archiving are personal data, not edits, so they are allowed.
3. An archived food is shown and found by every reader (past entries, N3), hidden from search, and refuses edits, aliases and portions (`food_archived`) until restored.
4. The source never changes on edit. Only the confidence does, including on an `llm_estimate` food the user corrects.
5. Ranges per 100 g: energy ≤ 900 kcal (`energy_too_high`), each mass ≤ 100 g (`nutrient_above_100g`); sugars ≤ carbohydrate and saturated fat ≤ fat when both are known (`part_exceeds_total`, one message per part: key `catalog.error.part_exceeds_total.<part>`, shown under « dont sucres » / « dont acides gras saturés »). The database only checks `>= 0`.
6. `update` writes an explicit column list (name, state, nutrients, confidence), so the source cannot change by accident.
7. `?archives=1` on `/aliments` lists active and archived personal foods together; the archived carry the « Archivé » tag.
Rejected: CIQUAL foods read-only for aliases and portions (A1 needs them), names unique across CIQUAL foods (a personal copy starts with the CIQUAL name), physical deletion of an unused food.

**D-122 — Aliases and portions: `food_alias` with a stored `alias_normalised`, unique per food; `food_portion` with label, `label_key` (normalised, stop-words removed), whole grams (1–5 000), soft delete; a log entry stores its grams, so editing a portion never rewrites the past; new unit kind `GRAMS`.**
Architect decision, 2026-12-16. Extended by D-313 (a portion weight change leaves recipe ingredients unchanged too).
- Refines D-054 (aliases through `catalog.alias_draft`) and D-058 (soft-deleted referenced rows).
- `label_key` is `domain/foods.portion_key` (`text.normalise`, then `search.STOP_WORDS` dropped: « un bol » → « bol »). It is the uniqueness key among a food's live portions (`portion_taken`) and the key A1 matches.
- `units.GRAMS` is whole grams typed and shown in g (`unit.g`); N3 reuses it.
- N3 entries keep `grams` as the fact and may keep `portion_id` for display.
- Rejected: portions in mg or typed in kg, physical deletion of portions, a database unique on live labels (a partial index is dialect-specific).

**D-123 — Food search reuses `domain/search.rank` over names and aliases, archived foods excluded unless asked; its speed is measured at CIQUAL scale (3 500 foods, median < 200 ms), and any speed-up goes into `domain/search` without changing a result.**
Architect decision, 2026-12-16. Refines D-056, which assumed about a hundred candidates.
- Allowed speed-ups:
  - skip the fuzzy tier when higher tiers already fill the limit (built in `domain/search.rank`);
  - a lower-bound rejection before `prefix_distance` (distinct query characters absent from the token; not built);
  - memoising `text.normalise` (not built).
- Each speed-up is proved equivalent by a randomised test against the reference ranking.
- Rendering: `portion_too_large` writes « 5 000 g » in its text, because message parameters render as raw integers (a `max` of 5000 would read « 5000 »).
Rejected: a second search module for foods, SQLite FTS5 and a stored normalised name (as in D-056), a compiled dependency.

**D-124 — `domain/foods.amounts(parts)` is the one computation of the nutrients of quantities of foods: Σ(value per 100 g × grams) / 100 per nutrient, rounded half up once to the canonical unit, with the keys unknown in any part listed as incomplete.**
Architect decision, 2026-12-16.
- Used by N1 (nutrients of a portion), N3 (recipes, entries, day totals) and A1 (drafts).
- Nothing it computes is stored (invariant 9).
Rejected: rounding per entry before summing (a drift of up to 0,5 unit per entry), treating an unknown as zero silently.

### CIQUAL import (N2, design note `docs/architecture/2026-12-16-n2-ciqual-import.md`)

**D-130 — The CIQUAL import reads the extracted official XML release (`alim_*.xml` and `compo_*.xml`) with the standard library; the path is their folder or one of the two files; the 7z and spreadsheet files are refused; the real release is never committed.**
Architect decision, 2026-12-16. Refines D-088 and brief §10.
- Release used at design time: CIQUAL 2025 (ANSES, 2025-11-03, Licence Ouverte / Etalab 2.0), from `https://ciqual.anses.fr/#/cms/telechargement/node/20`.
- The folder must hold exactly one `alim_*.xml` (not `alim_grp_*`) and one `compo_*.xml`; `const`, `alim_grp` and `sources` are not read. Both files are read by `xml.etree.ElementTree.iterparse` (`storage/ciqual`), compo rows filtered to the mapped constituents.
- The release date comes from the `alim` file name (`alim_YYYY_MM_DD.xml`), else none.
- Tests use a synthetic fixture in the same layout (`tests/fixtures/ciqual-release*`) and a generated file of the real size; a developer may extract the real release under `.local/dev-data/ciqual/`.
Rejected: `py7zr` or `openpyxl` (new dependencies without a measured need), committing the 72 MB file, requiring the unused files.

**D-131 — CIQUAL constituents map to Upkeep nutrients by fixed codes; `-`, `traces`, `< x` and empty values are unknown (`NULL`); numbers (decimal comma) are rounded half up to whole kcal or mg; any other text, or a value above the per-100 g limits, fails the whole import.**
Architect decision, 2026-12-16. The strict failure is a default, to confirm.
- `domain/ciqual.CONSTITUENTS`: energy 328 (kcal, EU 1169/2011), protein 25000 (N x Jones factor, CIQUAL's reference), carbohydrate 31000, sugars 32000, fat 40000, saturated fat 40302, fibre 34100, salt 10004. Its keys equal `metrics.NUTRIENTS` (tested).
- A mapped constituent missing for one food is unknown; a mapped constituent absent from the whole file, a duplicate code or pair, a value for an unknown food or an empty name fails the import.
- Limits are `domain/foods.ENERGY_MAX_KCAL` and `MASS_MAX_MG`; the form rule « part ≤ total » is not applied (published data is stored as published).
Rejected: `< x` read as x or x/2, traces as 0, an unreadable value stored as unknown (a format change would pass silently), reusing `units.parse` (lossless user input refuses six decimals by design).

**D-132 — The import upserts by `(user_id, ciqual_code)` in one transaction: new codes are created with `source = 'ciqual'` and no state or confidence; known codes get their name and nutrients rewritten only; personal foods, aliases, portions, archive dates and foods absent from the file are never touched.**
Architect decision, 2026-12-16. `state = NULL` and `confidence = NULL` are defaults, to confirm.
- The upsert rule is `domain/ciqual.plan` (create, update, unchanged, absent); `storage/foods.insert_ciqual` / `update_ciqual` execute it. Personal foods, copies included, have no code (`ck_food_ciqual_code`), so they cannot match.
- An archived CIQUAL food is updated and stays archived; a food absent from a newer release is kept as it is (N3 entries may point to it, invariant 8).
- Names are stored as published, whatever their length: the 1–160 rule is a form rule (D-121).
- A re-import changes the values past day totals are computed from (invariant 9); a snapshot is taken before the write (D-133), and a personal copy freezes values.
Rejected: inferring the state from the name, a food-level confidence aggregated from per-value codes, deleting or archiving absent foods, truncating long names.

**D-133 — `upkeep food import-ciqual PATH --config …`: current database required, the whole release read and checked before anything is written, then a snapshot, then one transaction for the single user; one English summary line; exit 0, 1 or 2.**
Architect decision, 2026-12-16. Refines D-004 and D-017.
- `food` is a command with nested actions, like `device` (`--config` after the action). The user is `domain/users.SINGLE_USER_ID`, as in `services/devices`.
- Output: `backup <path>`, then `CIQUAL <date> from <folder>: N foods read; N created, N updated, N unchanged; N kept absent from this release`. No « skipped » count: a record is imported or the whole import fails.
- Exit 1 with `upkeep: error: …` for a bad path, a malformed file or value (`storage.errors.CiqualFileError`, `domain.ciqual.CiqualError`), a database not at the head, a failed snapshot; nothing written in each case. Exit 2 for usage.
- The release date is stored as the `app_setting` `ciqual.release_date` for the attribution (D-135).
- Safe while the server runs (one short write transaction under WAL).
- An undated release (no date in the file name) keeps the previously stored `ciqual.release_date`, so the attribution may show the older date; deliberate, tested by `test_an_undated_release_keeps_the_stored_date`.
Rejected: no snapshot (the import rewrites values history is computed from), a snapshot only when something changes (a second read for a cheap file pruned by retention), import at `migrate` or from the web (D-083, D-088).

**D-134 — A CIQUAL food is corrected through a personal copy: `GET /aliments/{id}/copie` shows the food form prefilled with its values, `POST /aliments/{id}/copie` creates a `manual` food with `copied_from_id`, the live portions copied and no alias; the original is not modified.**
Architect decision, 2026-12-16. Copying portions but not aliases is a default, to confirm. Refines D-088 and D-121.
- Nothing is written before the user saves. The copy goes through every form rule (`food_draft`: name 1–160, state and energy required, ranges, parts; `check_food_name` among personal foods), so a long CIQUAL name or an unknown CIQUAL energy is fixed by the user, never truncated or invented.
- Only a CIQUAL, non-archived food can be copied (`domain/foods.check_copyable`: `food_not_ciqual`, `food_archived`); its copy page is 404 otherwise. Several copies are allowed; the original stays in search.
- `FoodView` carries `copied_from_id` / `copied_from_name`; a copy's page shows « Copie de … ».
Rejected: creating the copy on the first tap then redirecting to its edit form (a stray tap leaves a duplicate), copying aliases (A1's alias lookup would become ambiguous), archiving the original.

**D-135 — CIQUAL attribution: « Source : table de composition nutritionnelle Ciqual de l’Anses, version du {date}. Licence Ouverte / Etalab 2.0. » on a CIQUAL food's page, the copy page and a copy's page, without an external link; the same in `README.md` and the NAS guide.**
Architect decision, 2026-12-16. Refines D-088. Keys `food.ciqual_attribution` and `food.ciqual_attribution_undated` (no release date stored); the date is `ciqual.release_date`. The ui-designer places it. Rejected: an external link (web rule: no external URL), attribution on every page.

**D-136 — The « full import in < 60 s » criterion is checked in the default suite by importing a generated release of the real size (3 500 foods × 74 constituents, real layout) twice.**
Architect decision, 2026-12-16. Refines the roadmap criterion: the real file is not in the repository (D-130). `tests/integration/test_ciqual_import_performance.py` (`real_fsync`) times `read_release` + `import_release` on an empty database and on a second, unchanged run; a measure on the real file stays the user validation on the NAS. Rejected: a test that reads the real file when present (tests use `tests/fixtures/` and `tmp_path` only).

### Recipes and food log (N3, design note `docs/architecture/2026-12-16-n3-recipes-and-food-log.md`)

**D-140 — A recipe is a food: a `food` row (source `manual`; state, confidence and nutrient columns `NULL`) with one `recipe` row (servings 1–100, optional cooked weight) and `recipe_item` rows (a non-recipe food, whole grams, position, soft delete); its nutrients are computed from the ingredients through `amounts`, scaled by an exact fraction.**
Architect decision, 2026-12-16. Amended by D-310 to D-315: an ingredient is also typed as a count of one of the food's portions; its grams stay the fact.
- Refines D-120, D-121 and D-124.
- Reuse: search, aliases, archiving and name uniqueness come from the food row. `services/foods.search` finds recipes, except for ingredient search. Entries, N4 exclusions and A1 resolution point to one `food_id`.
- The kind is the presence of the `recipe` row. There is no `kind` column, so `food` is not altered.
- Yield: the total weight is the cooked weight when given, else the sum of the live ingredients. A quantity is a fraction `f` of the recipe (grams / total, or servings / recipe servings). Its nutrients are `amounts` over the ingredients' grams × `f`. `amounts` accepts `Fraction` grams and still rounds once. A recipe with no ingredient or a zero total contributes zero, every key incomplete, and cannot be logged (`recipe_empty`).
- Ingredients cannot be recipes in 2.0. A food is unique among a recipe's live items. A recipe takes no personal portions in N3: its portion is its serving.
Rejected:
- a separate recipe entity: second search, duplicated aliases and archiving, two nullable foreign keys on entries;
- recipe nutrients stored in the food columns: a stored derived value that goes stale;
- a `kind` column: two sources of truth and a table rebuild;
- nested recipes;
- scaling the recipe's total: a second formula and a second rounding.

**D-141 — Editing a recipe changes the past days that logged it: entries point to the recipe and store only their quantity.**
Architect decision, 2026-12-16; the roadmap default, kept.
- A grams entry follows the recipe's density. A servings entry stays the same fraction of the recipe.
- Food edits behave the same (nutrients read live). Portion edits do not (D-122: entries store grams).
- Why:
  - totals are computed from facts (invariant 9);
  - an edit is almost always a correction;
  - to keep the past as it was, the user creates a new recipe and archives the old one, which stays readable.
Rejected: a per-entry nutrient snapshot (a stored derived value), recipe versions (copies and a version table for one user).

**D-142 — Food log entries: one `food_entry` row (revision 0005) per item eaten, with the local date (D-065), the meal, `food_id` (food or recipe), exactly one quantity (whole grams, or hundredths of a serving for a recipe), an optional display `portion_id`, a precision, `created_at` and `deleted_at`.**
Architect decision, 2026-12-16. Refines D-021, D-065 and D-122. Amended by D-310 to D-314: an entry takes a portion and a count (« 3 × une tranche »); grams stay the fact.
- A portion copies its grams into the entry. An edit keeps `portion_id` only while the grams equal the portion's stored grams. The portion label is read even when soft-deleted.
- Servings use `units.DECIMAL` scale 2 (« 0,5 » → 50), up to 20.
- Grams go from 1 to 5 000 per entry.
- The food of an entry is fixed: to change it, delete the entry and add another.
- An archived food cannot be newly logged, but its past entries are shown, edited and deleted.
- Logging on a future date is refused (`date_in_future`). Viewing it is allowed.
- `services/food_log.add_entries` writes several entries in one transaction, all or nothing (the day view adds one, A1 commits a meal).
Rejected:
- grams only for recipes (a serving rounded to grams is no longer an exact fraction);
- whole servings only;
- an editable food on an entry.

**D-143 — Meals are a fixed list `breakfast`, `lunch`, `snack`, `dinner` (`vocabulary.MEALS`, a `CHECK`, labels `meal.<key>`); precisions are `weighed`, `estimated` (`vocabulary.ENTRY_PRECISIONS`), default `estimated`.**
Architect decision, 2026-12-16. The meal list is a default, to confirm: adding a meal later is one migration and one string.
- `estimated` is the default because a portion or a serving is an estimate; the form lets the user choose « Pesé ».
Rejected: user-defined meals (a settings page and an ordering for one user), a free text meal.

**D-144 — Day completion is one `food_day` row per user and local date (unique) with a nullable `completed_at`: set when marked, `NULL` when unmarked, the row kept; today and past days only.**
Architect decision, 2026-12-16. Refines brief §4.6 (adherence).
- Logging on a complete day does not unmark it.
- An empty day can be marked complete (a fast).
- E1 and G1 read completion only through `services/food_log.day_totals`.
Rejected: a row per calendar day, a deleted row on unmark (D-021).

**D-145 — Food totals are computed on read through `amounts`: each meal total and the day total round once (a day may differ by 1 unit from the sum of its meals' totals); a key unknown in any entry is shown « partiel »; `services/food_log.day`, `day_totals(first, last)` and `add_entries` are the API N4, E1, G1 and A1 reuse.**
Architect decision, 2026-12-16. Refines D-124 and D-085.
- `services/foods.sources(connection, user_id, ids)` is the one reader of what a food id contains (per-100 g nutrients or a recipe composition), in two queries for any number of ids.
Rejected: totals stored per day (invariant 9), rounding per entry (D-124).

**D-146 — The « Nutrition » day view is `GET /nutrition` (today in `calendar.time_zone`) and `/nutrition/{YYYY-MM-DD}`.**
Architect decision, 2026-12-16. Refines D-050, D-063 and D-066.
- Layout: one section per meal, plus a list of day panels built by `web/routes/food_log.day_panels`. N3 adds the totals panel; E1, N4 and G1 append theirs.
- Fast path: portion and « 1 portion » chips are submit buttons in an add panel listing the meal's recent foods. A known food with a saved portion takes 2 taps, no keyboard. Recently logged foods are passed to `domain/search.rank` as `recent`.
- Entry form steppers reuse `domain/sessions.step_values`, as GET re-renders with no write: grams ± 10, servings ± 0,5.
- Recipes live at `/recettes`. `/aliments/{id}` of a recipe redirects there.
- Performance: the day view (median of 30) and `day_totals` over a year (median of 10) each stay under 1 s on one simulated year (about 4 400 entries).
- Migrations: revision `0005_food_log.py` (down `0004`) adds the four tables. The test helper `with_extra_revision` now derives its extra revision from the head.
Rejected: a day view at `/` before E1 decides the home page, a keyboard-first add form, a cache of totals.

### AI ingestion (A1, design note `docs/architecture/2026-12-16-a1-text-meal-parsing.md`)

**D-160 — Raw inputs: one `raw_input` table (revision `0007`, down `0006`; renumbered at the merge with N4) holding kind (`text`), subject (`meal`), the text (1–2 000 characters), the day and meal to log on, a status (`pending`, `parsed`, `failed`, `committed`), the prompt version, the alias aiport answered with, the aiport run id, the validated extraction as JSON, error codes (Upkeep's and aiport's), timestamps and soft delete; the resolution is never stored.**
Architect decision, 2026-12-16. Refines D-086, D-021 and D-085. The text length and the absence of a link from entries to their raw input are defaults, to confirm.
- `parse_json` is the model's validated answer: an observation of an external call, kept for display and reprocessing; matched foods, quantities and confidences are computed on each read (invariant 9).
- Status machine: `pending` → `parsed` | `failed`; any non-committed row can be reprocessed (the previous parse is replaced); `parsed` → `committed` is final.
- Checks: meal fields present for a meal; a parse for `parsed` and `committed`; an error code for `failed`; `committed_at` iff `committed`. Error codes have no `CHECK` (they may grow).
Rejected: a `draft_json` updated per pick (a write per tap, a second truth that goes stale), stored match results, `food_entry.raw_input_id` (an `ALTER` for a reader that does not exist yet), physical deletion.

**D-161 — Settings: an optional `aiport:` section with `base_url` (http or https, no user info, query or fragment), `model` (an aiport alias), `timeout_seconds` (5–300, default 60) and `api_key_secret` (the name of the key in the `.env`, default `AIPORT_API_KEY`); the section present without that key is a `ConfigError`; without the section the feature is absent (no entry point, its routes 404). (amended by D-270 and D-273: the page values win, a section without a key now loads)**
Architect decision, 2026-12-16. Refines D-086, D-081 and D-044. The 60 s default is a default, to confirm. The key is read only by `config.py` from the `.env` (never `os.environ`, never the YAML) and hidden from `repr`. httpx becomes a runtime dependency (brief §10). Rejected: the key in the YAML, reading the process environment, a « disabled » flag beside the section.

**D-162 — The AI port is `services/llm.LlmPort` (`run(messages) -> LlmAnswer`, `LlmError(code)`); its one adapter `services/aiport.AiportClient` sends `POST {base_url}/api/runs` with `Authorization: Bearer <key>` and the body `{"model", "messages", "stream": false}` only, reads `output`, `model`, `id` and `finish_reason`, maps transport errors and aiport statuses to eight codes, never retries them, and is never called inside a database transaction.**
Architect decision, 2026-12-16. Refines D-086. Codes: `ai_unreachable` (connection), `ai_timeout` (timeout, 504), `ai_auth` (401), `ai_config` (403, 404, 422), `ai_busy` (429), `ai_unavailable` (502, 503), `ai_refused` (400), `ai_failed` (anything else); aiport's `ErrorResponse.code` is kept as `upstream_code`. No `settings` or `provider_payload` (the alias owns generation settings). `cli.serve` builds the adapter and passes it to `create_app(..., llm=)`; tests pass a fake. The three controls that call aiport carry a per-request htmx timeout of (2 × timeout + 10) s instead of the 10 s default. Rejected: `/v1/chat/completions`, retrying timeouts, asynchronous jobs (D-086), the adapter in `web/`.

**D-163 — Extraction: Pydantic models in `domain/meal_text` (`MealExtraction.items`, each `name`, `quantity`, `unit`, and `parts` for a composite dish), prompt `meal-v1` in English with the generated JSON Schema, no nutrient ever asked; the answer is read after stripping one code fence, a truncated or invalid answer gets one retry carrying the problem, then `invalid_answer`; resolution ranks each name with `domain/search.ranked` and reads quantities from mass units, the food's portions (`label_key`) or recipe servings, with a confidence per row.**
Architect decision, 2026-12-16. Refines D-086, D-122 and D-123. Two rules are defaults, to confirm: volumes read as grams 1:1 at low confidence; a bare count uses the food's only portion at medium confidence.
- Food confidence: exact name or alias `high` (`medium` when two foods tie exactly), prefix or token prefixes `medium`, weaker tiers `low`, nothing unresolved. Quantity: explicit mass or a matched portion `high`, recipe servings or the single portion `medium`, volumes and the LLM's estimated part quantities `low`.
- A dish matched at `high` or `medium` is one entry; otherwise its parts are the rows.
- Rows are `ok`, `check` or `unresolved`; the last two are highlighted.
- `search.ranked` returns ids with their tier score; `rank` is built on it (one ranking).
- A test pins the prompt's SHA-256: changing the prompt or the schema requires a new version.
Rejected: French unit words in code (the prompt asks for symbols), a « first brace » JSON search, a JSON mode field (none in aiport's common request).

**D-164 — Commit: the draft's picks live in the page until « Ajouter au journal »; one transaction checks the row is `parsed`, saves the remembered corrections (alias of the item name, portion of the item's unit word in grams per unit) through `services/foods.*_in`, writes the entries through `services/food_log.add_entries_in` with precision `estimated`, and marks the row `committed`.**
Architect decision, 2026-12-16. Refines D-142, D-145 and D-122. Defaults, to confirm: « Retenir » is checked by default; a remembered portion whose label exists on the food rewrites its grams (past entries keep theirs, D-122); low-confidence rows can be committed; entries are `estimated`.
- Alias and portion texts come from the stored parse, never from the request body. A correction refused by its own rule is skipped; it never blocks the commit. Recipes take no portions (N3).
- `add_entries` becomes a wrapper of `add_entries_in(connection, …)`; a refused input raises `EntriesRefusedError(index, problems)`, a `CatalogError` subclass, so the day view is unchanged. `add_alias`, `add_portion` and `update_portion` get `*_in` variants the same way.
Rejected: three transactions (aliases without entries on failure), corrections saved on each pick (a stray pick would rename the user's reference), copying `add_entries`.

**D-165 — The last-resort nutrient estimate is a second, on-demand aiport call for one unresolved item (prompt `estimate-v1`, `NutrientEstimate` per 100 g); it prefills the N1 food form, nothing is written until the user saves, and the food is created through `services/foods.create(source="llm_estimate")` at low confidence.**
Architect decision, 2026-12-16; a default, to confirm (the simplest choice that keeps brief §6: the first answer never carries nutrients). Refines D-121. The estimate is not stored on the raw input; the saved food is the fact, with its provenance shown. Rejected: estimates in the first answer for every item (nutrients supplied for foods in the reference, paid for nothing), an estimate saved without the form.

**D-166 — The feature lives at `/repas-texte` (capture form and the 20 latest raw inputs), `/repas-texte/{id}` (draft, failed or committed state) and its row, search, estimate, commit, reprocess and discard routes; entry points are a « Décrire en texte » link in each meal's add panel and on the day view, shown only when the adapter exists.**
Architect decision, 2026-12-16. Refines D-146 and D-034. The capture form's meal is preselected from the local time (before 10:30 breakfast, before 15:00 lunch, before 18:00 snack, else dinner): a default, to confirm. Every write is JSON; a capture or commit refusal re-renders with 200 (D-050); submit and reprocess answer `HX-Redirect` to the draft whatever the parse outcome. Rejected: a navigation item (the feature is optional), a path under `/nutrition/` (it collides with `/nutrition/{date}`).

**D-167 — The draft page stays under 1 s (median of 30) with 10 parsed items against a CIQUAL-size reference; the live aiport test reads its URL, alias and key only from `UPKEEP_LIVE_AIPORT_*` variables of the user's shell and is marked `live` and `external_network`.**
Architect decision, 2026-12-16. Refines D-123 and invariant 5. httpx is imported only by `services/aiport` (layering test). Rejected: a live test reading `.env` or `config.yaml` (invariant 4), no speed criterion for the draft (it ranks every item against 3 500 foods).

**D-168 — A row whose food is known (auto-matched or picked) but whose quantity the text does not give gets 100 g (1 serving for a recipe) at `low` confidence: its state is `check`, its include box is enabled and checked, and the default is never offered or remembered as a portion; typing in a row's quantity re-renders the row (`change`).**
Fix decision, 2026-12-17; a default, to confirm. Refines D-163 and D-164 (the auto-matched case was `unresolved` with « 100 » shown in a disabled row, so a quantity typed then committed was dropped without a word). A row stays `unresolved` only without a food or with an unreadable typed quantity, and says why. A « 100 » on such a row (posted, or stepped back to) is read as the default, so a deliberate « 100 » offers no portion. The parts of a dish follow the same rule: a part without a readable quantity starts at 100 g, ticked. Rejected: keeping the row `unresolved` and reading a posted quantity as a choice (the include box, disabled until the re-render returns, would still drop a row committed right after typing).

**D-169 — On commit the raw input takes the day and meal its entries were written to (the « Changer » choice), and the committed summary counts the entries written (`estimated`, `created_at` equal to `committed_at`, deleted or moved ones included), never the parsed items.**
Fix decision, 2026-12-17. Refines D-160 and D-164. The count is computed from the stored entries (invariant 9); no column, no migration. Accepted limits: timestamps are to the second, so another `estimated` entry written in the same second is counted too, and an entry whose precision was changed afterwards is not; a text committed before this fix keeps its captured day and meal. Rejected: storing the count (an indicator), a `raw_input_id` on `food_entry` (a schema change for one summary line).

### Nutrition plans and exclusions (N4, design note `docs/architecture/2026-12-16-n4-nutrition-plans.md`)

**D-150 — Nutrition plans: one `nutrition_plan` table (revision 0006) holding an optional name, a local start date, an optional end date (both included), one target column per `metrics.NUTRIENTS` key (energy required, the others optional, `> 0`, canonical kcal / mg), `created_at` and `deleted_at`; live plans never overlap.**
Architect decision, 2026-12-16. Refines D-021, D-065, D-087 and D-120. Two items are defaults, to confirm: the successor rule and re-judging on edit.
- Columns come from `storage/schema.nutrient_columns(positive=True)`. Rows map to `domain/foods.Nutrients` through `storage/foods.nutrients_of` / `nutrient_values`.
- Non-overlap is checked by `domain/nutrition_plans` inside the write transaction.
- On creation, a plan starting strictly after the start of the single open-ended plan it overlaps ends that plan the day before, in the same transaction, and the form announces it (successor, default, to confirm). Any other overlap, and any overlap on an edit, is refused with `plan_overlap`.
- Start and end may be in the past or the future.
- Soft delete only.
- Editing a plan re-judges the past days it covers (no versioning, like D-141; default, to confirm). A successor plan keeps the past.

Rejected: a target row table (D-120's reasons), plan versions, a database exclusion constraint (not portable), refusing every overlap with no successor rule.

**D-151 — The nutrition plan's targets are the user's nutrition goals: from N4 on, no standalone `goal` row of the `nutrition` family is created; « Objectifs » shows the plan active today in its « Nutrition » family.**
Architect decision, 2026-12-16; default, to confirm. Supersedes D-103 for the nutrition family only (D-103 is unchanged for body and performance goals).
- `domain/goals.check_creatable(metric)` refuses a nutrition metric with `nutrition_in_plan`. `services/goals.new_form` and `create` call it.
- The chooser links the « Nutrition » family to `/plans`.
- Nutrition `goal` rows created since C1 (development databases only; 2.0.0 is unreleased) are kept, listed, editable, closable and deletable. Nothing is migrated or deleted.
- The `nutrition.<key>` metrics stay the definitions (kind, label, range) of plan targets.
- G1 measures nutrition goals as plans: `services/nutrition_plans.plans_between` + `services/food_log.day_totals` + `domain/nutrition_plans.judge`.

Rejected: standalone nutrition goals next to plans (two sources of truth), plan targets as `goal` rows with a `nutrition_plan_id` (meaningless status, deadline and name per target, plus special cases in every goal page).

**D-152 — A day is judged against the plan covering its local date by `domain/nutrition_plans.judge(targets, eaten, *, energy=None)`: each nutrient has a fixed role and the role gives the states; the `energy` argument replaces the plan's base kcal; nutrition metrics get plausible ranges.**
Architect decision, 2026-12-16. The roles and ranges are defaults, to confirm. Refines D-087, D-101, D-114 and D-145.

Roles (`ROLES`):
- energy, protein, carbohydrate, fat are targets: `remaining` or `exceeded`, shown neutrally;
- sugars, saturated fat, salt are caps: `under_cap` or `over_cap`, the warning tone;
- fibre is a minimum: `below_minimum` or `minimum_met`.

Judging:
- `amount` is the non-negative gap in the canonical unit.
- A key of `Amounts.incomplete` is `partial`. Over states stay certain; the others are shown « partiel ».
- E1 passes `energy = base + net exercise kcal` (D-087); there is no second judging function.
- A past or future day uses the plan covering it (`plan_on`). A day without a plan has no judgement.

Ranges (`MetricDefinition.value_range`):
- energy 500–10 000 kcal;
- every other nutrient 0,1–1 000 g (100–1 000 000 mg);
- codes `out_of_range_energy` / `out_of_range_nutrient`, for plans and the remaining C1 nutrition goals alike.

Rejected: a comparator per target chosen by the user, a stored daily target (invariant 9), no ranges (a 22 000 kcal typo).

**D-153 — Food exclusions: one `food_exclusion` table (revision 0006) holding either a `food_id` (food or recipe) or a free `term` (1–60), a kind `refused` or `limited` (`vocabulary.EXCLUSION_KINDS`), `created_at` and `deleted_at`; an excluded food is tagged when listed, logged and announced, never blocked.**
Architect decision, 2026-12-16. Term matching and the meaning of `limited` are defaults, to confirm. Refines D-140 and D-145.
- The target (food or term) is fixed after creation; only the kind changes.
- One live exclusion per food and per normalised term (`exclusion_taken`, a domain check).

Matching (`domain/exclusions.match`):
- a term matches when its normalised words are prefixes of consecutive words of the food's name or an alias;
- a recipe also matches through its live ingredients (`via` the ingredient's name);
- `refused` outranks `limited`, then a direct match outranks an ingredient match.

Reading and writing:
- `services/exclusions.matches(connection, user_id, food_ids)` is the one reader, in at most three queries. It feeds `EntryView`, `LoggableFood` and `EntryFormView` of `services/food_log`, and A1's drafts.
- `add_entries` is unchanged: logging is never blocked.
- `limited` carries no quantity in 2.0.

Rejected: blocking, exact whole-word matching (misses plurals), a stored normalised term (D-056), checks inside the commit path.

**D-154 — Pages: `/plans` (list, `/plans/nouveau`, `/plans/{id}`, soft delete after confirmation), `/exclusions` (list, food search, free term, kind switch, soft delete); the day view gains a plan panel through `web/routes/food_log.day_panels`, out of band after every write; revision `0006_nutrition_plans.py` (down `0005`).**
Architect decision, 2026-12-16. Refines D-146 and D-050.
- Writes are JSON (D-034); refusals answer `200` (D-050).
- No new top-level navigation link (default, to confirm): `/plans` is reached from the day panel and from « Objectifs », `/exclusions` from `/plans` and the warnings. Superseded by D-264: Plans and Exclusions are in the Nutrition menu.
- The Pydantic body with one string per nutrient moves to `web/forms.nutrient_body`, shared by foods and plans.

Rejected: plan pages under `/nutrition/…` (they would collide with `/nutrition/{date}`), a confirmation before removing an exclusion (reversible by adding it again).

### Energy and daily balance (E1, design note `docs/architecture/2026-12-16-e1-energy.md`)

Design note 2026-12-16. Refines D-085 and D-087, supersedes nothing. Decisions marked « default, to confirm » are reversible (brief §10).

**D-170 — Stored energy facts: `exercise.energy_method` (`per_km`, `met`, `none`; `NULL` = the category default) and `met_tenths` (10–200), `session.measured_kcal` (1–5 000) and `session.source` (`device`, `manual`; `NULL` = unknown, only with a value); revision `0008_energy.py` (down `0007`). Nothing else about energy is stored.**
Default, to confirm: the override is per session, not per session exercise, and is read as the gross kcal of the whole session (a watch reports one number per activity; gross does not inflate the day's target). Basal, gross and net kcal, target, expenditure and balance are computed on every read (invariant 9). Existing rows get `NULL`. A MET stays when the method changes and is ignored unless `met`. Rejected: an `energy_entry` table or a cached target, an override per session exercise, an override read as net or active kcal.

**D-171 — Estimation methods: `per_km` = 1 kcal × kg × km, `met` = MET × kg × h, `none` = 0; an exercise with no method uses `met` at the MET of its category: strength 3,5, bodyweight 3,8, kettlebell 6,0, cardio 7,0, intervals 8,0. The weight is the body weight as of the session's local day.**
Default, to confirm (the category values). Cardio's default is MET 7,0: a 1 h run at 100 kg gives about 700 kcal gross. The brief's about 800 kcal for a 8 km run at 100 kg comes from `per_km` (100 × 8 × 1), which the user sets on the exercise (running); nothing infers `per_km` from the fields. Rejected: inferring `per_km` from a distance field (a rower or bike with distance would be mis-estimated).

**D-172 — Exercise duration in a session: a timed exercise (set durations) uses its own; the untimed ones share the session's wall time minus the timed ones, by live set count; with no wall time left, 180 s per set. The wall time (start to end of a closed session, to the last set of an open one) is capped at 3 h.**
Default, to confirm (cap and fallback). Warm-ups count. This covers a back-filled session, started and closed within minutes. Rejected: wall time for every exercise (double-counts a run inside a strength session), first-to-last set span per exercise (a one-set run would get 0 s).

**D-173 — Basal: Katch-McArdle (370 + 21,6 × lean kg, lean mass by `domain/body.lean_mass_g`) when weight and body fat are known as of the day, else Mifflin-St Jeor from the profile (height, birth date, sex; age on the day), else none. The formula and its inputs are shown.**
Default, to confirm (« as of »). Weight and body fat are read as of the day with B1's rule (`domain/body.value_on`: the trend once two days exist, else the raw daily value, readings up to that day); a body fat of any age is used, with its date shown. Rejected: the latest values for every day (a past day would change with each new weight), Mifflin-St Jeor always (D-087 requires Katch-McArdle when body fat is known).

**D-174 — Net exercise kcal = max(0, gross − basal × sedentary factor × seconds / 86 400): the resting share is subtracted. A measured value replaces the session's gross estimate (the estimate stays shown) and keeps its source. The seconds are the sum of the exercise durations (D-172); a measured session with no exercise seconds rests over its wall time, capped at 3 h.**
Default, to confirm (gross reading of the override, see D-170). Arithmetic is exact (`Fraction`) and each number shown is rounded half up once, so a day's net may differ by 1 kcal from the sum of its sessions as shown. Rejected: floats (platform-dependent half cases).

**D-175 — Day: expenditure = basal × factor + exercise net; target = plan base + exercise net (D-087, through `judge(energy=)`); balance = eaten − expenditure (negative is a deficit). A day without a plan has no target.**
Default, to confirm (missing data). No weight on or before the day: no estimate, no basal, the target is the plan base flagged « sans l'exercice », and the panel asks for a weight. A weight but no basal (profile incomplete, no body fat): an estimate has no net, a measured value counts in full without resting share, flagged. A `per_km` exercise without distance counts 0 and says so. A soft-deleted session never counts.

**D-176 — UI: a `food_log_energy.html` panel added by `web/routes/food_log.day_panels` (`day_plan(..., energy=)` carries the adjusted target into the plan panel); an « Énergie » section on a closed session page (and its history detail) with the override form `PATCH /seances/{id}/energie` (JSON `{measured_kcal, source}`, an empty value clears; open sessions are accepted by the server); « Méthode énergétique » and « Valeur MET » on the exercise form. `/` is unchanged.**
Default, to confirm: the form on closed sessions only (the logging path stays untouched), the home page without a card (Nutrition is one tap away in the header), the MET field shown only for `met`. No A1 template is edited. Amended by D-320: the target reaches the plan panel through `services/nutrition_days`.

**D-177 — API for G1: `services/energy.days_energy(connection, user_id, first, last) -> dict[date, DayEnergy]` (five queries for any range) and `domain/energy.balance(eaten, expenditure)`; `DayEnergy` carries `expenditure`, `target`, `exercise_net`, `basal` and `plan_base`. G1 applies the 7 700 kcal rule itself; E1 adds no ETA code.**

### Goal progress and forecast (G1, design note `docs/architecture/2026-12-16-g1-goal-progress.md`)

Architect decisions, 2026-12-16. Refine D-069, D-085, D-087, D-103, D-111, D-144, D-151, D-152 and D-177; D-185 refines D-176. Nothing is stored: no migration, the head stays `0008`. Items marked « default, to confirm » are reversible (brief §10).

**D-180 — A goal's current value is computed on read from stored facts: weight and body fat by B1's « now » rule as of today (trend once two days exist, else the raw day); a girth by its latest daily value; `e1rm` by the RM table's 1RM row (measured wins, D-069; the estimate, its formula and source set shown and flagged when later and higher), or the best estimate for a non-strength exercise; `best_pace` by the fastest counted set whose distance is at least the goal's minimum; `best_distance` by the longest counted set. The gap is `max(0, current − target)` for `at_most`, `max(0, target − current)` for `at_least`; 0 means the target is met.**
Default, to confirm: a met target is tagged « Cible atteinte » with a hint to mark it reached, the status is never changed automatically (the status is the user's fact, D-103; a trend can cross back); the 1RM value follows D-069 even when a later estimate is higher. Warm-ups never count (record sets only, `storage/sessions.record_history`). No qualifying set is a state (« aucune série d’au moins 10 km »), not an error. Rules in `domain/goal_progress` and `domain/indicators.best_pace_set` / `longest_set`. Rejected: max(measured, estimate), automatic status changes, the raw latest weight.

**D-181 — Forecast: ETA for `body.weight` goals only, from the 7 700 kcal ≈ 1 kg rule and a daily rate: the mean balance (`energy.balance(eaten, expenditure)`) of the complete days of the last 14 with known energy and expenditure when there are at least 7 of them (source `recent`), else the planned balance of today (`DayEnergy.target − expenditure` = plan base − sedentary kcal; source `plan`, flagged unreliable while complete days are below the minimum); the range is that rate ± 25 %: days = ⌈remaining kcal / (|rate| × 1,25)⌉ to ⌈remaining kcal / (|rate| × 0,75)⌉, shown as two dates; beyond 730 days, « plus de deux ans ».**
Default, to confirm: the minimum of 7 complete days, the ± 25 % band, weight goals only (body fat, girths and performance show value and gap, no date), the 730-day horizon. States: reached, no value, no rate (no plan and too few days, or no expenditure), wrong way (zero or a balance in the wrong direction), too far, range. With a future deadline later than the range, the daily balance that would meet it is shown. Exact arithmetic (`Fraction`), days rounded up once. Rules in `domain/forecast` (`KCAL_PER_KG`, `WINDOW_DAYS`, `MIN_COMPLETE_DAYS`, `BAND_PERCENT`, `MAX_ETA_DAYS`, `rate`, `eta`). Rejected: a single date (D-087), the trend slope (adaptive TDEE is 2.x), an ETA for body fat through constant lean mass (an unstated model), incomplete days in the average (brief §4.6).

**D-182 — Reliability = the number of complete days (D-144) among the 14 local days ending today, today counted only once marked complete; shown on « Objectifs », on each weight goal's ETA and on the home summary, with the minimum of D-181.**
Default, to confirm (today's inclusion). Completion is read only through `services/food_log.day_totals_in` (D-144). Rejected: counting days with entries (a partial day looks complete), a window ending yesterday (today's completion would not show until tomorrow).

**D-183 — Nutrition adherence is read from the plans (D-151): for each complete day of the 14-day window covered by a plan, `judge(plan.targets, totals, energy=DayEnergy.target)`; per nutrient, the days on target over the days judged. A target role is met within ± 10 % of the day's target; a cap is met under the cap, a minimum once reached; a partial total counts only when its outcome is already certain. Legacy C1 nutrition goals show the average of their complete days with the key known and the days meeting the comparator.**
Default, to confirm: the ± 10 % tolerance and the exclusion of uncertain partial days. Rules in `domain/goal_progress` (`on_target`, `adherence`, `nutrition_goal_progress`), reusing `domain/nutrition_plans.judge` (no second judgement). Rejected: exact equality for targets (never met), incomplete days, a separate adherence goal type.

**D-184 — `services/goal_progress` (`goals_overview`, `goal_progress`, `home_summary`) computes every goal's progress in one read snapshot with batched reads: body series once, one history read per distinct goal exercise, and one 14-day window of food totals, energy and plans for all goals; it reuses connection-level functions made public for it: `services/food_log.day_totals_in`, `services/progress.formula_in`, `history_in`, `rm_rows_in`, `services/goals.live_goals_in`, and `services/body.series_in(…, metric_keys)`.**
The engine-level functions become wrappers (the `add_entries_in` pattern), so nothing is reimplemented. Progress is computed for active goals on the list and for any goal on its page. Performance: `GET /objectifs`, `GET /objectifs/{id}` and `GET /` each stay under 1 s (median of 30) on one simulated year (`tests/integration/test_goals_performance.py`), with fewer than 30 statements for the overview. Rejected: per-goal or per-day queries, a cache of progress (invariant 9), copying private readers.

**D-185 — UI: « Objectifs » rows of active goals show the current value and its basis, the gap or « Cible atteinte », and for weight the ETA range or state with « peu fiable »; a reliability line heads the page; the « Nutrition » family's plan row shows the adherence. The goal page gains a « Progression » section that shows how each number was obtained (trend and reading dates, measured vs estimated 1RM with formula and source set, the qualifying set, remaining × 7 700 kcal/kg, rate source and days, band, reliability, deadline need). `/` gains, below the start / resume block, a summary of the three daily questions: active goals, today's eaten / burned / target / remaining, and the first weight goal's ETA with reliability.**
As built: the « Progression » section is swapped out of band after a goal edit or status change; units trim trailing zeros and kcal carry no thousands separator (superseded in part by D-200: numbers of 4 or more digits are now grouped). Refines D-176 (« `/` is unchanged » until G1). Default, to confirm: the summary below the session block (D-061 tap counts unchanged) and no G1 panel on the day view. No new route, no non-GET request, no script; templates `goal_progress.html` and `home_summary.html`; texts from `fr.json` (`goal.progress.*`, `goal.basis.*`, `forecast.*`, `reliability.*`, `adherence.*`, `home.summary.*`). Rejected: a `<details>` inside the row link (a link cannot hold interactive content), a separate forecast page, a chart of the ETA.

### Operations and release 2.0.0 (R2, design note `docs/architecture/2026-12-16-r2-operations-and-release.md`)

Architect decisions, 2026-12-16. No migration, the head stays `0008`. Items marked « default, to confirm » are reversible (brief §10).

**D-190 — The export writes `format_version` 2; `domain/export.read_json` reads versions 1 and 2 (`READABLE_VERSIONS`) and reports the version read.**
Applies D-090 item 2 (« R2 bumps the version ») and refines D-072: 2 marks the release 2.0.0 contract (every table of the 2.0 schema, `schema_revision` naming it); tables, columns and value rules are unchanged. Default, to confirm: reading version 1 (files from 2.0 development builds, a strict subset of version 2, no key changed meaning since F0). A bool or a non-integer version stays `unsupported_version`. Rejected: reading 2 only (refuses harmless files), a per-table version.

**D-191 — The populated test fixture (`tests/support/populated.py`) gives every exported column at least one non-`NULL` value, checked by a test; the restore criterion also asserts that the 2.0 fact tables hold rows.**
Extends the « every table has a row » check, so a future table or nullable column cannot be silently left out of the export and restore round trips (R2: « every stored fact »). An allowlist exists only for columns that can never be set, each with a comment (expected empty). Rejected: hand-listed tables in the tests (drifts with the schema).

**D-192 — `install.sh` options: `--help`, `--data-dir PATH` (wins over `UPKEEP_DATA_DIR`), `--service`, `--pair NAME`; every input is checked before the first write; exit 0 done, 1 error, 2 usage; still idempotent and never overwrites settings, data or a service file.**
The data folder must be absolute and free of `"`, `\`, `|`, `&` and newlines (it is written by `sed` into YAML), whether given by flag or variable, even when the settings file already exists (then it is ignored with a message). `UPKEEP_CIQUAL_FILE` must exist and `UPKEEP_SERVICE_MANAGER` be `systemd`, `launchd` or `none` when set. Messages are host-agnostic (no DSM wording). The new settings file is still `config.example.yaml` with `data_dir` rewritten, so the `aiport:` section stays commented out. Default, to confirm: running as root is refused (data would belong to root); `--pair` is not idempotent (D-195). Rejected: interactive prompts (the script runs piped from curl), a `--ciqual` flag (the roadmap names the variable). Refined by D-360 and D-361 (default data folder `~/upkeep-data`; a data folder that is the clone or inside it refused).

**D-193 — CIQUAL in `install.sh`: `UPKEEP_CIQUAL_FILE` (folder or file) is passed to `upkeep food import-ciqual PATH --config config.yaml` after `migrate`; a `.7z` is first extracted into a temporary folder (removed on exit) with the first of `7zz`, `7z`, `7za`, `bsdtar`; none → stop with « extract it and set UPKEEP_CIQUAL_FILE to the extracted folder »; a non-zero import fails the script.**
Refines D-130 and D-133: the script only extracts; checking the release, the snapshot and the idempotent upsert stay in the CLI command (no second implementation). A rerun with the variable set re-imports, which changes nothing (D-132).

**D-194 — `install.sh --service`: a systemd *user* unit `~/.config/systemd/user/upkeep.service` running `.venv/bin/upkeep serve` (`Restart=on-failure`) plus `loginctl enable-linger` on Linux; a launchd agent `~/Library/LaunchAgents/dev.upkeep.plist` running `.venv/bin/upkeep supervise` on macOS; elsewhere the start command is printed for the host's own boot mechanism. An existing unit or agent file is kept; `UPKEEP_NO_START=1` writes it without starting it; `UPKEEP_SERVICE_MANAGER` forces the detection.**
Refines D-076 and D-051. Detection: Darwin → launchd; Linux with `systemctl --user show-environment` working → systemd; else none (Synology DSM, a container). systemd restarts the server itself, so `serve`, not `supervise` (D-076); launchd keeps `supervise` as `docs/deployment/mac.md` (so `upkeep update` restarts it by SIGHUP). Paths in the files are absolute; a clone path outside `[A-Za-z0-9/._-]` is refused for `--service` before any write. Default, to confirm: the user unit with linger rather than a system unit (works without root; a linger failure is a warning naming the administrator command; the root system unit of D-076 stays the documented manual alternative on Jelastic), the label `dev.upkeep`, launchd's stderr in `~/Library/Logs/upkeep-launchd.log`, keeping an existing file rather than comparing it. Rejected: a system unit written with sudo, `supervise` under systemd, overwriting an edited unit.

**D-195 — `install.sh --pair NAME` runs `upkeep device add NAME --config config.yaml` after migration (and the service) and shows its output; a refusal (active device with that name, invalid name) fails the script with a hint to revoke or rename.**
Refines D-049: no pairing logic in the script. A code is an explicit request, so this step is the one exception to « a second run changes nothing ».

**D-196 — Deployment guides start with « Quick install » (`install.sh` and the options for that host) and keep the manual steps as « what the script does »; `install.sh` is tested from a temporary copy of the clone with stubbed tools.**
`nas.md` (no `--service`: the printed command goes into DSM Task Scheduler), `jelastic.md` (as user `upkeep` with `--service`), `mac.md` (plist aligned with D-194), `migration.md` (target prepared by the script). The test copies `install.sh`, `pyproject.toml` and `config.example.yaml` into `tmp_path`, sets a temporary `HOME`, and puts on `PATH` only stubs (`uv`, `git`, `systemctl`, `loginctl`, `launchctl`, `7zz`, recording their calls) and symlinks to the real tools the script needs, so it never writes into the repository, never reaches the network and never starts a service; `shellcheck` runs when installed, else the check is skipped. Rejected: running the script against the real clone (writes `config.yaml`, invariant 4).

**D-197 — A test that asserts a time limit carries the `timing` marker and is skipped inside a pytest-xdist worker; it runs when its file is run alone (the per-file commands of `CLAUDE.md`). Default, to confirm.**
Architect decision for R2, from the 2026-12-16 audit. Under `-n auto` every worker shares the CPU, so a median measured there flaked past its limit (food search 235 ms for 200 ms, the one-year chart 1 151 ms for 1 000 ms) and made the definition-of-done run red with no regression. Applies to the nine `tests/integration/test_*_performance.py` files and `tests/e2e/test_tracking.py::test_chart_ready_under_one_second_on_a_year`; the hook is in `tests/conftest.py`. The limits of D-066, D-071, D-123, D-136 are unchanged. Rejected: raising the limits (hides regressions), retries (slower and still flaky), an `xdist_group` (the group's worker still shares the CPU).

### Thousands separator (U1, release 2.1.0, design note `docs/architecture/2026-12-17-u1-thousands-separator.md`)

**D-200 — Every number shown to the user with four or more integer digits groups them with a narrow no-break space (U+202F); decimals keep the comma (« 1 234,5 »); inputs accept digits with or without a separator (U+0020, U+00A0, U+202F) and store the same integer; the JSON and CSV exports and the CLI stay without a separator.**
User decision, 2026-12-17 (roadmap U1). The rule covers pages, stepper and input values, summaries, error messages, and chart axis and tooltip labels. There is one formatting function on the server (`domain/units.grouped`), and the chart script has one helper fed by the same characters. The rule refines D-020 and D-029 (display only, storage unchanged), D-055 (display and input text of quantities), D-059 (target text), D-063 (stepper texts) and D-068 (what the chart script may format). It supersedes the « kcal carry no thousands separator » clause of D-185. D-072 and D-073 (exports), D-004 (CLI) and D-131 (CIQUAL amounts read from the ANSES file) are unchanged. Durations and paces stay clock texts (D-055). Identifiers (ids, years, CIQUAL codes, pairing codes) are not numbers in this sense and are never grouped. Rejected: a regular space or U+00A0 as the separator, grouping from 5 digits, a separator in exports.

**D-201 — U1 build: `units.grouped` / `ungrouped` in the domain; `format` and `decimal_text` group, so inputs are prefilled grouped; `parse` reads a valid grouping only; `Catalog.text` groups `int` placeholders; the chart JSON carries the separators for the tick callback. (negative ticks refined by D-390)**
Architect decisions, 2026-12-17, refining D-200:

1. `units.grouped(number_text)` inserts U+202F into the integer digits of a plain number text with 4 or more of them. It keeps the sign and the decimals and is idempotent. `format` (except `DURATION` and `PACE`) and `decimal_text` call it, so `input_text`, `column_number`, metric bounds and every display helper inherit it.
2. `units.ungrouped(text)` removes single separators only from valid groupings (`\d{1,3}( \d{3})+`). `parse` calls it first, and the template reps text calls it too. A bad grouping is left for the existing parser to refuse with its current code.
3. `web/locale.Catalog.text` writes an `int` placeholder (not a `bool`) through `units.grouped`, so every count in a catalog string is grouped. Years are passed as `str`. `locale.py` may import `domain/units`. `Display.number` serves the ints a template prints directly. Ids in attributes and URLs are never formatted.
4. The chart JSON gains `group` and `decimal`. `progress-chart.js` writes `decimal` and `count` axis ticks through one function using them (formatting only, the second exception after duration ticks, D-068).
5. Default, to confirm: in the discrete-values list field (exercise field editor), a regular space still separates values (D-054 behaviour). Only U+00A0 and U+202F group digits there, so « 1 000 » typed with a regular space reads as two values.

Rejected: Jinja `finalize` (would group ids in URLs), plain-digit inputs (contradicts « stepper values »), relying on `Intl.NumberFormat('fr')` for ticks (engine-dependent U+00A0 / U+202F), stripping every space between digits (« 10 5 » would become 105).

### Voice input by dictation (V1, release 2.1.0, design note `docs/architecture/2026-12-17-v1-voice-dictation.md`)

**D-210 — Voice input is the iOS keyboard dictation typed into a text field: no audio is recorded, sent or stored, Upkeep stays on plain HTTP (D-013 unchanged), and no aiport speech-to-text endpoint is used in 2.1. V1 parses a dictated session report into sets through the A1 pipeline and makes the meal and report text fields dictation-friendly.**
User decision, 2026-12-17 (roadmap V1; the former V2 is merged into V1). Refines D-086: in 2.1 aiport serves text meal parsing and session report parsing. `raw_input.kind` stays `text`, because Upkeep cannot tell dictated text from typed text. Rejected: recording audio (needs `getUserMedia`, so HTTPS), the Web Speech API (secure context and a script), a `voice` kind (a guess stored as a fact).

**D-211 — One AI ingestion core shared by meals and session reports: `domain/ai_answer` (strict base, schema text, answer reading with one fence stripped, `AnswerError`, `retry_request`, `match_name` confidences, draft states, `exact_decimal`, `alias_to_offer`, `KEY_PATTERN`), `services/ai_inputs` (store, `ask` with one retry on an invalid or truncated answer, outcome writing, reprocess, discard, `live` by subject, `skippable` corrections, `AiInputError`), `web/ai` (`require_llm`, `timeout_ms`, shared form helpers `text`, `first_message`) and `_ai_failed.html`; meal-specific rules stay in the A1 modules.**
Architect decision, 2026-12-17. Refines D-162 (one retry helper; the on-demand estimate now uses it, so a truncated estimate is retried once like an extraction), D-163 and D-164 (the match tiers and the alias rule are shared, unchanged). The `meal-v1` prompt stays byte-identical (pinned SHA-256). `storage/raw_inputs.get` and `recent` filter by subject: the meal list no longer shows session reports, and a report id is 404 under `/repas-texte`. Shared strings move to `ai_input.*`. The template global `ai_enabled` is added and replaced `meal_text_enabled` at the N5 merge. Rejected: a second retry loop and outcome writer, moving meal quantity and portion rules into the shared modules.

**D-212 — Report extraction: prompt `session-v1` (English, schema generated into it) asks for `SessionReport.exercises`, each a `name` as said and `sets` lines `{count, type, reps, weight_kg, duration_s, distance_m}` (`extra="forbid"`; `count` 1–20, `type` `work` / `warmup` / null, `weight_kg` the external or added load, durations in seconds, distances in metres, nothing invented); limits 2 000 characters, 20 exercises, 99 sets per exercise, 100 per report.**
Architect decision, 2026-12-17. The limits are defaults, to confirm. A test pins the prompt's SHA-256. `rm_test` is never produced. Rejected: variables and settings in the schema (user labels and enum keys in a prompt; settings follow D-062), units left to Upkeep for durations (the model converts « 1 min 30 » more reliably than a French parser in code, invariant 12).

**D-213 — Mapping: each reported quantity goes to the exercise's core field of that quantity as the text the set form would hold (`units.input_text`), and is validated at commit by `domain/sessions.set_draft` as a typed set; kilograms become grams half up; a quantity the exercise does not record is dropped and shown as a reason (`check`); measure variables are never filled; settings are written from the server prefill at commit (D-062); measures the report does not give stay empty.**
Architect decision, 2026-12-17. Refines D-062, D-063 and D-064 (on a bodyweight exercise that records `weight`, the said load is the added load). Leaving the missing measures empty, rather than prefilling them from last performance, is a default, to confirm. Rejected: a guessed load stored as a fact, a refusal for a dropped quantity.

**D-214 — Report draft: exercises are matched by `ai_answer.match_name` over non-archived exercises and their aliases, the open session's exercises first then the recent ones on ties; rows `i` and sets `i.j` are `ok`, `check` or `unresolved` (worst set for the row); an unknown exercise is resolved only by search (never created); the picks live in the page; a changed pick offers its said name as an alias, remembered at commit when « Retenir » is checked.**
Architect decision, 2026-12-17. Refines D-163 and D-164. « Retenir » checked by default and low-confidence rows committable are defaults, to confirm. The alias text comes from the stored parse, never the body; one refused by its rule, or for an exercise archived since the parse, is skipped. Rejected: creating exercises from a report (category and fields belong to the catalog form), a stored draft.

**D-215 — Storage: revision `0010_session_report` (down `0009`; written as `0009` and renumbered at the merge of N5, which took `0009_quick_entry`) adds the subject `session` to `raw_input` and a nullable `session_id` (FK `session.id`) set at commit, with checks `subject <> 'session' OR (local_date IS NOT NULL AND meal IS NULL)` and `session_id IS NULL OR (subject = 'session' AND status = 'committed')`; the downgrade is refused while a session report exists.**
Architect decision, 2026-12-17. Refines D-160. The link sits on `raw_input`, so no other table changes. The export picks the column up; `format_version` stays 2 because the change is additive (`schema_revision` announces it, D-072). The committed page shows the parsed report and a link to the session. It does not count the sets written, since they may be edited afterwards: a default, to confirm. Rejected: a separate report table, `set_entry.raw_input_id`, a `voice` kind.

**D-216 — Commit: one transaction writes the included sets through `services/sessions.record_set_in` (the body of `confirm_set`), into the open session or into a new session on the chosen day (not in the future, location defaulting to the last session's). Each exercise reuses its live row, else the pending menu offering it, else an added row. A new session for today with none open stays open and starts now; on a past day, or while another session is open, it is created closed, a past day at 12:00 local with `ended_at` equal to `started_at`. Every set of the commit shares one `completed_at` (now, or the past session's start). (set time rule made `domain/sessions.set_time` by D-283)**
Architect decision, 2026-12-17. Refines D-061 (a session can be recorded on a past day, closed at creation; `storage/sessions.insert_session` gains `ended_at`), D-064 (records still use `(completed_at, id)`) and D-065 (the settings' time zone). Defaults, to confirm: open or closed by day, noon for a past day, one shared completion time, the default target (the open session when its date is the chosen day, else new). Records, e1RM, volume and energy are computed on read as for typed sets; a zero wall time gives 180 s per set (D-172). Rejected: `confirm_set` per set (one transaction per set), sets spaced by invented seconds, always open or always closed.

**D-217 — The report feature lives at `/seance-texte` (capture and recent reports), `/seance-texte/{id}` (draft, failed / pending, committed) and its row, search, reprocess, commit and discard routes, all 404 without aiport; entry points are « Dicter une séance » on home when no session is open and « Dicter des séries » on the open session page, shown only when `ai_enabled`.**
Architect decision, 2026-12-17. Refines D-166. The commit answers `HX-Redirect: /seances/{id}`. Every write is JSON, refusals `200` (D-050), long htmx timeouts on submit and reprocess (D-162). No navigation item. Without aiport, home and the session page render as before. The live aiport test gains a session report case (D-167). Rejected: a path under `/seances/` (collides with `/seances/{id}`), an entry on the food log day view (not a training place, and N5 changes it in parallel).

**D-218 — Dictation-friendly text fields: the meal and report textareas come from one `_fields.html` macro with 6 rows, `maxlength="2000"`, `autocapitalize="sentences"`, `autocorrect="off"`, `spellcheck="false"`, `autocomplete="off"`, `enterkeyhint="enter"`, `inputmode="text"`, full width and a taller minimum height, plus a hint that the keyboard microphone dictates; no script, no microphone button of Upkeep's own.**
Architect decision, 2026-12-17; the attribute set is a default, to confirm. Rejected: autocorrect left on (it rewrites exercise abbreviations such as « DC » and food names after a manual fix), a single-line input (reports run over several lines), a custom record button.

### Quick macro entry (N5, release 2.1.0, design note `docs/architecture/2026-12-17-n5-quick-macro-entry.md`)

Architect decisions, 2026-12-17 (roadmap N5, user request). They refine D-145, D-146 and D-190 and supersede nothing. Items marked « default, to confirm » are reversible (brief §10).

**D-230 — A quick entry is a row of a new root table `quick_entry` (revision `0009_quick_entry.py`, down `0008`). It holds the local date, the meal, an optional label (1–60), one nullable column per `metrics.NUTRIENTS` key for the whole entry (kcal or mg; energy required and > 0, `NULL` = unknown, never zero), `created_at` and `deleted_at`. No food row is created; it has no precision column, since it is always `estimated`.**
The typed nutrients are the stored facts (invariants 7 and 9). The date is fixed; meal, label and nutrients can be edited; soft delete only (invariant 8). Nothing becomes searchable, recent or excludable. Rejected:
- a nullable `food_id` on `food_entry`: a SQLite table rebuild, outer joins everywhere, and a meaning change for released v2 exports;
- a hidden personal food per entry: catalogue rows the roadmap excludes;
- a precision column with one possible value.

**D-231 — A quick entry enters the totals as the parts `[(nutrients, 100)]` (`domain/food_log.quick_parts`), so `foods.amounts` returns the typed integers exactly and unknown keys become `incomplete`. `services/food_log.day` and `day_totals_in` read quick entries next to food entries (one more query each), and `DayTotals.entry_count` counts both. N4, E1 and G1 read them through `DayView.totals` / `day_totals_in` with no code of their own.**
Extends D-145 (still one rounding per meal and per day) and D-124 (no second formula). An energy-only entry makes the other nutrients of its meal and day « partiel », as a food with unknown values does; N4 judges them `partial`, G1 counts them only when certain (D-152, D-183).

**D-232 — Plausible ranges of a quick entry: energy 1 to 5 000 kcal (`quick_energy_too_high`, `must_be_positive`), every other nutrient 0 to 500 g (`quick_nutrient_too_large`), and a part never above its total (`part_exceeds_total`). They are parsed by `domain/foods.nutrients_draft(..., limits=NutrientLimits)`, whose default stays the per-100 g limits. Inputs accept the thousands separator through `units.parse` (D-200). Default, to confirm (the bounds).**
As built: `NutrientLimits(energy_max_kcal, mass_max_mg, energy_code, mass_code, mass_param=True)`; `PER_100G` sets `mass_param=False` so the per-100 g message keeps no `max`.
N4's daily ranges (D-152, energy from 500 kcal) are not reused: they would refuse a snack. Rejected: an energy / macro consistency check (estimates, alcohol and fibre make honest entries fail).

**D-233 — UI: the quick form is reached in two taps: « Ajouter un aliment » on a meal, then « Saisie rapide » at the top of the add panel. Routes:**
- **`GET /nutrition/{date}/rapide?repas=&entree=`: add or edit form, no write; a navigation gets a 303 to the day;**
- **`POST /nutrition/{date}/rapides`;**
- **`PATCH` / `DELETE /nutrition/rapides/{id}`.**

**The JSON body is `forms.nutrient_body` plus `meal` and `label`. A write answers like a food entry: the meal section(s), the day panels out of band and `#annonce`. Quick entries are listed after the food entries of their meal, by id, tagged « Rapide »; without a label they read « Saisie rapide ». Default, to confirm: the order, the entry point in the panel, the default label.**
As built: the buttons reuse `action.add` / `action.save` / `action.remove` and the energy label reuses `food.label_kcal`; `Display.quick_aria` names the row; the edit form answers 404 when the entry's date is not the path's date.
Extends D-146. The energy field takes the focus (typing is expected), and there is no stepper. Removal needs no confirmation, as for a food entry. A future day is refused (`date_in_future`). Rejected: a second button per meal (four more rows on the phone), merging both kinds by `created_at` (changes `MealView.entries`; timestamps are to the second).

**D-234 — The export keeps `format_version` 2. The `quick_entry` table is announced by `schema_revision` `0009`, and versions 1 and 2 stay readable. The version is bumped only when a released table or column is removed or renamed, or when a value changes meaning; an added table or nullable column is not a bump.**
Refines D-190 and D-072. `tests/support/populated.py` holds a full, an energy-only and a soft-deleted quick entry (D-191), so the JSON / CSV round trips and the restore test cover the table. Rejected: a version 3 for an additive table (refused by readers of 2 for no reason).

## After release 2.1.0

**D-250 — A service call that only reads opens `storage/db.read_transaction` (deferred, one WAL snapshot), not `engine.begin()` (`BEGIN IMMEDIATE`, the write lock). A call that writes, or may write, keeps `engine.begin()`.**
Audit 2026-12-17 (section 2, carried from 2.0.0): page reads took the write lock, so a page load could wait for, or delay, a set being logged (D-066). Extends D-046 (immediate transactions, so no read-to-write upgrade fails with `SQLITE_BUSY`) and its L6 refinement for the export: a read transaction never writes, so it never upgrades. 45 read-only calls of `services/` were converted (pages, forms, searches, lists, `devices.list_devices`); each was checked to reach no storage write, and the whole suite was run once with `PRAGMA query_only` set inside `read_transaction` (no write attempted). Rejected: keeping `engine.begin()` everywhere (readers serialised behind writers for nothing); `PRAGMA query_only` in production (two more statements per read for a rule the review and this check already hold).

## Release 2.2.0

### Past session (L7, release 2.2.0, design note `docs/architecture/2026-12-19-l7-past-session.md`)

Architect decisions, 2026-12-19 (roadmap L7, user request). They refine D-061, D-065, D-067, D-172 and D-216. D-282 narrows D-061 (« any action on a closed session redirects ») and D-067 (« no set is added to a closed session ») to requests outside past mode, as L7 requires. No migration. Items marked « default, to confirm » are reversible.

**D-280 — A session logged after the fact is inserted closed at creation: `started_at` is the chosen local date and start time in `calendar.time_zone`, stored in UTC; `ended_at` is the chosen end, or `started_at` when none is given. `local_date` is the chosen date. It never meets `uq_session_one_open`, so a live open session is untouched and the two coexist. No schema change.**
`services/sessions.start_past` reuses `_start_slots` and the start plan (`_insert_plan`, extracted from `start`). It inserts through `record_session_in`, whose `closed: bool` becomes `ended_at: str | None` with an optional `template_id`; `session_text` passes `ended_at` for D-216's closed sessions. Rejected:
- a `past` status or column (migration `0012`, a rebuild of the `session` checks and index);
- an open past session when none is open (fails while a live one is open, and becomes « the open session »).

**D-281 — Validation of the times: date through `catalog.date_input` with today (`required`, `bad_date`, `date_in_future`); start and end through the new `catalog.time_input` (ASCII `HH:MM`, `required` for the start, `bad_time`). `domain/sessions.past_times` adds `start_in_future` (start after now), `past_end_before_start` (end not after the start; `end_before_start` stays the plan period's code) and `end_in_future` (end after now), every problem at once.**
Confirmed by the user (2026-12-19): the end is on the same day, so a session crossing midnight is refused as `past_end_before_start`. A start equal to now is accepted. A local time skipped by a DST change is shifted as `zoneinfo` does.

**D-282 — Past mode: `GET /seances/{id}?saisie=1` shows a closed session in the live logging view (`SessionView`: prefill, steppers, ✓, ⭐, menus, search). Its page sets `hx-headers='{"X-Upkeep-Past": "1"}'`, and its plan links carry `saisie=1`. The logging services take `past=True` from that header: they accept the closed session and answer the live block. Without the marker, a write on a closed session still redirects (D-061) and a correction still answers the detail (D-067).**
Services with `past`: `show`, `pick`, `change_exercise`, `set_form`, `confirm_set`, `block`, `unlogged_count`, `update_set`, `delete_set`, `save_settings`. Any closed session can be completed this way (there is no data marker of « past »). The header is JSON in an attribute, so the CSP is unchanged. Rejected:
- relaxing every closed-session write with no marker: the route could not choose between block and detail, and a session closed on another device would silently take sets;
- duplicated routes under a path prefix;
- a query flag on every htmx URL.

**D-283 — A set confirmed on a closed session gets `completed_at` = the session's `started_at`; on an open one, `now` (`domain/sessions.set_time`, D-216's rule made the one rule).**
Records keep `(completed_at, id)` (D-064), so the entry order is kept within the session and the sets sit at the session's date. Rejected: invented spacing (as in D-216), the end, a clamp of now.

**D-284 — Closing in past mode is « Terminer la saisie »: the existing close flow, where `close` is a no-op on a closed session, so the chosen times are kept; then the summary. The closed summary links « Ajouter des séries » to past mode on every closed session; when `ended_at` equals `started_at` it shows the date and start without a duration.**
Confirmed by the user (2026-12-19): the link on every closed session (not only those logged after the fact), and the start-only line. With no end, energy uses 180 s per set (D-172), as for a dictated past session.

**D-285 — Entry points and routes: « Saisir une séance passée » on home (in both the resume and start states) and on the history page links to `GET /seance-passee`. That page has date (default yesterday), start, optional end, the location chips and the template buttons or « Séance libre », shared with the home start form through one macro. `POST /seance-passee` (JSON `{template_id, location, date, start, end}`) answers `HX-Redirect: /seances/{id}?saisie=1#seance-plan`; a refusal re-renders the form `200` (D-050).**
The path follows D-217: it stays outside `/seances/` to avoid colliding with `/seances/{id}`. The navigation (`_nav.html`) is unchanged; U2 owns it. Confirmed by the user (2026-12-19): the yesterday default and the entry places.

**D-286 — Indicators need no change: history, progress, records, e1RM, volume, energy, goals and consistency already read `local_date`, `started_at` and `completed_at`. Prefill and last settings keep D-062: the latest other session by `started_at`, even when it is later than the past date. The export is unchanged (`format_version` 2). `tests/support/populated.py` gains a past session, so the round trips and the restore cover it.**
Default, to confirm: the prefill from a later session. Rejected: prefill bounded to sessions before the past date (a second « last performance » definition).

### aiport settings (A2)

Design note `docs/architecture/2026-12-19-a2-aiport-settings.md`.

**D-270 — The aiport connection (base URL, API key, LLM model alias, timeout, STT profile, optional STT language) is edited on the page « aiport » (`/reglages/aiport`) and stored in the database; the `aiport:` section of the settings file and the key in `.env` are defaults, and a stored value wins field by field. The key is write-only: never shown again, never logged, never in an error message or in the JSON / CSV export; the snapshot backups contain it and the page says so. A changed setting takes effect without a restart.**
User decision, 2026-12-19 (roadmap A2). Supersedes the part of D-086 that puts the settings in the file only and the key in `.env` only, and the part of D-161 that makes an `aiport:` section without its `.env` key a `ConfigError`: such a section now loads with no key (the page can supply it). Everything else in D-086 (aiport only, no provider setting, SDK or model name in Upkeep) and D-161 (URL rule, alias rule, timeout 5–300, key never in the YAML, never `os.environ`) holds. An emptied field falls back to its file default; to turn the AI off entirely when the file holds a section, the section is removed. Rejected: writing the page values into `config.yaml` or `.env` (invariant 4), encrypting the key at rest (its key would sit on the same disk), showing a masked key.

**D-271 — Storage: a root table `aiport_setting` (revision `0011`, down `0010`), one row per user (unique `user_id`), nullable `base_url`, `model`, `api_key`, `timeout_seconds` (`CHECK` 5–300), `stt_profile`, `stt_language`, and `updated_at`; null means « use the default ». `storage/export.SECRET_COLUMNS` gains `("aiport_setting", "api_key")`; the export keeps `format_version` 2 (D-234).**
Architect decision, 2026-12-19. Refines D-016, D-072 and D-234. The downgrade drops the table (settings only; the file defaults remain). A 2.1.0 snapshot restores at `0010` and is upgraded like any older snapshot (D-075). Rejected: `app_setting` keys `aiport.*` (the export excludes columns, so the key would need a second, row-level exclusion; the timeout would be untyped text).

**D-272 — The effective settings and the adapters come from one object, `services/aiport_settings.AiportRuntime(engine, defaults, factory)`, built by `cli.serve` (factory `AiportClient.from_config`) and stored on `app.state.aiport`: `config(user)`, `llm(user)` (the `LlmPort` when URL, model and key are set), `stt(user)` (client, profile, language, timeout when URL, key and profile are set; S1's seam), `page`, `save`, `check`. It caches per user under a lock, rebuilds a client only when the effective settings change, and drops the user's entry on save. `ai_enabled` is put in every render by `web/rendering.render` instead of a static template global; `web/ai.timeout_ms` reads the effective timeout.**
Architect decision, 2026-12-19. Refines D-162 (the adapter is still built outside `web/`, by the factory the CLI passes) and D-211 (`ai_enabled`). `create_app(..., llm=)` stays for tests through `AiportRuntime.fixed(llm)`. The cache is exact because the server is one process and a restore needs it stopped (D-075). `services/stt` holds `SttProfiles` and the `SttPort` protocol; `services/aiport` stays the only httpx importer (D-167). Rejected: a database read on every request, a client rebuilt per request, the runtime in `web/`.

**D-273 — Validation of the page is `domain/aiport_settings.aiport_draft`: every field optional (empty = default), URL by the D-161 rule, model alias and STT profile by the alias pattern, timeout 5–300, language `^[a-z]{2,3}$` after lower-casing (a Whisper code, the aiport STT contract; aiport checks the exact list), key action `keep` / `replace` / `clear` (replace needs a key of 1–512 characters without whitespace or control character). The URL rule, the alias pattern and the timeout range move from `config.py` to that module, and `config` calls them.**
Architect decision, 2026-12-19. Refines D-161. A refused save writes nothing and the key input comes back empty. Defaults, to confirm: the STT profile follows the model alias pattern, the language pattern.

**D-274 — « Tester la connexion » (`POST /reglages/aiport/verification`) checks the saved effective settings: `GET /api/models` (the alias must be among the granted aliases; no paid run) and, when a profile is set, `GET /api/stt/profiles` (the profile must be among the `profile` fields of the returned objects; `limits` gives the file size, audio duration, timeout and media types). Each part reports one of `ok`, `wrong_key` (401), `unknown_alias` (403, 404, 422), `unknown_profile`, `unreachable`, `timeout`, `busy`, `failed`, `incomplete` (no call), `no_profile`, as distinct French messages; nothing is written.**
Architect decision, 2026-12-19. Refines D-162 (same status mapping, same log line: code and status only). Both contracts are confirmed against aiport. Tests use a fake factory; a real call is `live` (D-167). Rejected: testing the unsaved form (the key would be sent again), a paid minimal run for the LLM check.

**D-275 — The page lives at `/reglages/aiport` (`GET`, `PATCH`, and `POST …/verification`) in `web/routes/aiport_settings.py`, reachable whatever the AI state, linked from a section « aiport » of « Réglages »; the header link is U2's.**
Architect decision, 2026-12-19. Every write is JSON with `200` refusals (D-034, D-050); the check carries the long htmx timeout (D-162).


### Grouped navigation menus (U2, design note `docs/architecture/2026-12-19-u2-grouped-navigation.md`)

**D-260 — The header menus and the current link come from one module, `web/navigation` (`MENUS`, `current(path)`). The current link is found from the request path, by the longest matching path prefix on a segment boundary, not from a `section` key set by each route.**
Architect decision, 2026-12-19, for roadmap U2. `rendering.create_environment` exposes `nav_menus` and `nav_current`, and `_nav.html` loops over them. A new page gets the right mark with no route change, for example `/reglages/aiport` (A2) or L7's pages. The routes' `section` keys become unused. U2 leaves them in place so that the route modules A2 and L7 edit in parallel are not touched. R4's `/audit` removes them, along with `ai.base_context`'s `section` parameter. Rejected: splitting `section` into finer keys (15 route modules to edit, and a key every future page must remember); a prefix table in Jinja (cannot be unit-tested).

**D-261 — The header is four native `<details class="site-nav__menu">` menus: Sport, Nutrition, Progression, Config. On the phone the brand row is followed by one row of the four summaries. Below that row, an open menu's panel overlays the page at full width. From 40rem the summaries sit on the brand row, and each panel opens under its summary (the last one aligned to the right). No menu is open on load. The summary of the menu that holds the current page is styled as current, and the link carries `aria-current="page"`.**
Architect decision, 2026-12-19. Supersedes the L5 / N3 header layout: two link lists, the « Catalogue » `<details>` below 40rem, and four phone rows (193 px). The phone header drops to two rows, about 105 px (97 px as built, R4). `flex-wrap` stays as the fallback for a wide system font. There is no script, so the CSP is unchanged (D-034). One token is added: `--z-nav-panel`. Rejected: in-flow panels (they break the four-across row, or move the page under the finger); opening the current menu on load (the overlay would cover the page heading); keeping the plain lists from 40rem (two markups for one header).

**D-262 — Menus are exclusive through the native `name="site-nav"` attribute of `<details>` where the engine supports it (Safari 17.2+, Chromium 120+). Elsewhere several menus may be open at once. Esc and a tap outside do not close a menu; tapping its summary again does.**
Architect decision, 2026-12-19. The roadmap does not require at most one open menu and excludes a script. Rejected: a first-party script for outside-tap and Esc closing (new script, against the roadmap).

**D-263 — The menu contents, in order. Sport: Historique (also current for `/seances/…` and `/seance-texte…`), Séances types, Exercices, Variables. Nutrition: Journal (`/nutrition`, also `/repas-texte…`), Aliments, Recettes, Plans, Exclusions. Progression: Progression (also `/rm/…`), Objectifs, Corps. Config: Réglages (`/reglages`), aiport (`/reglages/aiport`). Home is marked by the brand only.**
User decision, 2026-12-19 (roadmap U2), with the architect's prefix assignment. New strings: `nav.menu.sport`, `nav.menu.nutrition`, `nav.menu.progress`, `nav.menu.config`, `nav.journal`, `nav.plans`, `nav.exclusions`, `nav.settings`, `nav.aiport`. `nav.nutrition` and `nav.catalog` are removed. The open session page counts as Sport / Historique, since it is a training page.

**D-264 — Plans (`/plans`) and Exclusions (`/exclusions`) get links in the Nutrition menu.**
User decision, 2026-12-19 (roadmap U2). Supersedes D-154 item « No new top-level navigation link (default, to confirm) ». The links from the day panel, « Objectifs » and the warnings stay.

### Speech-to-text from an audio file (S1)

Design note `docs/architecture/2026-12-19-s1-speech-to-text.md`. Architect decisions, 2026-12-19 (roadmap S1, user decision of the same day: file import over HTTP, no in-page recording, the audio forwarded then dropped). No migration, no export change. Items marked « default, to confirm » are reversible.

**D-290 — One exception to « every non-GET request is JSON » (invariant 11, D-034) and to the 64 KiB body limit (D-047): `POST /memo-vocal` with `Content-Type: multipart/form-data` and `HX-Request: true`, matched on the exact path, is let through with its own cap `MAX_UPLOAD_BYTES` = `domain/stt.FILE_MAX_BYTES` (25 MiB) + 64 KiB of multipart overhead. Every other method, path (prefixes, trailing slash, other case included) and media type follows the JSON and 64 KiB rules unchanged; a JSON body on `/memo-vocal` keeps 64 KiB. The `Host`, `Origin` / `Sec-Fetch-Site` checks and device authentication apply to the upload as to every request.**
User decision, 2026-12-19 (roadmap S1: « one documented exception … with its own size cap »). Supersedes the absolute form of D-034 (« Rules out: form-encoded bodies (a file upload later gets its own documented exception) »: this is that exception) and the single limit of D-047; invariant 11 is reworded to name it. The CSRF defence of D-034 relied on JSON forcing a CORS preflight; a multipart form needs none, so the upload keeps the same-origin header check and the `SameSite=Strict` cookie, and adds `HX-Request: true`, a header a cross-site HTML form cannot send and a cross-site `fetch` cannot send without a preflight this server never answers. The middleware knows the bound without a network call (a constant). The security middleware is the outer layer, so a chunked upload body is buffered (in memory, up to the cap) before device authentication rejects an unpaired client; accepted on the LAN (D-013). The precise aiport limit (`limits.max_file_bytes`, possibly lower) is checked by `services/voice_memo` before forwarding. Rejected: a path prefix or any multipart body (wider surface), one route per page (two exceptions), base64 audio in JSON (a script to read the file, a third larger, still a large-body exception), the middleware asking aiport for the limit.

**D-291 — Multipart is parsed with `python-multipart` (new runtime dependency, `>=0.0.20`) through Starlette's parser, subclassed in `web/uploads.MemoryMultiPartParser` with `spool_max_size = MAX_UPLOAD_BYTES` so no part ever rolls over to a temporary file; one `file` part and at most two fields (`cible`, `text`), the form closed in `finally`. The audio lives only in memory (the middleware's bounded buffer, the parser's spool, the httpx request) for the duration of the request; it is never written to disk, never stored in the database, never logged (no size, name, bytes or transcribed text in a log line), and the user's file name is replaced by `audio` before forwarding. Nothing is stored on failure; on success only the text reaches the page, and it is stored only when the user submits it as today (A1 / V1 raw input).**
Architect decision, 2026-12-19. Refines invariant 3 (no file write at all) and D-162 (log line: code, status, upstream code only). Rejected: Starlette's default `request.form()` (spools above 1 MiB to a temporary file that a crash can leave behind), a hand-written multipart parser (a second, security-sensitive implementation), streaming the body straight to aiport (no check of size, type or profile first; the middleware already buffers).

**D-292 — `services/stt.SttPort.transcribe(data, media_type, profile, language, timeout_seconds) -> Transcript(text, language, transcription_id)`; its one adapter `AiportClient.transcribe` sends `POST {base_url}/api/stt/transcriptions` as multipart (one `file` part named `audio` with the media type as its `Content-Type`, `profile`, `language` only when set), with a read timeout of aiport's `limits.timeout_seconds` + 30 s (never the LLM timeout of the settings) and the 10 s connect timeout, and reads `text`, `language`, `id` tolerantly (an empty `text` is returned, not an error). Statuses map to `LLM_ERROR_CODES` plus the transcription-only `STT_ERROR_CODES`: 401 `ai_auth`, 403 / 404 `stt_profile`, 413 `stt_too_large`, 415 `stt_unsupported`, 422 `stt_rejected`, 429 `ai_busy`, 502 / 503 `ai_unavailable`, 504 `ai_timeout`, else `ai_failed`; transport errors as D-162. `_call` gains `files`, `data`, `timeout` and a status map, so JSON and multipart share one request path.**
Architect decision, 2026-12-19. Refines D-086 (aiport now serves transcription too; still no provider, SDK, key or model name in Upkeep), D-162 (same adapter, never retried, never inside a transaction) and D-210 (no recording in the page; an aiport STT endpoint is used from 2.2, for an imported file). Messages are `ai_input.error.<code>` for both sets. Rejected: adding the `stt_*` codes to `LLM_ERROR_CODES` (the meal and report pages would map codes they never get), mapping 403 / 404 to `ai_config` (the message names the model, not the profile).

**D-293 — `services/voice_memo.transcribe(runtime, user_id, memo)` checks before sending, in order: STT configured (`stt_not_configured`), limits readable (`AiportRuntime.stt_limits`, the `LlmError` code), then `domain/stt.upload_problem`: a non-empty file (`stt_no_file`), size ≤ `min(limits.max_file_bytes, 25 MiB)` (`stt_too_large`), a known media type in `limits.media_types` after aiport's aliases (`audio/x-m4a`, `audio/m4a` → `audio/mp4`, …; `stt_unsupported`; an empty or `application/octet-stream` type is taken from the file extension, else forwarded as is for aiport to sniff), the profile among the granted ones (`stt_profile`); a blank transcription is `stt_empty`. `AiportRuntime.stt_limits(user_id)` caches `GET /api/stt/profiles` per user and effective config (dropped by `save`, not cached on failure, dropped after a `stt_too_large`, `stt_unsupported`, `stt_profile` or `stt_rejected` answer).**
Architect decision, 2026-12-19. Refines D-272 (one more cached item in the runtime) and D-274 (the same limits, now enforced). The 25 MiB bound is aiport's default and about half an hour of an iPhone memo: default, to confirm. The page reads the limits through the same cache; when they cannot be read the field still shows, with 25 MiB, aiport's default types and an htmx timeout of 7 200 s + 60 s (the real error comes at upload). Rejected: limits fetched on every upload (an extra call per memo), cached for the process life (stale after a gateway change), no pre-check (a 25 MiB upload to learn the profile is not granted).

**D-294 — UI: on `/repas-texte` and `/seance-texte`, when `AiportRuntime.stt(user)` is set, a separate form « Importer un mémo vocal » (`voice_memo_form.html`, placed before the capture form, since forms cannot nest) posts the file to `POST /memo-vocal` with `hx-ext="ignore:json-enc"`, `hx-encoding="multipart/form-data"`, `hx-include="#texte-saisie"`, the hidden `cible` (`meal` / `session`) and an `hx-request` timeout of `(limits.timeout_seconds + 60) s`; choosing a file starts the upload (`hx-trigger` on change of `#memo-fichier`; there is no submit button), and the re-rendered form is empty, so the same file can be chosen again to retry. The answer is the memo form (status slot: success or the readable refusal, `200`, D-050) and, on success only, the text field wrapper `#texte-champ` out of band with the transcription appended to the text already there (a newline between) and the focus on it; the date and meal fields are untouched. The slot's `data-message` covers the middleware's 413 / 415 and network failures (D-053). The route is 404 without an STT profile; no navigation change.**
Architect decision, 2026-12-19. Refines D-166, D-217 and D-218 (the text field keeps its macro; it gains the wrapper id). No script, no inline style (D-034); every string in `fr.json` (D-036). Defaults, to confirm: append rather than replace, upload on file choice, the form above the text field. Rejected: in-page recording (HTTPS and a script, D-013, D-210), swapping the whole capture form (loses the date and meal chosen), a nested form.

**D-295 — Tests never call aiport: `tests/support/fake_stt.py` scripts `transcribe` and `stt_profiles`, `tests/fixtures/audio/memo.m4a` is a few bytes, `httpx.MockTransport` pins the multipart request and every status mapping; the security tests prove, over every non-GET route of the app, that a multipart body is refused except on `POST /memo-vocal` and that 64 KiB holds everywhere else; a parser test proves no temporary file is created. The live test `test_a_real_aiport_transcribes_a_memo` is `live`, skipped without `UPKEEP_LIVE_AIPORT_STT_PROFILE` (and, like every live case, the URL, model and key variables), and sends `UPKEEP_LIVE_AIPORT_STT_AUDIO` when set, else a one-second silent WAV generated in the test.**
Architect decision, 2026-12-19. Extends D-167 (env-only live settings, excluded by default) and invariant 5.

**D-300 — `/seance-passee` (L7) marks Sport / Historique in the header, like `/seances/…` and `/seance-texte…`: `web/navigation` gives the history link the prefixes `/historique`, `/seances`, `/seance-texte`, `/seance-passee`.**
Release decision (R4 audit), 2026-12-19. Amends D-263: U2 and L7 were built in parallel, so the page that logs a session after the fact marked no menu. It is a training page reached from home and the history, as the session report page is.

**D-301 — « Tester la connexion » checks a voice-only setup (URL, key and STT profile, no model alias): the text line reports `incomplete` without a call and the dictation line checks the profile against `GET /api/stt/profiles` as usual. Only a setup that is neither text-ready nor voice-ready makes no call (`incomplete` / `not_run`).**
Release decision (R4 audit), 2026-12-19. Amends D-274: since S1 a voice-only setup is valid (`AiportConfig.stt_ready` does not need the alias), but the check stopped at the missing alias and never tested the profile.

**D-302 — Routes no longer pass a `section` key to the templates: the current menu and link come from the request path only (D-260). The `section` parameter of `web/ai.base_context` is removed.**
Release decision (R4 audit), 2026-12-19. Completes D-260; no visible change. The brand's `aria-current` on home still comes from the `current` key of the home route (kept: one page, one key).

## Release 2.3.0

### Quantities by portion count (N6, design note `docs/architecture/2026-12-19-n6-portion-count.md`)

Architect decisions, 2026-12-19 (roadmap N6, user request of the same day). They refine D-122, D-140, D-142 and D-234 and supersede none. Items marked « default » were confirmed by the user on 2026-12-20.

**D-310 — Storage: `food_entry.portion_count` and `recipe_item.portion_id` (FK `food_portion`) + `portion_count`, nullable integers in hundredths of the portion (« 1,5 » → 150), `CHECK portion_count > 0` and a pair check (`portion_id` and `portion_count` both set or both `NULL`) on each table; revision `0012` (down `0011`), columns appended after the existing ones. The upgrade sets `portion_count = 100` on every entry holding a `portion_id`. The downgrade clears `portion_id` where the count is not 100, then drops the columns.**
The backfill is exact: D-142 kept `portion_id` only while the grams equalled the portion's grams, so every stored portion was one portion. Portions are never physically deleted, so the foreign keys keep the default `ON DELETE` behaviour. The grams (the facts) survive a downgrade; the counts do not. Rejected: grams computed from portion × count on read (a portion edit would rewrite the past), a `NULL` count read as one portion (two encodings, no pair check), a shared quantity table.

**D-311 — Grams of a count = portion grams × count / 100, rounded half up to whole grams once at write time (`domain/foods.counted_grams` through `indicators.half_up`), and stored as the fact used by every total (invariant 7, D-145). A count is above 0 and at most 50 portions (`COUNT_MAX` 5 000 hundredths), with at most two decimals; else `portion_count_range` (with `max`), `too_many_decimals` or `not_a_number` on field `count`. Grams rounding to 0 are `must_be_positive`; the result is capped by the existing 5 000 g per entry (`entry_too_large`) and 20 000 g per ingredient (`ingredient_too_large`).**
Default confirmed by the user (2026-12-20): the maximum of 50 and the half-up rounding (« 1,5 × 25 g » → 38 g).

**D-312 — One shared rule for entries and ingredients: `domain/foods.resolve_quantity`, with `by_portion` (the count to grams) under it. `PortionRef` and `Counted(grams, portion_id, count)` live in `domain/foods`. `domain/food_log.entry_draft` / `edit_draft` and `domain/recipes.item_quantity` are thin callers. The modes: a count needs a portion and excludes typed grams (`quantity_both`; no portion: `portion_required`); a portion alone is one portion (`_portion_alone`: the chip, two taps, unchanged); typed grams keep the portion, at count 1, only when equal to its grams, else grams only (D-142's rule, kept for « Au poids » and A1). A count without a portion falls back to the stored portion on edit, otherwise `portion_required`: identical for entries and ingredients. Recipe entries in the day log keep servings (D-142).**
A1 sends no count (not in the roadmap); its single-portion rows get count 1 through the grams rule. Rejected: inferring a count from grams (ambiguous, and wrong after a weight change).

**D-313 — A later change of a portion's weight, or its removal, does not change the grams of past entries or recipe ingredients (extends D-122 to `recipe_item`; recipe nutrients do not move either, since D-141 concerns ingredient edits). An unchanged portion and count, or a PATCH with neither count nor grams, keeps the stored grams, even when the portion was removed or its weight changed. A changed count recomputes from the portion's current grams. A removed portion stays shown, is offered as the checked chip tagged « supprimée » in the edit form and can be kept unchanged; a changed count on it is `portion_unavailable` (field `portion`, shown by the chips in both forms). `services/food_log.portion_ref(live=…)` is the one loader of the portion (live, or the stored one even if removed), used by entries and ingredients.**
Default confirmed by the user (2026-12-20). Rejected: recomputing on every save (changing only the meal would move the grams).

**D-314 — Day log UI: in the quantity form, a checked portion chip shows a count stepper (`step_texts` gains a `count` field through `sessions.step_values`, step 0,5, start 1) and the result in grams (« Soit 90 g »), re-rendered by `GET …/saisie` with no write; « Au poids » shows the grams stepper as before. `POST` / `PATCH` bodies gain `count`. The row reads « 2 × un bol · 400 g »; a count of exactly 1 reads as before (« un bol · 200 g »), through one `Display.entry_quantity`; the count reads « 1,5 » (`Display.count`). The legend « Quantité » is shared with the A1 meal-text row. The `depuis` GET parameter (the portion just left) prefills « Au poids » with the grams of the count just left. `forms.tapped_control` with `autofocus` keeps focus on the tapped stepper or chip after a re-render.**
Default confirmed by the user (2026-12-20): step, start and the count-1 text. The chips of the add panel are unchanged (one portion in two taps).

**D-315 — Recipe UI: the ingredient form (add in a result row, edit in the item's `<details>`) becomes one template, `recipe_item_form.html`, with the portion chips of the food, the count stepper or the « Poids (g) » input, and the result line, re-rendered by the new `GET /recettes/{id}/ingredients/saisie` (no write). The stepper and portion chips are macros of the new `_quantity_fields.html`, shared with `food_log_entry_form.html` (invariant 2); the re-render takes the same `depuis` and `pas` parameters as the day form. `services/recipes.search_ingredients` returns each food with its live portions (`IngredientChoice`); `add_form` / `item_form` build the form views through `food_log.quantity_texts`; `add_item` / `update_item` take `portion_id` and `raw_count`. The line reads « 2 × un œuf · 100 g · 140 kcal ».**
Default confirmed by the user (2026-12-20): a new ingredient opens « Au poids » (today's behaviour). Rejected: inputs toggled by CSS `:has()` (json-enc sends hidden inputs, so both quantities would arrive).

**D-316 — The export keeps `format_version` 2 (D-234: added nullable columns); `schema_revision` `0012` announces the columns, which follow schema order in the JSON and as trailing columns of `food_entry.csv` and `recipe_item.csv` (empty cell for `NULL`). Versions 1 and 2 stay readable, so a 2.2.0 export still reads. `tests/support/populated.py` holds a day entry and a recipe ingredient by count, so the round trips and the restore cover them; `test_migration_0012.py` covers the upgrade and its backfill.**
Refines D-234 and D-072.

### Macro charts (N7, design note `docs/architecture/2026-12-19-n7-macro-charts.md`)

**D-330 — The page « Macros »: `GET /macros` (today), `/macros/{date}`, `/macros/semaine` (this week), `/macros/semaine/{date}` (a date that is not a Monday redirects 303 to its Monday; an invalid date is a 404), chart JSON `GET /api/macros/jour/{date}` and `GET /api/macros/semaine/{monday}?nutriment=` (unknown nutrient or non-Monday: 404). `services/macros.day_macros` / `week_macros` read in one snapshot; neighbours are None at the ends of the calendar. Nothing is stored (invariant 9).**
Architect decision, 2026-12-19. Paths are the default, confirmed by the user (2026-12-20). Refines D-068, D-145, D-175.

**D-331 — `services/nutrition_days.nutrition_days_in(connection, user_id, first, last)` is the one read of « each day of a range with its food totals, energy, covering plan and judgements » (`NutritionDay`), batched (`food_log.day_totals_in`, `energy.days_energy`, `nutrition_plans.plans_between` once each, then `domain.nutrition_plans.judge` per day with the day's raised energy target). G1 (`goal_progress._window_in`, adherence, today's view) and the Macros page (N7) both read through it; G1's behaviour is unchanged. The Macros page says what the plan panel says (« 1 800 / 2 500 kcal », « Restant : 700 kcal » / « Dépassé de 200 kcal »: `plan.progress`, `judgement.*`): default, confirmed by the user (2026-12-20). `domain/indicators._monday` becomes the public `monday`.**
Architect decision, 2026-12-19. Refines D-087, D-145, D-175, D-180. The composition lived inline in G1; a second copy in N7 would be a second implementation (invariant 2). The day view (`routes/food_log.day_panels` / `nutrition_plans.day_plan`) keeps its own one-day call (same `judge`); a test pins the equality. Amended by D-320: the day view reads through it too. Rejected: a copy in `services/macros`, a home in `services/nutrition_plans` (import cycle with `services/energy`) or `services/food_log` (no plan or energy there).

**D-332 — The week total of a macro sums eaten and target over the « counted days » only: a day with at least one entry and a target for that macro that day (the energy target already raised by the day's exercise, D-087). Days without entries and days without a target are named under the total, days not marked complete are counted and their number is said. The total is judged by the one rule, `nutrition_plans.judge`, on the sums. A week with entries but no counted day shows the eaten sum only. The week runs Monday to Sunday in `calendar.time_zone` (D-065), `indicators.monday`. (daily gaps and their running sum: D-401; the same count against maintenance: D-422)**
Architect decision, 2026-12-19, default, confirmed by the user (2026-12-20). Rejected: summing the target over all seven days (an unlogged or future day would show a large « remaining »), zero for days without entries. Extended by D-372 (renamed `period_total`, with `entry_days`, also used by the Journal week and month).

**D-333 — The day chart shows one horizontal bar per macro at eaten / target in percent with a marker at 100 %; the absolute numbers are in the text rows, the tooltips (« 1 800 / 2 500 kcal (72 %) ») and the data table. A day without a plan, or without an entry, has no bars. (maintenance marker on the energy row: D-424)**
Architect decision, 2026-12-19, default, confirmed by the user (2026-12-20). Rejected: absolute units with one chart per macro (four charts on a phone).

**D-334 — Chart JSON for categories: `web/charts.category_json(catalog, *, labels, titles, series, axis_key, unit_key, horizontal=False)` over `CategorySeries(label, kind, unit_kind, values, texts, open)` shares the frame of `chart_json` (`_frame`: separators, unit, axis, tooltip, scale) and adds `index_axis` (`x`, or `y` for horizontal bars) and `zero` (the value axis starts at 0). Kinds `bars` and `target` join `line` and `points`; `null` is nothing drawn, never 0 (a day without entry is empty, not zero). `open[i]` draws bar i hollow (a day not marked complete, N3): default, confirmed by the user (2026-12-20). `domain/units.chart_number` reads `NUTRIENT` as grams (one decimal), `charts.SCALES` gives it `decimal`. `static/js/progress-chart.js` draws these in place (no parallel script): `bar` chart when a series is `bars`, `target` as a line-style point marker (rotated for horizontal bars), per-point transparent fill for `open`; still no text, rule or conversion in the script, CSP unchanged. (line `gaps`, zero line and drawing order refined by D-403; maintenance markers: D-425; series slots: D-428)**
Architect decision, 2026-12-19. Refines D-068, D-113. Rejected: `chart_json` with all seven dates (its axis comes from the points, an empty day would vanish), a separate `macros-chart.js`.

**D-335 — « Macros » is the fourth link of the « Progression » menu (`/macros` prefix; `/api/macros/…` marks no menu), and the Nutrition plan panel gains the link « Graphiques des macros » to `/macros/{date}` (`food_log_plan.html`, shown with and without a plan).**
Architect decision, 2026-12-19. Refines D-260.

### Logged energy balance on the goal page (N8, design note `docs/architecture/2026-12-19-n8-logged-energy-balance.md`)

**D-340 — The logged energy balance (N8) is a section of the goal page `/objectifs/{id}` of `body.weight` and `body.body_fat` goals only (any status), after « Progression », with its chart at `GET /api/objectifs/{id}/bilan` (404 for another metric). Girth, performance and nutrition goals show nothing; the catalogue has no fat-mass metric, the fat mass shown is derived from weight and body fat.**
Architect decision, 2026-12-19 (N8, user choice of 2026-12-19: body goal page only). Design note `docs/architecture/2026-12-19-n8-logged-energy-balance.md`. Default confirmed by the user (2026-12-20): the two eligible metrics.

**D-341 — The balance range runs from the local date (D-065) of the goal's `created_at` to today, or to the local date of `status_changed_at` for a closed goal (capped at today). Today is in the range only once it counts; an uncounted today is neither drawn nor counted as « non compté ».**
Architect decision, 2026-12-19 (N8). Defaults confirmed by the user (2026-12-20): creation date as the start (goals have no start field), status date as the end, today only when counted.

**D-342 — A day counts when it is marked complete (N3), its energy intake is known (`"energy"` not in the totals' `incomplete`) and it has an expenditure (E1); its balance is `energy.balance(eaten, expenditure)` (negative: a deficit). Other days are counted by reason: `incomplete`, `no_intake`, `no_expenditure`. The rule is `domain/forecast.day_reason` / `day_balance`, also used by G1's recent rate (its private copy in `services/goal_progress` is replaced, no behaviour change). A complete day with no entry counts as 0 kcal eaten.**
Architect decision, 2026-12-19 (N8, user choice: complete days only). Defaults confirmed by the user (2026-12-20): excluding rather than estimating uncounted days; an empty complete day counts.

**D-343 — The cumulative balance is the exact sum of the counted days' whole-kcal balances (the numbers of each day's energy panel); the estimated fat change is `half_up(cumulative × 1 000 / forecast.KCAL_PER_KG)` grams at each point (never a sum of rounded grams), shown to 0,1 kg with a sign (U+2212 / « + »); kcal are grouped (D-200). Text: « Déficit cumulé : −14 000 kcal ≈ −1,8 kg de gras estimé », « Excédent cumulé : +… », « Bilan cumulé : 0 kcal ».**
Architect decision, 2026-12-19 (N8, user choice: 7 700 kcal/kg, the forecast constant, one value, no setting). Final wording by the ui-designer.

**D-344 — The measured change uses B1's « now » rule (`body.value_on`: trend from two days, else raw): baseline = the value as of the start day, else the first reading in the range; points on reading days after the baseline. The fat-mass change is `body.composition(weight, body fat).fat_g` as of each day, shown only when both are known.**
Architect decision, 2026-12-19 (N8). Defaults confirmed by the user (2026-12-20): trend rather than raw readings; the baseline fallback.

**D-345 — The balance chart has one x label per day of the range, three `weight` series in kg (display step 0,1 kg): the cumulative estimate with gaps on uncounted days, the measured weight change and the fat-mass change. `web/charts.chart_json` gains two optional keywords, `dates` (the axis) and `gaps` (series keys drawn with breaks, JSON key `"gaps": true`); `progress-chart.js` sets `spanGaps: item.gaps !== true`. Without them the JSON is unchanged. Drawn when the range has two days and one counted day; otherwise the empty state « Aucun jour complet depuis le début de l’objectif. ». (`gaps` reused by category charts: D-403)**
Architect decision, 2026-12-19 (N8). Extends D-068 and D-113 additively (one builder, one script, CSP unchanged). Amended by D-321 (the chart is redrawn after a status change).

**D-346 — Nothing of the balance is stored and no migration is added (invariant 9, D-085); `services/goal_progress.goal_balance` reads in one snapshot, in under 20 statements whatever the range; the goal page and the chart JSON each render under 1 s (median) for a goal started a year ago (`tests/integration/test_goal_balance_performance.py`).**
Architect decision, 2026-12-19 (N8). Same target as D-071 and G1.

### Release checks (R5)

**D-320 — The day view panels read through the one judged-day composition: `web/routes/food_log.day_panels` takes the energy, the covering plan and the judgements from `services/nutrition_days.nutrition_day(engine, user_id, date)` (one read transaction over `nutrition_days_in`, D-331), as the Macros day page does. `services/nutrition_plans.day_plan` is removed (its tests read `nutrition_day`, or `active_on` and `domain.nutrition_plans.judge`); `DayPlanView` stays the plan panel's context. No visible change.**
Release decision (R5 audit), 2026-12-19. Amends D-331 (the day view no longer keeps its own one-day call) and D-176 (the plan panel's raised energy target now comes from `nutrition_days`). Kept: `nutrition_plans.active_on` and `energy.day_energy`, small tested reads used as references by the tests.

**D-321 — `static/js/progress-chart.js` also draws a chart canvas that htmx swaps into the page (`htmx:load`, each canvas started once, `data-chart-state` `loading` while it loads). The goal page re-renders the « Bilan énergétique » section out of band with its chart after a status change (formerly without it, so the chart was missing until reload), and loads Chart.js and the chart script whenever the section is shown, so a reopened goal whose chart becomes drawable is drawn too.**
Release decision (R5), 2026-12-19. Amends D-345 (N8 open item). CSP unchanged, no inline script.

## Release 2.4.0

### Saved macro sets (N9, design note `docs/architecture/2026-12-20-n9-saved-macro-sets.md`)

Architect decisions, 2026-12-20 (roadmap N9, user request of the same day), settled in autonomous mode from the coordinator's defaults. They extend D-230 to D-234 and D-311 and supersede none. Items marked « default, to confirm » are reversible.

**D-350 — Storage: a root table `macro_set` (revision `0013_macro_set.py`, down `0012`) holds `user_id`, `name` (1–60), one nullable column per `metrics.NUTRIENTS` key for **one item** (kcal or mg; `energy IS NOT NULL AND energy > 0`, `NULL` = unknown), `created_at` and `archived_at` (archived, never deleted, invariant 8). `quick_entry` gains the nullable `macro_set_id` (FK `macro_set`) and `macro_set_count` (hundredths, `> 0`), both set or both `NULL` (`ck_quick_entry_macro_set_pair`). The downgrade drops the columns, then the table; quick entry values are kept.**
Nothing per 100 g: a set is not a food. Rejected: a hidden `food` per set (it would show up in food search, exclusions, A1 matching and name uniqueness), a separate `set_entry` fact table (a second totals path), a unique index on the name (normalisation and « live only » are rules, checked in `domain` as for foods, D-121).

**D-351 — Logging a set writes one `quick_entry`. Its nutrients are the set's × count, each rounded half up once (`domain/macro_sets.scaled`, through `indicators.half_up`, as D-311). Its label is the set's name at that moment, and it carries `macro_set_id` and the count. The values are facts: editing, renaming or archiving the set never changes past days (unlike recipes, D-141). The entry enters every total through `quick_parts` (D-231), so `day_totals_in` and `nutrition_days_in` keep their signatures, and N4, E1, G1, N7 and N8 count it with no code of their own.**
Rejected: reading the set's values live (the past would move, and it would add a join to the totals path).

**D-352 — Rules:**
- **Name**: 1–60 characters (`NAME_MAX = QUICK_LABEL_MAX`), unique among **live** sets after `text.normalise`. A restore is refused when a live set has the name (`macro_set_name_taken`). Default, to confirm: live-only uniqueness.
- **Nutrients**: those of a quick entry (D-232), through the extracted `domain/food_log.whole_nutrients`.
- **Count**: the N6 count rule, through the extracted `domain/foods.count_input` (0 < count ≤ 50, two decimals, `portion_count_range`). It uses the same stepper (step 0,5, start 1, `food_log.step_texts`).
- **Scaled values**: they must stay within the quick entry ranges (5 000 kcal, 500 g; `macro_set_total_too_large` on `count`), and a scaled energy of 0 is `must_be_positive`. Default, to confirm: the scaled-total limits.

**D-353 — A logged entry is edited as any quick entry (N5 form). A meal or label change keeps its set link. A nutrient change clears `macro_set_id` and `macro_set_count` (`domain/food_log.keeps_set_link`), so « 2 × » is never shown on values that are no longer twice the set. Default, to confirm. The row reads « 2 × Pizza 4 fromages » when the count is not 1 (`Display.quick_label(label, count)`) and keeps the tag « Rapide ».**

**D-354 — UI and routes:**
- **Management page « Plats enregistrés », `/plats`, the third link of the « Nutrition » menu (after « Recettes »): `GET /plats` (`?archives=1`), `GET /plats/nouveau`, `POST /plats`, `GET` / `PATCH /plats/{id}`, `POST` / `DELETE /plats/{id}/archive` (`web/routes/macro_sets`).**
- **Day add panel: the sets come first, in their own group « Plats enregistrés » (tag « Plat »), from `services/macro_sets.loggable` (an empty search shows the 4 sets used most recently, by last log else creation; a search ranks names through `search.rank`, 5 at most). A chip « 1 × » logs one in one tap (two taps from the day). The name opens a count form (`GET /nutrition/{date}/plat?repas=&plat=&count=&pas=`, no write). It posts `POST /nutrition/{date}/plats` `{meal, macro_set_id, count}` and answers like a quick entry (`food_log_changed.html`).**
- **The quick form's add mode gains « Enregistrer comme plat »: the label becomes the set's name (required), and the set and the entry are written in one transaction.**

`services/food_log.search_foods` and `LoggableFood` are unchanged (A1 reads them). Default, to confirm: the name and path, the group above the foods, 4 recent sets. Rejected: merging sets into the food results (changes A1's type and matches).

**D-355 — The export keeps `format_version` 2 (D-234: an added table and nullable columns). `schema_revision` `0013` announces `macro_set` and the two `quick_entry` columns (trailing in `quick_entry.csv`). `tests/support/populated.py` holds a full live set, an archived energy-only set and a quick entry logged from a set at count 1,5, so the JSON / CSV round trips and the restore cover them; `test_migration_0013.py` covers the upgrade from `0012`.**
Refines D-234 and D-072.

### Day log by day, week and month (N10, design note `docs/architecture/2026-12-20-n10-day-log-periods.md`)

Architect decisions, 2026-12-20 (roadmap N10, user request of the same day), settled in autonomous mode from the coordinator's defaults. They extend D-146, D-330 and D-332 and supersede none. Items marked « default, to confirm » are reversible without migration.

**D-370 — The Journal week and month are `GET /nutrition/semaine` (this week), `/nutrition/semaine/{date}` (a valid date that is not a Monday redirects 303 to its Monday; an invalid date, or a week ending past `date.max`, is a 404), `GET /nutrition/mois` (this month) and `/nutrition/mois/{YYYY-MM}` (anything else, a full date included, is a 404; parsed by the new `domain/timestamps.parse_month`). They live in a new read-only router `web/routes/food_log_periods`, included in `web/app.py` before `food_log.router` so the bare paths are not taken by `/nutrition/{date}`.**
Default, to confirm: the paths and the strict month format. Rejected: date-only paths (a typed `/nutrition/semaine` would 404 while `/macros/semaine` works), adding the routes to `routes/food_log.py` (the day view and every write already live there).

**D-371 — A « Jour · Semaine · Mois » switch (`_food_log_switch.html`, links, the current one `aria-current="page"`) sits under the h1 of the day, week and month views; the day view is otherwise unchanged. From a day it opens that day's week and month; from a week or a month, « Jour » and the other period open from the anchor day (`domain/macros.period_anchor`: today when it lies in the period, else its first day).**
As built: the « Semaine » item is not a link when the week would leave the calendar (December 9999, `domain/macros.week_fits` through `Display.view_switch`). The h1 stays « Nutrition » (`food_log.title`) as on the day view.
Default, to confirm: placement and anchor rule.

**D-372 — The total of a macro over any period is the N7 rule (D-332), renamed `domain/macros.period_total` / `PeriodTotal` (formerly `week_total` / `WeekTotal`, no alias), which gains `entry_days`. The daily average (`daily_average(total)`) divides the total's eaten and target sums by its counted days, each rounded half up once (`indicators.rounded_ratio`), judged by `nutrition_plans.judge` so it reads like the plan panel; with entries but no counted day, the eaten sum is divided by the days with entries; with no entry there is no average.**
Default, to confirm: the average's divisor. Rejected: dividing by every day of the period (an unlogged day halves the average), dividing by the days with entries while the total uses the counted days (total ÷ average would not give the counted days).

**D-373 — The Journal week (Monday to Sunday) shows one row per day — « lun. 14/12 » linking to `/nutrition/{date}`, energy eaten / the day's energy target when it has one (else eaten only, « — » without entries), the protein, carbohydrate and fat eaten, the state (terminée, non terminée, sans saisie) — then, for each of the four macros, the total and the daily average with the N7 basis and exclusion lines, and a link « Graphiques des macros » to `/macros/semaine/{monday}`. Its data is `services/macros.week_macros`, so its totals equal the « Macros » week by construction.**
Default, to confirm: the four macros in the summary.

**D-374 — The Journal month is a calendar table, Monday first, rows from `domain/macros.month_weeks`; a day cell links to its day view and shows the day number, the energy eaten as a grouped number without unit (« — » without entries, « ~ » before a partial energy) and the day's state as a class plus a full accessible name; days of the neighbouring months are blank and not read. Below: the total and daily average of the four macros over the month's counted days, and a link « Graphiques des macros » to the Macros week of the anchor day. At 360 px the grid spans the viewport so every cell link is at least 48 × 48 px.**
As built: the weekday column headers are `show.weekday` without `abbr`. Templates cannot build dynamic keys, so `Display` carries the helpers `state_text`, `month_mark`, `entry_days_text`, `month_path_text` and `month_legend`.
Default, to confirm: the cell content, blank neighbouring days, the « ~ » mark.

**D-375 — Interfaces: `domain/macros` gains `DailyAverage`, `daily_average`, `month_of(first)`, `month_weeks(first)`, `period_anchor(days, today)`; `domain/timestamps` gains `parse_month(text) -> date | None` (the one month parser); `services/macros` gains `MacrosMonth(first, days, weeks, totals, previous_month, next_month)` and `month_macros(engine, user_id, first)` (`ValueError` unless the 1st of a month; neighbours None at 0001-01 and 9999-12), sharing a private `_period(first, last)` with `week_macros` (no behaviour change). `week_fits(monday)` (formerly a private `_fits` in `services/macros`) moves to `domain/macros` and is also used by `Display.view_switch`. No new service module.**
Rejected: a `services/food_log_periods` (a second path to the same totals).

**D-376 — The week and month views are read only and store nothing (invariant 9, no migration, export unchanged); each page reads once through `nutrition_days_in` (D-331) whatever the range and renders under 1 s (median) for a month over a year of data (`tests/integration/test_food_log_periods_performance.py`).**
Same target as D-071 and N7.

### Data folder out of the clone (R6, design note `docs/architecture/2026-12-20-r6-data-folder-out-of-clone.md`)

**D-360 — `install.sh` writes the data folder `$HOME/upkeep-data` into a new settings file by default (formerly `$HOME/Upkeep`).**
Architect decision, 2026-12-20 (R6, bug fix). Refines D-192. Why: on a case-insensitive disk (macOS APFS) `~/Upkeep` is the clone `~/upkeep`, so the database, `backups/`, `logs/`, `supervise.lock` and `supervise.pid` land in the clone as untracked files and `upkeep update` refuses. Only new settings files get the new default; an existing `config.yaml` is never rewritten. Default, to confirm: the name `upkeep-data`. Rejected: renaming the clone default (breaks every guide and service file).

**D-361 — `install.sh` selects the clone in step 2 (no write: `app_dir` and whether to clone) and, unless `<clone>/config.yaml` exists, refuses (exit 1) a data folder equal to the clone or inside it, before any write; paths are compared physically (longest existing ancestor through `pwd -P`, the rest collapsed lexically) and lowercased.**
Architect decision, 2026-12-20 (R6). Refines D-192 (every input checked before the first write; one implementation of the clone selection, step 3 only clones). The message names both paths and suggests `--data-dir` and `$HOME/upkeep-data`. A data folder that is a parent of the clone is accepted. Default, to confirm: lowercasing on every system, Linux included (one portable rule; on a case-sensitive disk it only refuses a name differing by case from the clone). Rejected: comparing only when both folders exist (the clone does not exist yet before `git clone`).

**D-362 — `upkeep update` names the cause when the only local changes are the data folder's files: when the clone is on `main` and every entry of `git status --porcelain -z --untracked-files=all` is untracked and lies, on the filesystem (`os.path.samefile` on the path or an ancestor up to the clone, so a data folder above the clone never matches), inside `storage.data_dir`, it refuses with « the data folder … is inside the clone …; move it out of the clone first » pointing to `docs/deployment/mac.md`; any other change keeps the generic refusal.**
Architect decision, 2026-12-20 (R6). Refines D-051 and D-052 (preconditions unchanged: still refused, nothing ignored, nothing moved). Only untracked entries qualify, because a data folder equal to the clone contains every path and an edited tracked file is not data. A data folder inside the clone but gitignored (`.local/dev-data`) leaves the status empty and the update runs. A missing data folder is never « inside ». Rejected: ignoring the data files (hides a live database in a folder `git pull` rewrites), moving them automatically (data loss risk, `config.yaml` is the user's), string comparison (wrong on case-insensitive disks and through symlinks).

**D-363 — The way out is a documented manual procedure, `docs/deployment/mac.md` « Move the data folder out of the clone », referenced from `nas.md` and `jelastic.md`: stop the server, `upkeep backup`, move only the named data entries (`upkeep.sqlite*`: the database, its `-wal`, `-shm`, `-journal` and the `.before-restore-*` copies; the `.tmp-upkeep.sqlite-*`, `.tmp-supervise.pid-*` and `.tmp-restore-*` leftovers; `backups`, `logs`, `supervise.lock`, `supervise.pid`), in `bash` with `nullglob` from inside the old folder, into the new folder, then set `storage.data_dir`, `upkeep migrate` (must report the existing revision), restart, `git status` clean.**
Architect decision, 2026-12-20 (R6). Moving named entries, never the folder, is safe whether or not the old data folder is the clone. An existing install keeps working until moved; only `upkeep update` refuses. Rejected: an `upkeep` command that moves the data (rewrites the user's settings file, runs against a possibly live database).

**D-364 — The launchd agent and the systemd unit are unchanged: they name the clone, its `.venv` and `config.yaml`, never the data folder, which follows `storage.data_dir`.**
Architect decision, 2026-12-20 (R6). Refines D-194: no service file to rewrite after the move; the agent must be stopped with `launchctl bootout` (a killed supervisor is restarted by `KeepAlive`).

### Sets, reps and variables over time (P1, release 2.5.0, design note `docs/architecture/2026-12-23-p1-session-evolution.md`)

Architect decisions, 2026-12-23 (roadmap P1, user request of the same day), settled in autonomous mode from the coordinator's defaults. They refine D-032, D-054, D-062, D-064, D-068 and D-071 and supersede none. Items marked « default, to confirm » are reversible without migration.

**D-380 — The progress page of an exercise gains a section « Évolution des séances » (`#evolution-seances`, after « Évolution », before « Records ») showing one series at a time, chosen by `GET /progression/{id}?serie=<key>` (keys `sets`, `total_reps`, `best_reps`, `top_load`, `total_duration`, `total_distance`, `var_<variable id>`; absent or unknown → the first offered series). The chips are links to `?serie=<key>#evolution-seances` with `aria-current` on the shown one, only with two series or more. The chart JSON is `GET /api/progression/{id}/seances?serie=<key>` (absent or unoffered key → 404; `/api/` origin check, `no-store`).**
Default, to confirm: the heading, the placement, chips as plain links (the « Corps » `?metrique=` pattern) rather than an htmx swap. Rejected: every series on one chart (mixed scales), one chart per series (too long on a phone).

**D-381 — The evolution counts the counted sets of D-064 (work and RM-test sets of live sessions, warm-ups excluded), read through `services/progress.history_in`; sessions sharing a local date (D-065) merge into one point per date (D-068).**
Default, to confirm: RM-test sets included, so « Séries » equals the history's counted sets. Rejected: work sets only (numbers would differ from the history and records).

**D-382 — Series offered: `sets` (number of counted sets) always; `total_reps` (Σ reps) and `best_reps` (max reps of one set) when the exercise has the reps field; `top_load` (weight of the heaviest set) with the weight field; `total_duration` and `total_distance` (sums) with those fields; then one series per numeric variable (D-383), in field display order, measures before settings. A series without any point is not offered; a day without a value has no point, never 0.**
Default, to confirm: the list and its order; no « Volume » series (the strength data table already shows it).

**D-383 — A linked variable is charted when it is a live field of the exercise and numeric (`int`, `decimal` with its scale, `weight`, `duration`, `distance`); enum, bool and text variables, and variables archived or unlinked since, are left out. A set variable's day value is its maximum over the day's counted sets holding a value; a setting's day value is the value of the day's last row (session `started_at`, session id, then row id), counting only sessions that hold a counted set of the exercise: a setting changed within a day shows its last value, the earlier ones stay in the session detail.**
Default, to confirm: the last-row rule for settings (what D-062's prefill carries forward) and leaving archived variables out. Rejected: the maximum for a setting (meaningless for a seat position), several points on one date.

**D-384 — Everything is computed on read (invariant 9), no migration, no export change: `domain/evolution.evolution_series` (pure) from `history_in`, `storage/sessions.values_of` over the history's set ids and the new `storage/sessions.settings_history`, two queries more than the L5 page whatever the history; `services/progress` gains `Evolution`, `evolution_data` and `ProgressView.evolution`. `indicators._daily` becomes the public `daily`; `Series` gains `scale` and `variable_id`; `units.chart_number` / `column_number` take a `decimal` scale; `charts.chart_json` takes `axis_text` / `unit_text` (a variable's label and free unit); `progress-chart.js` is unchanged.**
Rejected: variable values on `LoggedSet` (every `history_in` reader would pay for them), a second chart script, a stored indicator.

**D-385 — The section reuses the D-068 states: a chart from two days of the shown series, else « Une seule journée … » (`progress.chart_one_point`); no counted set: a muted line, no chips, no chart, no table. The caption gives the span and the last value, plus a note for a setting (« valeur de la dernière séance du jour ») or a set variable (« valeur la plus haute du jour »). The data table holds the shown series only (Date, value, newest first), values written by `Display.evolution_value` (a variable through `field_value`: scale, free unit).**
Default, to confirm: the table of the shown series only (two columns at 360 px).

**D-386 — The page with the evolution and the evolution chart JSON each render under 1 s (median of 10, TestClient) over three years of sessions (`tests/integration/test_exercise_evolution_performance.py`, `tests/support/history.build(..., weeks=156)`); the L5 performance test (D-071) stays green.**

### Week energy balance chart (N11, release 2.5.0, design note `docs/architecture/2026-12-23-n11-week-energy-balance.md`)

Architect decisions, 2026-12-23 (roadmap N11, user request of the same day), settled in autonomous mode from the coordinator's defaults. They refine D-330, D-332, D-334, D-345 and D-372 and supersede none. Items marked « default, to confirm » are reversible without migration.

**D-400 — The « Macros » week page `/macros/semaine/{monday}` gains a first section « Bilan de la semaine » (`#bilan-semaine`, before « Énergie ») with its chart JSON at `GET /api/macros/semaine/{monday}/bilan` (invalid date, non-Monday or week past the calendar: 404; `/api/` origin check, `no-store`), built by `web/routes/macros.balance_chart` from the same `services/macros.week_macros` read (no new query, no service change).**
Default, to confirm: the placement first on the page. Rejected: the Journal week (`/nutrition/semaine`), a balance against expenditure (N8 owns it on the goal page).

**D-401 — One bar per day = the day's energy eaten − its energy target (the plan's target raised by the day's exercise, D-087), positive above the target, over the D-332 counted days only (an entry and an energy target; a day not marked complete is counted and drawn hollow through `open`); a line for the running sum of those bars from Monday. An uncounted day has no bar and no line point (`null`, never 0) and the line breaks there (`gaps: true`), resuming from the unchanged running sum on the next counted day. Rule: `domain/macros.running_gaps(key, days)` → `DayGap(local_date, gap, cumulative, open, partial)`, pure, through the existing counted-day rule; its last cumulative equals `period_total(key, days)` eaten − target by construction. (against maintenance, one reference at a time: D-426)**
Default, to confirm: the break in the line. Rejected: reusing `forecast.cumulative_balance` (N8: other counted rule, reference = expenditure), zero for uncounted days, leaving open days out (the energy total of the same page counts them).

**D-402 — The week figures, above the chart (the answer read first; default, to confirm), are the energy `PeriodTotal` (D-332) and its `daily_average` (D-372), not a new sum: « Restant / Dépassé » wording keyed by the judgement state (`macros.balance.week.<state>`, `macros.balance.average.<state>`) with the amount (`Display.kcal`) and the signed net (`Display.signed_kcal`, « + » above the target, U+2212 below), then the N7 basis and exclusion lines (`_macro_basis.html`) and « partiel » when the energy of a counted day is partial. Chart texts are signed kcal; axis « Écart à la cible ». No counted day: no chart, a muted line; no data at all: no section.**
Default, to confirm: « Restant / Dépassé » rather than N8's « Excédent / Déficit », because the reference is the plan target (itself possibly a deficit or a surplus), not the expenditure; « déficit » keeps N8's meaning (eaten below expenditure).

**D-403 — Chart JSON: `web/charts.CategorySeries` gains `gaps: bool = False`, written as `"gaps": true` only when set (the `chart_json` key of D-345; existing JSON unchanged). `static/js/progress-chart.js` already draws a `line` dataset in a bar chart, negative bars, `open` and `gaps`; its changes are the value-axis grid line at 0 drawn in `--color-muted` (others `--color-divider`) when the chart has `zero`, and `order: bars ? 1 : 0` on each dataset so lines and markers draw above bars (the cumulative line stays visible; N7 target markers now sit above their bars too). Still no text, rule or conversion in the script; CSP unchanged. (all-zero axis refined by D-391)**
Default, to confirm: the stronger zero line on every `zero` chart. Rejected: a dedicated JSON key for the zero line.

**D-404 — The week labels are shared: `web/routes/macros._week_labels` serves `week_chart` and `balance_chart`; titles come from the existing `_week_titles` (« lun. 14/12 · non terminée »).**
Architect decision (invariant 2).

**D-405 — Nothing is stored, no migration, no export change (invariant 9); the week page and the balance JSON each render under 1 s (median of 10) over a year of data (`tests/integration/test_macros_performance.py` extended).**
Same target as D-071 and N7.

### Week progress against the planned targets (N12, release 2.5.0, design note `docs/architecture/2026-12-23-n12-week-target-progress.md`)

Architect decisions, 2026-12-23 (roadmap N12, user request of the same day), settled in autonomous mode. They refine D-330, D-332, D-333 and D-400 and supersede none. Items marked « default, to confirm » are reversible by code or text.

**D-410 — Week progress of a macro = eaten ÷ week target. The week target sums the target of every day of the week that has one for that macro (past, today, future); eaten sums what was eaten on those same days (0 on a day without entries; a day not marked complete counts). Days without a target are left out of both sums; those without any macro target are named. Rule: `domain/macros.week_progress(key, days, today)` → `WeekProgress`, judged by `_sum_judgement` (`nutrition_plans.judge`); `plan_coverage(days)` → `PlanCoverage` gives the covered day count and the days without a plan.**
Default, to confirm. Refines D-332 without superseding it: `PeriodTotal` answers « on the logged days, am I on target? », this answers « how much of the week's plan is eaten? ». Rejected: eaten over all days with entries (food on a day without a plan would count against a plan that does not cover it), counted days only (the denominator would grow with logging and never show what is left of the week).

**D-411 — The energy target of each day is N7's (D-087, D-331): a past day or today is raised by its logged exercise, a future day has the plan's base target. The week energy target therefore grows when a session is logged; the current week's page says so.**
Default, to confirm. Rejected: base targets only (the percent would not match the day pages), a forecast of future sessions.

**D-412 — On the current week only, a « Prévu à ce jour » marker per bar sits at the ended days' share of the week target: a day has ended when it is before today (`calendar.time_zone`, D-065) or is today and marked complete (N3). Not shown on past or future weeks, nor where the share is 0.**
Default, to confirm. Rejected: days ended ÷ 7 (wrong when a plan starts mid-week or a training day raises the energy target), a time-of-day fraction of today (needs `now` and reads oddly before a meal).

**D-413 — « Avancement de la semaine » (`#avancement-semaine`) is the second section of `/macros/semaine/{monday}`, after « Bilan de la semaine » (D-400) and before « Énergie »; chart JSON at `GET /api/macros/semaine/{monday}/avancement` (404 as D-400, `/api/` origin check, `no-store`), built by `web/routes/macros.progress_chart` from the same `week_macros` read; no service change.**
Default, to confirm (placement).

**D-414 — The chart is the day chart's shape (D-333) over the week: horizontal bars in percent of the week target, a `target` marker at 100 %, a `points` marker for « Prévu à ce jour », no axis maximum (past 100 % drawn in full); texts « 8 400 / 14 700 kcal · 57 % » (`macros.progress.text`, numbers grouped, U1). `_percent_series` is shared with `day_chart`. The chart JSON format is unchanged; `progress-chart.js` only rings points drawn over bars with the surface colour. (week maintenance marker on the energy row: D-427)**
Default, to confirm: the « · » text form here while the day chart keeps « (72 %) ».

**D-415 — States: no plan on any day of the week → no chart, a muted line; a plan but nothing eaten → 0 % bars with their markers; no data at all → no section.**

**D-416 — Nothing is stored, no migration, no export change (invariant 9); the week page and the progress JSON each render under 1 s (median of 10) over a year of data (`tests/integration/test_macros_performance.py` extended).**
Same target as D-071 and N7.

### Release 2.5.0 checks (R7)

Decisions of the 2.5.0 release milestone, 2026-12-23, closing two open items of N11 (`docs/progress.md`). No migration, no export change.

**D-390 — One minus sign, U+2212, everywhere a negative number is shown: `domain/units.MINUS_SIGN` is written by `Display._signed` (tooltips, tables, figures) and carried by every chart JSON as `"minus"` (beside `"group"` and `"decimal"`, D-201); the tick callback of `static/js/progress-chart.js` writes it before a negative tick (« −1 200 »), falling back to « - » only for a JSON without the key.**
Release decision (R7), closing the N11 open item « hyphen vs U+2212 on negative axis ticks »: the balance chart's axis wrote « -1 200 » while its tooltips and table wrote « −1 200 ». Refines D-201. Affects every chart with negative values (N11 week balance, N8 goal balance). Rejected: a hyphen in the tooltips and tables (U+2212 is the typographic minus of French, already used since N8).

**D-391 — A `zero` chart (N7, N11) whose values are all 0 or none no longer forces the axis to start at 0: Chart.js then centres the empty range on 0 (−1 to 1), so a week exactly on target draws its bars and line on a zero line in the middle of the chart instead of at the bottom of a 0–1 axis.**
Release decision (R7), closing the N11 open item « a week exactly on target draws a 0–1 axis ». Refines D-403. Formatting only in the script (no rule: it reads the values it draws). Rejected: an axis range chosen on the server (a business-looking number for a display concern).

## Release 2.6.0

### Nutrition against the maintenance level (N13, design note `docs/architecture/2026-12-25-n13-maintenance.md`)

Architect decisions, 2026-12-25 (roadmap N13, user request of the same day), settled in autonomous mode from the coordinator's defaults. They refine D-175, D-331, D-332, D-333, D-334, D-401, D-402, D-410, D-411 and D-414 and supersede none. Items marked « default, to confirm » are reversible by code or text, without migration.

**D-420 — Maintenance is E1's day expenditure, `DayEnergy.expenditure` (D-087, D-175: basal × sedentary factor + the day's net exercise kcal, a measured session replacing its estimate), for energy only (protein, carbohydrate and fat have none). `domain/macros.DayMacros` gains `expenditure: int | None = None`, filled by `services/macros.macros_of` from the `NutritionDay.energy` that `nutrition_days_in` (D-331) already reads; no new query, no new service. A day without expenditure (no weight on or before it, or no basal) has no maintenance: never 0, never estimated.**
Rejected: a second `energy.days_energy` call from `services/macros`, a stored daily maintenance (invariant 9).

**D-421 — Wording: the reference is named « Maintenance » (chart legends, markers, chips) and defined once per section as the day's estimated total expenditure, the « Dépense totale » of the « Énergie du jour » panel. Against maintenance the balance uses the day panel's words, « déficit de … », « excédent de … », « à l'équilibre » (`Display.balance_text`, `energy.deficit` / `energy.surplus` / `energy.balanced`); against the target the N7 / N11 words « Restant / Dépassé » stay. A day without expenditure is named « Sans maintenance (poids ou profil manquant) ».**
Default, to confirm (the label « Maintenance » rather than « Dépense estimée »: the user's word, short enough for a 360 px legend; final texts by the ui-designer). Keeps D-402's distinction: « déficit » always means eaten below expenditure.

**D-422 — On the « Macros » pages a day counts against maintenance when it has an entry and an expenditure (the D-332 family: a day not marked complete counts and is drawn hollow, a partial energy counts and is flagged « partiel »); its figure is `domain/energy.balance(eaten, expenditure)`, the « Bilan » of the Énergie panel. Rule: `domain/macros.running_gaps(key, days, reference=TARGET)` gains `reference=MAINTENANCE` (energy only, else `ValueError`), one private `_reference_gap` for both references; `maintenance_total(days)` → `MaintenanceTotal(balance, average, counted, open_days, partial, without_entries, without_expenditure)` takes its balance from the last running sum and its average as `indicators.rounded_ratio(balance, counted)`.**
Default, to confirm. N8's rule (`forecast.day_reason`: complete days with a known intake, D-342) is not used here: switching the reference would drop today and open days that the target view draws, and the week page would hold two day sets. Every day N8 counts shows the same number in both places; when every day with entries is complete with a known energy, the week sums are equal (pinned by a test). Rejected: `forecast.cumulative_balance` (N8's rule), a copy of the balance arithmetic.

**D-423 — Today and future days follow D-411: a past day or today has its expenditure with the exercise logged so far (it grows when a session is logged); a future day has its sedentary expenditure only (body values as of the latest reading, no exercise). The week balance never counts a future day (no entries, D-332); the week progress marker (D-427) sums future days' sedentary expenditure, and the current week's page says so beside the energy note of D-411.**
Default, to confirm. Rejected: leaving future days out of the week maintenance (the marker would compare a partial maintenance with the whole week's target), a forecast of future sessions.

**D-424 — N7 day: when the day has an energy target, an entry and an expenditure, the day chart (D-333) gains a « Maintenance » `points` marker on the energy row at `percent_tenths(expenditure, target)`, its text the eaten amount against maintenance with the percent (« 2 100 / 2 450 kcal (86 %) »). The day page's energy row gains a maintenance line (« Maintenance : 2 450 kcal · déficit de 350 kcal », the amount alone without entries, « Sans maintenance … » without expenditure), shown with or without a plan; the data table gains the maintenance on the energy row.**
Default, to confirm. Rejected: a fifth « Énergie / maintenance » bar (two energy bars with different denominators read as two nutrients), a `target`-kind line marker (same shape as the plan target: colour alone, WCAG 1.4.1).

**D-425 — N7 week, energy only: when a day of the week has an expenditure, the energy week chart (D-334) gains a « Maintenance » `points` marker per day with one (`null` elsewhere, future days included as D-423), texts in kcal; its data is a second table after the existing one (Jour | Maintenance | Bilan; a sixth column would not fit 360 px). Protein, carbohydrate and fat charts are unchanged.**
Default, to confirm (the roadmap lists « N7 day and week » among the charts against the target).

**D-426 — N11 « Bilan de la semaine » shows one reference at a time: chips « Cible » / « Maintenance » as plain links `?reference=cible|maintenance#bilan-semaine` (`aria-current` on the shown one; the « Corps » and P1 `.chart-switch` pattern), shown only when both references have a counted day; the shown reference is the requested one when it has one, else the first that has one (target, then maintenance). The chart JSON `GET /api/macros/semaine/{monday}/bilan?reference=`: absent or `cible` → today's JSON unchanged; `maintenance` → bars and running sum from `running_gaps("energy", days, MAINTENANCE)`, axis « Écart à la maintenance »; another value → 404. The figures above the chart always give both balances that exist (target: D-402 unchanged; maintenance: « Semaine : déficit de 2 100 kcal (bilan −2 100 kcal) », « Par jour compté : … », its own basis and open-day count, and the days without expenditure named).**
Default, to confirm: the toggle rather than a second series (14 bars and two lines over 7 days at 360 px), the target first. Rejected: an htmx swap (the plain link pattern is established), both references on one axis.

**D-427 — N12 « Avancement de la semaine »: a « Maintenance » `points` marker on the energy row at `percent_tenths(Σ expenditure, week energy target)`, the sum running over the days that have an energy target (D-410's days), with a text row « Maintenance de la semaine : 16 800 kcal · mangé 50 % ». Rule: `domain/macros.week_maintenance(days)` → `WeekMaintenance(expenditure, planned_days, without_expenditure)`; when one of those days has no expenditure, no marker and those days are named.**
Default, to confirm (all or nothing; rare: only days before the first weight). Rejected: a second kcal row against maintenance (two energy bars, as D-424), summing only the days that have an expenditure (the marker would sit against a target covering more days).

**D-428 — Series slots of the percent and week charts: eaten 0, target 1, « Prévu à ce jour » 2, maintenance 3; when maintenance is drawn, a missing slot before it is an all-null series of its kind, so maintenance is always the fourth series (triangle, `--chart-4`) and its HTML legend item is `chart-legend__item--4`. Built by one helper `web/routes/macros._slots`. Without maintenance every JSON is unchanged. `static/js/progress-chart.js` is unchanged (it already draws `points` in vertical and horizontal bar charts, ringed over bars, D-414); CSP unchanged.**
Architect decision. Rejected: a dedicated JSON kind or colour key (a script change for a server-side ordering choice).

**D-429 — Nothing is stored, no migration, no export change (invariant 9). The maintenance comes from the one `nutrition_days_in` read per page or JSON (`days_energy`: five queries for any range), so `day_macros` and `week_macros` run the same number of statements as before (asserted). `tests/integration/test_macros_performance.py` gives the year of data a profile and a weekly session so every day has an expenditure, adds `?reference=maintenance` on the week page and the balance JSON, and keeps every median of 10 under 1 s.**
Same target as D-071, D-405 and D-416.
