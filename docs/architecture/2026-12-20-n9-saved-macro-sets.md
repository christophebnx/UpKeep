# N9 — Saved macro sets (design note)

Status: APPROVED FOR AUTONOMOUS MODE. Implements roadmap N9 (release 2.4.0, user request 2026-12-20). New decisions D-350 to D-355 (written in `docs/decisions.md`). Nothing is superseded: D-230, D-231, D-232, D-233 and D-234 are extended, D-141 is contrasted (a set is not a recipe). The export gains one table and two nullable columns and keeps `format_version` 2 (D-234). No existing value changes meaning, no data is at risk (one table added, two nullable columns appended). The user-visible behaviour is the roadmap's. No `/build-roadmap` stop condition applies.

**Defaults, to confirm** (reversible, marked in the decisions; the main session lists them under user validations):
- French name and path: « Plats enregistrés », `/plats` (D-354);
- name uniqueness among **live** sets only (an archived « Pizza » does not block a new one; its restore is then refused) (D-352);
- the scaled totals of a logged set must stay within the quick entry ranges of D-232 (D-352);
- the add panel lists sets in their own group above the foods; empty search shows the 4 sets used most recently (D-354);
- a logged entry keeps its link to the set only while its nutrients are unchanged (D-353).

## Context

Request: keep a named set of whole-item macros (« Pizza 4 fromages — Da Mario »: 1 100 kcal, 45 g protein…) and log it again in a few taps, with a count.

Current state (head `0012`, release 2.3.0 done):
- N5 quick entry: table `quick_entry` (D-230), whole-entry nutrients in kcal / mg, energy required and > 0. It enters every total as `domain/food_log.quick_parts` (D-231). That path is read by `services/food_log.day` / `day_totals_in`, so by N4, E1, G1, N7 (`nutrition_days_in`) and N8.
  - Rules: `domain/food_log.quick_draft` (ranges `QUICK_LIMITS`, D-232).
  - Services: `services/food_log.add_quick` / `update_quick` / `delete_quick` / `quick_entry`.
  - Routes and templates: `web/routes/food_log` (`/nutrition/{date}/rapide`, `/rapides`), `food_log_quick_form.html`.
- N6 count rule: `domain/foods.by_portion` parses the count (`unit_input` `DECIMAL` scale 2, `0 < count ≤ COUNT_MAX` → `portion_count_range`). The stepper is `domain/food_log.step_texts(..., raw_count)`, step `COUNT_STEP` 50, start `COUNT_START` 100. The HTML control is `_quantity_fields.html` `stepper`; the rounding is `indicators.half_up` once (D-311).
- Add panel: `web/routes/food_log._panel_ctx` → `services/food_log.search_foods` (empty query → `recent_foods`), rendered by `food_log_results.html`. A1 (`services/meal_text.search`) also calls `search_foods`, so its return type must not change.
- Header menus: `web/navigation.MENUS`, « Nutrition » = journal, foods, recipes, plans, exclusions.

## Chosen design

### 1. A saved set is its own catalogue row; logging it creates a quick entry (D-350, D-351)

New root table `macro_set` (revision `0013_macro_set.py`, `down_revision = "0012"`):

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | Integer PK | | |
| `user_id` | Integer | no | `_user_id()` (indexed) |
| `name` | Text | no | 1–60 characters as typed (stripped) |
| `energy` … `salt` | Integer | yes (energy: no, by check) | `nutrient_columns()`: kcal or mg **for one item**, `CHECK >= 0`, `NULL` = unknown |
| `created_at` | Text | no | UTC (`domain/timestamps`) |
| `archived_at` | Text | yes | archive (invariant 8), never deleted |

Check `ck_macro_set_energy_required`: `energy IS NOT NULL AND energy > 0`. No unique index: uniqueness is « live only after normalisation », a rule checked in `domain` (as foods, D-121), not a plain unique index.

`quick_entry` gains two nullable columns, appended after the existing ones:
- `macro_set_id` Integer, FK `macro_set.id` (`fk_quick_entry_macro_set_id_macro_set`);
- `macro_set_count` Integer, hundredths (« 1,5 » → 150);
- checks: `ck_quick_entry_macro_set_count` (`macro_set_count > 0`) and `ck_quick_entry_macro_set_pair` (both set or both `NULL`, through `schema._both_or_neither`).

The migration follows `0012`:
- `op.create_table("macro_set", …)` with literal column lists (no import of `schema` or `domain`);
- `batch_alter_table("quick_entry")` adds the columns, the FK and the two checks, with `op.f(...)` names equal to autogenerate.
- Downgrade: drop the checks, FK and columns, then the table. Quick entries keep their values, which are the facts; only the links and the sets are lost.

**Logging = one `quick_entry` row** whose nutrients are the set's × count, computed once at write time and stored as facts (invariants 7 and 9):
- `label` = the set's name at that moment;
- `macro_set_id` / `macro_set_count` = provenance for display and for the « recent sets » order.
- Editing, renaming or archiving the set later never changes past days. This is the opposite of a recipe (D-141): a set is a remembered estimate, not a composition.
- `day`, `day_totals_in` (signature unchanged) and therefore N4, E1, G1, N7 and N8 count it through `quick_parts` with **no code change** (D-231).

