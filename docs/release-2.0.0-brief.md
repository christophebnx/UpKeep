# Upkeep — Release 2.0.0 brief (training + body + nutrition)

2026-12-16 · Christophe Beneux · Status: **approved by the user on 2026-12-16** for `/build-roadmap` (section 10).

Release 1.0.0 (Rack Overflow, training only) is done and tagged; its brief stays in `docs/release-1.0.0-brief.md` and every decision taken there still holds unless a decision listed in section 9 supersedes it. Order and acceptance criteria of the 2.0 milestones: `docs/roadmap.md`.

## 1. Context and product goal

Upkeep is a full body-transformation tracker built on the Rack Overflow codebase: training, body composition and nutrition in one app, driven by measurable goals. The user is a 47-year-old sedentary beginner, 180 cm, about 100 kg and 31 % body fat, aiming for a fit, energetic body for the decades ahead.

Example goals the app must express and track:

- Body: reach 85 kg and 20 % body fat.
- Performance: run 10 km in 1 h, bench press 100 kg.
- Nutrition: a daily kcal target, a maximum of sugar or fat per day, a plan over a period.

Goals are added, changed and deleted at will.

The app answers three questions every day: where am I against my goals, what did I eat and burn today, and when will I get there at this pace.

## 2. Settled decisions

| Topic | Decision |
|---|---|
| Name | Upkeep. The repository is already renamed; distribution `upkeep`, package `upkeep`, CLI `upkeep`. The name « Rack Overflow » is dropped entirely, no internal nickname (D-080). |
| Versioning | This release is **2.0.0**. Later work is « 2.x » or « later »; « V1 » in older decisions means release 1.0.0. |
| Modules | Training, body, nutrition, energy and forecast share one database and one app. |
| Stack | Unchanged (D-014 to D-016): FastAPI + Jinja2 + htmx, SQLite WAL through SQLAlchemy Core and Alembic, Postgres-compatible SQL, no Docker, hosted on the NAS or Jelastic (D-024, D-076). |
| Settings file | YAML replaces TOML; secrets stay in the `.env` beside it (D-081). |
| Migrations | Nothing is installed: revisions 0001–0004 are squashed into a fresh 0001; no data migration (D-082). |
| Seed data | None. The 41 exercises and the four templates are removed; the user creates everything (D-083). |
| Users | Single user; `user_id` on root tables stays (D-017). |
| Offline | None (D-015). Data is entered in the app once home; free-form input (voice, text, photo) is a 2.x feature, except text meal parsing (section 6). |
| Language | UI in French (D-027); briefs, decisions and dev docs in English; the conversation with the user in French; Claude sessions and agents talk to each other in English (D-089). |
| AI services | Every LLM, speech-to-text and OCR call goes through the user's aiport gateway, behind a port / adapter. Upkeep defines no AI provider: no provider setting, SDK, key or model name; aiport owns them (D-086). |
| External integrations | **None.** No Garmin (scale or watch), no Apple Health, no Strava. Body measurements and exercise energy are entered by hand (D-084). |
| Energy balance | Training expenditure feeds the daily balance: a 1 h run counts against intake (D-087). |
| Provenance | A stored fact may carry its source, method and confidence; each is **optional** (a body-fat reading of unknown origin is valid). Derived numbers are computed, never stored, and shown with the formula or rule that produced them (D-085). |

## 3. Scope

### 3.1 Versions

| Version | Content |
|---|---|
| **2.0.0** | Milestones F0 to R2 of `docs/roadmap.md`: foundation (rename, YAML, squash, no seed), shared core (provenance, metrics, goals), body, food reference, CIQUAL import, recipes and daily food log, nutrition goals and plans, energy and daily balance, goal progress and forecast, AI ingestion with text meal parsing, operations and release. |
| **2.x** | Voice input (speech-to-text) for sessions and meals; session reports parsed into sets; adaptive TDEE and a learned exercise correction factor (needs 3–4 weeks of data); meal generation from targets and exclusions; OCR (nutrition labels, paper training logs); exercise variants (« variant of »); Excel import and %1RM targets (former V1.x). |
| **Later** | AI coaching (session analysis, suggestions, motivation); multi-user; HTTPS (D-013); offline. |

