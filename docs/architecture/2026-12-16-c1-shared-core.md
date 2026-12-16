# C1 — Shared core: provenance, metrics, profile, goals (design note)

Status: IMPLEMENTED (milestone C1, branch `claude/upkeep-c1`). Implements roadmap C1 and brief §4.1 / §5 as approved on 2026-12-16; new decisions D-100 to D-103. No decision is superseded, no released data format changes meaning (the export gains a table, announced by `schema_revision`, D-072), no data is at risk, and every user-visible behaviour is in the roadmap or the brief.

**User validations (defaults confirmed by the user on 2026-12-16)**:
1. **Girths and height stored in millimetres** (D-101, D-102): shown and typed in cm with one decimal (« 95,5 cm », « 175,5 »). Confirmed: the tenth of a centimetre is the wanted precision.
2. **Sedentary factor default 1,20, range 1,00–1,50** (D-102): read as 1,20 when absent; a value outside the range is refused (`sedentary_range`). Confirmed: the default and the bounds (E1 multiplies the basal rate by it).

**Deviations of the implementation from the text below** (the text keeps the original design; this list wins):
- **Shared form helpers.** `domain/catalog.unit_input(problems, name, kind, raw, *, required, scale=None)` (a number typed in display units → canonical integer, unit code with the typed `value`) and `catalog.choice_input(..., required=True)` (`required=False`: empty → `None`, stripped) are the one parsers of every form; `provenance`, `profile`, `goals` and `progress` use them, no private copy.
- **`MetricDefinition.needed_quantities`**: `needs` as a tuple in `CORE_QUANTITIES` order, the one source of the « needs » parameter of `exercise_not_allowed` and of the form's explanation.
- **`needs_text`** (`web/display`): core quantity keys as words; `forms.problem_text` uses it for a `needs` problem parameter, `Display.needs` for the form.
- **`PACE` parsing**: a bare number is refused with `bad_pace` (« 6 » would read as 6 s/km); only « m:ss » is accepted (D-101 amended after review).
- **`GoalForm.exercise_id`** is an `int | None` (the route parses the select through `forms.select_id`), not text.
- **`Profile.factor`** is a property (the stored factor, else `DEFAULT_SEDENTARY_FACTOR`); `Profile.sedentary_factor` stays `None` when not given.
- **Per-field error override.** `web/forms.form_errors` looks for `catalog.error.<code>.<field>` before `catalog.error.<code>`: used for `not_a_number` on the profile height (« Nombre attendu en cm … »). Add such a key instead of a new error code.
- **Goal form with no compatible exercise** hides the comparator, target, minimum distance, deadline and name fields (not only the submit button): only the explanation, the « Voir les exercices » link and « Annuler ».
- **Test files**: `tests/unit/test_c1_catalogue.py` (catalogue, units, `parse_day`), `tests/integration/test_profile_settings.py` (profile page; the design's `test_profile.py` is the unit test), `tests/e2e/test_goal_pages.py` (browser; the design's `test_goals.py`), `tests/integration/test_c1_review_fixes.py` (review-round regressions, among them the bare pace); `test_c1_done_when.py`, `test_goals_service.py`, `test_metrics.py`, `test_provenance.py`, `test_goals.py`, `test_profile.py` as planned.

## Context

Request: build the shared core of release 2.0.0 that B1 (body), N1 (foods) and later milestones reuse: one provenance value type, the closed catalogue of metric definitions with canonical units, the user profile in the settings page, and goals (create, edit, mark reached or abandoned, soft delete) with a « Objectifs » page showing target and deadline (roadmap C1; brief §4.1, §5, §10).

Current state (after F0):
- Schema at revision `0001` (`storage/schema.py`, `storage/migrations/versions/0001_initial_schema.py`); no goal, profile or provenance column anywhere.
- Per-user settings: `app_setting (user_id, key, value text)` through `storage/app_settings.get` / `put`; only `rm.formula` is stored (`services/progress.RM_FORMULA_KEY`).
- Settings page: `GET /reglages` and `PATCH /reglages` (formula) live in `web/routes/progress.py` with `settings.html` / `settings_formula.html`; the export links are in its « Données » section.
- Exercise fields: `exercise_field.core_quantity` in `vocabulary.CORE_QUANTITIES` (`reps`, `weight`, `duration`, `distance`) or a variable (D-031). Only core quantities drive computations (D-018), so they decide which performance metric an exercise allows.
- Units: `domain/units` parses and formats `weight` (g ↔ kg), `distance` (m ↔ km / m), `duration` (s ↔ m:ss), `decimal` (scale), and formats `pace` (s/km), `speed`, `density`. No percent, length (cm), kcal or milligram kind.
- Local date parsing: `domain/progress._iso_day` (private) and `_date` (RM entry). Today's local date in a route: `web/routes/history.local_today`.
- Form refusals: `domain/catalog.Problem` / `CatalogError` / `text_input` / `choice_input` / `raise_if`, rendered by `web/forms.form_errors` (key `catalog.error.<code>`), `200` re-render (D-050).

## Chosen design

### 1. Provenance value type (D-085, D-100)

**Domain** — new `domain/provenance.py`:
- `Provenance(source: str | None, method: str | None, confidence: str | None)`, frozen dataclass; `UNKNOWN = Provenance(None, None, None)`; `is_unknown`.
- `provenance_draft(problems, raw_source, raw_method, raw_confidence, *, sources, methods, confidences) -> Provenance`: each part optional; empty or missing → `None`; a value outside the subset the caller allows → `Problem(<part>, "invalid_choice")` (fields named `source`, `method`, `confidence`). Reuses `catalog.choice_input` semantics but an empty value is not `required`.
- Key sets live in `domain/vocabulary` (they become `CHECK`s, D-046):
  - `PROVENANCE_SOURCES = ("manual", "ciqual", "llm_estimate", "device")` — `manual`: typed by the user from their own knowledge; `ciqual`: CIQUAL import (N2); `llm_estimate`: a last-resort LLM estimate (A1); `device`: a number read on a device and typed by hand (watch, scale display; D-084: never a connection).
  - `PROVENANCE_METHODS = ("scale", "impedance", "caliper", "dexa", "tape")` — how a body value was measured.
  - `PROVENANCE_CONFIDENCES = ("low", "medium", "high")`.

**How a table embeds it** — new `storage/schema.provenance_columns(*, sources=None, methods=None, confidences=None) -> list[sa.SchemaItem]`, like `_values()`: for each part given a subset (a tuple of keys from the vocabulary tuple above), one column and one check:

| Column | Type | Null | Check (name by convention) |
|---|---|---|---|
| `source` | `Text` | nullable | `ck_<table>_source`: `source IN (<subset>)` |
| `method` | `Text` | nullable | `ck_<table>_method`: `method IN (<subset>)` |
| `confidence` | `Text` | nullable | `ck_<table>_confidence`: `confidence IN (<subset>)` |

`NULL` is « unknown » and passes the check (SQL `IN` on `NULL` is not false, as for `exercise_field.core_quantity` today). A table embeds only the parts that make sense (a food has no `method`); the column names never vary, so one mapper serves every table. Its migration writes the literal lists (migrations never import `schema` or `domain`).