### 2. Domain

**`domain/foods`** (extract, no copy):
- `count_input(problems, raw_count) -> int | None`: the count read and range of D-311, moved out of `by_portion`, which now calls it. Field `count`: `required`, `not_a_number`, `too_many_decimals`, `portion_count_range` with `{"max": 50}`. This is the one count reader for portions and sets.

**`domain/food_log`** (extract, no copy):
- `whole_nutrients(problems, raw_nutrients) -> Nutrients`: `foods.nutrients_draft(..., energy_required=True, limits=QUICK_LIMITS)`, plus `must_be_positive` on `energy` when it is 0. `quick_draft` calls it, and so does `macro_sets.macro_set_draft`.
- `quick_draft(..., save_as_set: bool = False)`: when `True`, an empty label is `required` on field `label` (the label becomes the set's name).
- `keeps_set_link(stored: Nutrients, edited: Nutrients) -> bool`: `stored == edited` (D-353).

**`domain/macro_sets`** (new module):
- `NAME_MAX = food_log.QUICK_LABEL_MAX` (60), so a set's name always fits a quick entry label.
- `MacroSetDraft(name: str, nutrients: Nutrients)` (frozen).
- `macro_set_draft(raw_name, raw_nutrients) -> MacroSetDraft`: name through `catalog.text_input(..., NAME_MAX, required=True)`, nutrients through `food_log.whole_nutrients`; every problem at once (`raise_if`).
- `check_set_name(name, live_names, *, field="name") -> None`: `catalog.name_taken` → `Problem(field, "macro_set_name_taken")`. The quick form passes `field="label"`.
- `scaled(nutrients: Nutrients, count: int) -> Nutrients`: each known value → `indicators.half_up(Fraction(value * count, 100))`; `None` stays `None`. This is the one « set × count » rule, rounded once per nutrient (as D-311).
- `SetLog(meal: str, label: str, nutrients: Nutrients, count: int)` (frozen).
- `set_log(raw_meal, raw_count, *, name, nutrients, local_date, today) -> SetLog`:
  - meal through `choice_input(MEALS)`;
  - count through `foods.count_input`;
  - scaled energy 0 → `must_be_positive` on `count`;
  - a scaled value above `QUICK_ENERGY_MAX_KCAL` / `QUICK_MASS_MAX_MG` → `macro_set_total_too_large` on `count`, `{"max": 5000}`;
  - future date → `date_in_future`;
  - every problem at once.
- `check_live(archived: bool)`: `macro_set_archived` on field `macro_set` (log, edit).

### 3. Storage

**`storage/schema`**: `macro_set` (above) and the two `quick_entry` columns and checks.

**`storage/macro_sets`** (new, no rule; nutrients through `storage/foods.nutrient_values` / `nutrients_of`):
- `insert(connection, user_id, draft, created_at) -> int`;
- `update(connection, set_id, draft) -> None`;
- `get(connection, user_id, set_id) -> sa.Row | None` (archived included);
- `list_sets(connection, user_id, *, archived: bool) -> list[sa.Row]`;
- `live_names(connection, user_id, *, except_id: int | None = None) -> list[str]`;
- `set_archived(connection, set_id, archived_at: str | None) -> None`;
- `search_candidates(connection, user_id) -> list[Candidate]` (live; no aliases);
- `recent_ids(connection, user_id, limit) -> list[int]`: live sets by last use, i.e. `COALESCE(MAX(live quick_entry.created_at), macro_set.created_at)` descending, then id descending (one query, `LEFT JOIN … GROUP BY`, Postgres-compatible);
- `summaries(connection, user_id, ids) -> list[sa.Row]` (id, name, energy, in the given order).

**`storage/food_log`** (extended):
- `insert_quick(..., macro_set_id: int | None = None, count: int | None = None)`;
- `update_quick(connection, entry_id, draft, *, keep_set: bool)` (clears both link columns when false);
- `quick_of_day` / `get_quick` select `macro_set_id`, `macro_set_count` (`quick_between` unchanged).

### 4. Services

**`services/macro_sets`** (new; one transaction each, `user_id` and `now` passed in; unknown or foreign id → `NotFoundError`):
- `MacroSetForm(name: str | None, nutrients: Mapping[str, str | None])`;
- `MacroSetView(id, name, nutrients: Nutrients, amounts: Amounts, archived: bool)`, where `amounts = foods.amounts(food_log.quick_parts(nutrients))`, so the templates reuse `show.amount`;
- `list_sets(engine, user_id, *, archived=False) -> list[MacroSetView]` (`catalog.sort_key` order);
- `get(engine, user_id, set_id) -> MacroSetView`;
- `create(engine, user_id, form, now) -> int`, through `create_in(connection, user_id, draft, now_text) -> int`, which checks the name against `live_names` (`macro_set_name_taken`, field `name`);
- `update(engine, user_id, set_id, form) -> MacroSetView`: refused when archived (`macro_set_archived`); name checked with `except_id`;
- `set_archived(engine, user_id, set_id, now: datetime | None) -> MacroSetView`: a restore re-checks the name (`macro_set_name_taken`);
- `LoggableSet(id, name, energy: int)`;
- `loggable(engine, user_id, query) -> list[LoggableSet]`: empty query → `recent_ids(RECENT_SETS = 4)`, otherwise `search.rank(query, candidates, limit=SEARCH_SETS = 5, recent=recent_ids(…))`. One read transaction.

**`services/food_log`** (extended):
- `QuickInput.save_as_set: bool = False`. `add_quick`: when true, in **one** `engine.begin()`, `macro_sets.check_set_name(label, live_names, field="label")`, then `macro_sets.create_in`, then `insert_quick(..., macro_set_id=new, count=100)`. All or nothing.
- `log_set(engine, user_id, local_date, set_id, raw_meal, raw_count, now, today) -> EntryChange`: one `engine.begin()`:
  - `storage/macro_sets.get` (None → `NotFoundError`);
  - `check_live`;
  - `rules.set_log`;
  - `insert_quick(QuickDraft(log.meal, log.label, log.nutrients), macro_set_id=set_id, count=log.count)`.
  - `EntryChange.name` = the label.
- `update_quick`: computes `keep_set = rules.keeps_set_link(stored nutrients, draft.nutrients)` and passes it to storage.
- `SetFormView(set_id, name, nutrients, count: str, result: Nutrients | None, meal)` and `set_form(engine, user_id, set_id, raw_count, step, meal) -> SetFormView`:
  - no write;
  - the count text goes through `rules.step_texts(None, None, step, raw_count or "1")["count"]`;
  - `result` = `macro_sets.scaled` when the count parses (`foods.count_input` on a scratch list), else None;
  - an archived set → `NotFoundError` (never offered).
- `QuickEntryView` gains `macro_set_id: int | None = None` and `count: int | None = None` (last, defaulted).
- `search_foods` / `recent_foods` / `LoggableFood` are **unchanged** (A1 keeps its type).

### 5. Web

**Navigation** (`web/navigation.MENUS`): `_link("sets", "/plats", "nav.macro_sets")` in « Nutrition » after « Recettes ».

**`web/routes/macro_sets`** (new router; French paths, English functions; `static/css/pages/macro_sets.css` only if needed, else `recipes.css` rows reused):

| Method, path | Function | Answer |
|---|---|---|
| `GET /plats` (`?archives=1`) | `sets_page` | `macro_sets.html`: live sets (name, « 1 100 kcal · P 45 g · G 120 g · L 50 g »), link « Nouveau plat », toggle to the archived ones |
| `GET /plats/nouveau` | `new_set` | `macro_set_new.html` with `macro_set_form.html` |
| `POST /plats` | `create_set` | `MacroSetBody` = `forms.nutrient_body("MacroSetBody", MacroSetBase{name}, TEXT_MAX)`; `HX-Redirect: /plats/{id}`; refusal → `macro_set_form.html` `200`, ids `SET_FIELDS` (`plat-nom`, `plat-energie`…) |
| `GET /plats/{id}` | `set_page` | `macro_set.html`: values, edit form (absent when archived), archive block |
| `PATCH /plats/{id}` | `update_set` | `macro_set_form.html` saved (`form_status` ok) + out-of-band title and values; refusal `200` |
| `POST /plats/{id}/archive` / `DELETE /plats/{id}/archive` | `archive_set` / `restore_set` | `macro_set_archive.html` (+ edit block out of band, as `food_archive.html`); a refused restore (`macro_set_name_taken`) shows the message in the archive block `200` |

**`web/routes/food_log`** (extended):

| Method, path | Function | Answer |
|---|---|---|
| `GET /nutrition/{date}/plat?repas=&plat=&count=&pas=` | `set_form` | `food_log_set_form.html` in `#ajout-{meal}`; a navigation 303s to the day; no write; focus through `forms.tapped_control` |
| `POST /nutrition/{date}/plats` | `log_set` | `SetLogBody {meal, macro_set_id, count}` (strings; `macro_set_id` through `forms.row_id`); answers `food_log_changed.html` (meal, panels out of band, `#annonce` « Plat ajouté : 2 × Pizza…, 2 200 kcal, Déjeuner. »), focus `ajout-{meal}`; refusal → `food_log_set_form.html` `200` with the message on `plat-{meal}-nombre` |

- `_panel_ctx` adds `"sets": macro_sets.loggable(engine, user, query)`.
- `food_log_results.html` renders them first, under the heading « Plats enregistrés » (`food_log.sets_heading`). Each row is a `form.pick` posting to `/nutrition/{date}/plats`:
  - the name button (`hx-get …/plat?repas=&plat={id}`) opens the count form;
  - one chip « 1 × » (`type=submit name=count value=1`) logs one in a single tap: two taps from the day, as a portion chip;
  - the tag « Plat » (`food_log.tag_set`).
- The « no match » state appears only when neither foods nor sets match. The announced count adds both.
- `food_log_set_form.html`:
  - `form_status` slot first;
  - `h3` with the set's name;
  - muted line with the values of one;
  - `_quantity_fields.stepper(id="plat-{meal}-nombre", name="count", …)`, label `food_log.set_count_label` « Nombre », step text `show.count(50)`;
  - result line `food_log.set_result` « Soit 2 200 kcal · P 90 g · G 240 g · L 100 g » (from `result`);
  - `button--confirm` « Ajouter » and « Retour à la recherche ».
- `food_log_quick_form.html` (add mode only): checkbox « Enregistrer comme plat » (`name="save_set"`, `forms.checked`), hint « Le libellé devient le nom du plat. ». `QuickBody` gains `save_set: str | None`. `macro_set_name_taken` and `required` land on `rapide-{meal}-libelle`.
- **Row** of a quick entry: `Display.quick_label(label, count=None)` → « 2 × Pizza 4 fromages » when `count` is set and ≠ 100 (`food_log.quick_counted`, count through `Display.count`); `quick_aria` follows. Tag « Rapide » unchanged.

### 6. Export, backup, restore (D-355)

- `storage/export.exported_columns` picks up `macro_set` (parent of `quick_entry` in `metadata.sorted_tables`) and the two columns with no code.
- `format_version` stays 2: an added table and nullable columns are not a bump (D-234). `schema_revision` `"0013"` announces them. The columns are trailing in `quick_entry.csv`; `macro_set.csv` is new.
- `tests/support/populated.py` gains:
  - a live set with every nutrient (D-191: every column non-`NULL` once);
  - an archived energy-only set;
  - a quick entry logged from the first set at count 150 (link columns set).
- Head pins move to `0013`:
  - `test_database.py:92`;
  - `test_migrations.py:219, 232` (the list gains `"0013"`), `323, 396, 467, 796`; the unknown-revision parameters `"0013"` become `"0014"` (`:143, 162, 194`);
  - `test_migration_0010.py:49, 98, 108`, `test_migration_0011.py:54`, `test_migration_0012.py:83, 120, 246`;
  - `test_l6_edges.py:162`, `test_n6_export.py:40` (assert the schema revision is the head, or `"0013"`);
  - `test_restore.py:377–378` (`"0013"` → `"0014"`), `515, 531–532, 575`;
  - `test_upgrade_2_*`: their `*_HEAD` constants.

### 7. Error handling

- Refused form: `200`, typed values kept, one message per field, nothing written.
- Count 0, « abc », « 1,234 » or 60 → `portion_count_range` / `not_a_number` / `too_many_decimals` / `portion_count_range`. A count × set above 5 000 kcal or 500 g → `macro_set_total_too_large` (« Au total, au plus {max} kcal et 500 g par nutriment pour une saisie. »).
- Archived set posted (stale panel) → `macro_set_archived` in the set form slot. A foreign, unknown or out-of-range id → 404.
- Name taken (create, edit, restore, quick « Enregistrer comme plat ») → `macro_set_name_taken` (« Vous avez déjà un plat de ce nom. »). In the quick form nothing is written: neither the set nor the entry.
- Future day: no add panel. A forged `POST` gets `date_in_future`.

### Reused and new responsibilities

Reused:
- `quick_entry` and its totals path (`quick_parts`, `day`, `day_totals_in`, `nutrition_days_in`);
- `QUICK_LIMITS`, `nutrients_draft`, `catalog.text_input` / `choice_input` / `name_taken` / `sort_key`;
- `indicators.half_up`, `search.rank`;
- `step_texts` and the count stepper (`_quantity_fields.stepper`);
- `forms.nutrient_body`, `row_id`, `checked`, `tapped_control`, `form_errors`;
- `food_log_changed.html`, `storage/foods.nutrient_values` / `nutrients_of`, `Display.amount` / `count`.

Extracted (one implementation kept): `foods.count_input` (from `by_portion`) and `food_log.whole_nutrients` (from `quick_draft`).

Map rows to add in `docs/architecture.md`:
- « Saved macro set rules (draft, live-name uniqueness, set × count, log draft; D-350 to D-353) » → `domain/macro_sets`;
- « Saved macro set schema and queries (revision `0013`) » → `storage/schema.macro_set`, `storage/macro_sets`, `0013_macro_set.py`;
- « Saved macro set operations (list, create, edit, archive, restore, loggable sets) » → `services/macro_sets`;
- « Logging a saved set as a quick entry; set count form » → `services/food_log.log_set`, `set_form`;
- « Saved set routes » → `web/routes/macro_sets`; add panel set rows → `food_log_results.html`, `food_log_set_form.html`.

Rows to extend:
- « Quantity by portion count » adds `count_input`;
- « Food log rules » adds `whole_nutrients` and `keeps_set_link`;
- « Header menus » (nothing to change but `MENUS`).

## Deviations from this design (as built, accepted)

- Count error key `catalog.error.macro_set_count_range` (« Indiquez un nombre supérieur à 0 et de {max} au plus. »).
- Empty label: `catalog.error.macro_set_label_required`, mapped in the route; no per-field key `catalog.error.required.label`.
- The announcement uses the lowercase meal name.
- The quick-form hint uses the classes `field__hint choice__hint`.

## Rejected options

- **A set as a hidden `food` (per 100 g, logged as 100 g)**: it is not a food. It would appear in food search, exclusions, A1 matching and name uniqueness with foods, and the roadmap says « nothing per 100 g ».
- **A quick entry that points to the set and reads its values live (like D-141)**: editing a restaurant estimate would rewrite past days. The roadmap asks that past days stay. It would also add a join to `day_totals_in`, the hot path.
- **A separate `set_entry` table**: a second fact table and a second totals path, read by N4, E1, G1, N7 and N8 (invariant 2).
- **Storing only `macro_set_id` without the count**: the row could not show « 2 × », and the recent order would be the same.
- **Merging sets into `search_foods` / `LoggableFood`**: changes A1's type and results. A separate group keeps A1 untouched.
- **A unique index on `(user_id, name)`**: it would block a new set under an archived name, and normalisation (accents, case) is not a column. A partial unique index on a normalised column would add a stored derived value for a single-user rule already checked in `domain`.
- **Recomputing a logged entry when its set is edited**: the past would move (rejected above).
- **Bumping `format_version` to 3**: additive change (D-234).

## Impacts

- **Decisions** D-350 to D-355 (`docs/decisions.md`, section « Release 2.4.0 »).
- **Migration** `0013_macro_set.py`, down `0012`; head `0013`.
- **Docs**:
  - package `CLAUDE.md` of `domain` (`macro_sets`, `foods.count_input`, `food_log`), `storage` (`schema`, `macro_sets`, `food_log`, revision list), `services` (`macro_sets`, `food_log`) and `web` (`routes/macro_sets`, `routes/food_log`, templates, `navigation`, display);
  - `docs/architecture.md` (map);
  - `docs/ui-spec.md` « N9 — » (ui-designer);
  - `CHANGELOG.md` (« Unreleased (2.4.0) »).
- **Strings** (`web/locales/fr.json`, additive):
  - `nav.macro_sets` and the `macro_sets.*` page keys;
  - `food_log.sets_heading`, `tag_set`, `set_chip`, `set_chip_aria`, `set_pick_aria`, `set_count_label`, `set_result`, `set_added`, `quick_save_set`, `quick_save_set_hint`, `quick_counted`;
  - `catalog.error.macro_set_name_taken`, `macro_set_archived`, `macro_set_total_too_large`.
  - Final wording by the ui-designer.
- **Compatibility**: `QuickInput`, `QuickEntryView` and `quick_draft` gain defaulted fields or keywords. `day_totals_in`, `nutrition_days_in`, `search_foods` and `LoggableFood` keep their signatures. An export of 2.3.0 still reads.
- **Layering**: new modules in existing layers; `domain/macro_sets` imports only `domain`.

## Test plan

| « Done when » criterion | Tests |
|---|---|
| A set is created, edited, archived and restored | `tests/integration/test_macro_sets_routes.py`: `POST /plats` (1 100 kcal, 45 / 120 / 50 g) → `HX-Redirect`; `PATCH` renames and changes protein; `POST …/archive` hides it from `/plats` and from the add panel; `/plats?archives=1` lists it; `DELETE …/archive` restores it; the restore is refused `macro_set_name_taken` when a live set took the name meanwhile; the row is never deleted |
| Logging adds a quick entry with the right totals, also at 0,5 and 2 | `tests/integration/test_n9_done_when.py`: set 1 100 kcal, P 45 g, G 120,5 g, L 50 g, salt 2,3 g. `POST /nutrition/{today}/plats` count « 1 », « 0,5 », « 2 » → three `quick_entry` rows: energy 1 100 / 550 / 2 200, protein 45 000 / 22 500 / 90 000 mg, carbohydrate 120 500 / 60 250 / 241 000, salt 2 300 / 1 150 / 4 600; label = name, `macro_set_count` 100 / 50 / 200; the lunch and day totals rise by the sums. A set with 1 kcal at 0,5 → 1 (half up); an odd mg value at 0,5 rounds half up |
| Day totals, macros charts (N7), energy and goal balance (N8) count it like any quick entry | same file: `services/food_log.day_totals` and `nutrition_days.nutrition_days_in` include it; `GET /api/macros/jour/{today}` texts show the eaten energy including 2 200; `macros.day_macros` eaten = sum; `energy` panel eaten and `goal_progress.goal_balance` (weight goal, day marked complete, expenditure known) count the day's balance with it; editing or archiving the set afterwards leaves all of these unchanged |
| Tests at 360 px | `tests/e2e/test_macro_sets.py` (Chromium, WebKit when installed, 360 and 1280 px, light and dark): create a set from « Nutrition » → « Plats enregistrés »; on the day, « Ajouter un aliment » on Déjeuner, the set row is listed first, tap « 1 × » → row « Pizza… » and totals update without navigation (2 taps); open the name, tap « + » twice (1 → 2), the result line shows 2 200 kcal, « Ajouter »; save a quick entry with « Enregistrer comme plat » and find it in the panel; no horizontal scroll, targets ≥ 48 px, no external resource |

Other tests:
- `tests/unit/test_macro_sets.py`:
  - `macro_set_draft`: required name, 61 characters `too_long`, energy missing / 0 / 5 001, mass 500,001 g, `part_exceeds_total`, all at once;
  - `check_set_name`: accents and case normalised, custom field;
  - `scaled`: exact values, `None` kept, half up at 0,5 and 1,5;
  - `set_log`: count 0 / 50,5 / « abc » / « 1,234 », scaled energy 0 → `must_be_positive`, 3 × 2 000 kcal → `macro_set_total_too_large`, 2 × 300 g protein → same, future date, unknown meal, all at once.
- `tests/unit/test_foods.py`: `count_input` cases. The existing `by_portion` cases pass unchanged (behaviour pinned).
- `tests/unit/test_food_log.py`: `whole_nutrients` equals the former `quick_draft` behaviour; `quick_draft(save_as_set=True)` without a label → `required` on `label`; `keeps_set_link`.
- `tests/unit/test_navigation.py`: `/plats` and `/plats/3` → `Current("nutrition", "sets")`.
- `tests/integration/test_macro_sets_service.py`:
  - CRUD; foreign / unknown id → `NotFoundError`; archived update refused;
  - live-only uniqueness (archived name reusable; restore refused);
  - `loggable`: empty query gives up to 4 by last use (a set logged yesterday before one created today, a set created today before an older unused one); search ranks by name; archived never offered.
- `tests/integration/test_food_log_service.py`:
  - `log_set` (count, label, link, `NotFoundError`, `macro_set_archived`);
  - `add_quick(save_as_set=True)` writes both in one transaction; a taken name writes neither;
  - `update_quick` keeps the link on a meal or label change and clears it on a nutrient change;
  - `set_form` stepper texts (« 1 » → « 1,5 »), no write;
  - `search_foods` unchanged.
- `tests/integration/test_food_log_routes.py`:
  - each new route: success, refusal fragment, 404 for an invalid date, a foreign id or an unknown meal;
  - a navigation to `/plat` 303s; the GET writes nothing;
  - the results fragment lists sets above foods with the tag; « no match » only when both are empty;
  - the existing audits (slot per `hx-*`, strings from `fr.json`, no inline script or style) cover the new templates.
- `tests/integration/test_migration_0013.py`:
  - upgrade from `0012` with quick entries keeps them, with link columns `NULL`;
  - head `0013`; upgrade from empty equals `create_all`;
  - down to `0012` and back up keeps quick entry values;
  - the database refuses `macro_set.energy NULL` / 0, a negative nutrient, a count without a set id and a count of 0.
- `tests/integration/test_n9_export.py`:
  - JSON and CSV of `populated.py` hold `macro_set` rows (archived included) and the two `quick_entry` columns (trailing in the CSV, empty for `NULL`);
  - `format_version` 2, `schema_revision` `"0013"`; `read_json` reads it;
  - a 2.3.0 export (version 2, revision `0012`) still reads.
- `tests/integration/test_restore.py`: a snapshot taken at `0012` restores and upgrades to `0013`; `macro_set` joins the fact tables asserted after a restore of `populated.py`.
- Performance: `tests/support/food_log.py` logs one set-derived quick entry every fifth day. `test_food_log_performance.py`, `test_macros_performance.py` and `test_goal_balance_performance.py` keep their limits. The add panel answers under 200 ms with 50 sets (asserted in `test_food_search_performance.py`, one more case).

## Commit plan

Branch: the session's designated branch, footer `Milestone: N9`, each commit green.
1. `docs(docs): add the N9 design note and decisions D-350 to D-355`.
2. `refactor(domain): extract count_input and whole_nutrients` (no behaviour change, tests pinned).
3. `feat(domain): add saved macro set rules`: `domain/macro_sets`, `quick_draft(save_as_set=)`, `keeps_set_link`, unit tests, `domain/CLAUDE.md`.
4. `feat(storage): add the macro_set table (revision 0013)`: schema, migration, `storage/macro_sets`, `storage/food_log`, head pins, migration tests, `storage/CLAUDE.md`.
5. `feat(nutrition): save and log macro sets`: services, routes, navigation, templates, strings, display, `populated.py`, integration / export / restore / e2e tests, `services` / `web` `CLAUDE.md`.
6. `docs(docs): close milestone N9`: `docs/architecture.md`, `docs/roadmap.md`, `docs/progress.md`, `CHANGELOG.md`.

## UI design

Task and decision. At a restaurant or a repeated takeaway, the user logs the same estimated dish again: one tap if it is « 1 × », three taps with another count. Outside the gym, on desktop, they keep the list tidy (name, values, archive). The decision at log time is only « which dish, how many »; the values are already known. No new dependency, script, colour, token, breakpoint or CSS file beyond a small `pages/macro_sets.css` (only if `recipes.css` rows do not fit; tokens only).

### Management page `/plats` (`macro_sets.html`, patterns of `recipes.html`)

```
360 px                               1280 px
Plats enregistrés                    Plats enregistrés        [Nouveau plat]
[Nouveau plat]  (48 px, full width)  ---------------------------------------
-----------------------              Pizza 4 fromages         1 100 kcal
Pizza 4 fromages                       P 45 g · G 120 g · L 50 g
1 100 kcal                           Kebab                      850 kcal
P 45 g · G 120 g · L 50 g              P 40 g · G 70 g · L 45 g
Kebab ...                            Voir les archivés
Voir les archivés
```

- Page head `h1` + primary button « Nouveau plat »; `ul.rows` of `a.row` to `/plats/{id}` (name, then `row__meta` energy and macros; unknown macros left out, never « 0 g »; archived rows carry `tag.archived_m`). Sorted by name. Toggle link `inline-link` « Voir les archivés » / « Voir les plats » (`?archives=1`), as recipes.
- Empty (no live set): `.empty` title « Aucun plat enregistré. », text « Un plat garde les valeurs d’un repas entier estimé (resto, plat à emporter) pour le saisir de nouveau en un geste. », button « Nouveau plat ». Empty archives: muted « Aucun plat archivé. ».
- Create (`/plats/nouveau`, `macro_set_new.html` + `macro_set_form.html`): status slot, « Nom » (required, 60, autofocus), then the quick form's nutrient fields in the same order and markup (« Énergie (kcal) » required, P / G / L three columns from 40rem, `<details>` « Autres nutriments » open when filled or in error), « Créer le plat » (`button--primary`). Values are for **one** dish, stated by intro « Valeurs pour un plat. Seule l’énergie est obligatoire. ». Refusal `200`, values kept, message under its field (ids `plat-nom`, `plat-energie`…), first invalid field focused. Success: `HX-Redirect` to the detail.
- Detail (`macro_set.html`): `h1` name, values grid (`show.amount`), edit form (same fields, « Enregistrer », saved state in the slot), then archive block. Past days are not changed by an edit: muted note « Modifier le plat ne change pas les journées déjà saisies. ».
- Archive: no confirmation (reversible); block text « Un plat archivé n’est plus proposé dans le journal. Les journées où il a été saisi restent inchangées. », button « Archiver » / « Restaurer ». Archived detail: edit form absent, notice « Plat archivé : restaurez-le pour le modifier. » Refused restore (name taken): message in the block.
- Focus: after create, the detail `h1` (page load); after save, stays on the button; after archive or restore the toggled button keeps `autofocus`.

### Add panel (`food_log_results.html`)

```
Déjeuner [Saisie rapide]
[ Rechercher un aliment ......... ]
Plats enregistrés
+--------------------------------+
| Pizza 4 fromages  Plat         |
| 1 100 kcal         [ 1 × ]     |
+--------------------------------+
Récents
| Pain  ... [1 tranche · 30 g]   |
```

- Group heading `h4.add-panel__recent` « Plats enregistrés » (also while searching), above the foods group; the foods keep their text `food_log.recent` when the query is empty.
- Row = the food row markup: `form.pick` (id `ajout-{meal}-plat-{id}`), name button (opens count form), tag « Plat », muted energy of one; below or beside (as portions chips), one `.chip` submit « 1 × » (48 px) with `aria-label` « Ajouter 1 × Pizza 4 fromages au déjeuner ». Two taps from the day, as a portion chip.
- Empty query: the 4 most recently used sets, then the recent foods. No set and no food: existing `recent_empty` line. No match: the existing « no match » block only when foods and sets are both empty.
- Announcement: `foods.results` count includes sets (live region `#annonce`).

### Count form (`food_log_set_form.html`, `GET /nutrition/{date}/plat`)

```
[status slot]
Pizza 4 fromages
1 100 kcal · P 45 g · G 120 g · L 50 g   (muted, one dish)
Nombre
[ − ]  [   1   ]  [ + ]     (48 px, step 0,5)
Soit 2 200 kcal · P 90 g · G 240 g · L 100 g
[ Ajouter ]  [ Retour à la recherche ]
```

- Reuses `_quantity_fields.stepper` (`id=plat-{meal}-nombre`, name `count`, `inputmode="decimal"`, step text « 0,5 », hint « Par ex. 2 ou 1,5. »). The `+` / `−` re-render with GET (`pas=count:up|down`), nothing written; focus stays on the tapped button (`forms.tapped_control`).
- Live total: free, server side. Each stepper tap re-renders the form with the result line (`quantity__result`, `aria-live` not needed: the tapped button keeps focus and the line sits right after the stepper; the line is read on the next tab). Typing a number then « Ajouter » needs no preview. No JavaScript added. Result line shows energy and the known macros of the scaled values; an unparsable count hides it.
- « Ajouter » is `button--confirm`; success refreshes meal, panels and `#annonce` « Plat ajouté : 2 × Pizza 4 fromages, 2 200 kcal, Déjeuner. », focus « Ajouter un aliment ».
- Refusals `200`, count kept, message on the count field (`aria-invalid`, focus on it): `portion_count_range` (shared text, « Indiquez un nombre de portions supérieur à 0 et de 50 au plus. », accepted wording to review), `macro_set_total_too_large`, archived set (message in the slot, panel offers search again).

### Quick form (`food_log_quick_form.html`, add mode only)

- After « Libellé » and before the actions: one checkbox, native `<input type="checkbox" name="save_set">` in a 48 px label row using the existing `.choice` markup, text « Enregistrer comme plat », hint below « Le libellé devient le nom du plat. ». The label stays marked optional; without JavaScript the rule is enforced on the server: checked with an empty label → message on the label field « Donnez un libellé pour enregistrer le plat. » (`catalog.error.required.label`), name taken → « Vous avez déjà un plat de ce nom. » on the label field. Nothing is written on refusal. The checkbox state is kept on a re-render.
- Edit mode: no checkbox (a logged entry is not turned into a set later; create it on `/plats`).

### Logged entry (`food_log_meal.html`)

- Label « 2 × Pizza 4 fromages » (`quick_counted`, count through `show.count`: « 1,5 × Kebab »), count 1 shows the plain name. Tag « Rapide » unchanged, energy right, muted line unchanged. `quick_aria` starts with the same counted label. The edit form is the N5 form; a nutrient change drops the link and the « 2 × » (D-353), so the row then reads the bare label.

### Navigation and header

« Plats enregistrés » third link of the « Nutrition » menu (after « Recettes »); current when the path starts `/plats`.

### Accessibility and responsive

- 360 px: single column, chip and buttons 48 px, stepper row `− input +`, no horizontal scroll (long names wrap in `row__title`); from 40rem the management rows put energy right, as recipes. Checked at 360 and 1280 px, light and dark.
- Every field labelled; errors tied by `aria-describedby`; keyboard order = visual order; checkbox native (Space); contrast through existing tokens; no colour-only meaning (tag « Plat », not a colour).

### Strings (`web/locales/fr.json`, additive)

| Key | Text |
|---|---|
| `nav.macro_sets` | Plats enregistrés |
| `macro_sets.title` | Plats enregistrés |
| `macro_sets.new` | Nouveau plat |
| `macro_sets.empty_title` / `empty_text` | Aucun plat enregistré. / Un plat garde les valeurs d’un repas entier estimé (resto, plat à emporter) pour le saisir de nouveau en un geste. |
| `macro_sets.empty_archived` | Aucun plat archivé. |
| `macro_sets.show_archived` / `show_active` | Voir les archivés / Voir les plats |
| `macro_sets.row_macros` | P {protein} · G {carbohydrate} · L {fat} (known ones only, as `quick_line`) |
| `macro_sets.form_intro` | Valeurs pour un plat. Seule l’énergie est obligatoire. |
| `macro_sets.name_label` | Nom |
| `macro_sets.create` | Créer le plat |
| `macro_sets.saved` | Plat enregistré. |
| `macro_sets.edit_note` | Modifier le plat ne change pas les journées déjà saisies. |
| `macro_sets.archive_text` | Un plat archivé n’est plus proposé dans le journal. Les journées où il a été saisi restent inchangées. |
| `macro_sets.archived_text` | Plat archivé : il n’est plus proposé dans le journal. |
| `macro_sets.archived_notice` | Plat archivé : restaurez-le pour le modifier. |
| `macro_sets.archived_announce` / `restored_announce` | Plat archivé. / Plat restauré. |
| `food_log.sets_heading` | Plats enregistrés |
| `food_log.tag_set` | Plat |
| `food_log.set_chip` | 1 × |
| `food_log.set_chip_aria` | Ajouter 1 × {name} au {meal} |
| `food_log.set_pick_aria` | Choisir le plat : {name} |
| `food_log.set_count_label` | Nombre |
| `food_log.set_count_hint` | Par ex. 2 ou 1,5. |
| `food_log.set_one` | Pour un plat : {values} |
| `food_log.set_result` | Soit {values} |
| `food_log.set_added` | Plat ajouté : {label}, {energy}, {meal}. |
| `food_log.quick_save_set` | Enregistrer comme plat |
| `food_log.quick_save_set_hint` | Le libellé devient le nom du plat. |
| `food_log.quick_counted` | {count} × {label} |
| `catalog.error.macro_set_name_taken` | Vous avez déjà un plat de ce nom. |
| `catalog.error.macro_set_archived` | Ce plat est archivé : restaurez-le pour l’ajouter. |
| `catalog.error.macro_set_total_too_large` | Au total, au plus {max} kcal et 500 g par nutriment pour une saisie. |
| `catalog.error.required.label` | Donnez un libellé pour enregistrer le plat. |

(`required.label` is the per-field override of `forms.form_errors`, `catalog.error.<code>.<field>`.) « Nombre » is the label for sets; the shared `portion_count_range` text mentions portions, so the set form reuses it unchanged, accepted as wording to review.

### Rejected for the UI

- Live preview by JavaScript on typing: needs a script; the server preview on stepper taps is enough.
- A « Plats » tab or a separate screen in the day view: one more step than the add panel group.
- Confirmation on archive: reversible.