### 3.2 Out of scope for 2.0

Offline mode, PWA, service worker, separate mobile app; HTTPS and reverse proxy; rest timer; work / rest ratio of intervals; unit switch; every external integration (Garmin, Apple Health, Strava, OpenFoodFacts); voice and photo input; OCR; meal generation; adaptive TDEE; AI coaching; social; auto-progression programs; actual multi-user; automatic CI (D-079).

## 4. Domain modules

Five modules on a shared core (goals, metric definitions, provenance, AI ingestion).

### 4.1 Shared core

- **Provenance** (D-085): optional `source` (manual, ciqual, llm_estimate, device, …), `method` (impedance scale, caliper, DEXA, tape, …) and `confidence` (low, medium, high) on the facts where they make sense: body measurements, foods, exercise energy overrides. Stored by stable keys (D-032). Unknown is a valid value, not an error.
- **Metric definitions**: the closed list of metrics a goal or a measurement can target (weight, body fat, girths, daily kcal, a nutrient per day, an exercise performance such as e1RM, best distance or pace over a minimum distance). Each has a canonical integer unit (D-020).
- **Goals**: type (body, performance, nutrition), target metric, comparator (at most, at least), target value, optional deadline, status (active, reached, abandoned). Changed freely; deleting a goal is a soft delete (invariant 8).

### 4.2 Body

- Dated measurements: weight, body-fat %, waist and other girths, typed by hand. Method optional, because impedance body fat swings by about 3 points with hydration.
- Weight shown as a smoothed trend (exponential moving average), not the daily reading; body fat likewise.
- Lean mass derived from weight and body fat (computed, never stored).
- Goal coherence check: compare the lean mass a body goal implies with the current one and flag unrealistic goals. Example: 100 kg at 31 % ≈ 69 kg lean; 85 kg at 20 % = 68 kg lean, so the goal means losing about 15 kg of fat while keeping muscle: coherent. A goal implying a lean-mass gain beyond a plausible rate is flagged.

### 4.3 Training

- Release 1.0.0 as built (catalog, templates, fast logging, history, progress, RM measured or estimated with the formula shown), with an empty catalog at install (D-083).
- New in 2.0: each exercise carries an **energy method** (section 4.5) and a session or session exercise may carry a **measured kcal** override typed by hand (from a watch, say), with its source shown.
- Performance goals target a metric, possibly derived: « 10 km in 1 h » = a pace of 6:00/km or better over at least 10 km in one set; « bench 100 kg » = a 1RM, measured or estimated (D-069).

### 4.4 Nutrition

- **Food reference**: name, aliases, state (raw, cooked, as sold), macros and chosen nutrients per 100 g (kcal, protein, carbohydrate, of which sugars, fat, of which saturated, fibre, salt), provenance (CIQUAL, manual, LLM estimate) and confidence. Looked up once, reused forever. Values in canonical integers (milligrams per 100 g; kcal as an integer, or a fixed scale decided by the architect).
- **CIQUAL import**: the ANSES CIQUAL table is imported in bulk by a CLI command from the official file (section 10, D-088). Imported foods carry source `ciqual` and are never edited in place: the user's corrections create a personal food.
- **Personal portions**: « a bowl of lentils » = X g of a given food, calibrated once. Raw vs cooked is explicit (cooked lentils carry about 2.5 times fewer kcal per gram than dry).
- **Recipes**: compositions of foods with quantities and a number of servings (or a cooked total weight), reusable like a food.
- **Daily log**: entries point to a food or a recipe with a quantity (grams or a portion) and a precision (weighed, estimated); the day can be marked « complete » (logging adherence).
- **Goals and plans**: daily kcal and macro targets, caps on chosen nutrients (sugar, saturated fat, fibre minimum, salt), plans over a period.
- **Exclusions**: refused or limited foods; logging an excluded food shows a warning (meal generation that honours them is 2.x).

### 4.5 Energy

Daily expenditure is split to avoid double counting (D-087):

