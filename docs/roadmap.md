# Roadmap

# Release 2.2.0 (in progress)

Scope chosen by the user on 2026-12-18: sessions are often logged after the fact, so a session report can come from an audio file the user uploads (for example an iOS Voice Memo). This lifts the « audio » part of the 2.x exclusion (D-250 supersedes D-210 in part). Recording in the browser stays out of scope. The rules are the same as for 2.1.0: `/feature` per milestone, built in sub-sessions coordinated from the main session, acceptance criteria checked locally. Order: **V2 → R4**.

## V2 — Session report from an audio file

Status: implemented; the *(user validation)* item below is open (see `docs/progress.md`).

On the session report capture page (`/seance-texte`), the user picks an existing audio file (`<input type="file" accept="audio/*">`, for example an m4a) and a day. Upkeep sends it to aiport's speech-to-text (contract v1, `POST /api/stt/transcriptions`, the profile set in `aiport.stt_profile`) and keeps only the transcript, never the audio. The transcript then goes through the V1 pipeline unchanged: `session-v1`, draft, corrections, commit into the open session or a new session on the chosen day, past days included (D-216).

The upload is the one `multipart/form-data` route, a written exception to invariant 11 with the same security checks plus a required `Origin`, a required `Content-Length` and a 25 MiB cap. `python-multipart` becomes a runtime dependency. The transcript is shown on the report and can be corrected through a prefilled text report. Session report texts may run to 6 000 characters. Revision `0011` adds the `audio_transcript` kind. Decisions D-250 to D-257; design note `docs/architecture/2026-12-18-audio-session-report.md`.

Done when:
- With fake STT and LLM adapters, uploading an m4a describing « développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10 » for yesterday gives a draft of 6 sets on two resolved exercises. Committing it creates a closed session on that day, exactly as a typed report would.
- No audio byte is written by Upkeep: no file is left in the data folder or the temp folder, and the raw input holds the transcript (`kind = 'audio_transcript'`, the STT profile and id).
- The transcript is visible on the draft. « Corriger le texte » opens the capture form prefilled with it, and submitting creates a new text report.
- Each aiport STT error (unreachable, timeout, auth, profile not granted or unknown, engine unavailable, file too large, unsupported file) and an empty transcript give a readable message on the upload form and store nothing. An LLM failure after transcription leaves the transcript stored and reprocessable.
- The security middleware accepts multipart only on `POST /seance-texte/audio`, only with a same-origin `Origin` and a `Content-Length` under the cap. Every other route still refuses non-JSON bodies, and the 64 KiB cap elsewhere is unchanged.
- Without `aiport.stt_profile`, the upload form is absent and the route is 404. Without `aiport`, everything behaves as in 2.1.0.
- Migration `0010` → `0011` and back are tested (the downgrade is refused while an audio report exists), and the export round trip and restore include an audio report.
- A `live` STT test against a real aiport exists and is excluded by default. *(user validation)* Record a Voice Memo after a session, upload it from Safari on the iPhone, and commit the draft on that day.

## R4 — Release 2.2.0

