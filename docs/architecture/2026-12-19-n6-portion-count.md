# N6 — Quantities by portion count (design note)

Status: APPROVED FOR AUTONOMOUS MODE. Implements roadmap N6 (release 2.3.0) as described there. New decisions D-310 to D-316 (`docs/decisions.md`, section « Quantities by portion count »). No decision is superseded: D-122 and D-142 are refined (the D-142 edit rule « portion kept only while the grams equal its grams » still holds for a quantity typed in grams). The released export format keeps its meaning: two tables gain nullable columns, announced by `schema_revision` `0012`, `format_version` stays 2 (D-234). No data is at risk: the migration only adds columns and fills one from a fact already true (see §3). No `/build-roadmap` stop condition applies.

**Defaults, to confirm** (reversible; the main session lists them under user validations):
1. A later change of a portion's weight, or its removal, does not change the grams of past entries or recipe ingredients (D-313). Saving an edit with the same portion and count keeps the stored grams.
2. The count steps by 0,5 and starts at 1 (D-314; the roadmap's values).
3. The count is above 0 and at most 50 portions, with at most two decimals (D-311).
4. Grams = portion grams × count, rounded half up to whole grams, once (D-311): « 1,5 × 1 tranche (25 g) » stores 38 g.
5. A count of exactly 1 reads as today (« un bol · 200 g »); any other count reads « 2 × un œuf · 100 g » (D-314).
6. A recipe ingredient opens « Au poids » on add (today's behaviour); a portion chip switches it to the count (D-315).

## Context

Request: let the user count portions, in recipes and in the day log, instead of only typing grams or logging exactly one portion.

Current state (head `0011`, release 2.2.0):
- `recipe_item` stores whole `grams` only (D-140). The ingredient form is a plain « Poids (g) » input, in `recipe_item_results.html` (add) and `recipe_items.html` (edit). `services/recipes.add_item` / `update_item` take `raw_grams`, and `domain/recipes.item_grams` validates it.
- `food_entry` stores `grams` or `servings` (hundredths, recipes only), plus an optional display `portion_id` (D-142). A portion chip logs one portion. In the quantity form (`food_log_entry_form.html`), choosing a portion puts its grams in the grams stepper. `domain/food_log.entry_draft` keeps the portion only while the grams equal the portion's grams. `services/food_log.update_entry` falls back to the stored portion when none is sent.
- Portions are never physically deleted (`food_portion.deleted_at`). So a foreign key to `food_portion` never dangles, and `storage/foods.portion_labels` / `get_portion_any` read soft-deleted portions.
- Every total reads grams (`entry_parts`, `recipes.Composition`, `day_totals`, E1, N4, G1). Nothing there changes.
- A1 (`services/meal_text`) commits through `food_log.add_entries_in` with `EntryInput(meal, food_id, portion_id, grams, servings, precision)`.

## Chosen design

### 1. The rule (D-311, D-312): one function in `domain/foods`

A quantity by portion count is a portion of the ingredient's or entry's food and a count in hundredths (`units.DECIMAL` scale 2, as recipe servings: « 1,5 » → 150). Its grams are computed once, at write time, and stored. The count and the portion are stored for display and editing only.

`domain/foods` (extended; recipes and the food log both import it, so it lives in their common module):
- `PortionRef(id, grams, removed=False)`: lives here (final design); `removed` flags the soft-deleted stored portion.
- `one_portion(portion)` and `typed_grams(grams, portion)`: the two small results (one portion; grams that keep the portion at count 100 only when equal).
- `resolve_quantity(problems, raw_count, *, typed, grams, portion, max_grams, too_large_code, stored)`: **the one shared rule** (D-312). A count needs a portion and excludes typed grams (`quantity_both`, `portion_required`); a portion alone is one portion (`_portion_alone`: the stored quantity when it is the stored portion, else a live portion at count 100, else `portion_unavailable` on field `portion`); typed grams keep the portion only when equal. It returns None when the caller's own rule applies (grams, servings). `by_portion` is under it.
- `Counted(grams: int, portion_id: int | None, count: int | None)`: a resolved quantity. Exactly one of these holds:
  - `portion_id` and `count` are both set;
  - both are None (grams only).
- Constants:
  - `COUNT_SCALE = 2`;
  - `COUNT_MAX = 5000` (50 portions);
  - `COUNT_STEP = 50` (0,5);
  - `COUNT_START = 100` (1).
- `counted_grams(portion_grams: int, count: int) -> int`: `indicators.half_up(Fraction(portion_grams * count, 100))`. This is the one conversion of a count to grams.
- `by_portion(problems, raw_count, portion: PortionRef, *, max_grams, too_large_code, stored: Counted | None = None) -> Counted | None`. It appends problems and returns None when it refuses.
  - The count is read through `catalog.unit_input(problems, "count", units.DECIMAL, raw_count, required=True, scale=COUNT_SCALE)`. Unit codes come from there, for example `too_many_decimals` on « 0,125 ».
  - `count <= 0` or `count > COUNT_MAX` adds `Problem("count", "portion_count_range", {"max": 50})`.
  - The grams then come from `counted_grams`:
    - below 1 adds `Problem("count", "must_be_positive")` (a 1 g portion × 0,25);
    - above `max_grams` adds `Problem("count", too_large_code, {"max": max_grams})`.
  - **Unchanged edit** (D-313): once the count is read and in range, when `stored` has the same `portion_id` and the same count, it returns `stored` as is, with the grams kept even if the portion's weight changed since or the portion was removed.
  - A changed count on a removed portion (`portion.removed`) adds `Problem("count", "portion_unavailable")`.

The entry and ingredient rules go through `resolve_quantity`, which calls `by_portion`. Neither copies it.

**Food log** (`domain/food_log`, extended):
- `EntryDraft` gains `count: int | None` (last field). `storage/food_log.insert_entries` and `update_entry` write it to `portion_count`.
- `entry_draft(..., raw_count: str | None = None, stored: Counted | None = None)`. Both are keyword arguments with defaults, so A1 and existing callers are unchanged. The quantity modes are evaluated in this order:

  | Input | Result |
  |---|---|
  | `raw_servings` (recipe) | unchanged (D-142); a count as well → `quantity_both` |
  | portion and `raw_count` | `by_portion(max_grams=ENTRY_MAX_G, too_large_code="entry_too_large")` |
  | portion, no count, no grams | count 1: `Counted(portion.grams, portion.id, 100)`. The chip's two taps; the stored grams are the portion's, as today |
  | portion and `raw_grams`, no count | grams typed (A1 and the D-142 edit rule): `portion_id` and count 100 kept only when the grams equal `portion.grams`, else grams only |
  | portion, `raw_grams` and `raw_count` | `quantity_both` |
  | `raw_count` without a portion | `Problem("count", "portion_required")` |
  | no portion | grams, as today |

- `edit_draft` passes `stored` through.
- `step_texts(raw_grams, raw_servings, step, raw_count=None)` gains a third `SessionField("count", FieldKind(units.DECIMAL, COUNT_SCALE), FieldParams(increment=COUNT_STEP))`. It goes through the same `sessions.step_values`; there is no new stepper rule.
- `readable_quantity` is unchanged. A1 drafts do not send a count.

**Recipes** (`domain/recipes`, extended):
- `ItemQuantity = foods.Counted`.
- `item_quantity(raw_grams, raw_count, portion: PortionRef | None, stored: Counted | None = None) -> Counted` is a thin caller of `foods.resolve_quantity(max_grams=ITEM_MAX_G, too_large_code="ingredient_too_large")`, so every problem comes at once and the modes are those of entries:
  - a portion and a count: `by_portion`;
  - a portion with neither a count nor grams: one portion (`_portion_alone`; the stored quantity when it is the stored portion);
  - grams typed: `item_grams`'s rules. Grams with a portion keep it at count 100 only when equal;
  - grams and a count: `quantity_both`;
  - a count without a portion: the service falls back to the stored portion on edit (as for entries), otherwise `portion_required`.
- `item_grams` stays, as the grams branch.
- `step_texts` is reused from `domain/food_log` for the ingredient count stepper. The `grams` field is not stepped in recipes (no stepper there today).

### 2. Portion weight changes and removed portions (D-313)

- **Weight change**: entries and ingredients store grams (D-122), so nothing changes in the past, and recipe nutrients do not change either (D-141 concerns ingredient edits; a portion edit is not one). Editing an entry or ingredient with the same portion and count keeps its grams (`stored`). Changing the count recomputes from the portion's current grams. The edit form shows the result line (§5), so the change is visible before saving.
- **Removed portion** (soft-deleted):
  - its label is still read (`storage/foods.portion_labels`);
  - the edit form offers it as the checked chip with the tag « supprimée », so a save with the same count keeps it;
  - a changed count on it → `portion_unavailable` (field `portion`, shown by the chips in both forms);
  - another portion, or « Au poids », is always possible.
  - A PATCH with neither count nor grams keeps the stored grams, even when the portion was removed or its weight changed.
  - The one loader is `services/food_log.portion_ref(connection, food_id, portion_id, *, live, field)`: `live = (portion_id != stored.portion_id)` for edits; a removed portion is refused when `live`, else returned with `removed=True`. Entries and ingredients both call it.
- **Archived food**: its portions stay. Past entries and ingredients stay editable (D-142, N3 §9).
- **Foreign key**: `food_portion` rows are never physically deleted, so `ON DELETE` behaviour is irrelevant and stays the default. A portion of another food in a body gives `NotFoundError` (404) through `get_portion_any(food_id, portion_id)`, as today.

### 3. Data model (revision `0012_portion_count.py`, `down_revision = "0011"`; D-310)

`storage/schema` (new columns appended **after** the existing ones, so `create_all` and the upgraded database share the column order, and so does the export):

**`food_entry`** gains:

| Column | Type | Null | Notes |
|---|---|---|---|
| `portion_count` | Integer | yes | hundredths of `portion_id` (« 1,5 » → 150); `CHECK portion_count > 0` (name `portion_count`); domain cap 5 000 |

New check `portion_pair`: `(portion_id IS NULL AND portion_count IS NULL) OR (portion_id IS NOT NULL AND portion_count IS NOT NULL)`. `portion_grams` (`portion_id IS NULL OR grams IS NOT NULL`) stays, so servings never carry a count.

**`recipe_item`** gains:

| Column | Type | Null | Notes |
|---|---|---|---|
| `portion_id` | Integer FK `food_portion.id` | yes | `_fk("portion_id", "food_portion", nullable=True)`; display only, like `food_entry.portion_id` |
| `portion_count` | Integer | yes | hundredths; `CHECK portion_count > 0` |

The same `portion_pair` check. The portion belongs to the ingredient's food: that is a service check (it needs another row), as for entries.

Migration (literal SQL, no import of `schema` or `domain`; Postgres-compatible):
- Upgrade:
  - `batch_alter_table("food_entry")`: `add_column(portion_count)`, then the two checks (`op.f("ck_food_entry_portion_count")`, `op.f("ck_food_entry_portion_pair")`).
  - Before the pair check is created (inside the batch, after `add_column`, or as an `op.execute` between an `add_column` batch and a constraint batch), run `UPDATE food_entry SET portion_count = 100 WHERE portion_id IS NOT NULL`. This is exact: D-142 kept `portion_id` only while the grams equalled the portion's grams, so every stored portion is one portion.
  - `batch_alter_table("recipe_item")`: `add_column(portion_id)` with its FK (`fk_recipe_item_portion_id_food_portion`), `add_column(portion_count)`, and the two checks. No backfill is needed: no item has a portion yet.
- Downgrade:
  - first `UPDATE food_entry SET portion_id = NULL WHERE portion_count IS NOT NULL AND portion_count <> 100`, so a 2.2.0 reader never shows « un bol · 400 g »;
  - then drop the checks and the columns of both tables (batch).
  - The counts are lost on downgrade. The grams (the facts) are kept.

No index is needed: nothing filters on these columns.

### 4. Storage and services

**`storage/food_log`**:
- `insert_entries` and `update_entry` write `portion_count` from `EntryDraft.count`;
- `get_entry`, `entries_of_day` and `entries_between` select it. `entries_between` keeps only what totals need; it is not changed.

**`storage/recipes`**:
- `insert_item(connection, recipe_id, food_id, quantity: Counted)` and `update_item(connection, item_id, quantity: Counted)` write `grams`, `portion_id` and `portion_count`;
- `items_of` and `get_item` select `portion_id` and `portion_count`;
- `compositions` is unchanged (grams).

**`storage/foods`**: no new query. The services use the existing `portions_for(food_ids)` (live portions, one query), `get_portion_any` and `portion_labels`.

**`services/food_log`**:
- `EntryInput` gains `count: str | None = None` (last).
- `EntryView` gains `portion_count: int | None` (after `portion_label`).
- `PortionChip` gains `removed: bool = False`.
- `EntryFormView` gains:
  - `count: str | None`, the count text;
  - `count_grams: int | None`, the computed grams shown under the stepper: None when the count is unreadable or refused, through `foods.by_portion` with a throwaway problem list, like `readable_quantity`.
- `_entry_draft`: passes `item.count`.
- `update_entry`:
  - builds `stored = Counted(row.grams, row.portion_id, row.portion_count)` when the row has grams;
  - looks up the portion with `live=False` only for the stored one;
  - passes `item.count` and `stored`.
  - In the form, « Au poids » sends no portion, and today's fallback to the stored portion (`picked = item.portion_id or row.portion_id`) is kept. The D-142 grams rule then keeps it only when the typed grams equal the portion's grams (the table in §1).
- `entry_form(..., texts)`: `texts` gains `"count"`.
  - With a portion chosen: the count text is the typed one; else the stored one (edit, same portion); else `"1"` (a switch from « Au poids » or another portion with nothing typed).
  - With no portion: grams as today.
  - The removed stored portion is appended to `portions` with `removed=True`.
  - `step_texts` gets `raw_count`.
- `recent_foods` and `search_foods` are unchanged: a chip still sends only `portion_id`.

**`services/recipes`**:
- `ItemView` gains `portion_label: str | None` and `portion_count: int | None`. The labels come through `food_queries.portion_labels` (one query for the page).
- `add_item(engine, user_id, recipe_food_id, food_id, raw_grams, *, portion_id: int | None = None, raw_count: str | None = None)`:
  - the portion is loaded by `food_log.portion_ref(live=True)` (a removed one → `portion_unavailable`; another food → `NotFoundError`);
  - then `rules.item_quantity`, then `check_ingredient`.
  - Every refusal is still a `CatalogError` with its field. The current refusals use field `grams` (`check_ingredient`): keep them. The count's problems use `count`.
- `update_item(..., item_id, raw_grams, *, portion_id=None, raw_count=None)`: the item's food fixes the portion's food. `stored` comes from the item, and the stored portion is allowed even when removed.
  - « Au poids » with grams equal to the stored portion's grams keeps it (fallback to the stored portion, as `update_entry`).
- `search_ingredients` returns `list[IngredientChoice(summary: FoodSummary, portions: tuple[PortionChip, ...])]`, through one `portions_for` call. `PortionChip` is imported from `services/food_log`; it is not copied.
- New `item_form(engine, user_id, recipe_food_id, food_id, item_id | None, texts, step, portion_id) -> ItemFormView`. It is the re-render of one ingredient's quantity form, with no write, the counterpart of `food_log.entry_form`. Its fields are:
  - `recipe_id`, `food_id`, `name`, `item_id`;
  - `portions` (with the removed stored one);
  - `portion_id`, `count`, `count_grams`, `grams` (texts as displayed).

  Shared code (final): `services/food_log.quantity_texts(...)` → `QuantityTexts(portions, portion_id, grams, count, count_grams)` is the one assembly of the default texts and the removed stored portion, called by `entry_form` and `recipes.item_form` (they differ only in the grams default: 100 for an entry, none for an ingredient). Builders: `portion_chip`, `row_chip`, `stored_chip`, `counted_of` (a stored row as `Counted`). `services/recipes.add_form(recipe_food_id, choice)` is the first form of a search result; `item_form` re-renders; `ItemView.form` carries the edit form at the stored quantity. `storage/foods.portions_any(ids)` reads portions by id, removed included.

### 5. Web

**Routes**:
- `web/routes/food_log`:
  - `EntryBody` gains `count: str | None = Field(default=None, max_length=TEXT_MAX)`, and `entry()` passes it;
  - `GET …/saisie` gains the query parameters `count` / `nombre`, read like `grams` / `grammes`;
  - `FORM_FIELDS` gains `"count": "nombre"`.
  - The chip path (`is_chip`) is unchanged.
- `web/routes/recipes`:
  - the ingredient bodies gain `portion_id: str | int | None` (through `forms.select_id`) and `count`;
  - field ids gain `count` → `{prefix}-nombre`;
  - new `GET /recettes/{id}/ingredients/saisie?aliment=&ingredient=&portion_id=&depuis=&count=&grams=&pas=` → `recipe_item_form.html`. `depuis` is the portion just left: « Au poids » is prefilled with the grams of the count just left (the day form's `saisie` takes it too). `web/forms.tapped_control(pas, portion_id)` names the control that gets `autofocus` after the re-render. It writes nothing. A navigation without `HX-Request` gets a 303 to `/recettes/{id}`, as the day view's `ajout` does.

**Templates**:
- New `_quantity_fields.html`: the `stepper(...)` macro moved out of `food_log_entry_form.html` (parameterised by the step URL, the form id and the disabled element), and `portion_chips(prefix, portions, chosen, step_url, form_id)`, the « Portion » radio fieldset with « Au poids » and the « supprimée » tag. `food_log_entry_form.html` and `recipe_item_form.html` both import them. This is the one implementation of the quantity controls (invariant 2).
- `food_log_entry_form.html`:
  - with a portion checked: the count stepper (`name="count"`, `inputmode="decimal"`, step text `show.count(50)`), then a muted result line « = 90 g » (`food_log.count_result`) when `count_grams` is known;
  - otherwise: the grams stepper as today, or servings for a recipe.
- New `recipe_item_form.html`: one ingredient's form, in add mode (in a result row, `hx-post`) or edit mode (inside the item's `<details>`, `hx-patch`). It holds:
  - the slot first;
  - the portion chips when the food has portions;
  - the count stepper or the « Poids (g) » input (a plain input as today, no grams stepper);
  - the result line;
  - the submit button.
  
  `recipe_item_results.html` and `recipe_items.html` include it, replacing their inline forms. The edit / add focus ids are kept.
- `food_log_meal.html`: `shown` becomes `show.entry_quantity(entry.grams, entry.servings, entry.portion_label, entry.portion_count)`. The announcement texts in `food_log_changed.html` / the route use the same call.
- `recipe_items.html`: `recipe.item_line` gets `quantity=show.entry_quantity(item.grams, None, item.portion_label, item.portion_count)` instead of `grams=`. The key's placeholder is renamed in `fr.json` (`{quantity} · {energy}`); only this template uses the key.

**`web/display.Display`**:
- `entry_quantity(grams, servings, portion_label=None, count=None)`:
  - a portion at count 100: « un bol · 200 g » (`food_log.chip_text`, unchanged);
  - another count: « 2 × un bol · 400 g » (`food_log.counted_text`, « {count} × {portion} · {grams} »);
  - no portion: « 200 g » or servings, as today.
- New `count(hundredths)` gives « 1,5 » (`units.decimal_text`, grouped).

**Strings** (`locales/fr.json`, additive except `recipe.item_line`; the ui-designer writes the exact texts in `docs/ui-spec.md` « N6 — »):
- `food_log.count_label` (« Nombre de portions »), `food_log.count_hint` (« Par ex. 2 ou 1,5. »), `food_log.counted_text`, `food_log.count_result` (« Soit {grams}. »), `food_log.portion_removed` (« supprimée »);
- `catalog.error.portion_count_range` (« Indiquez un nombre de portions entre 0 et {max} (0 exclu). »), `catalog.error.portion_required` (« Choisissez une portion pour compter. »).

CSS: none expected beyond `.entry-form__result` (muted line) in `components.css`, because both pages share it. The ui-designer decides.

### 6. Export, backup, restore (D-316)

- `storage/export.exported_columns` picks up the three columns. JSON rows gain `portion_count` (`food_entry`) and `portion_id`, `portion_count` (`recipe_item`). The CSV files `food_entry.csv` and `recipe_item.csv` gain the same trailing columns: integers, and empty for `NULL` (the CSV's `NULL` rule, D-073).
- `format_version` stays 2 (D-234: added nullable columns are not a bump). `schema_revision` reads `0012`. `domain/export.read_json` already accepts unknown columns in versions 1 and 2, and a 2.2.0 export (no such columns) still reads.
- Backup and restore need no code. A 2.2.0 snapshot restores at `0011` and `upkeep migrate` upgrades it (D-075), with the backfill.
- `tests/support/populated.py` gains:
  - a day entry « 1,5 × un bol » of the lentils (`EntryInput(..., portion_id=bowl, count="1,5")` → 300 g, count 150);
  - in the existing recipe, an ingredient added by count (a food with a portion, for example an egg food « un œuf » 50 g × 2 → 100 g).

  The existing chip entry becomes count 100 through the service.

## Changes made in the review loops

Final code differs from the first design on these points (same behaviour, fewer copies):
- The branch order lives once in `foods.resolve_quantity`; `entry_draft` and `item_quantity` are thin callers (the first design had each repeat the modes around `by_portion`). `PortionRef` is in `domain/foods` with a `removed` flag, with no re-export from `domain/food_log`.
- A portion alone on an edit keeps the stored quantity (`_portion_alone`), so a PATCH with neither count nor grams keeps the grams even when the portion was removed or re-weighed. A changed count on a removed portion gives `portion_unavailable`, on field `portion` for a chip alone, on `count` with a count.
- One loader, `services/food_log.portion_ref(live=)`, and one form-text assembly, `quantity_texts`, are shared by the day log and recipes.
- `depuis` (GET) prefills « Au poids » with the grams of the count just left; `forms.tapped_control` plus `autofocus` keeps focus on the tapped stepper or chip. The legend « Quantité » is shared with the A1 meal-text row.
- `ItemView.form` holds the edit form view; `add_form` builds the first form of a search result.

## Rejected options

- **Grams computed on read from the portion × count** (count as the fact): a portion's weight edit would silently rewrite past days and recipes. It breaks D-122 and invariant 7's « grams are the stored fact ». It also needs a join on every total.
- **A whole count**: half an egg or 1,5 slices are common. Hundredths reuse `units.DECIMAL` scale 2, as servings do.
- **One generic `quantity` table shared by entries and items**: an extra join on every total and a rebuild of two tables, for two columns.
- **Inferring a count from grams** (« 100 g of a 50 g egg is 2 eggs »): ambiguous when portions share a weight, and wrong after a weight change. An explicit count only.
- **Leaving existing portion rows at `NULL` count, read as 1**: two encodings of « one portion », and no pair check possible. The backfill is exact (D-142).
- **Recomputing grams on every edit save**: changing only the meal would move the grams after a portion's weight edit (against D-313).
- **A count for A1 parsed meals now**: not in the roadmap. A1 keeps sending grams, and its single-portion rows get count 1 through the grams rule. A later milestone can pass `count`.
- **Hidden inputs toggled by CSS `:has()` for the ingredient form**: json-enc sends hidden inputs too, so grams and count would both arrive. The server re-render pattern (L4, N3) is already the rule.
- **A grams stepper in recipes**: not requested. The plain input stays.
- **`format_version` 3**: refused by readers of 2 for an additive change (D-234).

## Impacts

- **Decisions** D-310 to D-316 (written). They refine D-122, D-140, D-142, D-234 and supersede none.
- **Migration** `0012_portion_count.py`; the head becomes `0012`. Head pins to move (`with_extra_revision` derives from the head):
  - `tests/integration/test_database.py:92`;
  - `test_entry_points.py:31, 54`;
  - `test_l6_edges.py:158–162, 417`;
  - `test_migration_0010.py:48, 98, 108`;
  - `test_migration_0011.py` (its « head » assertions only; its 0010 downgrades stay);
  - `test_migrations.py:218–245` (add `"0012"` and `"0012_portion_count.py"`), `321, 394, 465, 794`;
  - `test_restore.py:258, 513–529, 570–572`;
  - `tests/unit/test_cli.py:19, 21`;
  - `test_upgrade_2_0_to_2_1.py` and `test_upgrade_2_1_to_2_2.py`. Their « head reached » constants become `0012`, and their row comparisons expect `food_entry` rows `(*row, 100 if portion_id else None)` and `recipe_item` rows `(*row, None, None)`, as `raw_input` did for `0010`.
- **Docs**:
  - `docs/architecture.md`: the map row « Food, nutrient, portion rules » adds « counted quantities (`PortionRef`, `Counted`, `counted_grams`, `by_portion`, D-311) »; « Food log rules » and « Recipe rules » mention the count.
  - Package `CLAUDE.md`s:
    - `domain` (`foods`, `food_log`, `recipes`);
    - `storage` (`schema`, `food_log`, `recipes`, revision `0012`);
    - `services` (`food_log`, `recipes`);
    - `web` (routes, `_quantity_fields.html`, `recipe_item_form.html`, `display`).
  - `docs/ui-spec.md` « N6 — » (ui-designer), `CHANGELOG.md` « Unreleased (2.3.0) », and `docs/progress.md`.
- **Compatibility**:
  - every new dataclass field and keyword is defaulted, so A1, `populated.py` callers and existing tests keep compiling;
  - `services/recipes.search_ingredients` changes its return type: only `web/routes/recipes` reads it;
  - `storage/recipes.insert_item` / `update_item` take a `Counted`: only `services/recipes` calls them.
- **Performance**: no new query on the day view (the labels query exists) and one more column. The recipe page gains one `portion_labels` query. The performance tests are unchanged.

## Test plan

| « Done when » criterion | Tests |
|---|---|
| Ingredient « 2 × 1 œuf (50 g) » stores 100 g, shows « 2 × un œuf · 100 g », nutrients match; switch to grams and back | `tests/integration/test_n6_done_when.py` (TestClient, paired device). Create the egg food (e.g. 140 kcal / 100 g) with portion « un œuf » 50 g and a recipe. `POST /recettes/{id}/ingredients {food_id, portion_id, count: "2"}`: the row has `grams = 100`, `portion_id`, `portion_count = 200`. The fragment shows « 2 × un œuf · 100 g ». `recipe_nutrients` equals `services/recipes.get` computed from 100 g of egg (140 kcal for the whole). `PATCH {grams: "120"}` (no portion): `grams 120`, `portion_id` and `portion_count` NULL, « 120 g ». `PATCH {portion_id, count: "2"}`: back to 100 g and count 200 |
| Day entry « 3 × 1 tranche (30 g) » adds 90 g to meal, day, plan panel, energy and goals; count editable; 0,5 steps; 0 and > max refused readably | Same file. `POST /nutrition/{today}/entrees {meal, food_id, portion_id, count: "3", precision}` stores 90 g and count 300. The response's meal and `#jour-panneaux` show the kcal of 90 g. `services/food_log.day_totals` and `services/energy.day_energy(...).eaten` equal 90 g's energy. A plan exists, so `food_log_plan.html` shows the remaining energy reduced by it. `goal_progress.goals_overview` adherence reads the same day total. `PATCH` with `count: "3,5"` gives 105 g. `GET …/saisie?…&portion_id=&count=3&pas=count:up` shows « 3,5 » and « Soit 105 g », with no row written (count rows before and after). `count: "0"` → `200` with « Indiquez un nombre de portions… » under `saisie-…-nombre`, `aria-invalid`, nothing written. `count: "50,5"` → same message. `count: "0,125"` → the `too_many_decimals` message. A count giving more than 5 000 g (portion 200 g × 30) → `entry_too_large` on the count |
| A food without portions keeps grams only; recipes use servings in the day log | Same file. The quantity form of a portion-less food has no « Portion » fieldset and no `name="count"`; `POST {count: "2"}` without `portion_id` → `portion_required`. A recipe's form keeps the servings stepper; `POST {servings: "1", count: "2"}` → `quantity_both`. A portion-less ingredient result row keeps the plain « Poids (g) » form |
| Export, restore, round trips include a count in an item and an entry; upgrade test | `populated.py` additions (§6) feed the existing JSON / CSV round trips, the « every column exported » test and the restore test. New asserts in `tests/integration/test_export*.py`: the JSON `food_entry` row of the « 1,5 × un bol » entry has `portion_count: 150`, its `recipe_item` row `portion_id` and `portion_count: 200`; `food_entry.csv` has a `portion_count` header and `150` in that row, with an empty cell for a grams-only row; `format_version == 2`, `schema_revision == "0012"`. New `tests/integration/test_migration_0012.py` (pattern of `test_migration_0011.py`): migrate to head and populate, downgrade to `0011`, check that the entries with a non-100 count lost `portion_id` while the chip entry kept it, upgrade back and check that the chip entry has `portion_count = 100`, the grams-only entries `NULL`, and every other column of every table is unchanged. The database checks refuse `portion_id` without a count and the reverse (both tables), `portion_count = 0`, and a count on a servings entry (`portion_grams`). A 0011 snapshot restored with `upkeep restore` then `migrate` reaches `0012` with the backfill |
| Two taps still log one portion on a phone | `tests/e2e/test_food_log.py` (existing chip test) still passes unchanged: « Ajouter un aliment », chip, the row shows « un bol · 200 g ». Add an assertion that the stored row has `portion_count = 100`. New e2e case at 360 px: open the entry, choose « un bol », tap « + » twice (1 → 2), save; the row reads « 2 × un bol · 400 g »; no horizontal scroll, steppers ≥ 48 px |

Unit tests:
- `tests/unit/test_foods.py`:
  - `counted_grams`: 50 × 200 → 100, 25 × 150 → 38 (half up), 30 × 300 → 90, 1 × 25 → 0;
  - `by_portion`:
    - a valid count;
    - `portion_count_range` at 0 and at 5 001 hundredths, with `{"max": 50}`;
    - `too_many_decimals`;
    - `not_a_number` on « deux »;
    - `must_be_positive` when the grams round to 0;
    - the `too_large_code` passed in;
    - an unchanged `stored` is returned with its old grams after a portion weight change (`PortionRef(id, 60)`, stored 2 × 50 = 100 → still 100);
    - a changed count recomputes with the new weight;
  - `PortionRef` is the same object as `food_log.PortionRef`.
- `tests/unit/test_food_log.py`:
  - every row of the mode table in §1: servings, portion + count, the chip (portion alone → count 100), portion + equal grams → count 100, portion + other grams → grams only, `quantity_both` for grams + count and for servings + count, `portion_required`;
  - `edit_draft` with `stored`;
  - `step_texts` on `count:up` from « 1 » → « 1,5 », `count:down` from « 0,5 » → « 0 », an empty count starts at one step;
  - the existing tests unchanged.
- `tests/unit/test_recipes.py`: `item_quantity` for every mode, with `ITEM_MAX_G` and `ingredient_too_large`; `item_grams` unchanged.
- `tests/unit/test_display.py` (or the existing display test): `entry_quantity` gives « un bol · 200 g » at count 100, « 2 × un bol · 400 g », « 1,5 × un bol · 300 g », « 200 g », « 1,5 portion »; `count(150)` gives « 1,5 ».

Integration tests:
- `tests/integration/test_food_log_service.py`:
  - `add_entries` with a count;
  - all or nothing when the second input has a bad count;
  - a removed portion on add → `portion_unavailable`;
  - a portion of another food → `NotFoundError`;
  - `update_entry`:
    - same portion and count after the portion's grams were edited → grams kept;
    - a count change → the new weight;
    - the stored portion removed and the count unchanged → kept;
    - the stored portion removed and the count changed → `portion_unavailable`;
    - « Au poids » with other grams → portion and count cleared;
    - « Au poids » with the grams equal to the stored portion's grams → kept at count 100;
  - `entry_form`:
    - a portion choice gives count « 1 » and `count_grams`;
    - edit opens on the stored count;
    - the removed stored portion is listed with `removed=True`;
  - `day` exposes `portion_count`.
- `tests/integration/test_recipes_service.py`:
  - `add_item` and `update_item` by count, by grams, and switching between them;
  - `ingredient_taken` still on field `grams`;
  - a removed portion → `portion_unavailable`;
  - a portion of another food → `NotFoundError`;
  - a portion weight edit leaves `get(...).whole` unchanged;
  - `search_ingredients` returns the live portions;
  - `item_form` re-renders without a write;
  - `ItemView.portion_label` is read for a removed portion.
- `tests/integration/test_food_log_routes.py` and `test_recipe_routes.py`:
  - JSON bodies with `count`;
  - the refusal fragment ids (`saisie-…-nombre`, `resultat-{id}-nombre`, `ingredient-{id}-nombre`);
  - `GET /recettes/{id}/ingredients/saisie` (htmx fragment; a navigation gets 303; a stepper writes nothing);
  - a forged `portion_id` of another food → 404.
- The existing web audits (a status slot per `hx-*`, strings from `fr.json`, no inline script or style) cover `recipe_item_form.html` and `_quantity_fields.html`.
- Edge cases:
  - a count of exactly 50 is accepted;
  - « 0,5 » of a 25 g portion → 13 g;
  - an edit of an archived food's entry by count;
  - an archived recipe refuses ingredient changes, the count included;
  - A1's commit path (`test_meal_text_*`) is unchanged: a single portion row stores count 100.

## Commit plan

Branch: the session's designated branch, footer `Milestone: N6`, each commit green.

1. `docs(docs): add the N6 design note and decisions D-310 to D-316`
2. `feat(domain): count portions in entries and recipe ingredients`: `domain/foods`, `food_log`, `recipes`, unit tests, `domain/CLAUDE.md`.
3. `feat(storage): add portion counts (revision 0012)`: schema, migration, `storage/food_log`, `storage/recipes`, the head pins and upgrade tests, `test_migration_0012.py`, `storage/CLAUDE.md`.
4. `feat(nutrition): log and compose by portion count`: services, routes, templates, display, strings, `populated.py`, integration and e2e tests, `services` and `web` `CLAUDE.md`, `docs/ui-spec.md`.
5. `docs(docs): close milestone N6`: `docs/architecture.md`, `CHANGELOG.md`, `docs/progress.md`.

## UI design

### Task and decision

- Task: say « 2 œufs » or « 1,5 tranche » instead of converting to grams, in the day log (phone, between sets of a meal or after) and in a recipe's ingredients (desktop, mostly).
- Decision: which portion, how many. Information needed: the portion's label and weight, the count, and the resulting grams (the fact that is stored and totalled), visible before saving.
- Frequent path stays unchanged: one portion in two taps from the day view (« Ajouter un aliment », then the portion chip in the result row). The chip sends only `portion_id`; the server stores count 1. No count field is shown on that path. A count is only reachable through the quantity form (name tap), where « un bol · 200 g » checked gives count 1 already filled: name, chip (already checked if default), « Ajouter » stays 3 taps; changing the count adds one tap per 0,5 step, never the keyboard.
- No new component, dependency, colour, token, breakpoint, script or inline style (D-034). Native radio chips, the existing L4 stepper, one muted line.

### Shared quantity fields (`_quantity_fields.html`)

Three states of one quantity block, the same in the day log form and the ingredient form:

```
Portion (radio chips, only when the food has live portions)
[ un œuf · 50 g ] [ 2 œufs · 100 g ] [ Au poids ]

A. a portion checked          B. « Au poids » checked         C. recipe in the day log
Nombre de portions            Quantité (g)                    Portions
[ − ] [   2   ] [ + ]         [ − ] [  100  ] [ + ]           [ − ] [ 1 ] [ + ]
Par ex. 2 ou 1,5.             (recipe ingredient: plain       (servings, unchanged)
Soit 100 g.                   « Poids (g) » input, no stepper)
```

- One quantity at a time, chosen by the checked chip; the server re-renders (`GET`, nothing written), the pattern of L4 and N3. No hidden input toggled by CSS, so a body never carries both quantities.
- Chip text unchanged: « {portion} · {grams} » (`food_log.chip_text`). « Au poids » is always the last chip. The checked chip is the stored one on edit; on add in the day log: none checked (grams, as today) when the form opens from the name; a portion chosen from the chips list starts at count 1.
- Count stepper: `.stepper` markup of L4, label « Nombre de portions », text input `inputmode="decimal"` (so the decimal pad shows if the user types), `+` / `−` 48 px, step 0,5, start 1 (an empty field starts at one step, 0,5 − 0,5 gives 0 and is refused on save). Buttons keep ids `{prefix}-nombre-moins` / `-plus`, `name="pas"`, `value="count:down|up"`, aria-labels from `session.step_down|up` with the field label and « 0,5 ». Hint under the field (`aria-describedby`): « Par ex. 2 ou 1,5. ».
- Result line under the stepper, muted, one line: « Soit 100 g. » (`.entry-form__result`, `components.css`, `color: var(--color-muted)`, same size as `.field__hint`). Shown only when the count is readable and accepted; otherwise absent (the error message takes its place). It carries no live region: the whole form is swapped by the tap and the number sits next to the control; the stepper's `aria-label` already names the field.
- Switching portion → « Au poids »: the grams field opens with the grams just computed (« Soit 100 g. » → 100), so nothing is lost and no retyping. If the count was unreadable or refused, today's default applies (100 in the day log, empty for an ingredient). Switching « Au poids » → a portion: count 1 (or the stored count when it is the stored portion), the grams typed are dropped, the result line shows the new grams. Switching between two portions keeps the typed count.
- Removed stored portion (edit only): listed as the checked chip with a `.tag` « supprimée » after the text. Keeping the count saves; changing it is refused with « Cette portion n’existe plus. » on the count field. The user's way out is another chip or « Au poids », both visible.
- Grams, count and portion changes from a weight edit of the portion: the result line shows the grams that will be stored. On the same portion and count, the stored grams stay (D-313) and the line shows them (`count_grams` is the stored value then).

### Layout at 360 px (day log entry form, portion checked, edit mode)

```
Œuf dur                                  <h3>
Portion
[ un œuf · 50 g ] [ Au poids ]
Nombre de portions
[ − ][      2      ][ + ]    48 px each, input flexible
Par ex. 2 ou 1,5.
Soit 100 g.
Précision  [ Pesé ] [ Estimé ]
Repas      [ Déjeuner       v ]
[ Enregistrer ]  [ Retirer ]
```

- Single column, no horizontal scroll: chips wrap (`.chips`), stepper row is the existing flex row (`− input +`, the input shrinks). At 1280 px the form keeps its current width (the day-view column); nothing new.
- Day view meal row (`food_log_meal.html`), one line, existing wrapping: « 2 × un œuf · 100 g » (count ≠ 1), « un œuf · 50 g » (count 1), « 100 g » (grams). Tabular figures and right alignment of energy as today.

### Recipe ingredient form (`recipe_item_form.html`)

Desktop first, usable at 360 px.

```
1280 px, add (result row)                   360 px
Œuf dur  140 kcal                           Œuf dur  140 kcal
Portion [un œuf · 50 g] [Au poids]          Portion
Poids (g) [ 100 ]            [ Ajouter ]    [un œuf · 50 g] [Au poids]
                                            Poids (g)
(chip « un œuf » tapped)                    [ 100                  ]
Nombre de portions [−][ 1 ][+] Soit 50 g.   [ Ajouter ]
                   [ Ajouter ]
```

- Opens on « Au poids » with the plain « Poids (g) » input, as today; a food without portion shows no « Portion » fieldset and is identical to today. One tap on a chip switches to the count (`GET /recettes/{id}/ingredients/saisie`, no write).
- Count mode: the same count stepper and result line; submit `button` « Ajouter » (add) or « Enregistrer » (edit, inside the item's `<details>`, same `hx-patch`) full width at 360 px, 48 px high.
- The ingredient list row reads « 2 × un œuf · 100 g · 140 kcal » (`recipe.item_line`: `{quantity} · {energy}`), count 1 « un œuf · 50 g · 70 kcal », grams « 100 g · 140 kcal ».
- Edit opens with the stored mode (portion + count, or grams). Focus ids kept: `ingredient-{id}-modifier`, `resultat-{id}-formulaire`; after a swap re-render the tapped stepper button or chip keeps focus by stable id (`autofocus`, as the day form).

### States

| State | Display |
|---|---|
| Loading | htmx request: the form's `hx-disabled-elt` disables the confirm button during a stepper re-render (as today); status slot first in every form. No spinner |
| Empty | Food without live portions: no « Portion » fieldset, no count field; grams only. A removed-only food: same, the stored removed portion still appears on edit of its own entry |
| Success | Day log: row updated, announcement as today (« Ajouté : … », text uses the new quantity text). Recipe: nutrients out of band, announcement as today |
| Count empty, « 0 », « -1 », > 50 | `200`, form re-rendered, typed text kept, `aria-invalid`, message under the count field (`{prefix}-nombre`), field focused. Message `portion_count_range` |
| Not a number (« deux ») | `not_a_number.count` under the count field |
| More than two decimals (« 0,125 ») | `too_many_decimals.count` |
| Grams round to 0 (1 g portion × 0,25) | `must_be_positive.count` |
| Result above the cap | `entry_too_large` (5 000 g) or `ingredient_too_large` (20 000 g), under the count field |
| Count sent without a portion, or grams and count together | Cannot happen from the form; a forged body gets `portion_required` / `quantity_both` in the form's general slot |
| Portion removed, count changed | `portion_unavailable` under the count field |
| Portion of another food | 404, as today |
| Network or server error | the request-error script writes the slot message; the form keeps its values |

### Keyboard and focus order

Heading, portion fieldset (arrow keys between radios; a change triggers the re-render), count `−`, count input, count `+`, precision chips, meal (edit), confirm, remove or back. The re-render of a stepper tap keeps focus on the same stepper button (stable id). After a refusal, focus on the first invalid field. Targets: stepper buttons and chips at least 48 px (existing `.stepper__button`, `.chip`). Contrast and focus ring from existing tokens. Every field has a visible label; the hint and error are tied by `aria-describedby` (`described`).

### Strings (`web/locales/fr.json`, additive except `recipe.item_line`)

| Key | Text |
|---|---|
| `food_log.count_label` | Nombre de portions |
| `food_log.count_hint` | Par ex. 2 ou 1,5. |
| `food_log.count_result` | Soit {grams}. |
| `food_log.counted_text` | {count} × {portion} · {grams} |
| `food_log.portion_removed` | supprimée |
| `recipe.item_line` (renamed placeholder) | {quantity} · {energy} |
| `catalog.error.portion_count_range` | Indiquez un nombre de portions supérieur à 0 et de {max} au plus. |
| `catalog.error.portion_required` | Choisissez une portion pour compter. |
| `catalog.error.not_a_number.count` | Nombre attendu, par ex. 2 ou 1,5. |
| `catalog.error.too_many_decimals.count` | Deux décimales au plus, par ex. 1,25. |
| `catalog.error.must_be_positive.count` | Ce nombre de portions pèse moins de 1 g. |

This replaces the wording of `portion_count_range` in §5 (« entre 0 et {max} (0 exclu) »). Reused: `food_log.portion_legend`, `food_log.by_weight`, `food_log.chip_text`, `food_log.grams_label`, `recipe.grams_label`, `session.step_up|down`, `catalog.error.quantity_both`, `entry_too_large`, `ingredient_too_large`, `portion_unavailable`. The error field id is `count`, so the per-field keys above apply (`form_errors` looks up `<code>.<field>`). `{max}` is passed as the int 50 and `{grams}` through `show.value("grams", …)`.

### Style changes

- `components.css`: `.entry-form__result` renamed `.quantity__result` (shared by the day and recipe forms; muted, `margin-top` token, no new token); the `.stepper*` rules stay where they are.
- `recipes.css`: `.ingredient-form__line` stays for the grams input; in count mode the stepper takes its own row and the submit button goes below at 360 px, beside from 40rem. Tokens only.
- No other CSS, no JS.

### Checks the reviewer will run

360 and 1280 px: no horizontal scroll; stepper buttons ≥ 48 px; the chip path still logs one portion in two taps and the row reads « un bol · 200 g »; at 360 px choose « un bol », tap `+` twice, save: « 2 × un bol · 400 g »; refusal messages tied to the count field.