1. **Basal metabolism**: Katch-McArdle from the latest lean mass; when no body fat is known, Mifflin-St Jeor from the profile (height, birth date, sex) and the latest weight. The formula used is shown.
2. **Non-exercise activity**: one fixed sedentary factor from settings (desk job). Never an « active » factor on top of logged training.
3. **Exercise**: computed per logged session, net of the resting kcal it replaces (a 1 h run at 100 kg over about 8 km ≈ 800 kcal gross, about 700 net).

Each exercise carries an estimation method: running ≈ 1 kcal per kg per km; cycling, swimming and others = METs × kg × hours with a MET value on the exercise; strength = a low flat MET (about 3–5) over the session time; kettlebell higher. A measured kcal value, when typed, overrides the estimate and shows its source.

**Daily target**: the plan's base kcal target plus the net exercise kcal of the day's logged sessions; training and rest days thus get different targets without two settings (D-087).

### 4.6 Forecast (simple version in 2.0)

- Static model: basal + sedentary factor + estimated exercise; daily balance = intake − expenditure.
- Goal ETA shown as a **range**, not a date, from the plan's deficit (or the recent average balance when enough complete days exist) and the 7 700 kcal ≈ 1 kg rule, with an uncertainty band.
- Logging adherence gates the numbers: days not marked complete are excluded from averages, and a reliability indicator shows how many of the last 14 days are complete.
- Daily view: today's target (adjusted for training), eaten, remaining, reliability.
- Adaptive TDEE and the learned correction factor are 2.x.

## 5. Core data model sketch

A first cut for the architects of each milestone to challenge; every name may change. Facts only (invariant 9): nothing derived is a table.

| Module | Entity | Key fields | Notes |
|---|---|---|---|
| Core | `goal` | type, metric key, comparator, target value, deadline, status, `deleted_at` | soft delete |
| Core | `raw_input` | kind (text in 2.0), text, created_at, processing status, prompt / model version | kept for reprocessing |
| Core | `user_profile` (or `app_setting` keys) | height, birth date, sex, sedentary factor | for basal formulas |
| Body | `body_measurement` | measured_at, metric key, value (integer), source?, method?, confidence?, note, `deleted_at` | provenance optional |
| Training | `exercise` (+) | energy method, MET value | added to the 1.0 table |
| Training | `session` (+) | measured kcal?, its source | manual override |
| Nutrition | `food` | name, state, nutrients per 100 g, source, confidence, archived_at | |
| Nutrition | `food_alias` | food, alias | |
| Nutrition | `portion` | food, label, grams | |
| Nutrition | `recipe`, `recipe_item` | name, servings or cooked weight; food + grams | |
| Nutrition | `meal_entry` | eaten_at / local date, meal slot, food or recipe, grams, precision, `deleted_at` | |
| Nutrition | `day_log` | local date, complete flag | adherence |
| Nutrition | `nutrition_plan` | period, base kcal, macro targets, nutrient caps | |
| Nutrition | `food_exclusion` | food or free term, kind (refused, limited) | |

Not tables (computed on read): records, e1RM, lean mass, trends, basal, energy entries, daily balance, ETA.

## 6. AI ingestion pipeline (aiport)

One pipeline for free-form input; in 2.0 only **text meal descriptions** use it (sessions and voice are 2.x).

1. Capture: raw text typed or pasted in the app.
2. (2.x: aiport speech-to-text or OCR.)
3. Store the raw text (`raw_input`), with the prompt and model versions used.
4. Extract: one aiport LLM call returning JSON for a strict schema (meal: items, quantities, units, precision). Upkeep validates the answer against its own Pydantic model and retries once on invalid JSON (D-086).
5. Resolve entities against local data: food aliases, personal portions, recipes.
6. Draft: show the parsed result with unresolved or low-confidence items highlighted.
7. Validate and commit: the user confirms or corrects; corrections enrich aliases and portions.

Rules:

- The LLM never supplies nutrients for a food that exists in the reference. It splits « pasta bolognese plate » into ingredients and quantities; numbers come from the reference. An LLM nutrient estimate is a last resort, flagged, and saved as a low-confidence food with source `llm_estimate`.
- Raw inputs are kept so they can be reprocessed when prompts or models improve.
- AI calls always go through aiport; Upkeep defines no provider (no provider setting, SDK, key or model name). Models are aiport aliases.
- The aiport client sits behind a port in `services/` (protocol) with an HTTP adapter; tests use a fake adapter; a test calling the real gateway carries `@pytest.mark.live`.
- AI is optional: with no aiport configured, the parsing entry is hidden and manual logging is complete.