**Storage** — new `storage/provenance.py`: `values(provenance) -> dict[str, str | None]` (only for the columns the table has: `values(p, table)` keeps keys present in `table.c`) and `of(row) -> Provenance` (missing columns read as `None`). The one row ↔ value mapping of B1, N1 and E1.

**Display** — `web/display.Display.provenance(p)`: « origine inconnue » when `is_unknown`, else the labels of the known parts joined by « · » (`provenance.source.<key>`, `provenance.method.<key>`, `provenance.confidence.<key>`). Form inputs for provenance are B1's (ui-designer), from the same keys.

C1 creates no table with provenance (goals carry none); the helper, the mapper and the display are built and unit-tested here against a scratch table so B1 and N1 start from them.

### 2. Metric catalogue (D-101)

**Domain** — new `domain/metrics.py`, the one closed catalogue of what a goal (C1, N4, G1) or a measurement (B1) can target:

```python
@dataclass(frozen=True)
class MetricDefinition:
    key: str  # stable, "<family>.<name>", stored as is
    family: str  # BODY | PERFORMANCE | NUTRITION (= goal type)
    kind: str  # a domain/units kind: parse, format, canonical unit
    comparators: tuple[str, ...]  # allowed; the first is the default
    needs: frozenset[str] = frozenset()  # core quantities an exercise must record (performance)
    needs_min_distance: bool = False  # best pace: a minimum distance per set
    methods: tuple[str, ...] = ()  # provenance methods a measurement may carry (body)
```

`METRICS` (ordered tuple, the display order), `BY_KEY`, `get(key)` (unknown → `MetricError("unknown_metric")`), `of_family(family)`, `FAMILIES = (BODY, PERFORMANCE, NUTRITION)`, `NUTRIENTS` (nutrient keys, below), `allows(metric, core_quantities) -> bool` (`metric.needs <= core_quantities`), `check_value(metric, value)` (canonical; `must_be_positive` when ≤ 0, `percent_too_large` above 100 %, `too_large` above `units.MAX_VALUE`; a metric with a `value_range`, every body metric since D-114, checks that range alone: `out_of_range_<kind>`).

The catalogue (labels `metric.<key>` in `fr.json`):

| Key | Family | Kind (canonical unit → display) | Comparators (default first) | Needs / methods |
|---|---|---|---|---|
| `body.weight` | body | `weight` (g → « 85 kg ») | at_most, at_least | methods `scale` |
| `body.body_fat` | body | `percent` (tenths of a percent → « 20 % », « 20,5 % ») | at_most, at_least | `impedance`, `caliper`, `dexa` |
| `body.waist`, `body.hips`, `body.chest`, `body.neck`, `body.arm`, `body.thigh` | body | `length` (mm → « 95,5 cm ») | at_most, at_least | `tape` |
| `performance.e1rm` | performance | `weight` (g → kg) | at_least | needs `reps`, `weight` |
| `performance.best_distance` | performance | `distance` (m → km / m) | at_least | needs `distance` |
| `performance.best_pace` | performance | `pace` (s per km → « 6:00 /km ») | at_most | needs `distance`, `duration`; `needs_min_distance` |
| `nutrition.energy` | nutrition | `energy` (kcal → « 2 200 kcal ») | at_most, at_least | — |
| `nutrition.protein`, `nutrition.carbohydrate`, `nutrition.sugars`, `nutrition.fat`, `nutrition.saturated_fat`, `nutrition.fibre`, `nutrition.salt` | nutrition | `nutrient` (mg → « 50 g », « 5,5 g », « 0,25 g ») | at_most, at_least (fibre and protein: at_least first) | — |

`NUTRIENTS = ("energy", "protein", "carbohydrate", "sugars", "fat", "saturated_fat", "fibre", "salt")` (brief §4.4); a nutrition metric key is `nutrition.<nutrient>`. Nutrition goals are amounts **per day**.

Performance semantics, read by G1: `e1rm` = the 1RM, measured wins over estimated (D-069); `best_distance` = the longest distance of one counted set; `best_pace` = the fastest pace of one counted set whose distance is at least the goal's `min_distance_m` (« 10 km en 1 h » = `best_pace`, at most 360 s/km, `min_distance_m` 10 000).

**Units** — `domain/units` gains four kinds, parse and format both ways (D-055 rules: decimal comma, field error codes, unit keys only):
- `PERCENT` (tenths of a percent; one decimal in input, « 20 » or « 20,5 »; shown without trailing zero; `unit.percent` « {value} % »).
- `LENGTH` (millimetres; input in cm with one decimal; `unit.cm` « {value} cm »).
- `ENERGY` (whole kcal; `unit.kcal` « {value} kcal »).
- `NUTRIENT` (milligrams; input in g with up to 3 decimals, lossless; `unit.g` « {value} g »).
- `PACE` becomes parseable: typed as a duration (m:ss) and read in seconds per km, shown « 6:00 /km » (format unchanged).
- `input_unit_key` covers the new kinds. Thousands are not grouped in V1 (« 2200 kcal »), as for every number today.

Kinds are a units concern; the metric only names its kind, so B1, N1 and N4 format through `units.format(metric.kind, value)` and `web/display.Display.value` / a new `Display.metric_value(key, value)`.

**Referencing a metric** — every other module stores and passes the **key** (`text`), never a copy of the definition, and resolves it with `metrics.get`. The key is not a database `CHECK` (D-101): the list grows with B1 / N1 / N4 in code, and a `CHECK` would rebuild every referencing table at each addition. Keys are never renamed or removed (like enum keys, D-032 / D-054).

### 3. User profile (D-102)

**Storage** — `app_setting` keys, no new table (reuse `storage/app_settings`; the one per-user settings store): `profile.height_mm` (integer text), `profile.birth_date` (`YYYY-MM-DD`), `profile.sex` (`female` | `male`), `profile.sedentary_factor` (integer hundredths text, « 1,20 » = `120`). An absent key is « not given ». `storage/app_settings` gains `get_many(connection, user_id, keys) -> dict[str, str]` (one query) and `delete(connection, user_id, key)` (a cleared value).

**Domain** — new `domain/profile.py`: `Profile(height_mm, birth_date, sex, sedentary_factor)` (each `None` when not given except the factor, read as `DEFAULT_SEDENTARY_FACTOR = 120` when absent), `SEXES = ("female", "male")` (Mifflin-St Jeor needs one, E1), `SEDENTARY_RANGE = (100, 150)`, `HEIGHT_RANGE_MM = (1000, 2500)`, `profile_draft(raw_height, raw_birth_date, raw_sex, raw_factor, today) -> Profile` (every field optional; codes `height_range`, `bad_date`, `date_in_future`, `age_range` (10 to 120 years at `today`), `invalid_choice`, `sedentary_range`, unit codes), `to_settings(profile) -> dict[str, str | None]` and `from_settings(values) -> Profile` (stored text ↔ value; unparseable stored text reads as not given). Age and basal formulas are E1's.

**Services** — new `services/profile.py`: `profile(engine, user_id) -> Profile`, `save_profile(engine, user_id, form: ProfileForm, today) -> Profile` (one transaction: validate, put or delete each key).

