# N3 — Recipes and daily food log (design note)

Status: IMPLEMENTED (commits 325d8cc, 62a1838; deviations in « Implementation deviations » below). Implements roadmap N3 and brief §4.4 / §4.6 / §5 (`recipe`, `recipe_item`, `meal_entry`, `day_log`) as approved on 2026-12-16. New decisions D-140 to D-146 (written in `docs/decisions.md`). No decision is superseded; D-124 is refined (`amounts` accepts exact fractional grams). No released data format changes meaning: the export gains tables, announced by `schema_revision` (D-072, as N1 did). No data is at risk. Every user-visible behaviour is in the roadmap or the brief. No `/build-roadmap` stop condition applies.

**Default to confirm** (reversible, recorded as « default, to confirm » in D-143; the main session lists it under user validations): the meal slots are a fixed list of four, « Petit-déjeuner », « Déjeuner », « Collation », « Dîner » (`breakfast`, `lunch`, `snack`, `dinner`). Adding a slot later is one migration of a `CHECK` and one string.

## Context

Request: let the user compose recipes from foods and log what they eat per local day and meal, with grams or a portion and a precision, see totals per meal and per day in place, and mark a day complete. The services must serve N4 (targets per day, exclusion warnings), E1 (eaten kcal in the daily balance), G1 (complete days, adherence) and A1 (commit a parsed meal into the log).

Current state (after N1; N2 and B1 run in parallel on other branches):
- Schema head `0004` (`food`, `food_alias`, `food_portion`), down `0002`. `tests/support/migrations.with_extra_revision` ships a no-op `0005` down `0004`.
- Reusable pieces:
  - `domain/foods`: `Nutrients`, `UNKNOWN`, `amounts` (D-124, the one nutrients-of-a-quantity computation), `portion_key`, `check_not_archived`, `PORTION_MAX_G`.
  - `domain/units.GRAMS` (whole grams in g), `units.DECIMAL` with a scale (D-032), `domain/catalog` validators (`text_input`, `choice_input`, `unit_input`, `raise_if`, `check_name`), `domain/timestamps.parse_day`, `domain/search.rank(recent=)`, `domain/sessions.stepped` / `step_values` (L4 steppers, D-063).
  - `storage/foods`: `get` (archived included), `summaries`, `search_candidates`, `portions_of`, `nutrients_of`, `set_archived`, `personal_names`.
  - `services/foods.search` (no `recent` parameter yet: N1 left it to N3).
  - `web/routes/history.local_today` (today in `calendar.time_zone`, D-065), `Display.nutrient`, `Display.value`, `_form_status.html`, `_fields.html`, the L4 stepper and chip markup, `food_aliases.html`.
  - `storage/export.exported_columns` exports every table; `tests/support/populated.py`.
  - `tests/support/history.py` and the performance tests (`test_progress_performance.py`, `test_food_search_performance.py`) for the timing pattern (median of N runs, `statistics.median`).

## Chosen design

### 1. A recipe is a food (D-140)

A recipe is a `food` row plus one `recipe` row (1:1) and its `recipe_item` rows. Because it is a food row:
- it is found by `services/foods.search` with no second search, ranked with foods, by name and alias (« bolo »);
- it takes aliases (`food_alias`), is archived (`food.archived_at`) and shares the personal-name uniqueness of D-121 (a food and a recipe cannot share a name, which keeps search results unambiguous);
- a log entry, an N4 exclusion and an A1 resolution point to one column, `food_id`, whatever the kind.

The recipe's `food` row has `source = 'manual'`, `confidence`, `state` and every nutrient column `NULL`. Its nutrients are never read from those columns: they are computed from the ingredients on every read (invariant 9). `NULL` on these columns keeps D-120's meaning (not known as a per-100 g fact). The kind is the presence of the `recipe` row; there is no `kind` column, so there are not two sources of truth and `food` is not altered.

Ingredients are non-recipe foods (`ingredient_is_recipe`): no nesting in 2.0, no cycle to check. Personal portions on a recipe (`food_portion`) are not offered in N3 (`services/foods` refuses portion operations on a recipe); a recipe's portion is its serving (below). A1 or 2.x may lift this with a decision.

**Yield and the nutrients of a quantity of recipe** (one formula, D-124 refined):
- `total_grams` = `cooked_grams` when given (the cooked dish weighed), else the sum of the live ingredients' grams.
- One serving = `1 / servings` of the recipe. Its weight, shown only, is `total_grams / servings` rounded half up.
- A quantity of recipe is a fraction `f` of the whole: `grams / total_grams` for grams, `servings / recipe.servings` for servings.
- Its nutrients are `amounts([(n_i, g_i * f) for each live ingredient])`: the ingredients' parts scaled by the exact `Fraction`, then the one Σ value × grams / 100, rounded half up once. `domain/foods.amounts` is extended to accept `grams: int | Fraction` (`numbers.Rational`). The arithmetic is unchanged; the rounding `(total + 50) // 100` works on a `Fraction`. No second formula exists: per 100 g (`f = 100 / total_grams`), per serving, per entry, per meal and per day all go through it.
- A recipe without a live ingredient and without a positive total contributes `[(UNKNOWN, 0)]`: zero with every key in `incomplete`. It cannot be logged (`recipe_empty`). Past entries of a recipe emptied later show as incomplete, never as a crash.

« Bolognaise maison », 4 servings, logged as 1 serving: `f = 1/4` exactly, whatever the total weight. Each nutrient is `round_half_up(Σ v_i g_i / 400)`, a quarter of the recipe's exact total.

### 2. Recipe edits change past days (D-141)

Entries point to the recipe (`food_id`) and store only their quantity. Editing a recipe's ingredients, servings or cooked weight changes the totals of past days that logged it:
- a grams entry follows the recipe's density;
- a servings entry stays the same fraction of the recipe.

Why (the roadmap default, kept):
- Invariant 9: the totals are computed from facts. A per-entry nutrient snapshot would store a derived value.
- Recipe versions would need copies of the ingredients and a version table for a single user.
- A recipe edit is almost always a correction: the true recipe was always that one, so past days become more accurate.
- To change a recipe without touching the past (a new way of cooking), the user creates a new recipe and archives the old one. Past days keep pointing to the archived one, which stays readable (D-121 §3).

Food edits already follow the same rule: a food's nutrients per 100 g are read live (N1). Portion edits do not (D-122): an entry stores its grams.

### 3. Data model (revision `0005_food_log.py`, `down_revision = "0004"`; D-140, D-142, D-144)

The migration writes literal lists and imports neither `schema` nor `domain`. SQL is Postgres-compatible. `food_entry` and `food_day` are root tables with `user_id`; `recipe` and `recipe_item` reach the user through `food`.

**`recipe`** (child of `food`, 1:1)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | Integer PK | | |
| `food_id` | Integer FK `food.id` | no | `UniqueConstraint(food_id)`: one recipe per food row |
| `servings` | Integer | no | `CHECK servings BETWEEN 1 AND 100` (`domain/recipes.SERVINGS_MAX`) |
| `cooked_grams` | Integer | yes | the cooked dish weighed, whole grams, `CHECK cooked_grams > 0`; domain cap 50 000 |

**`recipe_item`** (child of `recipe`)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | Integer PK | | |
| `recipe_id` | Integer FK `recipe.id` | no | `ix_recipe_item_recipe_id` |
| `food_id` | Integer FK `food.id` | no | the ingredient, a non-recipe food |
| `grams` | Integer | no | whole grams, `CHECK grams > 0`; domain cap 20 000 |
| `position` | Integer | no | `storage/positions.next_position`; shown in this order |
| `deleted_at` | Text | yes | soft delete: the row stays for the export and as a trace (template_slot pattern, D-058). Past days follow the change (D-141) |

A food is unique among a recipe's live items (`ingredient_taken`, domain check; no partial index, as D-122).

**`food_entry`** (root; brief `meal_entry`)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | Integer PK | | |
| `user_id` | Integer | no | |
| `local_date` | Text | no | `YYYY-MM-DD` in `calendar.time_zone` (D-065), as `session.local_date` |
| `meal` | Text | no | `CHECK meal IN ('breakfast', 'lunch', 'snack', 'dinner')` (`vocabulary.MEALS`, D-143) |
| `food_id` | Integer FK `food.id` | no | a food or a recipe; `ix_food_entry_food_id` |
| `grams` | Integer | yes | whole grams, `CHECK grams > 0`; domain cap 5 000 (`food_log.ENTRY_MAX_G`) |
| `servings` | Integer | yes | recipes only, hundredths of a serving (`units.DECIMAL`, scale 2: « 0,5 » → 50), `CHECK servings > 0`; domain cap 2 000 (20 servings) |
| `portion_id` | Integer FK `food_portion.id` | yes | the portion it was logged with, for display only (D-122); the label is read even when soft-deleted |
| `precision` | Text | no | `CHECK precision IN ('weighed', 'estimated')` (`vocabulary.ENTRY_PRECISIONS`, D-143) |
| `created_at` | Text | no | UTC (`domain/timestamps`); entries of a meal are shown by `id` |
| `deleted_at` | Text | yes | soft delete (invariant 8) |