Steps:
- `/audit` on the whole tree, and fixes inside scope. The R3 audit suggestions (`_engine` defined 15 times, small display duplications, unclosed test connections) are closed or kept as open points with a reason.
- Export and restore round trip with the 2.2 columns.
- Deployment guides (STT profile and `stt:<profile>` grant for Upkeep's key) and CLAUDE.md true for 2.2: the overview names release 2.2.0, and invariant 11 and « Out of scope » match D-251 and D-250.
- Version 2.2.0, a `CHANGELOG.md` 2.2.0 entry (it names the new dependency `python-multipart`), and a local annotated tag `v2.2.0` in the build container only (the user tags `main` after the merge).

Done when:
- `/audit` reports no blocking finding and no docs drift left open.
- Tests green (`not live`), ruff clean, duplicate-code 10/10, `upkeep --version` prints 2.2.0.
- An upgrade from a 2.1.0 database (head 0010) to 2.2.0 (head 0011) is tested.

# Release 2.1.0 (done)

Scope chosen by the user on 2026-12-17: the thousands separator and voice input, both taken from the 2.x list of `docs/release-2.0.0-brief.md` §3. Same rules as 2.0.0 (below): `/feature` per milestone, built in sub-sessions coordinated from the main session, acceptance criteria checked locally. Order: **U1 → N5 ∥ V1 → R3** (N5 added by the user on 2026-12-17; voice is iOS keyboard dictation, user choice 2026-12-17, so the former V2 is merged into V1) .

## U1 — Thousands separator

Every number shown to the user with four digits or more gets a thousands separator, a narrow no-break space (U+202F), as in French typography: « 2 200 kcal », « 12 345 kg », « 1 000 m ». One formatting function used everywhere (`units.format` and the display helpers it feeds); inputs keep accepting digits without a separator, and also accept one typed or pasted. Exports and the CLI are unchanged (machine-readable). Decision D-200 (user request, 2026-12-17).

Done when:
- « 2200 kcal », « 7700 », « 12345 kg » and every chart label, stepper value and summary render with the separator; numbers below 1 000 and decimals (« 1 234,5 ») are right.
- A form accepts « 2 200 », « 2 200 » and « 2200 » and stores the same integer.
- JSON and CSV exports and CLI output contain no separator.
- Browser checks at 360 px show no wrap inside a number.

## V1 — Voice input by dictation: session reports and meals

Voice input is the iOS keyboard dictation typed into a text field (user choice, 2026-12-17): no audio is recorded or sent, Upkeep stays on HTTP (D-013 unchanged) and no speech-to-text endpoint of aiport is used in 2.1. What V1 adds is the parsing of a dictated **session report** into sets, through aiport, reusing the A1 pipeline (raw input stored, one LLM call with a strict schema validated by Upkeep with one retry, entity resolution, draft, commit; D-086, D-160 to D-169): « développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10 » becomes a draft of sets resolved against the exercises and their aliases, with the settings each exercise uses, then is committed into the open session (or a new one). The meal text field of A1 and the new report field are made dictation-friendly (large field, hint that the keyboard microphone works, no autocorrect fight). Decisions D-210 onwards.

Done when:
- With the fake adapter, the example above becomes a draft of 6 sets on two resolved exercises with weights in grams and reps; an unknown exercise is highlighted and can be resolved by search (no exercise is created silently).
- Committing writes the sets to the open session exactly as if logged by hand (same storage, records and e1RM computed as usual); without an open session, a new session is started on the chosen day.
- An invalid JSON answer triggers one retry then a readable error; an aiport error or timeout leaves the raw input stored and reprocessable; without `aiport` settings the entry point is hidden.
- A correction (an alias for an exercise named differently) is reused by the next parse.
- A `live` test against a real aiport exists and is excluded by default. *(user validation)* Dictate a real session report and a meal on the iPhone.

## N5 — Quick macro entry

In the day log, add an entry by its nutrients instead of a food, for when the user knows the meal's totals but has no time to log each food (user request, 2026-12-17): a meal, energy in kcal and optionally protein, carbohydrate, fat (and the other nutrients a plan can judge: sugar, saturated fat, salt, fibre), and an optional short label (« Resto midi »). The numbers typed are the stored facts (canonical integer units, invariant 7); no food is created in the catalogue and nothing is searchable afterwards. The entry counts everywhere a food entry counts: day and meal totals, plan judgement (N4), energy balance (E1), goal adherence and forecast (G1), export and restore. It can be edited and soft-deleted like a food entry; its precision is `estimated`.

Done when:
- From « Nutrition », a quick entry of 850 kcal, 40 g protein, 90 g carbohydrate, 30 g fat at lunch appears in the lunch list with its label and adds exactly those numbers to the day and meal totals, the plan panel, the energy balance and the goals page.
- A quick entry with only kcal is accepted; unknown nutrients stay unknown (not zero) and the day shows that its nutrient totals are incomplete for the nutrients missing, the same way an incomplete food would.
- Plausible ranges refuse absurd values (e.g. 50 000 kcal) with a readable message; numbers accept the thousands separator (D-200).
- Editing and deleting work like a food entry; export `format_version` stays readable and the round-trip and restore tests include a quick entry.
- Two taps to reach the form from the day view on a phone.

## R3 — Release 2.1.0

`/audit` on the whole tree and fixes inside scope; the 2.0.0 open audit points (public domain functions without a named unit test, A1 estimate error paths and nested `items` commit body untested) closed or kept as open points with a reason; export and restore round-trip with the 2.1 tables (quick entries, session reports); deployment guides and CLAUDE.md true for 2.1 (the CLAUDE.md overview still says « Release 2.0.0 (in progress) »); version 2.1.0, `CHANGELOG.md` 2.1.0 entry, local annotated tag `v2.1.0` in the build container only (the user tags `main` after the merge).

Done when:
- `/audit` reports no blocking finding and no docs drift left open.
- Tests green (`not live`), ruff clean, duplicate-code 10/10, `upkeep --version` prints 2.1.0.
- An upgrade from a 2.0.0 database (head 0008) to 2.1.0 (head 0010) is tested.

# Release 2.0.0 (done)

Release 2.0.0 as approved in `docs/release-2.0.0-brief.md`, which holds the content of each module; this file holds the order and the acceptance criteria. Run each milestone through `/feature`, or all of them with `/build-roadmap`, on the session's designated branch (it plays the role of `dev`). A milestone is done when its acceptance criteria pass, the definition of done in CLAUDE.md is met (checked locally: CI is paused, D-079) and its commits follow the git workflow. The branch is pushed at the end of each milestone; the user reviews and merges into `main` through a pull request.

Milestone ids go in the `Milestone:` footer of every commit. Order: **F0 → C1 → B1 → N1 → N2 → N3 → N4 → E1 → G1 → A1 → R2.** N2 (CIQUAL import) may be skipped and come back later if BLOCKED (brief §10); nothing else depends on it. Criteria marked *(user validation)* can only be checked by the user; the run notes them in `docs/progress.md` and continues. Every milestone with UI passes the browser checks: 360 and 1280 px, light and dark, Chromium and WebKit (WebKit skipped where not installed), no external resource, no inline script or style.

Release 1.0.0 (milestones B0, L1a, L1b, L2 to L6) is done; its roadmap is kept at the end of this file for reference.

## F0 — Upkeep foundation

Rename to Upkeep (D-080): package `upkeep`, distribution `upkeep`, CLI `upkeep`, export format `upkeep-export`, snapshot / log names, every `CLAUDE.md`, agents, skills, hooks, the isolation guard, deployment guides (NAS, Jelastic; user and systemd unit `upkeep`). Settings file in YAML (D-081): `config.example.yaml`, PyYAML, same validation. Alembic 0001–0004 squashed into one 0001 (D-082). Seed data removed (D-083). The UI brand becomes « Upkeep ». `CHANGELOG.md` opens an « Unreleased (2.0.0) » section.

Done when:
- `grep -ri "rack.overflow\|rack_overflow"` finds nothing outside `CHANGELOG.md`, `docs/release-1.0.0-*.md`, the 1.0.0 part of this roadmap and superseded decision texts; `uv run upkeep --version` works and `rack` is no longer a command.
- `upkeep migrate --config config.example.yaml` creates the database from scratch at revision 0001 with no exercise and no template, and is idempotent; a database at an unknown revision is refused with a clear message.
- A settings file with an unknown key, a wrong type or invalid YAML is refused (exit 1); `config.yaml` is protected by the hook and the isolation guard like `config.toml` was.
- The full test suite passes with the fixtures it now builds itself (no seed); export / restore round trip still lossless.
- `docs/deployment/*.md` describe the Upkeep install from scratch with YAML settings.

## C1 — Shared core: provenance, metrics, profile, goals

Provenance value types (D-085, optional source / method / confidence by stable keys); the closed catalogue of metric definitions with canonical units (body metrics, nutrition per day, exercise performance: e1RM, best distance, best pace over a minimum distance); user profile (height, birth date, sex, sedentary factor) in settings pages; goals: create, edit, mark abandoned or reached, soft delete; a « Objectifs » page listing goals by type (progress values come in G1; C1 shows target and deadline).

Done when:
- Create the goals « 85 kg », « 20 % de masse grasse », « 10 km en 1 h » (best pace ≤ 6:00/km over ≥ 10 km) and « développé couché 100 kg » (1RM), edit one, delete one (it disappears but stays in the database).
- A performance goal can only target an exercise whose fields allow the metric (pace needs distance and duration; 1RM needs load and reps).
- Units are canonical integers in storage and shown in kg, %, km, m:ss/km (D-020, D-055).
- Domain tests cover each metric definition and goal validation with valid and invalid inputs.

## B1 — Body

Manual body measurements (weight, body fat %, waist and other girths), each with optional method and note; list by date, edit, soft delete; « Corps » page with the latest values, the smoothed trend (EMA, parameters in settings or a documented constant), lean mass (computed), a chart (Chart.js, as in L5) and the goal coherence check of brief §4.2.

Done when:
- A body-fat measurement with no method is accepted and shown as « origine inconnue ».
- With daily weights over 30 days, the trend is shown next to the raw reading; a missing day does not break it (unit-tested EMA with irregular dates).
- 100 kg at 31 % and the goal « 85 kg and 20 % » show lean ≈ 69 kg now vs 68 kg at goal, about 15 kg of fat to lose: coherent; a goal implying a lean-mass gain above the documented plausible rate is flagged with its reason.
- Logging a weight takes ≤ 3 taps from the body page with the last value prefilled (steppers as in L4).
- *(user validation)* Log a week of weights on the iPhone.

## N1 — Food reference and portions

Foods (name, aliases, state raw / cooked / as sold, nutrients per 100 g in canonical integers, provenance, confidence), create / edit / archive (manual foods), search by name and alias (reuse `domain/search`), personal portions per food.

Done when:
- Create « Lentilles vertes, sèches » and « Lentilles vertes, cuites » with their nutrients; « un bol » of cooked lentils = 200 g; both found by typing « lentille ».
- Nutrient values round-trip from display to storage without loss at the chosen scale (property test).
- An archived food stays readable from past log entries (checked again in N3).

## N2 — CIQUAL import

`upkeep food import-ciqual FILE` (D-088): parses the official ANSES CIQUAL file, maps its components to Upkeep nutrients, upserts by CIQUAL code, never overwrites a personal food; attribution in the UI and docs. Brief §10 rules for an unreachable file.

Done when:
- Importing the synthetic fixture twice yields the same foods (idempotent) with `source = ciqual`; missing or « traces » values are stored as unknown, not zero.
- Editing a CIQUAL food in the UI creates a personal copy and leaves the original unchanged.
- The import of the full file runs in < 60 s on the dev machine (measured on the real file if available, else on a generated file of the same size).
- *(user validation)* Run the import on the real file on the NAS.

## N3 — Recipes and daily food log

Recipes (foods with grams, servings or cooked total weight), usable like a food; daily log per local date (D-065) and meal slot, entries pointing to a food or recipe with grams or a portion and a precision (weighed, estimated); edit, soft delete; « Nutrition » day view with totals per meal and per day; mark the day complete.

Done when:
- Log « un bol de lentilles cuites » in ≤ 3 taps from the day view once the portion exists; totals update in place.
- A recipe « Bolognaise maison » (4 portions) logged as one portion counts a quarter of its nutrients; editing the recipe later changes past days only if the decision recorded by the architect says so (default: entries keep pointing to the recipe; the choice is a recorded decision).
- A soft-deleted entry leaves the totals but stays in the database; an archived food still shows in past days.
- The day view renders under 1 s (median) on one year of simulated food log.

## N4 — Nutrition goals, plans and exclusions

Nutrition plan over a period (base kcal, protein / carbohydrate / fat targets, caps on sugar, saturated fat, salt, a fibre minimum); nutrition goals of C1 bound to it; exclusions (refused, limited); day view shows target vs eaten per nutrient and warns on an excluded food.

Done when:
- A plan of 2 200 kcal with a sugar cap of 50 g shows « restant » and an over-cap state when exceeded.
- Two plans cannot overlap; a past day is judged against the plan active on that day.
- Logging a refused food shows a warning but is not blocked.

## E1 — Energy and daily balance

Energy method and MET value per exercise (catalog form), measured kcal override on a session with its source, basal (Katch-McArdle, else Mifflin-St Jeor), sedentary factor, net exercise kcal, daily balance; the daily target = plan base + net exercise kcal (D-087). The day view (becoming the home page or linked from it, ui-designer decides) shows target, eaten, burned, remaining and how each number was computed.

Done when:
- 100 kg, 31 % fat → basal by Katch-McArdle from lean mass ≈ 69 kg; without body fat, Mifflin-St Jeor from the profile, and the formula shown says which.
- A 1 h run of 8 km at 100 kg gives ≈ 800 kcal gross and ≈ 700 kcal net (unit tests with the worked figures of the brief); a typed 650 kcal from a watch replaces the estimate and shows its source.
- A training day's target exceeds a rest day's by the day's net exercise kcal.
- Nothing energy-related is stored except the per-exercise method, the MET value and manual overrides (invariant 9).

## G1 — Goal progress and forecast

Progress per goal (current value from stored facts: trend weight, latest body fat, best pace, measured or estimated 1RM, nutrition adherence), distance to target, ETA as a range (brief §4.6), reliability indicator (complete days in the last 14), « Objectifs » page and a summary on the home page answering the three daily questions.

Done when:
- « 85 kg » shows the trend weight, the remaining kg and an ETA range from the plan's deficit; with fewer than the documented minimum of complete days, the ETA says it is unreliable.
- « 10 km en 1 h » reads the best qualifying set (distance ≥ 10 km); a 5 km run does not count.
- « développé couché 100 kg » shows measured vs estimated with the formula (D-069).
- The goals page renders under 1 s (median) on one year of simulated history.

## A1 — AI ingestion: text meal parsing

`raw_input` storage, aiport port and HTTP adapter (D-086), meal extraction schema and prompt, validation with one retry, entity resolution against food aliases, portions and recipes, draft view with unresolved and low-confidence items highlighted, commit into the day log, corrections saved as aliases and portions, last-resort `llm_estimate` foods flagged.

Done when:
- With the fake adapter, « une assiette de pâtes bolognaise et un yaourt » becomes a draft of resolved items; nutrients come only from the reference; an unknown item is highlighted and can be resolved by search or saved as an `llm_estimate` food at low confidence.
- An invalid JSON answer triggers one retry then a readable error; an aiport error or timeout leaves the raw input stored and reprocessable.
- Without `aiport` settings, the entry point is hidden and nothing else changes.
- A correction (« un bol » → 250 g) is reused by the next parse.
- A `live` test against a real aiport exists and is excluded by default. *(user validation)* Parse a real meal through the user's aiport.

## R2 — Operations and release 2.0.0

`install.sh` completed for 2.0, for any macOS or Linux host, the NAS being one option among others (user request, 2026-12-16; it exists since 1.0.0 and installs uv, the clone, the dependencies, the settings file and the database): optional CIQUAL import from a given file or folder (`UPKEEP_CIQUAL_FILE`, N2's command); a `.7z` archive is extracted with the first tool found among `7zz`, `7z`, `7za` and `bsdtar`, else the script stops and asks for the extracted folder (no host-specific tool assumed), the `aiport` section written commented out in a new settings file, optional start at boot (`--service`: a systemd unit on Linux, a launchd agent on macOS; on a host with neither (Synology DSM, say) it prints the start command to register with the host's own boot mechanism), optional first pairing code (`--pair NAME`), `--help`, and `--data-dir` as an alternative to `UPKEEP_DATA_DIR`; still idempotent, never overwrites settings or data. Export (`upkeep-export`, `format_version` 2) holds every new table; restore unchanged in principle and tested on the new schema; NAS and Jelastic guides updated for 2.0; WebKit run; `CHANGELOG.md` 2.0.0 entry; local annotated tag `v2.0.0` (`/release`).

Done when:
- Restoring a backup on a blank instance yields identical data, food log and body measurements included (test).
- The export contains every stored fact and re-reads without loss (test).
- `install.sh` is tested: `shellcheck` clean when available (skipped otherwise), and an integration test runs it from the clone with a stub `uv` on the `PATH` in a temporary home: first run creates the settings file and calls `migrate`, a second run changes nothing, an existing settings file is kept, an invalid `--data-dir` is refused; `--service` writes the unit or agent file without starting it in the test.
- `docs/deployment/*.md` use `install.sh` as the first step and keep the manual steps as the explanation.
- `/audit` reports no duplicated responsibility, layering leak or docs drift left open.
- *(user validation)* Install 2.0.0 on the NAS from the guide; pair the iPhone; a week of real use (training, body, food).

**Planned stop** at the end of R2.

---

# Release 1.0.0 (done)

Kept for reference; names are those of 1.0.0 (Rack Overflow, `rack`).

## B0 — Bootstrap

- Initialise the template: package `rack_overflow`, distribution `rack-overflow`, CLI `rack`; fill the `TODO(project)` markers from the brief.
- `uv sync` (versioned `uv.lock`), `uv run pre-commit install`.
- Check the Claude Code hooks: a read of a secret file is blocked, an edited Python file is formatted, a commit or push on `main` is blocked.
- Write the project docs from the brief: decisions D-014 to D-043, roadmap, architecture overview, `docs/ui-spec.md` global rules.
- Run ruff, duplicate-code and the tests locally. Push, then stop for the user.

Done when: the B0 commits are pushed, local checks pass, the hooks are confirmed working, no `TODO(project)` marker is left.

## L1a — Technical foundation

App factory and `rack serve`; configuration (machine settings file + secrets file, loaded once, passed explicitly); SQLAlchemy Core + Alembic with the full schema of brief section 7 and `rack migrate`; daily backup and `rack backup` (D-037); base layout (Jinja2, vendored htmx + `json-enc`, CSS tokens light / dark, `locales/fr.json`); security middleware (D-034); isolation guard (D-043); Playwright set-up on Chromium and WebKit (D-042). The template `hello` command and `domain/greeting.py` are removed.

Done when:
- `rack migrate` creates the database from scratch and is idempotent; a migration test runs upgrade from empty on a temp database.
- `rack serve` serves the home page; it renders at 360 and 1280 px, light and dark, in Chromium and WebKit, with no external resource and no inline script or style.
- A non-GET request without `Content-Type: application/json` gets `415`; a foreign `Origin` gets `403`; a wrong `Host` is refused; the security headers are on every response.
- `rack backup` writes a dated, consistent copy; retention keeps 30; a corrupt database is never backed up nor deleted.
- The isolation guard fails a test that writes under the real home, reads a secret file or opens a non-loopback connection.

## L1b — Per-device authentication and NAS deployment

`rack device add | list | revoke`, pairing page, hashed token cookie (D-040); every route except pairing and static assets requires a paired device; `rack supervise` (D-038); `rack update`; NAS install docs (LAN only during development, D-013).

Done when:
- An unpaired browser is redirected to the pairing page; a valid code pairs it once; an expired, reused or wrong code is refused; attempts are limited.
- A revoked device loses access on its next request.
- The cookie is `HttpOnly`, `SameSite=Strict`, and `Secure` only when `[server] https = true`.
- `rack supervise` restarts a crashed server with an increasing delay and rotates logs (tested with a fake server process).
- *(user validation)* Installed on the NAS from the docs; after a NAS reboot the app answers on the LAN; the iPhone pairs.

**Planned stop** at the end of L1b for the user validation.

## L2 — Catalog: exercises and variables

Variables (shared, created in the UI), exercises, `exercise_field` (D-031), aliases, fuzzy search, exercise seed of brief section 6.1.

Done when:
- Create a « Siège » setting variable (enum 1–10) in the UI and link it to « Presse à cuisses » and « Développé couché machine », with no schema migration.
- Create « Kettlebell swing » with discrete loads 16 / 20 / 24 kg; create « Vélo » with duration and distance plus a « Résistance » measure variable created in the UI.
- An unused variable can be archived; a variable linked to exercises with history cannot be deleted; archiving an exercise with history deletes no data.
- « Développé couché » is found by typing « DC », « bench » or « developpe ».
- Catalog pages pass the browser checks (360 / 1280 px, light / dark, Chromium / WebKit).

## L3 — Session templates (menus)

Templates as ordered slots (exercise or menu), indicative targets, template seed of brief section 6.1 (Salle A, Salle B, Maison, Cardio).

Done when:
- Create « Salle 1 » with a « Tirage » menu slot offering three exercises; reorder slots; archive a template.
- The four seed templates exist after `rack migrate` on an empty database, and seeding twice creates no duplicate.
- Template pages pass the browser checks.

## L4 — Session logging

Start a session (empty or from a template), pick from menus, add an exercise by search, prefill sets and settings, steppers and discrete values, ✓ with server-side record detection, set types, optional variables collapsed, layout by category, resume an open session, close with a summary.

Done when:
- A full session from « Salle A » is logged in the browser test, at 360 px in WebKit.
- Speed targets (brief section 4): an unchanged set is confirmed in 1 tap, a modified set in ≤ 3 taps, a session starts from a template in ≤ 3 taps, no keyboard in the nominal path (counted in the browser test).
- Server handling of a set confirmation < 100 ms on a database with one year of simulated history.
- A failed request keeps the form values and shows « Non enregistré, réessayer »; the button is disabled while its request runs.
- Settings are prefilled from the last session with the same exercise; sets from its last performance, else the target.
- *(user validation)* A real session at the gym on the iPhone.

## L5 — Minimal tracking

History (list, detail, correction, soft delete), per-exercise last performance, records and chart, indicators by category, RM measured / estimated with selectable formula, sessions per week.

Done when:
- Changing the formula recomputes estimates without touching measured RMs.
- A measured RM wins over an estimate on display; an estimate above an older test is flagged.
- Warm-up sets and sets above 12 reps are excluded from estimation.
- A corrected set changes the indicators; a deleted session disappears from history and indicators but stays in the database.
- Charts render in < 1 s with one year of simulated history.

## L6 — Operations and release 1.0.0

JSON and CSV export (UI and `rack export`), `rack restore`, NAS and Jelastic install and update docs, NAS ↔ Jelastic migration docs, release 1.0.0.

Done when:
- Restoring a backup on a blank instance yields identical data (test).
- The export contains every stored fact and re-reads without loss (test).
- The Jelastic docs put the database on the node's local disk, never a network volume.
- `CHANGELOG.md` has the 1.0.0 entry and a local annotated tag `v1.0.0` exists (`/release`).