**Web** — the settings routes move from `web/routes/progress.py` to a new `web/routes/settings.py` (one router per area): `GET /reglages` (the page: « Profil », then the formula, then « Données »), `PATCH /reglages` (formula, unchanged), new `PATCH /reglages/profil` (`ProfileBody`: four optional strings; saved → `settings_profile.html` with saved state; refused → same fragment `200` with messages, D-050). `GET /api/export` stays in `routes/progress.py`. Inputs are typed in display units (cm, date, « 1,20 »); the sex is a radio pair. Whether each field saves on change (as the formula) or with a button is the ui-designer's choice.

### 4. Goals (D-103)

**Domain** — new `domain/goals.py`, refusals as `catalog.CatalogError`:
- `GoalDraft(metric_key, comparator, target_value, exercise_id, min_distance_m, deadline, name)`.
- `goal_draft(metric, raw_comparator, raw_target, exercise_id, raw_min_distance, raw_deadline, raw_name, *, today, previous_deadline=None)`: comparator in `metric.comparators` (`invalid_choice`; a single allowed comparator is imposed); target parsed with `units.parse(metric.kind, …)` then `metrics.check_value`; `exercise_required` when the family is performance and no exercise is given (and `exercise_id` must be `None` otherwise); min distance (`distance` kind) `required` for `best_pace`, refused for any other metric; deadline optional, ISO local date (`bad_date`), `deadline_past` when before `today` unless it equals `previous_deadline` (an edit never forces a new date on an old goal); name optional, 1 to 60 chars (`text_input`).
- `check_exercise(metric, core_quantities, archived, *, current_id=None, exercise_id)`: `exercise_not_allowed` when `not metrics.allows(metric, core_quantities)`; `exercise_unavailable` when archived, unless it is the goal's current exercise (D-058 pattern).
- `check_status(raw)`: one of `vocabulary.GOAL_STATUSES` (`invalid_choice`).
- `grouped(goals) -> list[GoalGroup]`: one group per family in `metrics.FAMILIES` order (empty families kept so the page can offer « Ajouter »); within a group, active goals by deadline (none last) then `created_at`, then reached and abandoned goals by `status_changed_at` newest first.
- Local date parsing: `domain/progress._iso_day` is promoted to `domain/timestamps.parse_day(text) -> date | None` and reused by `progress`, `goals` and `profile` (one implementation).

**Vocabulary** — `GOAL_STATUSES = ("active", "reached", "abandoned")`, `COMPARATORS = ("at_most", "at_least")`.

**Schema** — `goal` table, revision `0002_goals.py` (revises `0001`):

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | Integer PK | | |
| `user_id` | Integer | no | indexed (`ix_goal_user_id`), root table |
| `metric_key` | Text | no | `domain/metrics` key, no `CHECK` (D-101) |
| `comparator` | Text | no | `CHECK comparator IN ('at_most', 'at_least')` |
| `target_value` | Integer | no | canonical unit of the metric; `CHECK target_value > 0` |
| `exercise_id` | Integer FK `exercise.id` | yes | performance goals only (domain rule) |
| `min_distance_m` | Integer | yes | `CHECK min_distance_m > 0`; `CHECK min_distance_m IS NULL OR exercise_id IS NOT NULL` (`min_distance_exercise`) |
| `deadline` | Text | yes | local date `YYYY-MM-DD` |
| `name` | Text | yes | optional title; otherwise the title is generated |
| `status` | Text | no | `server_default 'active'`; `CHECK status IN ('active', 'reached', 'abandoned')` |
| `created_at` | Text | no | UTC (`domain/timestamps`) |
| `status_changed_at` | Text | yes | `CHECK (status = 'active' AND status_changed_at IS NULL) OR (status <> 'active' AND status_changed_at IS NOT NULL)` (`status_changed_at`) |
| `deleted_at` | Text | yes | soft delete (invariant 8) |

Plus `ix_goal_exercise_id` (G1 reads goals of an exercise; cheap). No `type` column: the type is `metrics.get(metric_key).family` (one write per fact, invariant 9). SQL is Postgres-compatible (`<>`, no SQLite-only function).

**Storage** — new `storage/goals.py` on a caller's connection, no rule: `insert`, `update`, `get` (live, of the user), `list_live(user_id)` (with the exercise's `name` and `archived_at` by outer join), `set_status(id, status, changed_at)`, `soft_delete(id, now)`. `storage/exercises` gains `core_quantities(connection, user_id) -> dict[int, frozenset[str]]` (one query over `exercise_field` joined to `exercise`, every exercise of the user, archived included).

**Services** — new `services/goals.py`, one transaction each, `user_id`, `today`, `now` passed in; unknown, foreign or deleted ids → `NotFoundError`:
- `GoalForm` (raw texts: comparator, target, exercise id text, min distance, deadline, name).
- `goals_page(engine, user_id) -> list[GoalGroup]` of `GoalView` (id, metric, comparator, target, min distance, exercise name and archived flag, deadline, name, status).
- `new_form(engine, user_id, metric_key) -> GoalFormView` (the metric; for performance, the non-archived exercises allowing it, grouped through `services/templates.exercise_groups`).
- `create(engine, user_id, metric_key, form, today, now) -> int`; `update(engine, user_id, goal_id, form, today)` (the metric is fixed after creation; the exercise can change to another allowed one); `set_status(engine, user_id, goal_id, raw_status, now)` (any status to any other: reopening clears `status_changed_at`); `delete(engine, user_id, goal_id, now)`; `get_detail`.
- Exercise eligibility is checked from `storage/exercises.core_quantities` at create and edit only. A field removed later does not invalidate the goal; G1 reports « no qualifying data ».

**Web** — new `web/routes/goals.py` (French paths): `GET /objectifs` (`?supprime=1` notice), `GET /objectifs/nouveau` (choose the metric, grouped by family) and `GET /objectifs/nouveau?metrique=<key>` (the form for it; unknown key → the chooser), `POST /objectifs` (`HX-Redirect: /objectifs`; refusal → form `200`), `GET` / `PATCH /objectifs/{id}` (edit page and form), `PATCH /objectifs/{id}/statut` (`{status}` → the status fragment), `GET /objectifs/{id}/suppression` (`?annuler=1`), `DELETE /objectifs/{id}` (soft → `HX-Redirect: /objectifs?supprime=1`). `_nav.html` gains « Objectifs » in the tracking list (`section` `goals`). Display: `Display.metric_value(key, value)`, `Display.goal_target(goal)` (« ≤ 85 kg », « ≤ 20 % », « ≤ 6:00 /km sur ≥ 10 km », « ≥ 100 kg »), `Display.goal_title(goal)` (the name, else `metric.<key>` and, for performance, the exercise name), deadline through `Display.local_date`. No progress value in C1 (G1).

**Error handling**: every refused input → the form `200` with messages (D-050); a failed request → « Non enregistré, réessayer » (D-053); unknown or deleted goal → 404 page; a race between two tabs on the same goal: last write wins (one user). Nothing is ever physically deleted.

### Extension points for B1 and N1