Checks:
- `ck_food_entry_quantity`: `(grams IS NOT NULL AND servings IS NULL) OR (grams IS NULL AND servings IS NOT NULL)`. Exactly one quantity is stored.
- `ck_food_entry_portion_grams`: `portion_id IS NULL OR grams IS NOT NULL`.
- Index `ix_food_entry_user_id_local_date (user_id, local_date)`: the day view and the range reads.

Servings only on a recipe and a portion only of the entry's food are domain checks (they need other rows).

**`food_day`** (root; brief `day_log`, D-144)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | Integer PK | | |
| `user_id` | Integer | no | |
| `local_date` | Text | no | `UniqueConstraint(user_id, local_date)` |
| `completed_at` | Text | yes | UTC time the day was marked complete; `NULL` = not complete (unmarked) |

One row per day ever marked complete. Marking it again rewrites `completed_at`; unmarking sets it to `NULL` (the row stays). Nothing else is stored per day: no totals (invariant 9).

### 4. Domain

**`domain/vocabulary`** (extended): `MEALS = ("breakfast", "lunch", "snack", "dinner")` (display order) and `ENTRY_PRECISIONS = ("weighed", "estimated")`.

**`domain/foods`** (extended, no copy): `amounts(parts)` accepts `grams: int | Fraction`; the docstring and D-124's refinement say so. Nothing else changes.

**`domain/recipes.py`** (new; refusals are `catalog.CatalogError`):
- Constants: `SERVINGS_MAX = 100`, `COOKED_MAX_G = 50_000`, `ITEM_MAX_G = 20_000`.
- `RecipeDraft(name, servings, cooked_grams)` and `recipe_draft(raw_name, raw_servings, raw_cooked)`:
  - the name goes through `text_input` (1–`foods.NAME_MAX`);
  - servings go through `unit_input(INT, required=True)`, then `servings_range`;
  - the cooked weight goes through `unit_input(GRAMS)` (optional), then `must_be_positive` / `cooked_weight_too_large`.
- `check_recipe_name(name, personal_names)`: `catalog.check_name(..., code="recipe_name_taken")` over the same list as foods (D-121).
- `item_grams(raw_grams) -> int`: `GRAMS`, required, `must_be_positive`, `ingredient_too_large`.
- `check_ingredient(is_recipe, archived, food_id, live_food_ids)`: `ingredient_is_recipe`, `food_archived`, `ingredient_taken`.
- `Composition(servings, cooked_grams, items: tuple[tuple[Nutrients, int], ...])`, with `total_grams` (`cooked_grams` or the item sum) and `serving_grams` (rounded half up, display only).
- `parts(composition, fraction: Fraction) -> list[tuple[Nutrients, Fraction]]`: each item scaled by `fraction`; an empty composition (`total_grams == 0` or no item) gives `[(UNKNOWN, 0)]`.
- `fraction_of(composition, *, grams, servings) -> Fraction | None`: `grams / total_grams` or `servings / (100 * composition.servings)`; None when the total is 0.
- `per_100g`, `per_serving`, `whole`: thin calls of `amounts(parts(...))` for the recipe page.

**`domain/food_log.py`** (new; refusals are `catalog.CatalogError`):
- Constants: `ENTRY_MAX_G = 5000`, `SERVINGS_SCALE = 2`, `SERVINGS_MAX = 2000`, `GRAMS_STEP = 10`, `SERVINGS_STEP = 50`, `DEFAULT_PRECISION = "estimated"`.
- `Source = Nutrients | recipes.Composition`: what one food id contains.
- `EntryDraft(meal, food_id, grams, servings, portion_id, precision)`.
- `entry_draft(raw_meal, food_id, raw_grams, raw_servings, raw_precision, *, is_recipe, portion: PortionRef | None, local_date, today) -> EntryDraft` (`PortionRef(id, grams)` is the live portion of this food, looked up by the service):
  - the meal and the precision go through `choice_input` over `MEALS` / `ENTRY_PRECISIONS`; an empty precision is `DEFAULT_PRECISION`;
  - a portion gives `grams = portion.grams` and keeps `portion_id`; grams typed (`GRAMS`, 1–`ENTRY_MAX_G`) or servings typed (`DECIMAL` scale 2, `> 0`, ≤ `SERVINGS_MAX`) otherwise;
  - `quantity_required` when nothing is given, `quantity_both` when grams and servings are both given, and `servings_not_recipe` for a food;
  - `date_in_future` when `local_date > today`.
- `edit_draft(...)`: the same, for a stored entry. The food is fixed; `portion_id` is kept only while grams equal the portion's stored grams, else cleared.
- `entry_parts(source, grams, servings) -> list[tuple[Nutrients, int | Fraction]]`:
  - a food gives `[(nutrients, grams)]`;
  - a recipe gives `recipes.parts(composition, fraction_of(...))`, or `[(UNKNOWN, 0)]` when the fraction is None.
- `total(parts_lists) -> Amounts`: `amounts` over the concatenated parts. A meal total and a day total each round once (D-145).
- `MealTotals` / `day_totals(entries) -> (by meal, day)`, where entries are `(meal, parts)`.
- Steppers: `step_texts(raw_grams, raw_servings, step)` reuses `domain/sessions.step_values` with two `SessionField`s (`grams`: `GRAMS`, increment `GRAMS_STEP`; `servings`: `DECIMAL` scale 2, increment `SERVINGS_STEP`). There is no second stepper rule; if `SessionField` cannot express a kind, the developer extends `sessions` rather than copying `stepped`.
- `check_completable(local_date, today)`: `date_in_future`.

### 5. Storage

**`storage/schema`**: the four tables above.

**`storage/foods`** (extended, edits kept local to merge with N2):
- `get` and `summaries` gain `is_recipe` (an outer join on `recipe`).
- `list_personal` leaves recipes out (`/aliments` stays a food list).
- `search_candidates(..., include_recipes=True)`: ingredient search passes False.
- New `by_ids(user_id, ids)`: food rows with nutrient columns and `is_recipe`, archived included (the day view reader).
- New `portions_for(food_ids)`: live portions of many foods in one query, by grams then id (the add panel chips).
- New `portion_labels(portion_ids)`: labels of portions, soft-deleted included (entry display).