## 7. aiport contract (as of 2026-12-16)

From the aiport repository (`christophebnx/aiport`), which the architect of A1 reads for the exact contract:

- Synchronous HTTP; native `POST /api/runs` (the reference) and an OpenAI-compatible `/v1/chat/completions`; `stream` defaults to false.
- Authentication by API key; the model is an alias defined in aiport, not a provider model.
- Errors are `ErrorResponse(code, message, details?)`.
- No structured-output field in the common request core: Upkeep validates JSON itself (D-086).
- Speech-to-text and OCR endpoints exist (for 2.x); their size limits are aiport settings.

Upkeep settings: `aiport.base_url`, `aiport.model` (alias) and a timeout in the YAML file; the API key in `.env`.

## 8. Cross-cutting requirements

All of release 1.0.0 still apply (CLAUDE.md invariants, D-034 JSON-only requests, D-036 strings, browser checks at 360 / 1280 px, light / dark, Chromium / WebKit). Additionally:

- Food logging speed: logging a known food with a saved portion takes ≤ 3 taps from the daily view; a search finds a food by alias or accent-free prefix (reuse `domain/search`, D-056).
- The daily view and the goals page render under 1 s (median) on one year of simulated history (food log included).
- Every derived number on screen can show how it was obtained (formula, source, measured or estimated).

## 9. Decisions recorded with this brief

D-080 (Upkeep name), D-081 (YAML settings), D-082 (squashed migrations), D-083 (no seed data), D-084 (2.0 scope, no external integration), D-085 (optional provenance, derived values computed), D-086 (aiport port / adapter, JSON validated by Upkeep), D-087 (energy model and daily target), D-088 (CIQUAL import), D-089 (conversation language). See `docs/decisions.md`.

## 10. Approvals for the unattended run

The user approved this brief on 2026-12-16 for `/build-roadmap`:

- The architect records new decisions without stopping when this brief settles the point, and marks the design note APPROVED FOR AUTONOMOUS MODE.
- On a question this brief does not settle, the architect takes the most conservative option consistent with the brief when it is reversible, records it as a decision marked « default, to confirm », and lists it in `docs/progress.md` under user validations. Only an irreversible or scope-changing question blocks: it goes into `docs/progress.md` and the run moves to the next independent milestone, else stops (`BLOCKED`).
- **CIQUAL (N2)**: the architect fetches the official ANSES CIQUAL file (Etalab open licence, attribution in the UI and docs). If the file cannot be reached from the build environment, the parser is written against its documented format with a synthetic fixture, and running it on the real file becomes a user validation; if the format itself cannot be established, N2 is BLOCKED and the run continues with N3 (manual foods work without CIQUAL).
- Planned stop: end of R2 (release 2.0.0). Criteria marked *(user validation)* are listed in `docs/progress.md` and the run continues.
- Dependencies allowed when a milestone needs them: PyYAML (F0, replacing `tomllib`), httpx (A1, the aiport adapter; already a test dependency through FastAPI's TestClient). Any other dependency needs a measured reason in the design note.
- The branch is pushed at the end of each milestone; no pull request is opened unless the user asks.

## 11. Settled open questions (2026-12-16)

- **Rack Overflow name**: dropped entirely (D-080).
- **Text meal parsing in 2.0**: yes, optional and behind the port (D-086), superseding the « all AI in V2 » rule of D-025.
- **Food reference seed**: bulk CIQUAL import by a CLI command, no lazy online lookup (D-088).
- **Garmin**: no connection of any kind, manual entry only (D-084).
- **aiport contract**: synchronous, JSON validated by Upkeep (D-086).
- **Seed data**: removed; everything is created by the user (D-083).
- **Daily targets**: one base target plus net exercise kcal (D-087).
- **Provenance**: optional; unknown origin is valid (D-085).