Shared helpers B1 and N1 **must reuse** (invariant 2), never a copy:
- Provenance: the value type `domain/provenance.Provenance` (and `provenance_draft`), `storage/schema.provenance_columns`, the mapper `storage/provenance.values` / `of`, display `Display.provenance`.
- Metrics: `domain/metrics` (`METRICS`, `get`, `of_family`, `NUTRIENTS`, `MetricDefinition.methods`, `allows`, `check_value`); never a second list of body measures or nutrients.
- Form parsing: `domain/catalog.unit_input` (a number in display units) and `catalog.choice_input` (`required=False` for optional parts), plus `raise_if`.
- Display: `Display.metric_value(key, value)` and `Display.provenance(p)`; units through `units.format(metric.kind, value)`.

1. **Provenance**: a fact table calls `*schema.provenance_columns(sources=…, methods=…, confidences=…)` with the subsets it accepts and maps rows with `storage/provenance.values` / `of`; forms call `domain/provenance.provenance_draft` with the same subsets; pages show `Display.provenance`. B1 `body_measurement`: `methods` = the metric's `MetricDefinition.methods` (union for the column check), `confidences` all, no `source` unless B1 finds a use (keep `manual` / `device` if it does). N1 `food`: `sources = ("manual", "ciqual", "llm_estimate")`, `confidences` all, no `method`. E1 session kcal override: `sources = ("manual", "device")`. A new key is appended to the vocabulary tuple (never renamed or removed) together with its `fr.json` label; tables created afterwards include it in their literal list; a table already created needs a migration to accept it (batch rebuild of the check).
2. **Metrics**: B1 validates `metric.family == BODY` and stores `metric_key` plus a value in the metric's canonical unit; it reuses `units.PERCENT` / `LENGTH` / `WEIGHT` and `MetricDefinition.methods`. Lean mass is computed (D-085); if B1 wants it as a goal target, it adds `body.lean_mass` (kind `weight`) to `METRICS` — no migration. N1 uses `metrics.NUTRIENTS` as its nutrient keys (food columns or rows named after them) and the `NUTRIENT` (mg) / `ENERGY` (kcal) kinds for display; the per-100 g scale is N1's decision, and daily sums are rounded to the metric's canonical unit. N4 binds nutrition goals (`family == NUTRITION`) to plans (e.g. a nullable `nutrition_plan_id` on `goal`, its own revision).
3. **Profile**: E1 reads `services/profile.profile` (height, birth date, sex, factor); no other module reads the `profile.*` keys.
4. **Goals**: G1 adds progress to `GoalView` in `services/goals` (or a `services/forecast` reading `goals_page`), from the metric semantics above; B1's coherence check reads the active `body.weight` and `body.body_fat` goals through `services/goals`.

### Reused (responsibility map)

`domain/units` (parse / format), `domain/catalog` (`Problem`, `CatalogError`, `text_input`, `choice_input`, `raise_if`), `domain/timestamps` (`to_text`; new `parse_day`), `domain/errors.NotFoundError`, `domain/vocabulary`, `storage/app_settings`, `storage/exercises`, `storage/db` (`create_engine`, transactions), `services/templates.exercise_groups` + `_exercise_select.html` (exercise select by movement pattern), `web/forms` (`form_errors`, `RowId`, `select_id`), `web/display.Display` (`value`, `local_date`), `web/routes/history.local_today`, `_form_status.html`, `_fields.html`, `confirm_delete.html` pattern, `request-errors.js`. Search is not needed in C1 (exercise select is short and grouped); N1 reuses `domain/search` for foods.

New map rows: provenance value and draft (`domain/provenance`), provenance columns (`storage/schema.provenance_columns`), provenance row mapping (`storage/provenance`), metric catalogue (`domain/metrics`), local date text → date (`domain/timestamps.parse_day`), profile rules (`domain/profile`), profile operations (`services/profile`), goal rules (`domain/goals`), goal queries (`storage/goals`), core quantities per exercise (`storage/exercises.core_quantities`), goal operations (`services/goals`), settings routes (`web/routes/settings`), goal routes (`web/routes/goals`), metric value / goal target / goal title / provenance text (`web/display.Display.metric_value`, `goal_target`, `goal_title`, `provenance`).

## Rejected options