**`storage/recipes.py`** (new; no rule):
- `insert(food_id, servings, cooked_grams)` and `update`, with the `food` row written through `storage/foods.insert_recipe_food(user_id, name, created_at)` (name and `source = 'manual'`; nutrients, state and confidence `NULL`) and `foods.rename(food_id, name)`.
- `get(user_id, food_id)`: the recipe row with its food's name and archive date.
- `list_recipes(user_id, archived)`.
- Items: `items_of(recipe_id)` (live, by position, with the food's name, archive date and nutrient columns), `insert_item` (position through `positions.next_position`), `update_item`, `soft_delete_item`.
- `compositions(food_ids) -> dict[food_id, Composition]`: one query joining `recipe`, live `recipe_item` and `food`; nutrients through `foods.nutrients_of`. It is the one reader of what a recipe contains.

**`storage/food_log.py`** (new; no rule):
- Entries: `insert_entries(user_id, local_date, drafts, created_at)` (several rows, one statement), `get_entry` (live, of the user), `update_entry`, `soft_delete_entry`.
- Reads: `entries_of_day(user_id, local_date)` (live, by meal order then id, with the food's name, archive date and `is_recipe`) and `entries_between(user_id, first, last)` (live; `food_id`, `meal`, `grams`, `servings`, `local_date`; for the range totals).
- `recent_food_ids(user_id, meal, limit)`: distinct foods of the user's latest live entries, that meal's first, then any meal; archived foods left out.
- Days: `completed_days(user_id, first, last) -> set[str]`, `set_completed(user_id, local_date, completed_at | None)` (insert or update; the row is kept on unmark).

### 6. Services (one transaction each; `user_id`, `now`, `today` passed in)

**`services/foods`** (extended):
- `search(..., recent: Sequence[int] = (), include_recipes: bool = True)` passes `recent` to `domain/search.rank`.
- `FoodSummary` gains `is_recipe` (last field, default False).
- `update`, `get_detail` and the portion operations treat a recipe id as `NotFoundError` (the web layer redirects `/aliments/{id}` of a recipe to `/recettes/{id}`).
- Aliases and archiving accept recipes.
- New connection-level `sources(connection, user_id, food_ids) -> dict[int, Source]`, built from `storage/foods.by_ids` and `storage/recipes.compositions` in two queries. It is the one place that tells what a food id contains, for `food_log`, `recipes` and A1's drafts.

**`services/recipes.py`** (new):
- `RecipeForm` (raw name, servings, cooked weight) and `RecipeView`:
  - id, name, archived, servings, cooked weight;
  - `total_grams` with its origin (`cooked` or `sum`);
  - `serving_grams`;
  - `whole`, `per_serving` and `per_100g` `Amounts`;
  - `items: tuple[ItemView(id, food_id, name, archived, grams, amounts)]`;
  - `aliases`.
- `create(engine, user_id, form, now) -> int`: the `food` row, then the `recipe` row, one transaction, name checked.
- `update`: name, servings, cooked weight; refused while archived.
- `set_archived`: reuses `storage/foods.set_archived`.
- `get(engine, user_id, recipe_food_id) -> RecipeView` and `list_recipes(engine, user_id, archived=False)`.
- `add_item(..., food_id, raw_grams)`, `update_item`, `remove_item(..., now)` (soft). Archived recipes refuse item changes.
- `search_ingredients(engine, user_id, query)`: `services/foods.search(include_recipes=False)`.

**`services/food_log.py`** (new; the API N4, E1, G1 and A1 reuse):
- Views:
  - `EntryView`: id, food id, name, `is_recipe`, archived, grams, servings, portion label, precision, `Amounts`.
  - `MealView`: key, entries, `Amounts`.
  - `DayView`: date, meals in `MEALS` order, `totals: Amounts`, `complete`, `is_today`, `can_log` (not in the future), previous and next dates.
  - `DayTotals`: `Amounts`, `complete`, `entry_count`.
- `day(engine, user_id, local_date, today) -> DayView`: one read of the day's entries, `sources`, and the completion.
- `day_totals(engine, user_id, first, last) -> dict[date, DayTotals]`: one read for a range, days without entries included as empty. E1 (balance), G1 (adherence over 14 days, averages over complete days) and N4 (past days against their plan) read nutrition only through it.
- `add_entries(engine, user_id, local_date, inputs: Sequence[EntryInput], now, today) -> list[int]`:
  - `EntryInput` holds raw texts and ids: meal, food id, portion id, grams, servings, precision;
  - every input is validated (food of the user, not archived, not an empty recipe; portion live and of this food) and every row is written in one transaction, all or nothing;
  - the day view adds one entry this way, and A1 commits a parsed meal through the same call.
- `update_entry(..., entry_id, inputs, today)` (meal, quantity, precision; the food is fixed) and `delete_entry(..., entry_id, now)` (soft).
- `recent_foods(engine, user_id, meal, limit=8) -> list[LoggableFood]`: food summary plus portion chips; for a recipe, one « 1 portion » chip.
- `search_foods(engine, user_id, query, meal) -> list[LoggableFood]`: `services/foods.search(recent=recent ids)`, then the same chips.
- `entry_form(engine, user_id, food_id, entry_id | None, texts, step) -> EntryFormView`: the stepper re-render, no write.
- `set_complete(engine, user_id, local_date, complete: bool, now, today)`: `date_in_future` refused.

Every unknown, foreign or deleted id raises `NotFoundError`. A refusal raises `CatalogError` with every problem at once.

### 7. Web (French paths, English functions)

`web/routes/food_log.py`. Every write is JSON through `json-enc`. A refusal re-renders its fragment with `200` (D-050); a failure shows the D-053 slot. The date in a path goes through `timestamps.parse_day`, and an invalid date is a 404.

| Method, path | Function | Answer |
|---|---|---|
| `GET /nutrition` | `today_page` | the day view of `local_today` (no redirect, so the URL stays short) |
| `GET /nutrition/{date}` | `day_page` | `food_log_day.html`: date navigation, one section per meal, the day panels, the complete toggle |
| `GET /nutrition/{date}/ajout?repas=` | `add_panel` | `food_log_add.html` in the meal section: search field and recent foods with chips. A navigation gets a 303 to `/nutrition/{date}?repas=…#repas-{meal}` (page with the panel open) |
| `GET /nutrition/{date}/recherche?repas=&q=` | `search_foods` | `food_log_results.html` (an empty `q` gives the recent foods) |
| `GET /nutrition/{date}/saisie?repas=&aliment=&entree=&grammes=&portions=&pas=` | `entry_form` | `food_log_entry_form.html`: quantity form (portion chips, grams or servings stepper, precision chips, meal for an edit). A `pas` tap re-renders it with no write (L4) |
| `POST /nutrition/{date}/entrees` | `add_entry` | body `{meal, food_id, portion_id?, grams?, servings?, precision?}`. Answers the meal section (`food_log_meal.html`), the day panels out of band and `#annonce`. A refusal gives `200` with the form or panel and the message |
| `PATCH /nutrition/entrees/{id}` | `update_entry` | same answer as `add_entry`; a meal change also refreshes the old meal's section out of band |
| `DELETE /nutrition/entrees/{id}` | `delete_entry` | same answer as `add_entry` |
| `POST` / `DELETE /nutrition/{date}/complet` | `mark_complete` / `unmark_complete` | `food_log_complete.html` |

**Extensible day view.** The route builds `panels: list[DayPanel(template, context)]` from one function, `day_panels(request, view)`. N3 adds one panel: totals per day (energy and the seven nutrients, « partiel » when a key is incomplete), out of band after every write. E1 (energy), N4 (targets, warnings) and G1 (goal summary) append their panels in that function without touching the day template. `DayView` is the shared input.

**Fast path (≤ 3 taps; brief §8).**
1. Tap « Ajouter » on « Déjeuner ».
2. In the recent list, tap the chip « un bol » on « Lentilles vertes, cuites »: logged (`POST`, precision `estimated`, grams copied from the portion).

That is 2 taps. Through search it is still 2 taps plus typing. Tapping a food's name instead of a chip opens the quantity form, then a 3rd tap on « Ajouter » logs it. Chips are submit buttons (`name="portion_id"` / `servings=100`), as the L4 template buttons are. No keyboard is needed in the nominal case: the search field is not focused when the panel opens.

`web/routes/recipes.py`:

| Method, path | Function | Answer |
|---|---|---|
| `GET /recettes` (`?archives=1`) | `recipes_page` | `recipes.html` |
| `GET /recettes/nouvelle` | `new_recipe` | `recipe_new.html` with `recipe_form.html` |
| `POST /recettes` | `create_recipe` | `HX-Redirect: /recettes/{id}` (the id is the recipe's food id); refusal → form `200` |
| `GET` / `PATCH /recettes/{id}` | `recipe_page` / `update_recipe` | `recipe.html`: form, ingredients, nutrients (whole, per serving, per 100 g, total weight and its origin), aliases (`food_aliases.html`, posting to `/aliments/{id}/alias`), archive. A PATCH refreshes the nutrients out of band |
| `GET /recettes/{id}/ingredients/recherche?q=` | `search_ingredients` | `recipe_item_results.html` (foods only, no recipes) |
| `POST /recettes/{id}/ingredients` | `add_item` | `recipe_items.html` + nutrients out of band |
| `PATCH` / `DELETE /recettes/{id}/ingredients/{item_id}` | `update_item` / `remove_item` | same |
| `POST` / `DELETE /recettes/{id}/archive` | `archive_recipe` / `restore_recipe` | `recipe_archive.html` |

`web/routes/foods.py`:
- `GET /aliments/{id}` of a recipe gives a 303 to `/recettes/{id}`.
- Search results tag recipes « Recette » and link to the recipe.

**Templates**:
- day view: `food_log_day.html`, `food_log_meal.html`, `food_log_totals.html` (the N3 panel), `food_log_add.html`, `food_log_results.html`, `food_log_entry_form.html`, `food_log_complete.html`;
- recipes: `recipes.html`, `recipe_new.html`, `recipe_form.html`, `recipe.html`, `recipe_items.html`, `recipe_item_results.html`, `recipe_nutrients.html`, `recipe_archive.html`.

CSS: `pages/food_log.css` and `pages/recipes.css`. No new script.

**Navigation**: « Nutrition » (`/nutrition`, `section = "nutrition"`) joins the tracking list and « Recettes » (`/recettes`) the catalog list. The ui-designer settles the phone header, which N1 flagged as full. If the header pattern changes, that is a UI decision recorded in this milestone's range.

**Display** (`web/display.Display`, extended):
- `meal(key)` and `precision(key)`;
- `servings(hundredths)` (« 1 portion », « 1,5 portion »; through `units.format(DECIMAL, scale=2)`);
- `day_title(date)`;
- `amount(key, amounts)`: `Display.nutrient` plus the « partiel » mark when the key is incomplete.
Grams use `value(units.GRAMS, g)`.

**Strings**: new keys go into `locales/fr.json`, all additive:
- prefixes `nav.nutrition`, `nav.recipes`, `food_log.*`, `recipe.*`, `meal.<key>`, `precision.<key>`;
- new error codes under `catalog.error.<code>`: `recipe_name_taken`, `servings_range`, `cooked_weight_too_large`, `ingredient_is_recipe`, `ingredient_taken`, `ingredient_too_large`, `recipe_empty`, `quantity_required`, `quantity_both`, `servings_not_recipe`, `entry_too_large`, `food_unavailable`, `portion_unavailable` (`date_in_future`, `food_archived` and `must_be_positive` already exist).

No existing string changes.

### 8. Export, backup, restore

- **Export** needs no code. `storage/export.exported_columns` picks up `recipe`, `recipe_item`, `food_entry` and `food_day` (JSON and CSV, foreign-key order). `format_version` stays 1 and the new tables are announced by `schema_revision` (D-072), as N1 did. R2 bumps the version.
- `tests/support/populated.py` gains:
  - one recipe with two live items and one soft-deleted item, and a cooked weight;
  - four entries: grams with a portion, a recipe in servings, a soft-deleted one, one of an archived food;
  - two `food_day` rows, one complete and one unmarked.

  The « every column exported » test and the JSON / CSV round trips then cover the new tables.
- **Backup / restore** are unchanged. `tests/support/migrations.with_extra_revision` derives the extra revision from `migrate.head_revision()` (`f"{int(head) + 1:04d}"`, down = head) instead of the literal `0005`, so later milestones no longer touch it. The tests pinning the head move to `0005`:
  - `test_database.py:92`;
  - `test_migrations.py:219–220, 297, 370`; the « unknown revision » parameters `0005` become `0006` / `0007` (lines 143, 162, 193–194);
  - `test_restore.py:421–422, 453`;
  - `test_l6_edges.py:158–162`.

  `tests/unit/test_export.py` keeps its literal `"0004"`: it is fixture metadata, not the head.

### 9. Error handling

- Refused input: the fragment is re-rendered with `200`, a message per field, the first invalid field focused, and nothing written. `add_entries` is all or nothing.
- A foreign, unknown or soft-deleted id, or a forged `food_id` / `portion_id` in a body, gives a 404 through `forms.row_id`.
- An archived food or recipe:
  - cannot be newly logged or added as an ingredient (`food_unavailable` / `food_archived`);
  - past entries and ingredients show it with the « Archivé » tag;
  - its existing entries can still be edited and deleted.
- A recipe emptied after being logged: its past entries show « partiel », with zero and every nutrient incomplete.
- A date that is not a valid day gives a 404. A future date can be viewed, but logging and completing are refused (`date_in_future`).

### Reused (responsibility map) and new rows

Reused:
- `domain/foods.amounts`, `Nutrients`, `UNKNOWN`, `check_not_archived`, `NAME_MAX`;
- `domain/catalog` validators and `check_name`;
- `units.GRAMS` / `DECIMAL`;
- `domain/search.rank(recent=)`, `domain/sessions.step_values`, `domain/timestamps.parse_day`;
- `storage/foods`, `storage/positions`, `storage/export`;
- `services/foods.search`;
- `web/routes/history.local_today`, `forms.row_id`, `Display.nutrient` / `value`, `_form_status.html`, `_fields.html`, `food_aliases.html`;
- the L4 chips and stepper markup, `tests/support/history.py` (timing pattern).

New map rows:

| Responsibility | Implementation |
|---|---|
| Recipe rules; a recipe's composition, yield and the parts of a fraction of it | `domain/recipes` (`recipe_draft`, `check_ingredient`, `Composition`, `parts`, `fraction_of`) |
| Food log rules (entry draft, entry parts, meal and day totals, steppers of the entry form) | `domain/food_log` |
| What a food id contains (nutrients per 100 g or a recipe composition), many ids at once | `services/foods.sources` (through `storage/foods.by_ids`, `storage/recipes.compositions`) |
| Recipe and ingredient queries | `storage/recipes` |
| Food entry, recent foods and completed-day queries | `storage/food_log` |
| Recipe operations | `services/recipes` |
| Food log operations; the day view and range totals read by N4, E1, G1; entry commit used by A1 | `services/food_log` (`day`, `day_totals`, `add_entries`) |
| Food log and recipe routes; the day view's panel list | `web/routes/food_log` (`day_panels`), `web/routes/recipes` |
| Meal, precision, servings, day title, partial-total text | `web/display.Display.meal`, `precision`, `servings`, `day_title`, `amount` |
| One year of simulated food log for performance tests | `tests/support/food_log.py` |

Changed rows:
- « Food, nutrient, portion rules; nutrients of a quantity (D-124) » adds « (exact fractional grams, D-140) ».
- `services/foods` adds « recipes found by search, `recent` ».

## Implementation deviations

Small differences from the design above, none changing a decision:
- `services/food_log.entry_date(engine, user_id, entry_id)` was added: the web layer needs the local date of a stored entry to answer `PATCH` / `DELETE /nutrition/entrees/{id}`.
- `services/foods.summary(engine, user_id, food_id)` was added (one `FoodSummary`), used by the quantity form.
- `storage/foods.get_portion_any(portion_id)` was added: a portion of any food, soft-deleted included, to tell `portion_unavailable` from `NotFoundError`.
- `web/display.Display` gains `add_heading(meal_key)` and `energy_of(amounts)` next to the planned methods.
- The grams stepper uses the `INT` kind: `GRAMS` is not in `units.NUMERIC_KINDS`, so `sessions.step_values` cannot take it.
- `food_log_day.html` loads `session.css` for `button--confirm` (the shared ✓ look), besides `food_log.css`.
- `GET /nutrition?date=` answers 303 to `/nutrition/{date}` (the date form of the day picker), as the ui-spec says.
- Extra templates: `food_log_panels.html`, `food_log_changed.html`, `food_log_add_button.html`.

## Rejected options

- **A separate `recipe` table that is not a food row** (brief sketch):
  - search would need a second candidate set with tagged ids and a merge;
  - aliases, archiving and name uniqueness would be duplicated;
  - entries, N4 exclusions and A1 resolution would need two nullable foreign keys and a « food or recipe » check everywhere.
- **Storing a recipe's nutrients per 100 g in the `food` columns** (recomputed on each edit): a stored derived value (invariant 9). It goes stale when an ingredient food is edited, and two writes per change.
- **A `kind` column on `food`**: two sources of truth with the `recipe` row, plus an `ALTER` of `food` that SQLite's `CHECK` handling would make a table rebuild (with N2 editing the same table in parallel).
- **Freezing past days on recipe edits** (a nutrient snapshot per entry, or recipe versions): it stores derived values or duplicates recipes for one user. Most edits are corrections. A new recipe gives the same result when wanted (D-141).
- **Recipe entries in grams only** (a serving converted to grams at write): the serving then rounds to whole grams, so « 1 portion » is no longer exactly a quarter, and changing the cooked weight later shifts what « 1 portion » meant.
- **Servings as a whole number**: half a serving is common. Hundredths keep `units.DECIMAL` with no new kind.
- **Nested recipes**: cycles, depth and a recursive composition reader for a rare need; 2.x.
- **Scaling the recipe total instead of the parts** (`whole × f`): a second formula next to `amounts` and a second rounding. Scaling the parts by an exact `Fraction` keeps D-124's single rounding.
- **Rounding per entry, then summing**: rejected by D-124. As a consequence, a day total may differ by 1 unit from the sum of the shown meal totals (D-145).
- **A free meal list or user-defined slots**: a settings page and an ordering for one user. A fixed list plus labels is enough for 2.0 (default, to confirm).
- **`food_day` as a boolean column with a row created for every day**: a fact of « not complete » is the absence of a mark. A nullable `completed_at` keeps when it was marked, with no row per untouched day.
- **Totals stored per day** (for E1 and G1 speed): invariant 9. The range read is measured instead (test plan).

## Impacts

- **Decisions** (written in `docs/decisions.md`):
  - D-140: a recipe is a food row with a `recipe` row and `recipe_item`s; nutrients come from ingredients scaled by an exact fraction through `amounts` (refines D-124, D-120, D-121).
  - D-141: recipe edits change past days; entries store only their quantity.
  - D-142: `food_entry`: local date, meal, food id, grams or hundredths of a serving, display portion, precision, soft delete; future dates refused; the food of an entry is fixed.
  - D-143: meals `breakfast`, `lunch`, `snack`, `dinner` (default, to confirm); precisions `weighed`, `estimated` (default `estimated`).
  - D-144: `food_day` per user and date with a nullable `completed_at`; today and past only.
  - D-145: totals computed on read, one rounding per meal and per day; `services/food_log.day`, `day_totals` and `add_entries` are the shared API.
  - D-146: the day view at `/nutrition[/{date}]` with a panel list, chips as submit buttons (2 taps), recent foods fed to search, a median under 1 s on one year (day view and year range); revision `0005` and the head-derived extra test revision.

  None is superseded.
- **Migration** `0005_food_log.py` creates the four tables and their indexes; the downgrade drops them in reverse. The head becomes `0005`. If B1's `0003` merges first, nothing changes here (`0004` stays the parent); the main session renumbers if needed.
- **Docs**:
  - `docs/architecture.md`: a « Food log and recipes » flow line and the map rows above, added locally.
  - Package `CLAUDE.md` of `domain` (`recipes`, `food_log`, `vocabulary`, `foods.amounts`), `storage` (`recipes`, `food_log`, `foods`, `schema`, `0005`), `services` (`recipes`, `food_log`, `foods`) and `web` (`routes/food_log`, `routes/recipes`, templates, CSS, display, nav).
  - `docs/ui-spec.md` (ui-designer: « N3 — » sections).
  - `CHANGELOG.md` under « Unreleased (2.0.0) ».
- **Parallel work**: edits to `storage/foods`, `services/foods` and `web/routes/foods` are small and additive, to merge with N2 (which adds the CIQUAL copy flow there). `fr.json`, `_nav.html`, `architecture.md` and `CHANGELOG.md` get additive edits only.
- **Layering**: no new package.
- **Compatibility**: no existing table changes; `FoodSummary` gains a defaulted field.

## Test plan

| « Done when » criterion | Tests |
|---|---|
| Log « un bol de lentilles cuites » in ≤ 3 taps from the day view once the portion exists; totals update in place | `tests/integration/test_n3_done_when.py` (TestClient, paired device): create the cooked lentils (116 kcal / 100 g) and « un bol » = 200 g; `POST /nutrition/{today}/entrees {meal: lunch, food_id, portion_id}` stores `grams = 200`, `portion_id`, precision `estimated`; the answer holds the « Déjeuner » section (« un bol · 200 g », 232 kcal) and the totals panel out of band (232 kcal). `tests/e2e/test_food_log.py` (Chromium, WebKit when installed, 360 px): after one prior entry, from `/nutrition` tap « Ajouter » on Déjeuner, tap the « un bol » chip: 2 taps counted, totals change without a navigation (no `load` event), no keyboard opened; through search: « Ajouter », type « lent », chip: 2 taps |
| « Bolognaise maison » (4 portions) logged as one portion counts a quarter; recipe edits follow D-141 | `test_n3_done_when.py`: create the recipe through `/recettes` with 4 ingredients (500 g minced beef, 400 g tomato, 100 g onion, 250 g dry pasta), 4 servings; log `servings = "1"`; each nutrient of the entry equals `round_half_up(exact_total / 4)` computed independently in the test, and the recipe page's « par portion » equals it. Then add an ingredient: the past day's total grows by a quarter of it (D-141); edit a portion of a food logged in grams: the past day is unchanged (D-122) |
| A soft-deleted entry leaves the totals but stays in the database; an archived food still shows in past days | `test_n3_done_when.py`: `DELETE /nutrition/entrees/{id}`; the totals drop, the row has `deleted_at`, the export still holds it. Archive the lentils; `GET /nutrition/{yesterday}` shows the entry with « Archivé » and its kcal; the add panel no longer offers it; `POST` of it gives `food_unavailable` |
| Day view < 1 s median on one year of simulated food log | `tests/integration/test_food_log_performance.py` with `tests/support/food_log.py`: 300 foods with 1–2 portions, 12 recipes of 6 ingredients, 365 days × 4 meals × 3 entries (about 4 400 entries, 5 % soft-deleted, 1 in 10 a recipe), 200 completed days. Median of 30 `GET /nutrition/{date}` under 1 s, and median of 10 `services.food_log.day_totals` over the 365 days under 1 s (E1 / G1 headroom). Prints both medians, as the existing tests do |

Other tests:
- `tests/unit/test_recipes.py`:
  - `recipe_draft`: valid; `servings_range` at 0 and 101; `cooked_weight_too_large`; `must_be_positive`; name too long.
  - `check_ingredient`: each refusal.
  - `Composition.total_grams` with and without a cooked weight, and `serving_grams` rounding.
  - `parts` with fractions 1, 1/4, 100/total; an empty composition gives `[(UNKNOWN, 0)]`.
  - `fraction_of` for grams and servings; None at total 0.
  - `per_100g` with a cooked weight smaller than the raw sum (evaporation): denser per 100 g.
- `tests/unit/test_foods.py` (extended): `amounts` with `Fraction` grams equals the integer path on whole values, rounds half up once, and keeps `incomplete` keys.
- `tests/unit/test_food_log.py`:
  - `entry_draft`: portion, grams, servings; `quantity_required`; `quantity_both`; `servings_not_recipe`; `entry_too_large`; « 0,5 » servings gives 50; `too_many_decimals` on « 0,125 »; `date_in_future`; precision default; unknown meal or precision gives `invalid_choice`.
  - `edit_draft` clears `portion_id` when grams change.
  - `entry_parts` for a food and for a recipe in grams and in servings.
  - Meal and day totals each rounded once: a case where the day total ≠ the sum of the meal totals by 1, documented.
  - `step_texts` (grams +10 / −10, servings +0,5, empty start) through `sessions.step_values`.
  - `check_completable`.
- `tests/unit/test_vocabulary.py`: `MEALS` and `ENTRY_PRECISIONS` keys are stable.
- `tests/integration/test_recipes_service.py`:
  - create, update and archive / restore;
  - the name is shared with foods (`recipe_name_taken` against a food and vice versa);
  - items add, update and remove (soft, the row stays), `ingredient_taken`, a recipe as an ingredient refused, an archived food refused;
  - an archived recipe refuses edits;
  - a foreign id gives `NotFoundError`;
  - `services/foods.search` finds the recipe by name and alias with `is_recipe`; `include_recipes=False` leaves it out; `list_foods` leaves it out;
  - `services/foods.get_detail`, `update` and `add_portion` on a recipe give `NotFoundError`.
- `tests/integration/test_food_log_service.py`:
  - `add_entries` with three inputs is all or nothing (the third refused gives no row);
  - a foreign food or a portion of another food gives `NotFoundError`; a soft-deleted portion gives `portion_unavailable`;
  - `update_entry` moves the meal and changes the quantity;
  - `delete_entry` is soft;
  - `day` meal order and entry order; `day_totals` over a range with empty days, complete flags and deleted entries ignored;
  - `recent_foods`: the meal's own foods first, then others; archived left out; distinct;
  - `search_foods` passes `recent`;
  - `set_complete` marks, re-marks and unmarks (the row stays with `NULL`); a future day is refused.
- `tests/integration/test_migrations.py`:
  - head `0005`; upgrade from empty equals `create_all`; down to `0004` and back up keeps foods.
  - Database checks refuse: both or neither quantity, `grams = 0`, `servings = 0`, an unknown meal or precision, `portion_id` with servings, `servings = 0` on a recipe, a second `recipe` row for one food, a duplicate `(user_id, local_date)` in `food_day`.
- `tests/integration/test_food_log_routes.py` and `test_recipe_routes.py`:
  - every route's success and refusal fragments;
  - out-of-band totals after add, edit and delete; the old meal refreshed on a meal change;
  - an invalid date gives a 404; `/nutrition` is today in `calendar.time_zone` (clock just after midnight UTC, Brussels already the next day);
  - a stepper GET writes nothing;
  - `/aliments/{recipe}` gives a 303 to `/recettes/{recipe}`;
  - a navigation to `/nutrition/{date}/ajout` gives a 303 to the day.

  The existing web audits (status slot per `hx-*`, strings from `fr.json`, no inline script or style) cover the new templates.
- Export: the existing tests through the enlarged `populated.py`.
- `tests/e2e/test_food_log.py` and `test_recipes.py`: at 360 and 1280 px, light and dark, no horizontal scroll on the day view (four meals, the add panel open, the entry form) and on the recipe page; targets ≥ 48 px; no external resource.

## Commit plan

Branch `claude/upkeep-n3`, footer `Milestone: N3`, each commit green.

1. `docs(docs): add the N3 design note and decisions D-140 to D-146`.
2. `feat(domain): add recipe and food log rules`: `domain/recipes`, `domain/food_log`, `vocabulary`, `foods.amounts` with fractions, unit tests, `domain/CLAUDE.md`.
3. `feat(storage): add recipe, food entry and food day tables (revision 0005)`: schema, `0005_food_log.py`, `storage/recipes`, `storage/food_log`, the `storage/foods` additions, the head-derived extra revision and the head pins, migration tests, `storage/CLAUDE.md`.
4. `feat(nutrition): add recipes`: `services/recipes`, `services/foods` additions, `web/routes/recipes`, templates, CSS, strings, display, tests.
5. `feat(nutrition): add the daily food log`: `services/food_log`, `web/routes/food_log`, templates, CSS, nav, strings, display, `populated.py`, `tests/support/food_log.py`, integration, performance and e2e tests, `services` / `web` `CLAUDE.md`.
6. `docs(docs): close milestone N3`: `docs/architecture.md`, `CHANGELOG.md`.

## UI design

Behaviour and strings are mirrored in `docs/ui-spec.md` « N3 — » (the exact French strings and their `fr.json` keys live there, once). Everything below is in roadmap N3 and brief §4.4 / §4.6 / §8: no approval needed, no new dependency, script, colour, token or breakpoint (40rem and 64rem as before). New files: `pages/food_log.css`, `pages/recipes.css`. One decision is recorded in the ui-spec because it changes an existing pattern: the phone header (below).

### Tasks and decisions

- **Log what I ate** (phone, between bites, one hand): « what did I eat, in which meal, how much? ». Frequent path: a food or recipe already eaten, with a portion chip. The information needed is the recent foods of this meal, the chip label with its grams, and the new meal and day totals once logged.
- **Check the day** (phone or desktop): « where am I today, is the day complete? ». Needs the day total and per-meal totals, with a clear « partiel » when a value is unknown.
- **Correct a past entry or mark a day complete** (desktop mostly): edit the quantity, precision or meal, or remove it.
- **Compose a recipe** (desktop): « what is in it, how many portions, what does one portion hold? ». Needs ingredients with grams and the nutrients per portion and per 100 g updating as ingredients change.

### Header (decision; supersedes the N1 phone header layout)

N1 left the phone header at four rows (193 px). Adding « Nutrition » and « Recettes » would make it six. The catalog is a desktop task (CLAUDE.md), the day log is a phone task.
- Tracking list becomes « Historique », « Progression », « Nutrition », « Objectifs » (`section = "nutrition"`, `aria-current` on `/nutrition…`); after the B1 merge it also holds « Corps » (five links). At 360 px: line 1 « Historique · Progression · Nutrition » (277 of 328), line 2 « Objectifs · Corps ». Five links cannot share one line (about 380 px of text), so B1's one-line tracking list is superseded: two lines on purpose, header still four rows (193 px).
- Catalog list (« Exercices », « Variables », « Séances types », « Aliments », « Recettes ») is rendered twice in `_nav.html`: from 40rem as the plain `ul.site-nav__list`; below 40rem as `<details class="site-nav__more">` with `<summary class="site-nav__link">` « Catalogue » and the same `ul` inside. Each copy is `display: none` where it does not apply (so never in the tab order or the accessibility tree twice). Native, no script. The details closes on every navigation (new page).
- Phone header: brand, 2 tracking rows, one « Catalogue » row = 4 rows, 193 px, same as N1. `.main--nav` home height unchanged. From 40rem: one row at 1280 px, the L2 wrap fallback below about 900 px. `aria-current="page"` on « Catalogue » summary is not set; the opened list marks the current link.
- Tab order (phone): skip link, brand, Historique, Progression, Nutrition, Objectifs, Corps, Catalogue (then its five links once opened), main. Desktop: … Objectifs, Corps, Exercices, Variables, Séances types, Aliments, Recettes, main.

### Day view `/nutrition[/{date}]` (`food_log_day.html`)

```
360 px                                  1280 px (>= 64rem)
+--------------------------------+      +-----------------------------------------------------------+
| Nutrition                  (h1)|      | Nutrition                                                 |
| Mardi 16 décembre 2026     (h2)|      | [‹ Précédent] Mardi 16 décembre 2026 [Aujourd’hui] [Suivant ›]
| [‹ Précédent][Aujourd’hui][Suiv›]      | Choisir une date v                                        |
| Choisir une date v             |      +-------------------------------------+---------------------+
| Total du jour                  |      | Petit-déjeuner            420 kcal  | Total du jour       |
|  Énergie           1 640 kcal  |      |  Flocons d’avoine  60 g · Pesé  228 | Énergie   1 640 kcal|
|  Protéines 82 g  Glucides 190 g|      |  Lait demi-écrémé  200 ml…      92  | Protéines      82 g |
|  Lipides 48 g                  |      |  [Ajouter un aliment]               | Glucides      190 g |
|  Autres nutriments v           |      | Déjeuner                  640 kcal  | Lipides        48 g |
| Petit-déjeuner      420 kcal   |      |  Lentilles vertes, cuites           | Autres nutriments v |
|  Flocons d’avoine      228 kcal|      |   un bol · 200 g · Estimé   232     | (panneaux E1/N4/G1) |
|   60 g · Pesé                  |      |  [Ajouter un aliment]               |                     |
|  [Ajouter un aliment]          |      | Collation / Dîner …                 |                     |
| Déjeuner            640 kcal   |      | Journée complète [Rouvrir…]         |                     |
|  …                             |      +-------------------------------------+---------------------+
| Collation / Dîner              |
| Marquer la journée complète    |
+--------------------------------+
```

- **Structure.** `h1` « Nutrition »; `h2` the date (`Display.day_title`, « Mardi 16 décembre 2026 », with the tag « Aujourd’hui » when it is today). `div.day-layout`: one column on the phone in this order: day nav, `#jour-panneaux`, the four `section.meal`, `#jour-complet`. From 64rem a grid `minmax(0, 1fr) 22rem` (`--space-6` gap): meals and complete block left, panels right (`align-self: start`, not sticky). Content max width follows the grid; no horizontal scroll at 360 px.
- **Date navigation** (`nav.day-nav[aria-label]`): `<a class="button">` « ‹ Précédent » and « Suivant › » to `/nutrition/{date±1}`, between them « Aujourd’hui » as `<a class="button">` when the page is another day, a plain muted « Aujourd’hui » text (`aria-current="date"`) on today. Phone: a 3-column grid (`1fr` each, about 104 px, 48 px high); the date title sits above. Below it `<details class="day-pick">` « Choisir une date » holding a native `<form method="get" action="/nutrition">` with a label « Date », `<input type="date" name="date" required>` and a « Afficher » button. `GET /nutrition?date=YYYY-MM-DD` answers 303 to `/nutrition/{date}` (invalid date: 404, as a path); this is a plain navigation, not htmx. The previous and next days are links, so the browser back button works.
- **Totals panel `#jour-panneaux`** (`food_log_totals.html`, one `section.panel[aria-labelledby]` per panel, built from `day_panels`): `h2` « Total du jour »; a `dl`: « Énergie » at `--text-2xl` weight 600 (`1 640 kcal`), then « Protéines », « Glucides », « Lipides » as `dt`/`dd` rows with right-aligned tabular values (`show.amount`); `<details>` « Autres nutriments » with the five other keys (« dont sucres », « dont acides gras saturés », « Fibres », « Sel »; sub-lines indented as N1). A value with an incomplete key reads « 12 g » and, below it in muted `--text-sm`, « partiel »; one hint line under the list when any is partial: « Partiel : au moins un aliment saisi n’a pas cette valeur. » (`aria-describedby` on the `dl`). An empty day shows « 0 kcal » and the zeros, not « inconnu ». The whole `#jour-panneaux` is swapped out of band after every write. Future panels (E1 energy balance, N4 targets, G1 goals) add their own `section.panel` through `day_panels`; contract: own `h2`, own `id`, compact on the phone (a panel taller than about 8 rows puts the extra in a `<details>`).
- **Meal section** (`food_log_meal.html`, `section.meal#repas-{key}[aria-labelledby]`, `data-request-scope`, slot first): head row `h2` (« Déjeuner ») left and the meal total right (`640 kcal`, tabular, `--text-lg`; « partiel » under it when incomplete). Then `ul.rows` of entries, then `div#ajout-{key}` holding the « Ajouter un aliment » button. Empty meal: muted « Rien de saisi. » above the button. The meal totals show energy only; the seven nutrients are in the day panel.
- **Entry row** (`li > details.entry#entree-{id}`): the `summary` is the 48 px row: name (« Archivé » / « Archivée » tag for an archived food / recipe, « Recette » tag for a recipe), muted line « un bol · 200 g · Estimé » (portion label when it was used; grams; precision; a recipe: « 1,5 portion · Estimé »), energy right (`232 kcal`, « inconnu » muted when null). Phone: name and energy on line 1, the muted line below; never an ellipsis. Opening it shows the edit form (below). The summary has no « Modifier » word: its accessible name is « {food}, {quantity}, {energy} » (`food_log.entry_summary_aria`) and the native marker shows it opens.
- **Edit form** (`food_log_entry_form.html` in edit mode, inside the `details`; `hx-patch="/nutrition/entrees/{id}"`, `hx-target="#repas-{meal}"`, `hx-swap="outerHTML"`): slot first; the quantity controls of the add form (next section), plus a « Repas » `<select class="input">` of the four meals (changing it refreshes the old meal out of band). Buttons: primary « Enregistrer », then « Retirer » (`button--danger`, `hx-delete`, `aria-label` « Retirer l’entrée {food} »), far from « Enregistrer » (full-width stacked on the phone, 56 px between them is not needed: 8 px gap and 48 px each). No confirmation: soft delete of one cheap entry, as N1 portions; the announcement « Entrée retirée : {food}. » names it. Archived food: the form is offered (the note allows editing and removing past entries).
- **Complete block** (`food_log_complete.html`, `section#jour-complet`, slot first): not complete: muted hint « Marquez la journée quand tout est saisi : elle servira aux moyennes. » and a secondary « Marquer la journée complète » (`hx-post …/complet`, `hx-target="#jour-complet"`, `hx-swap="outerHTML"`). Complete: `p` « Journée complète. » (with the `tag`) and a secondary « Rouvrir la journée » (`hx-delete`). Reversible, so no confirmation. Entries stay editable when complete. Future date: the block is replaced by the muted « Jour à venir : la saisie n’est pas ouverte. », and the meals show no « Ajouter un aliment ». Focus after a toggle: the new button (`autofocus`), announced « Journée marquée complète. » / « Journée rouverte. ».
- **Past days**: logging is allowed (back-fill). An archived food or recipe keeps its row with its tag and its kcal; the add panel never offers it.
- **States**: loaded; empty day (four « Rien de saisi. », zero totals); future; every value partial; archived entries; invalid date (404 page); a request failure shows in the scope's slot (D-053), the tapped control kept; refused write: the fragment re-rendered `200` with the message under the field, the first invalid field `autofocus`, typed values kept.

### Add-entry flow (≤ 3 taps, no keyboard in the nominal case)

```
tap 1 « Ajouter un aliment » (Déjeuner)         tap 2 chip « un bol · 200 g »
+--------------------------------+              result: the panel closes, the Déjeuner section
| Déjeuner               640 kcal|              re-renders with the new row and total, the day panel
|  …entries                      |              updates out of band, « Ajouter un aliment » has focus
| Rechercher un aliment ou une   |              and the status line announces
|  recette  [______________]     |              « Ajouté : Lentilles vertes, cuites, un bol, 200 g, Déjeuner. »
|  Nom ou alias, par ex. …       |
| Récents                        |              tap 2 alternative (name tapped): the quantity form
|  Lentilles vertes, cuites      |              +--------------------------------+
|  [un bol · 200 g] [une louche] |              | Quantité : Lentilles vertes…   |
|  Bolognaise maison  Recette    |              | Portion (•un bol)(Au poids)    |
|  [1 portion]                   |              | Quantité (g) [-] [ 200 ] [+]   |
|  Flocons d’avoine              |              | Précision (Pesé)(•Estimé)      |
|  (name only, no portion)       |              | [✓ Ajouter]   [Retour]         |
|  [Fermer]                      |              +--------------------------------+
+--------------------------------+
```

- **Open**: « Ajouter un aliment » (`button`, `hx-get="/nutrition/{date}/ajout?repas={key}"`, `hx-target="#ajout-{key}"`, `hx-swap="innerHTML"`, accessible name `food_log.add_label`, « Ajouter un aliment : Déjeuner », since the four buttons share a visible text). The panel does not take focus on the search field (no keyboard opens); focus goes to the panel heading `h3` « Ajouter au déjeuner » (`tabindex="-1"`, `autofocus`) so a screen reader announces the context. Opening a second meal's panel closes none (each is its own target); the developer may leave several open.
- **Panel** (`food_log_add.html`): slot first; `h3`; search `<input type="search" name="q">` with label « Rechercher un aliment ou une recette », hint, `autocomplete="off"`, `enterkeyhint="search"`, `hx-get="/nutrition/{date}/recherche?repas={key}"` on `input changed delay:200ms` / `search`, target `#resultats-{key}`, same trigger as N1. Under it `div#resultats-{key}` (`aria-live` is not used; the count goes to `#annonce`): « Récents » (`h4`) with the recent foods of that meal first (`recent_foods`, 8), or the search results. « Fermer » (`button`, `hx-get` of the closed button state) at the end of the panel.
- **Result row** (`food_log_results.html`, `li` in `ul.rows.rows--pick`): one `<form hx-post="/nutrition/{date}/entrees" hx-target="#repas-{key}" hx-swap="outerHTML" hx-disabled-elt="find button">` per food with hidden `meal` and `food_id`. Line 1: the name as a `button.row__pick` (`hx-get` the quantity form, 48 px, left aligned, the whole line; « Recette » tag for a recipe; muted energy per 100 g or per serving on the right). Line 2: the portion chips as `button.chip` with `type="submit" name="portion_id" value="{id}"`: text `food_log.chip_text` « un bol · 200 g » (`min-height` 48 px, `min-width` 48 px, `flex-wrap`); a recipe has one chip « 1 portion » (`name="servings" value="1"`, one serving). A food without portion shows no chip, only the name (tap it, then the grams form). Each chip has `aria-label` « Ajouter {food}, {portion}, {meal} » (`food_log.chip_aria`). The chip logs with precision `estimated` and the portion's grams; nothing else to tap. Chips use the L4 chip look (accent on hover/active only; unselected look, because they are actions).
- **Quantity form** (`food_log_entry_form.html`, add mode; replaces the panel content): slot first; `h3` « Quantité : {food} »; for a food with portions a radio `fieldset.chips` « Portion » (one chip per portion « un bol · 200 g » and « Au poids »); a change triggers `hx-get …/saisie?…` (no write) re-rendering the form with the grams of that portion in the stepper; the grams stepper (L4 markup: label « Quantité (g) », `−` / `+` 56 px buttons `hx-get …&pas=grams:down|up`, input `inputmode="numeric"`, step 10, start: the chosen portion's grams, else 100) or, for a recipe, the servings stepper (label « Portions », `inputmode="decimal"`, step 0,5, start 1); « Précision » radio chips « Pesé » / « Estimé » (default « Estimé »); the primary `button--confirm` « Ajouter » (`✓` as L4) and « Retour à la recherche » (`button`, `hx-get` panel). Typing the grams makes the portion chip « Au poids » apply (the server clears `portion_id`). This path is 3 taps: « Ajouter un aliment », the name, « Ajouter ».
- **Refusals** under the field with `aria-invalid`: `quantity_required` (« Indiquez une quantité. ») under the stepper, `entry_too_large`, `food_unavailable`, `portion_unavailable` in the slot of the panel. On a chip refusal (archived while the panel was open) the panel is re-rendered `200` with the message in its slot.
- **Search states**: results counted in `#annonce` (« Résultats : 3 »); no query and no entry yet: « Aucun aliment récent. Cherchez un aliment ci-dessus. »; no match: « Aucun aliment ne correspond à « {query} ». » + « Créez-le, ou essayez un autre mot. » + two link-buttons « Nouvel aliment » → `/aliments/nouveau`, « Nouvelle recette » → `/recettes/nouvelle`; request failure in the slot (`error.search_failed`). Archived foods are never listed.
- **Totals in place**: every successful `POST`, `PATCH` and `DELETE` answers the meal section, `#jour-panneaux` and `#annonce` (and the old meal on a meal change) in one response; no navigation, no scroll jump (the focus target is the « Ajouter un aliment » button just below the new row, or the edited `details` summary after an edit).
- **Busy state**: every `<form>` and action group carries `hx-disabled-elt="find button"` (L6), so a double tap on a chip cannot log twice; the slot is cleared before each request and filled on failure (D-053).

### Recipes

**List `/recettes`** (`recipes.html`): `.page-head` h1 « Recettes » and primary link-button « Nouvelle recette ». `ul.rows` of `a.row.row--recipe` (whole row a 48 px target): name (« Archivée » tag), « 4 portions » and « 412 kcal par portion » (« énergie inconnue » when incomplete). Phone: name, then a muted line « 4 portions · 412 kcal par portion »; from 40rem a grid name | portions | energy (right, tabular). No search (a personal list stays short; the day view search finds recipes). Below the list an `a.inline-link` « Voir les archivées » (`?archives=1`) or « Voir les recettes » on that page. Empty: `.empty` « Aucune recette. » + « Une recette regroupe des ingrédients et un nombre de portions : vous la saisissez ensuite en une portion. » + primary « Nouvelle recette ».

**New `/recettes/nouvelle`** (`recipe_new.html` with `recipe_form.html`): h1 « Nouvelle recette », `<form id="recette-formulaire" class="form" hx-post="/recettes" hx-target="this" hx-swap="outerHTML" hx-disabled-elt="#recette-formulaire button">`, slot first: « Nom » `recette-nom` (`maxlength="160"`, `autofocus`, `required`, hint « Par ex. « Bolognaise maison ». »); « Nombre de portions » `recette-portions` (`inputmode="numeric"`, `required`, prefilled `4`, hint « Combien de portions la recette donne, de 1 à 100. »); « Poids cuit total (g) » + `optional()` `recette-cuit` (`inputmode="numeric"`, hint « Facultatif : le plat fini, pesé. Sans lui, la somme des ingrédients sert de poids total. »). Actions: primary « Créer la recette », « Annuler » → `/recettes`. Success: `HX-Redirect: /recettes/{id}`, where the ingredients come next. Refusal: `200`, messages under fields (`recette-nom`, `recette-portions`, `recette-cuit`), first invalid `autofocus`.

**Recipe page `/recettes/{id}`** (`recipe.html`), one column of at most `--text-max` (two columns from 64rem: ingredients left, nutrients right), DOM order: h1 (name) with `#recette-etat` (« Archivée » tag); the nutrients block; « Ingrédients »; « Modifier la recette »; « Alias »; « Archivage ».
- **Nutrients** (`recipe_nutrients.html`, `section#recette-valeurs`, out of band after every ingredient or form change): h2 « Valeurs nutritionnelles »; muted line « 4 portions · 1 150 g (somme des ingrédients) · portion ≈ 288 g » (`recipe.meta`; origin « pesé cuit » when a cooked weight is given); `table.data-table` with a hidden caption, columns « Par portion » and « Pour 100 g », and a third column « Recette entière » only from 40rem (below, it would not fit three numeric columns in 328 px; it is a secondary value), eight rows in `NUTRIENTS` order, values right-aligned tabular, « partiel » under an incomplete value. No live ingredient: the table is replaced by muted « Ajoutez des ingrédients pour voir les valeurs. ».
- **Ingredients** (`recipe_items.html`, `section#recette-ingredients[data-request-scope]`, slot first): h2; intro « Les valeurs viennent des ingrédients. Modifier la recette met à jour les journées où elle a été saisie. »; `ul.fields` of `li.field-row#ingredient-{id}`: name (« Archivé » tag), muted « 500 g · 1 250 kcal »; `.actions--inline`: `details.field-row__edit` with `summary.button` « Modifier » and a form (`hx-patch`, field « Poids (g) », « Enregistrer »), and « Retirer » (`hx-delete`, `aria-label` « Retirer l’ingrédient {food} », no confirmation, soft). Empty: « Aucun ingrédient. ». **Add** form below the list: search `input#ingredient-recherche` « Ajouter un ingrédient » (hint « Cherchez un aliment, par ex. « tomate ». », `hx-get …/ingredients/recherche`, target `#ingredient-resultats`), results (`recipe_item_results.html`) each a `<form hx-post="/recettes/{id}/ingredients">` row: name and energy per 100 g, then « Poids (g) » (`inputmode="numeric"`) and « Ajouter » (one line from 360 px: the input 6rem, the button 48 px high). No recipes in results; no match: « Aucun aliment ne correspond à « {query} ». » + « Nouvel aliment ». Added: the list and nutrients refresh, `autofocus` on the emptied search, « Ingrédient ajouté : Tomates, 400 g. ». Refused (`ingredient_taken`, `ingredient_too_large`, `must_be_positive`, `food_archived`): message under the weight field of that result. Edited: focus its « Modifier », `<details>` closed; removed: focus the search.
- **Modifier la recette**: `<details id="recette-modifier">` « Modifier la recette » with the form in edit mode (`hx-patch="/recettes/{id}"`, primary « Enregistrer », saved: slot « Modifications enregistrées. », open, `#annonce` « Recette enregistrée. », title and nutrients out of band).
- **Alias** (`food_aliases.html`, posting to `/aliments/{id}/alias`) and **Archivage** (`recipe_archive.html`, as `food_archive.html`): « Une recette archivée disparaît de la recherche ; les journées où elle a été saisie restent lisibles. Pour changer la recette sans toucher au passé, créez-en une nouvelle et archivez celle-ci. » + « Archiver » / « Restaurer »; archived state: « Recette archivée : restaurez-la pour la modifier. », no edit, add or remove control, lists readable.
- **States**: loaded, no ingredient, partial values (an ingredient with unknown nutrient), archived, unknown id (404), failures in the scope slots.

### Style (`pages/food_log.css`, `pages/recipes.css`; tokens only)

`.day-layout` (single column; grid from 64rem), `.day-nav` (3-column grid, 48 px items, centred), `.day-pick`, `.panel` (surface, 1 px `--color-border`, `--radius-md`, padding `--space-4`), `.panel dl` (grid label | right-aligned tabular value; « partiel » in `--color-muted`), `.meal` (head flex space-between; `--space-6` between meals), `.entry > summary` (grid name | energy, 48 px min, `list-style: none` with the marker redrawn by `::after`, focus ring from base), `.entry__line` muted, `.rows--pick` and `.row__pick` (full-width 48 px button look-alike text, no border), `.chips` reused with `.chips--actions` (unselected look for submit chips), `.row--recipe` (grid from 40rem, as `.row--food`), `.recipe-whole` (hidden below 40rem), `.site-nav__more` (details shown below 40rem; the plain catalog list from 40rem). Light and dark come from tokens; contrast unchanged. Check at 360 and 1280 px in light and dark: no horizontal scroll with four meals, the panel open and the quantity form; targets ≥ 48 px (chips, summaries, steppers 56 px); focus ring visible on summary, chip and stepper.

### Keyboard and focus order

Day view: skip link, header, « Précédent », « Aujourd’hui », « Suivant », « Choisir une date », panel « Autres nutriments », then per meal: each entry summary (Enter / Space opens it; inside: quantity controls, precision, meal, « Enregistrer », « Retirer »), « Ajouter un aliment », (open panel: search, rows in order: name button, its chips; « Fermer »), then « Marquer la journée complète ». On desktop the panels (right column) follow the meals in the DOM only if they are placed after them; the DOM order is panels first so the phone order and the reading order agree, and the grid places them in the right column. Escape does not close the panel (native elements only). After every swap the focus targets are those named above, so the focus is never lost to `body`.

### Strings

All new keys are listed with their text in `docs/ui-spec.md` « N3 — Strings », additive in `locales/fr.json` under `nav.*` (3), `meal.*`, `precision.*`, `food_log.*`, `recipes.*`, `recipe.*` and `catalog.error.*`. No existing string changes.