- **A `user_profile` table** (brief §5 alternative): one row of four optional values duplicates `app_setting`, the existing per-user settings store (invariant 2); typed checks are done by the domain on write.
- **A `type` column on `goal`**: derivable from the metric key; two writes of one fact.
- **A `CHECK` on `metric_key`**: every metric added by B1 / N1 / N4 would rebuild `goal` and `body_measurement`; the closed list is enforced by `domain/metrics.get` at every write, like `variable.code`.
- **One generic `provenance` table referenced by facts**: a join per read and a second row per fact; three nullable columns are simpler and Postgres-portable.
- **Girths in metres or centimetres**: metres lose the precision of a tape (D-020 integer rule); centimetres lose the half centimetre. Millimetres displayed in cm.
- **Body fat as an integer percent or as basis points**: impedance scales show one decimal; tenths of a percent is exact, basis points invite false precision.
- **Nutrient masses in grams**: 0,5 g of salt is not an integer gram; the brief fixes milligrams (§4.4).
- **A metric editable on an existing goal**: changing what a goal measures makes it another goal (as a slot's kind, D-058); delete and create instead.
- **Blocking a field removal when a goal uses it**: couples the catalog to goals for a rare case; G1 shows the absence of data.
- **Strength category required for `e1rm`**: the roadmap rule is by fields (load and reps); a kettlebell goal gets an estimated 1RM only (measured RMs stay strength-only, D-069).

## Impacts

- Decisions: D-100 (provenance), D-101 (metric catalogue and new canonical units; girth / height in mm, a default confirmed by the user), D-102 (profile in `app_setting`; sedentary factor default 1,20 and range 1,00–1,50, a default confirmed by the user), D-103 (goals). None superseded; D-101 refines D-020 / D-055 (new units, same integer rule; nutrient mg settled by brief §4.4), D-103 refines D-021 (goals soft-deleted).
- Migration `0002_goals.py`: creates `goal` and its indexes only; downgrade drops it. Postgres-compatible; `user_id` on the root table. `storage/migrate` head becomes `0002`; the restore of a `0001` snapshot now takes the real « older revision » path (D-075).
- Export: `goal` appears in JSON and CSV automatically (`storage/export.exported_columns`); `format_version` stays 1 (D-072: a new table is announced by `schema_revision`); `tests/support/populated.py` adds one goal row (and the profile `app_setting` rows). The `settings.export_units` text must mention the new units (mg, mm, tenths of a percent, kcal).
- Docs: `docs/architecture.md` (flows: goals, settings; responsibility map rows above; the settings-page row moves from `routes/progress`), package `CLAUDE.md` of `domain`, `storage`, `services`, `web`, `docs/ui-spec.md` (ui-designer), `CHANGELOG.md`.
- Layering: no new package; `tests/unit/test_layering.py` unchanged.

## Test plan

Mapping of the C1 « Done when » criteria:

| Criterion | Tests |
|---|---|
| Create « 85 kg », « 20 % de masse grasse », « 10 km en 1 h », « développé couché 100 kg », edit one, delete one (gone from the page, still in the database) | `tests/integration/test_c1_done_when.py`: through the app (TestClient, paired device, catalog from `build_catalog` plus a cardio exercise with distance and duration): `POST /objectifs` × 4 (`body.weight` at_most « 85 »; `body.body_fat` at_most « 20 »; `performance.best_pace` « 6:00 », min distance « 10 », the run exercise, name « 10 km en 1 h »; `performance.e1rm` « 100 », « Développé couché »); `GET /objectifs` shows four goals under three families with targets « ≤ 85 kg », « ≤ 20 % », « ≤ 6:00 /km sur ≥ 10 km », « ≥ 100 kg »; `PATCH` the weight goal to « 84 » and a deadline; `DELETE` one → absent from `/objectifs`, row present with `deleted_at` set; stored values 85 000, 200, 360 / 10 000, 100 000. E2E `tests/e2e/test_goals.py`: the same flow in the browser plus the 360 / 1280 px, light / dark, no inline script or style, no external resource checks (Chromium, WebKit when installed). |
| A performance goal only targets an exercise whose fields allow the metric | Unit `tests/unit/test_metrics.py` (`allows` for each performance metric with every subset of core quantities); unit `tests/unit/test_goals.py` (`check_exercise`: pace on an exercise with distance only → `exercise_not_allowed`; 1RM on reps only → refused; on reps + weight → ok; archived → `exercise_unavailable`, unless current); integration `test_c1_done_when.py`: `POST` a pace goal on « Développé couché » → `200` with the message, no row; `new_form` lists only allowed, non-archived exercises. |
| Units canonical in storage, shown in kg, %, km, m:ss/km | Unit `tests/unit/test_units.py`: parse / format / `input_text` round trip for `PERCENT`, `LENGTH`, `ENERGY`, `NUTRIENT`, `PACE` (valid, too many decimals, negative, garbage, too large; property test: `parse(format(v)) == v` for each new kind); integration: stored integers above and page texts. |
| Domain tests cover each metric definition and goal validation, valid and invalid | `tests/unit/test_metrics.py`: every key of `METRICS` resolves, has a `fr.json` label (test reads the catalog), a known kind, non-empty comparators within `COMPARATORS`, methods within `PROVENANCE_METHODS`; `check_value` bounds per kind (0, 1, 100 %, 100,1 %, `MAX_VALUE + 1`); unknown key. `tests/unit/test_goals.py`: `goal_draft` for each family: valid inputs; missing target; comparator not allowed (`at_least` on pace); exercise missing / given for a body goal; min distance missing for pace, given for e1rm; deadline bad, past, past but unchanged on edit; name too long; several problems at once; `check_status`; `grouped` order. |

Other tests:
- `tests/unit/test_provenance.py`: `provenance_draft` (all empty → `UNKNOWN`, each part alone, a key outside the subset → `invalid_choice` on that field); `schema.provenance_columns` on a scratch `MetaData` table in a temp SQLite: `NULL` accepted, a key outside the subset refused by the database, only the requested parts created; `storage/provenance.values` / `of` round trip; `Display.provenance` « origine inconnue » and joined labels.
- `tests/unit/test_profile.py`: `profile_draft` valid / each refusal, `to_settings` / `from_settings` round trip, default factor, unparseable stored text. `tests/integration/test_profile.py`: `PATCH /reglages/profil` saves, clears a field (key deleted), refuses with messages `200`; `GET /reglages` shows the saved values and still the formula and export sections; the formula `PATCH /reglages` tests keep passing after the route move.
- `tests/unit/test_timestamps.py`: `parse_day`; `test_progress.py` unchanged in behaviour.
- `tests/integration/test_goals_service.py`: create / update / set_status (reached, abandoned, back to active clears `status_changed_at`) / delete / foreign user → `NotFoundError`, deleted goal → `NotFoundError`, metric fixed on update, archived current exercise kept on edit.
- `tests/integration/test_migrations.py`: head `0002`; upgrade from empty equals `metadata.create_all` (existing comparison, now with `goal`); downgrade to `0001` then up; a `0001` database upgrades to `0002` keeping its data; database checks refuse `status = 'reached'` without `status_changed_at`, `target_value = 0`, `min_distance_m` without exercise.
- Restore / export: the existing « every column exported » and JSON / CSV round-trip tests cover `goal` through `populated.py`; the restore « older revision » test runs on the real `0001` → `0002` path.
- Web audits already in place (every `hx-*` in an element with a status slot, every string from `fr.json`) cover the new templates.

## New French strings (keys for `web/locales/fr.json`; the ui-designer finalises texts and adds layout keys)

- Navigation and page: `nav.goals` (« Objectifs »), `goals.title`, `goals.intro`, `goals.empty`, `goals.add`, `goals.add_family` ({family}), `goals.family.body` (« Corps »), `goals.family.performance` (« Performance »), `goals.family.nutrition` (« Nutrition »), `goals.status.active`, `goals.status.reached` (« Atteint »), `goals.status.abandoned` (« Abandonné »), `goals.closed_heading`, `goals.deadline` (« Échéance : {date} »), `goals.no_deadline`, `goals.deleted_notice`, `goals.progress_later` (« La progression arrivera avec le suivi des objectifs. » — or nothing, ui-designer).
- Form: `goal.new_title`, `goal.choose_metric`, `goal.edit_title`, `goal.metric_label`, `goal.comparator_legend`, `comparator.at_most` (« au plus »), `comparator.at_most_symbol` (« ≤ »), `comparator.at_least` (« au moins »), `comparator.at_least_symbol` (« ≥ »), `goal.target_label`, `goal.exercise_label`, `goal.no_exercise_allowed` (no exercise records what the metric needs), `goal.min_distance_label`, `goal.min_distance_hint`, `goal.deadline_label`, `goal.name_label`, `goal.name_hint`, `goal.create`, `goal.save`, `goal.saved`, `goal.mark_reached`, `goal.mark_abandoned`, `goal.reopen`, `goal.status_saved`, `goal.delete`, `goal.delete_confirm`, `goal.delete_cancel`, `goal.target_text` (« {comparator} {value} »), `goal.pace_target_text` (« {comparator} {pace} sur ≥ {distance} »), `goal.exercise_archived`.
- Metrics: `metric.body.weight` (« Poids »), `metric.body.body_fat` (« Masse grasse »), `metric.body.waist` (« Tour de taille »), `metric.body.hips`, `metric.body.chest`, `metric.body.neck`, `metric.body.arm`, `metric.body.thigh`, `metric.performance.e1rm` (« 1RM »), `metric.performance.best_distance` (« Meilleure distance »), `metric.performance.best_pace` (« Meilleure allure »), `metric.nutrition.energy` (« Énergie par jour »), `metric.nutrition.protein`, `metric.nutrition.carbohydrate`, `metric.nutrition.sugars`, `metric.nutrition.fat`, `metric.nutrition.saturated_fat`, `metric.nutrition.fibre`, `metric.nutrition.salt`.
- Units: `unit.percent` (« {value} % »), `unit.cm` (« cm »), `unit.kcal` (« kcal »), `unit.g` (« g »).
- Provenance: `provenance.unknown` (« origine inconnue »), `provenance.source.manual`, `provenance.source.ciqual`, `provenance.source.llm_estimate`, `provenance.source.device`, `provenance.method.scale`, `provenance.method.impedance`, `provenance.method.caliper`, `provenance.method.dexa`, `provenance.method.tape`, `provenance.confidence.low`, `provenance.confidence.medium`, `provenance.confidence.high`, `provenance.separator` (« · »).
- Profile: `settings.profile_heading` (« Profil »), `settings.profile_intro` (used for the energy estimate), `profile.height_label`, `profile.birth_date_label`, `profile.sex_legend`, `profile.sex.female`, `profile.sex.male`, `profile.sex_unset`, `profile.sedentary_label`, `profile.sedentary_hint` (« 1,20 pour un travail de bureau »), `profile.save`, `profile.saved`.
- Errors: `catalog.error.unknown_metric`, `catalog.error.exercise_required`, `catalog.error.exercise_not_allowed` (« Cet exercice n'enregistre pas les mesures nécessaires : {needs}. »), `catalog.error.deadline_past`, `catalog.error.percent_too_large` (unreached since D-114: body fat has a range), `catalog.error.height_range`, `catalog.error.age_range`, `catalog.error.sedentary_range`; reused: `required`, `invalid_choice`, `too_long`, unit codes, `must_be_positive`, `bad_date`, `date_in_future`, `exercise_unavailable`.
- Changed: `settings.export_units` (mentions mg, mm, tenths of a percent and kcal).

## Commit plan

Branch: the session's designated branch. Footer `Milestone: C1`. Each commit green.

1. `feat(domain): add provenance, metric catalogue and new unit kinds` — `domain/provenance`, `domain/metrics`, `domain/units` kinds, `domain/vocabulary` keys, `domain/timestamps.parse_day` (and `progress` switched to it), `storage/schema.provenance_columns`, `storage/provenance`, `Display.provenance` / `metric_value`, `fr.json` metric, unit and provenance keys, tests, `domain` / `storage` `CLAUDE.md`, map rows.
2. `feat(core): add user profile in the settings page` — `domain/profile`, `storage/app_settings.get_many` / `delete`, `services/profile`, `web/routes/settings.py` (moved routes + profile), templates, strings, tests.
3. `feat(core): add goals and the Objectifs page` — `domain/goals`, schema + `0002_goals.py`, `storage/goals`, `storage/exercises.core_quantities`, `services/goals`, `web/routes/goals.py`, templates, CSS, nav, `populated.py`, tests including `test_c1_done_when.py` and e2e.
4. `docs(docs): close milestone C1` — `docs/architecture.md`, `CHANGELOG.md` (progress and roadmap are the main session's).

## UI design

Approval: nothing needs user approval (profile, « Objectifs » page and form are in roadmap C1 and brief §4.1 / §5; no new dependency, no script; the header gains one link). Full rules and strings also in `docs/ui-spec.md` (« C1 — … » sections).

### Tasks and decisions

- **Profile** (rare, desktop or phone, once): give height, birth date, sex, activity factor so E1 can estimate energy. No decision under pressure; every field optional, so nothing blocks. One explicit « Enregistrer » button (four fields, two of them typed text: saving on `change` would fire on every blur and show half-typed refusals), unlike the formula radios.
- **Goals page** (a few times a month): see what I am aiming for and by when; decide which goal to open, edit or close. Information in order: what (title), target, deadline, status.
- **Goal form** (rare): choose what to measure, which way, how much, by when. Frequent path: choose the metric (one tap), type one number, tap « Créer ». Never a keyboard beyond the number (and optional name/date).

### Navigation

`_nav.html`, tracking list: « Historique », « Progression », **« Objectifs »** (`/objectifs`, `section = "goals"`, `aria-current` on every `/objectifs…` page). Phone row 2: 80 + 16 + 95 + 16 + about 72 = 279 px of 328: still one line. 1280 px: one row. Tab order: skip link, brand, Historique, Progression, Objectifs, Exercices, Variables, Séances types, main.

### Settings: « Profil » (`GET /reglages`, `settings.html` + `settings_profile.html`)

Order of sections: **Profil**, Estimation du 1RM, Données, then « Voir la progression ».

```
360 px                                  1280 px (column max 40rem)
+------------------------------+        +------------------------------------------+
| Réglages                     |  h1    |  Réglages                                |
| Profil                       |  h2    |  Profil                                  |
| Sert à estimer votre dépense |        |  Sert à estimer votre dépense d’énergie. |
| d’énergie. Tout est facultatif|       |  Tout est facultatif.                    |
| Taille (cm)  facultatif      |        |  Taille (cm)  facultatif                 |
| [ 175,5                    ] | 48     |  [ 175,5                  ]              |
| En cm, par ex. 95,5.         |        |  En cm, par ex. 95,5.                    |
| Date de naissance facultatif |        |  Date de naissance  facultatif           |
| [ 12/03/1979               ] | 48     |  [ 12/03/1979             ]              |
| Sexe  facultatif             |        |  Sexe  facultatif                        |
| (●) Femme ( ) Homme ( ) Non  |        |  ( ) Femme  (●) Homme  ( ) Non précisé   |
|     précisé       (wrap)     |        |  Facteur d’activité facultatif           |
| Facteur d’activité facultatif|        |  [ 1,20                   ]              |
| [ 1,20                     ] |        |  Entre 1,00 et 1,50 ; 1,20 pour un       |
| Entre 1,00 et 1,50 ; …       |        |  travail de bureau. Vide : 1,20.         |
| [       Enregistrer        ] | 48     |  [ Enregistrer ]                         |
+------------------------------+        +------------------------------------------+
```

- `<section class="section settings" aria-labelledby="profil-titre">`, h2 `profil-titre`, then `<form class="form settings-profile" id="reglages-profil" hx-patch="/reglages/profil" hx-target="this" hx-swap="outerHTML" hx-disabled-elt="#reglages-profil button">`; slot first (`form_status`, `kind="ok"` « Profil enregistré. » when saved). Muted `.section__intro`.
- Fields (`.field`, label `.field__label`, `optional()` tag on all four, `described`, `field_error`, `field_hint`): `profil-taille` (`name="height"`, `type="text"`, `inputmode="decimal"`, `autocomplete="off"`, `spellcheck="false"`, `enterkeyhint="next"`, `maxlength="6"`, prefilled `show.input_text("length", mm)`); `profil-naissance` (`name="birth_date"`, `type="date"`, `max` = today, ISO value; native picker on iPhone, no keyboard); sex: `<fieldset class="choices choices--row" id="profil-sexe">`, legend, three radios `name="sex"` values `female`, `male`, `""` (« Non précisé », the way to clear it; checked when no value), ids `profil-sexe-female` / `-male` / `-aucun`; `profil-facteur` (`name="sedentary_factor"`, `inputmode="decimal"`, `maxlength="5"`, prefilled « 1,20 » only when stored, else empty; hint says the default).
- Empty field saved = value cleared (key deleted). Everything empty is valid.
- Refused → the fragment `200`, messages under each field (D-050), focus on the first invalid field (`autofocus` through `described`), announce the first message. Failure → D-053 slot. Saved → slot « Profil enregistré. » + `#annonce`; focus stays on the page (the button is re-rendered, no autofocus: nothing to correct).
- Tab order: the four fields in order (sex = one stop, arrows), « Enregistrer », then the formula group, export links.
- No horizontal scroll at 360 px; the radios wrap (`.choices--row`). Date input full width like `.input`.

### « Objectifs » (`GET /objectifs`, `goals.html`)

```
360 px                                  1280 px (column max 48rem)
+------------------------------+        +------------------------------------------------------+
| Objectifs                    |  h1    |  Objectifs                       [ Ajouter un objectif ] |
| [  Ajouter un objectif     ] | 48     |  Corps                                               |
| Corps                        |  h2    |  Poids              ≤ 85 kg           Échéance : 30/06/2027 |
| Poids                        |  48+   |  Masse grasse       ≤ 20 %            Sans échéance      |
| ≤ 85 kg                      |        |  Performance                                         |
| Échéance : 30/06/2027        |        |  10 km en 1 h       ≤ 6:00 /km sur ≥ 10 km   Sans échéance |
| ──────────────────────────── |        |    Meilleure allure · Course                         |
| Masse grasse                 |        |  Nutrition                                           |
| ≤ 20 %    Sans échéance      |        |  Aucun objectif.                                     |
| Performance                  |  h2    |  Atteints et abandonnés (h3, in Corps)               |
| 10 km en 1 h                 |        |  Poids   ≤ 90 kg   Atteint · Échéance : 01/03/2026   |
| ≤ 6:00 /km sur ≥ 10 km       |        +------------------------------------------------------+
| Meilleure allure · Course    |
| Nutrition                    |
| Aucun objectif.              |
+------------------------------+
```

- Page head: `.page-head` with h1 and the primary link-button « Ajouter un objectif » (`href="/objectifs/nouveau"`; at 360 below the h1, full width, 48 px). When `?supprime=1`: `<p class="form-status" data-kind="ok" role="status">` « Objectif supprimé. » above the list (as `history.deleted_notice`).
- One `<section aria-labelledby>` per family, h2 from `goals.family.*`, in the order body, performance, nutrition. Inside: `<ul class="rows">` of active goals, then, when any, `<h3>` « Atteints et abandonnés » and a second `<ul class="rows goals-closed">` (muted title, status `.tag`: « Atteint » / « Abandonné »). A family with no goal at all shows `<p class="muted">` « Aucun objectif. » (no per-family button: the one top button leads to the chooser, grouped by the same families).
- Row = one link, `<li><a class="row row--goal" href="/objectifs/{id}">` (whole row a target ≥ 48 px, no nested control; edit, status and delete live on the goal page: fewer controls, fewer mistakes): `.row__title` `Display.goal_title` (the name, else « Poids », « 1RM · Développé couché »); `.row__meta .goal__target` `Display.goal_target` (tabular, no-break space between number and unit); `.row__meta` deadline « Échéance : 30/06/2027 » or « Sans échéance »; when a name is set, a further `.row__meta` with the generated subject (`Display.goal_subject`: « Meilleure allure · Course »); an archived exercise adds the `.tag` « Archivé ». Closed goals add the status tag after the title. From 40rem the row is a grid `minmax(0,1fr) auto auto`: title (+ subject) | target, right-aligned | deadline, right-aligned; below, stacked.
- Whole-page empty state (no live goal): no family sections; `.empty` « Aucun objectif. » + muted « Fixez une cible, par exemple 85 kg ou un 1RM de 100 kg : elle apparaît ici avec son échéance. » + the same primary button. No progress value (G1): nothing says « progression à venir »; `goals.progress_later` is not used and is dropped.
- Failure: a page load failure is the error page (L1a); no htmx here. 404 for an unknown goal: error page.
- `Display` additions (beyond the design note): `goal_subject(goal)` = generated title (metric label, and for performance « · exercise name »); `goal_title` = name else `goal_subject`.

### Choose the metric (`GET /objectifs/nouveau`, `goal_new.html` chooser)

h1 « Nouvel objectif », muted « Que voulez-vous atteindre ? ». Per family an h2 and `<ul class="rows">` of `<a class="row" href="/objectifs/nouveau?metrique={key}">{metric label}</a>` (one tap, 48 px; no select, no script; 8 body, 3 performance, 8 nutrition rows, about 19 rows scrolled on the phone, accepted: rare task). Link « Annuler » (`.button`) back to `/objectifs` at the end. Unknown `metrique` → this page.

### Goal form (`GET /objectifs/nouveau?metrique=<key>`, `GET /objectifs/{id}`; `goal_new.html`, `goal.html` including `goal_form.html`)

```
360 px (performance, create)                1280 px (column max 40rem)
+------------------------------+            +------------------------------------------+
| Nouvel objectif              |  h1        |  Nouvel objectif                         |
| Meilleure allure             |  metric    |  Meilleure allure  Changer               |
| Changer (link, 48)           |            |  Exercice                                |
| Exercice                     |            |  [ Choisir…              v ]             |
| [ Choisir…               v ] | 48         |  Cible (au plus)                         |
| Cible (au plus)  (fixed text)|            |  [ 6:00      ]                           |
| [ 6:00                     ] | 48         |  En m:ss par km, par ex. 6:00.           |
| En m:ss par km, par ex. 6:00.|            |  Distance minimale                       |
| Distance minimale            |            |  [ 10 km     ]                           |
| [ 10 km                    ] |            |  Seules les séries d’au moins …          |
| Seules les séries d’au moins |            |  Échéance  facultatif                    |
| …                            |            |  [ jj/mm/aaaa ]                          |
| Échéance  facultatif         |            |  Nom  facultatif                         |
| [ date                     ] |            |  [                        ]              |
| Nom  facultatif              |            |  [ Créer l’objectif ] [ Annuler ]        |
| [                          ] |            +------------------------------------------+
| [  Créer l’objectif        ] |
| [  Annuler                 ] |
+------------------------------+
```

- Field order: (1) the metric as plain text (`<p class="goal-metric">` label; create: followed by `.inline-link` « Changer » → chooser; edit: no link, muted « La mesure ne change pas : supprimez l’objectif pour en créer un autre. »); hidden `<input type="hidden" name="metric_key">` on create only. (2) **Exercice** (performance only): `<select class="input" id="objectif-exercice" name="exercise_id" required>` with `form.choose` placeholder option (empty value) and `_exercise_select.exercise_options` groups, only exercises allowing the metric, not archived; edit: the goal's current exercise stays even archived (suffix « (archivé) » from `tag.archived_m` in the option text) and is preselected. If none is allowed: the select is replaced by a muted `<p>` « Aucun exercice n’enregistre ce qu’il faut : {needs}. » with an `.inline-link` « Voir les exercices » to `/exercices`, and no submit button (only « Annuler »). (3) **Sens**: two comparators → `<fieldset class="choices choices--row">` legend « Sens », radios « Au plus » / « Au moins » (`name="comparator"`, default = the metric's first comparator checked); one comparator → no field, the target label carries it: « Cible (au moins) ». (4) **Cible**: `id="objectif-cible"`, `name="target"`, `type="text"`, `inputmode="decimal"` (`text` for pace, which needs « : »), `autocomplete="off"`, `spellcheck="false"`, `enterkeyhint="done"`, `required`, `maxlength="12"`; hint by kind (below); edit prefilled `show.input_text(kind, value)`. The number is the only typing in the nominal path. (5) **Distance minimale** (`best_pace` only): `id="objectif-distance-min"`, `name="min_distance"`, `inputmode="text"` (« km » or « m » accepted, D-055), `required`, prefilled « 10 km » style, hint `unit.hint.distance` extended by `goal.min_distance_hint`. (6) **Échéance**: `<input type="date" id="objectif-echeance" name="deadline">`, optional, `min` = today when creating or when the stored deadline is today or later (else no `min`, so an old deadline can be saved untouched; the server stays the authority, `deadline_past`). (7) **Nom**: `id="objectif-nom"`, `name="name"`, `maxlength="60"`, `autocapitalize="sentences"`, optional, hint « Sinon le nom est déduit de la mesure. ».
- Form: `<form id="objectif-formulaire" class="form goal-form" hx-post="/objectifs"` (create) or `hx-patch="/objectifs/{id}"` (edit) `hx-target="this" hx-swap="outerHTML" hx-disabled-elt="#objectif-formulaire button">`; slot first. Create success → `HX-Redirect: /objectifs` (the list shows the goal; no notice needed). Edit success → fragment with slot « Modifications enregistrées. » (`status.saved`) + announce.
- Actions: `.actions`: primary submit « Créer l’objectif » (create) / « Enregistrer » (edit); create also `<a class="button" href="/objectifs">Annuler</a>`; edit has no cancel (the « Objectifs » nav link leaves the page).
- Hints by kind (new `unit.hint.*`): percent « En %, par ex. 20 ou 20,5. »; length « En cm, par ex. 95,5. »; energy « En kcal par jour, par ex. 2200. »; nutrient « En g par jour, par ex. 50 ou 0,5. »; pace « En m:ss par km, par ex. 6:00. »; weight and distance reuse `unit.hint.weight` / `unit.hint.distance`.
- Refusals (D-050): form `200`, message under the field, first invalid field focused and announced. Error to field: `comparator` → `objectif-sens-at_most`; `target` → `objectif-cible`; `exercise` → `objectif-exercice`; `min_distance` → `objectif-distance-min`; `deadline` → `objectif-echeance`; `name` → `objectif-nom`.
- Edit page extras (below the form, each its own `<section class="section">` with h2):
  - **Statut** (`goal_status.html`, `id="objectif-statut"`, `data-request-scope`): slot first; the current status as `.tag` (« En cours », « Atteint », « Abandonné ») in a line; active → two secondary buttons « Marquer comme atteint » (`#objectif-atteint`) and « Abandonner l’objectif » (`#objectif-abandonne`); reached or abandoned → « Rouvrir l’objectif » (`#objectif-rouvrir`). Each `hx-patch="/objectifs/{id}/statut"` with `hx-vals='{"status": "reached"}'`, `hx-target="#objectif-statut" hx-swap="outerHTML" hx-disabled-elt="#objectif-statut button"`. No confirmation (reversible by « Rouvrir »). Saved → section re-rendered, slot « Statut enregistré : Atteint. » (`kind="ok"`), same text announced, focus (`autofocus`) on the first button of the new state. Failure → D-053 slot.
  - **Suppression** (`goal_delete.html` / `goal_delete_confirm.html`, same pattern as `session_delete*.html`, `id="objectif-suppression"`): `.button--danger` « Supprimer l’objectif » → `GET /objectifs/{id}/suppression` swaps in `.confirm` (title « Supprimer cet objectif ? », text « Il disparaîtra de la liste. La suppression ne peut pas être annulée. », « Annuler » (autofocus, `?annuler=1` puts the button back) and danger « Supprimer »). Confirmed → `DELETE /objectifs/{id}`, `HX-Redirect: /objectifs?supprime=1`.
- Tab order (edit): header, exercise (if any), comparator group, target, [min distance], deadline, name, « Enregistrer », status buttons, « Supprimer l’objectif ». Create: same, « Créer l’objectif », « Annuler ».

### States

| Screen | State | User sees |
|---|---|---|
| Profil | empty | all fields empty, « Enregistrer » enabled |
| Profil | saved / refused / failed | slot « Profil enregistré. » / messages under fields, focus on the first / « Non enregistré, réessayer » (D-053) |
| Objectifs | no goal | `.empty` + add button |
| Objectifs | a family empty | h2 + « Aucun objectif. » |
| Objectifs | after delete | notice « Objectif supprimé. » |
| Objectifs | closed goals | h3 « Atteints et abandonnés », tagged rows, muted |
| Chooser | unknown metric key | the chooser |
| Form | no exercise allows the metric | explanation + link to « Exercices », no submit |
| Form | refused | message per field, `200`, first invalid focused |
| Form | saved (edit) / created | slot « Modifications enregistrées. » / redirect to the list |
| Statut | changed / failed | slot « Statut enregistré : … » + focus / D-053 |
| Suppression | confirm | `.confirm`, « Annuler » focused |
| Any goal URL | unknown, deleted, foreign | error page 404 |

Loading: server-rendered; during a request every button of the form is disabled (`hx-disabled-elt`). Nothing optimistic.

### Style (`pages/goals.css`, loaded by `goals.html`, `goal.html`, `goal_new.html`; `pages/progress.css` stays for settings)

Tokens only, no new colour or breakpoint. `.row--goal` from 40rem: `display: grid; grid-template-columns: minmax(0, 1fr) auto auto; column-gap: var(--space-4); align-items: baseline`; `.goal__target` and `.goal__deadline` `text-align: right; font-variant-numeric: tabular-nums`. `.goals-closed .row__title` muted weight regular. `.settings-profile` reuses `.form`; `.settings-profile .input` max `--text-max`. `.goal-metric` semibold. Everything else is `.field`, `.choices`, `.rows`, `.row`, `.tag`, `.confirm`, `.empty`, `.actions`, `.inline-link`, `.form-status`. Contrast: all on existing tokens. Touch: every control ≥ 48 px, 8 px between neighbours. Light and dark from tokens.

### Browser check

`tests/e2e/test_goals.py`: at 360 and 1280 px, light and dark: no horizontal scroll on `/objectifs`, `/objectifs/nouveau`, the form (each family) and `/reglages`; targets ≥ 48 px; create « 85 kg » in two taps and one typed number; the pace form shows the exercise, min distance; a body goal shows neither; the date input is native; delete flow focus lands on « Annuler »; no inline script or style, no external resource.

### New and changed French keys

Authoritative table: `docs/ui-spec.md` « C1 — Strings ». Compared with the architect's list: added `unit.hint.percent`, `unit.hint.length`, `unit.hint.energy`, `unit.hint.nutrient`, `unit.hint.pace`, `goals.family_empty`, `goals.empty_title`, `goals.empty_text`, `goal.change_metric`, `goal.metric_fixed`, `goal.target_label_with`, `goal.no_exercise_link`, `goal.status_heading`, `goal.delete_heading`, `goal.subject`, `goal.delete_confirm_title`, `goal.delete_confirm_text`; replaced by reuse: `goal.save` / `goal.saved` / `goal.delete_cancel` (`action.save`, `status.saved`, `action.cancel`); dropped: `goals.intro`, `goals.add_family`, `goals.progress_later`, `goal.min_distance_hint` kept, `goal.status_saved` kept with `{status}`.
