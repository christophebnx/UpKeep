# N4 — Nutrition goals, plans and exclusions (design note)

Status: APPROVED FOR AUTONOMOUS MODE. Implements roadmap N4 and brief §4.4 (« Goals and plans », « Exclusions »), §4.6 (daily view: target, eaten, remaining) and §5 (`nutrition_plan`, `food_exclusion`). New decisions D-150 to D-154 (written in `docs/decisions.md`). D-151 partly supersedes D-103 for the nutrition family only. Release 2.0.0 is not released, so no released data format changes. No row is deleted or rewritten. The question is reversible, so under brief §10 it is a « default, to confirm », not a stop. No other decision is superseded. The export gains two tables, announced by `schema_revision` (D-072), as N1 and N3 did.

**Defaults to confirm** (reversible; the main session lists them under user validations in `docs/progress.md`):
1. **The plan's targets are the nutrition goals** (D-151). From N4 on, no standalone nutrition goal is created on `/objectifs`. The « Nutrition » family of « Objectifs » shows the plan active today and links to it. Nutrition `goal` rows created since C1 (development databases only) are kept as they are: listed, editable, closable and deletable, with no new creation.
2. **Fixed role per nutrient** (D-150, D-152):
   - energy, protein, carbohydrate and fat are **targets**, judged neutrally: « restant » or « dépassé de »;
   - sugars, saturated fat and salt are **caps** (« restant » / over cap);
   - fibre is a **minimum** (« manque » / reached).
   The user picks no comparator.
3. **Successor plan** (D-150): a new plan that starts after the start of an open-ended plan ends that plan the day before, in the same transaction, and the form says so. Every other overlap is refused.
4. **Plausible ranges of nutrition targets** (D-152, the D-114 pattern):
   - energy 500–10 000 kcal;
   - every other nutrient 0,1–1 000 g (100–1 000 000 mg).
   C1 nutrition goal targets get the same ranges through `metrics.check_value`.
5. **Plan edits re-judge past days** (D-150, like D-141). A plan is not versioned. To change targets from a given date, the user creates a successor plan.
6. **Term matching of exclusions** (D-153):
   - each word of the term is a prefix of consecutive words of the food's name or of one of its aliases, after `text.normalise`, so « porc » matches « Côte de porc » and « porcs »;
   - a recipe is also matched through its live ingredients;
   - a false warning is cheaper than a missed refused food.
7. **Kinds** (D-153): `refused` outranks `limited`. « Limité » carries no quantity in 2.0; it is a softer warning.
8. **Navigation**: no new top-level link. `/plans` is reached from the day view's plan panel and from the « Nutrition » family of « Objectifs ». `/exclusions` is reached from the plans page and from the day view's warning. The ui-designer may decide otherwise and records it in `docs/ui-spec.md`.

## Context

Request: let the user set a nutrition plan over a period (base kcal, macro targets, caps on sugar, saturated fat and salt, a fibre minimum). That plan is the user's nutrition goals. The user can also declare refused or limited foods. The day view then shows target versus eaten per nutrient (remaining, over cap, under minimum) and warns when an excluded food is logged or about to be logged, without blocking it.

Acceptance criteria (roadmap N4, given by the main session):
- A plan of 2 200 kcal with a sugar cap of 50 g shows « restant », and an over-cap state when the cap is exceeded.
- Two plans cannot overlap. A past day is judged against the plan active on that day.
- Logging a refused food shows a warning but is not blocked.

Current state (after N3, schema head `0005`):
- C1 `goal` table, `domain/goals`, `services/goals` (`active_goals`), `/objectifs`. The nutrition metrics `nutrition.<nutrient>` exist in `domain/metrics` (kinds `ENERGY` in kcal, `NUTRIENT` in mg) with no `value_range`.
- N1 `domain/foods.Nutrients` (one `int | None` per `metrics.NUTRIENTS` key), `Amounts(values, incomplete)`, `nutrient_kind`, and the mapper `storage/foods.nutrients_of` / `nutrient_values`. `storage/schema.nutrient_columns()` holds one nullable integer column per nutrient with `CHECK >= 0`.
- N3 `services/food_log.day` → `DayView.totals: Amounts`, `day_totals(first, last)`, `add_entries`, `recent_foods` / `search_foods` → `LoggableFood`, `entry_form` → `EntryFormView`, and `web/routes/food_log.day_panels(request, view)`, which returns `[DayPanel("food_log_totals.html")]`. Writes answer `food_log_changed.html` with the panels out of band.
- Reusable helpers:
  - `domain/catalog`: `unit_input`, `choice_input`, `text_input`, `raise_if`;
  - `domain/timestamps.parse_day`, `domain/text.normalise`;
  - `services/foods.search`, `storage/foods.search_candidates`, `storage/positions`;
  - `web/forms`: `form_errors`, `row_id`, `select_id`;
  - `web/display`: `Display.metric_value`, `nutrient`, `amount`, `local_date`, `comparator`;
  - the templates `confirm_delete.html`, `_form_status.html`, `_fields.html`;
  - `FoodBody` built with `create_model` in `web/routes/foods` (one string per nutrient).

## Chosen design

### 1. What « nutrition goals bound to the plan » means (D-151)

**The plan's targets are the nutrition goals.** A plan stores, for its period, one value per nutrient with a fixed role. There is no second place where a daily nutrition target lives.

Options weighed (see « Rejected options »):
- standalone C1 nutrition goals next to plans would give two sources of truth (a 2 200 kcal goal and a 2 300 kcal plan);
- plan targets stored as `goal` rows with a `nutrition_plan_id` would reuse the comparator machinery, but the goal fields `status`, `deadline` and `name` mean nothing per target, and every goal page would need a special case.

Concretely:
- `domain/goals.check_creatable(metric)` refuses a metric of the `nutrition` family with `CatalogError([Problem("metric_key", "nutrition_in_plan")])`. `services/goals.new_form` and `create` call it. `update`, `set_status` and `delete` are unchanged, so legacy nutrition goals stay manageable.
- `/objectifs/nouveau` (chooser): the « Nutrition » family shows a link to `/plans` instead of metric rows. A `?metrique=nutrition.*` request answers the chooser.
- `/objectifs`: the « Nutrition » family shows the plan active today (name, period, targets as `Display.plan_target`: « 2 200 kcal », « ≤ 50 g », « ≥ 30 g ») with a link to it. With no active plan, it shows a link to create one. Legacy nutrition goals, if any, are listed under it as before.
- The metric catalogue is unchanged: `nutrition.<key>` stays the definition of each target's kind, label and range. The plan reuses it through `metrics.get(f"nutrition.{key}")`.
- G1 reads nutrition goals as plans: adherence over a range is `nutrition_plans.plans_between` + `food_log.day_totals` + `domain/nutrition_plans.judge`.

### 2. Data model (revision `0006_nutrition_plans.py`, `down_revision = "0005"`; D-150, D-153)

The migration writes literal lists and imports neither `schema` nor `domain`. SQL is Postgres-compatible. Both tables are root tables with `user_id`.

**`nutrition_plan`**

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | Integer PK | | |
| `user_id` | Integer | no | `ix_nutrition_plan_user_id` |
| `name` | Text | yes | optional, 1–60 (`text_input`); otherwise the title is generated from the period |
| `start_date` | Text | no | local `YYYY-MM-DD` (D-065), included |
| `end_date` | Text | yes | included; `NULL` = open-ended. `CHECK end_date IS NULL OR end_date >= start_date` (`period`; ISO text compares as dates) |
| `energy`, `protein`, `carbohydrate`, `sugars`, `fat`, `saturated_fat`, `fibre`, `salt` | Integer | yes | `storage/schema.nutrient_columns(positive=True)`: canonical units (kcal, mg), `CHECK <key> > 0`. `NULL` = no target for that nutrient |
| `created_at` | Text | no | UTC (`domain/timestamps`) |
| `deleted_at` | Text | yes | soft delete (invariant 8) |

Plus `CHECK energy IS NOT NULL` (`energy_required`): the base kcal is required, because E1's daily target builds on it (D-087).

The role of each column is fixed in code (`domain/nutrition_plans.ROLES`). It is not stored, so the role is not a second fact.

Non-overlap cannot be expressed as a portable `CHECK`. It is checked by the domain inside the writing transaction (single user, `BEGIN IMMEDIATE`: no race).

`storage/schema.nutrient_columns` gains a keyword: `nutrient_columns(*, positive: bool = False)`. With `positive=True` the check is `> 0` instead of `>= 0`. The constraint names stay `<key>`, prefixed by the table through the naming convention. `food` is unchanged (default False).

**`food_exclusion`**

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | Integer PK | | |
| `user_id` | Integer | no | `ix_food_exclusion_user_id` |
| `food_id` | Integer FK `food.id` | yes | a food or a recipe (D-140) |
| `term` | Text | yes | free term as typed, 1–60 |
| `kind` | Text | no | `CHECK kind IN ('refused', 'limited')` (`vocabulary.EXCLUSION_KINDS`) |
| `created_at` | Text | no | UTC |
| `deleted_at` | Text | yes | soft delete |

Plus `_exactly_one("food_id", "term", "target")`, which means one of the two and never both.

Uniqueness among live exclusions (one per food, one per normalised term) is a domain check, `exclusion_taken`. There is no partial index, as in D-122.

The normalised term is computed on read. It is not stored, as D-056 does for food names, and N1 search already normalises on every read.

What an exclusion targets (food or term) is fixed after creation; only `kind` changes. To change the target, the user removes the exclusion and adds another.

### 3. Domain

**`domain/vocabulary`** (extended): `EXCLUSION_KINDS = ("refused", "limited")`. `PLAN_ROLES = ("target", "cap", "minimum")` is not a column, so it lives in `nutrition_plans`.

**`domain/metrics`** (extended, D-152): every nutrition metric gets a `value_range`:
- energy `(500, 10_000)` kcal;
- every other nutrient `(100, 1_000_000)` mg.

`check_value` then raises `out_of_range_energy` / `out_of_range_nutrient` with `min` / `max` display numbers, as D-114 does for body metrics. New `fr.json` keys go under `catalog.error.*`. This changes C1 nutrition goal targets the same way, which is intended: a 22 000 kcal typo is refused everywhere.

**`domain/goals`** (extended): `check_creatable(metric)`, with code `nutrition_in_plan` (§1).

**`domain/nutrition_plans.py`** (new; refusals are `catalog.CatalogError`):
- `TARGET`, `CAP`, `MINIMUM`, and `ROLES: Mapping[str, str]`:
  - `energy`, `protein`, `carbohydrate`, `fat` → `TARGET`;
  - `sugars`, `saturated_fat`, `salt` → `CAP`;
  - `fibre` → `MINIMUM`.

  A test checks that its keys equal `metrics.NUTRIENTS`. `ROLE_COMPARATOR` (`CAP` → `at_most`, `MINIMUM` → `at_least`, `TARGET` → None) serves only the target text.
- `NAME_MAX = 60`.
- `PlanDraft(name, start: date, end: date | None, targets: foods.Nutrients)`.
- `plan_draft(raw_name, raw_start, raw_end, raw_targets: Mapping[str, str | None]) -> PlanDraft`:
  - name through `text_input` (optional);
  - start: `required`, `bad_date` (through `parse_day`). A future start is allowed (plan ahead), and so is a past one (back-fill);
  - end: optional, `bad_date`, `end_before_start`;
  - each target through `catalog.unit_input(problems, key, foods.nutrient_kind(key), raw, required=(key == "energy"))`, then `metrics.check_value(metrics.get("nutrition." + key), value)`, so errors land on the field `key`.

  Every problem is reported at once.
- `Period(id: int, start: date, end: date | None)` with `covers(day)`.
- `overlapping(start, end, others: Iterable[Period]) -> list[Period]`: periods sharing at least one day (an open end is infinite).
- `to_close(start, end, others) -> Period | None`, the creation rule (default 3):
  - no overlap → None;
  - exactly one overlap that is open-ended and starts strictly before `start` → that period, to be ended at `start - 1 day`;
  - otherwise `CatalogError([Problem("start", "plan_overlap")])`.
- `check_no_overlap(start, end, others)`, the edit rule: any overlap raises `plan_overlap` (no automatic closing on an edit).
- `plan_on[T: PeriodLike](plans: Iterable[T], day: date) -> T | None`: the plan covering `day`. At most one exists, by the invariant above.
- `Judgement(key, role, target, eaten, state, amount, partial)`:
  - `amount` is always ≥ 0: the remaining, missing or excess quantity in the canonical unit;
  - `partial` = the key is in `Amounts.incomplete`.
- States:
  - `TARGET`: `remaining` (eaten ≤ target, amount = target − eaten) or `exceeded` (eaten > target, amount = eaten − target);
  - `CAP`: `under_cap` (eaten ≤ cap, amount = cap − eaten) or `over_cap` (eaten > cap, amount = eaten − cap);
  - `MINIMUM`: `below_minimum` (eaten < minimum, amount = minimum − eaten) or `minimum_met` (amount = eaten − minimum).

  « Eaten » is the known sum. A `partial` value can only rise, so `over_cap` and `exceeded` stay certain, while `remaining`, `under_cap` and `below_minimum` are shown with « partiel ».
- `judge(targets: Nutrients, eaten: Amounts, *, energy: int | None = None) -> tuple[Judgement, ...]`:
  - one judgement per nutrient that has a target, in `NUTRIENTS` order;
  - `energy`, when given, replaces `targets.energy`. **E1's extension point (D-087):** E1 passes `plan.energy + net exercise kcal` and N4 passes nothing. There is no second judging function.

**`domain/exclusions.py`** (new):
- `TERM_MAX = 60`.
- `ExclusionDraft(food_id: int | None, term: str | None, kind: str)`.
- `exclusion_draft(food_id, raw_term, raw_kind, *, taken_food_ids, taken_terms) -> ExclusionDraft`:
  - `kind` through `choice_input` over `EXCLUSION_KINDS`;
  - the term through `text_input` (1–60);
  - `exclusion_target_required` (neither given) or `exclusion_target_both`;
  - `exclusion_taken` (the food id is already excluded, or `text.normalise(term)` is among the `taken_terms` normalised).
- `term_matches(term: str, label: str) -> bool` (default 6): the term's `normalise` tokens must be prefixes of consecutive tokens of the label's `normalise` tokens. The term « pain de mie » matches « Pain de mie complet »; the term « porc » matches « Rôti de porc » and « porcs »; « ail » matches « Ail » and « ailes de poulet », a false positive that is accepted.
- `Exclusion(id, food_id, term, kind)`.
- `Labelled(food_id, labels: tuple[str, ...])`: a food's name and aliases.
- `Match(kind, exclusion_id, via: str | None)`:
  - `via` is None for a direct match;
  - otherwise it is the ingredient's name (« contient : Lardons »).
- `match(exclusions, food: Labelled, ingredients: Sequence[Labelled] = ()) -> Match | None`:
  - a food-id exclusion matches the food or an ingredient by id;
  - a term exclusion matches any label of the food or of an ingredient;
  - `refused` wins over `limited`, then a direct match over an ingredient match, then the lowest id.

### 4. Storage

**`storage/schema`**: the two tables above; `nutrient_columns(*, positive=False)`.

**`storage/nutrition_plans.py`** (new; no rule):
- `insert(user_id, draft, created_at)` and `update(plan_id, draft)`, using `foods.nutrient_values` for the eight columns (the one `Nutrients` → row mapping);
- `set_end(plan_id, end)`;
- `get(user_id, plan_id)` (live);
- `list_live(user_id)` (by `start_date` descending);
- `periods(user_id, *, except_id=None)` (live; id, start, end);
- `between(user_id, first, last)` (live plans that overlap the range, for G1 and the day panel);
- `soft_delete(plan_id, now)`.

Rows map to `Nutrients` through `storage/foods.nutrients_of(row)`; no second mapper.

**`storage/exclusions.py`** (new; no rule): `insert`, `get` (live, of the user), `set_kind`, `soft_delete`, `live(user_id)` (with the food's name, `archived_at` and `is_recipe` by outer join, ordered by kind then label).

**`storage/foods`** (extended): `labels_of(connection, user_id, food_ids) -> dict[int, tuple[str, ...]]`, the name then the aliases, archived foods included, in one query. It is the reader `search_candidates` already contains, restricted to ids; the developer factors out the shared select instead of copying it.

**`storage/recipes`** (extended): `ingredient_ids(connection, recipe_food_ids) -> dict[int, list[int]]`, the live ingredient food ids of each recipe in one query.

### 5. Services (one transaction each; `user_id`, `today`, `now` passed in)

**`services/nutrition_plans.py`** (new):
- `PlanForm`: raw name, start, end, and `targets: Mapping[str, str | None]`.
- `PlanView`: id, name, start, end, `targets: Nutrients`, `is_current(today)`; plus `period: Period`.
- `PlansPage`: `current`, `upcoming`, `past` (each a tuple of `PlanView`).
- `plans_page(engine, user_id, today) -> PlansPage`.
- `new_form(engine, user_id, today) -> PlanFormView`:
  - prefilled with the targets of the plan active today, or the latest one, with start = today;
  - the open-ended plan the new one would close, if any, so the form can say « Le plan en cours se terminera le … ».
- `create(engine, user_id, form, now) -> int`: `plan_draft`, then `to_close` against `storage.periods`, then `set_end` on the closed plan (if any) and `insert`, in one transaction.
- `get(engine, user_id, plan_id) -> PlanView`.
- `update(engine, user_id, plan_id, form) -> PlanView`: `check_no_overlap` with `except_id`. Past days are re-judged (default 5).
- `delete(engine, user_id, plan_id, now)`: soft delete.
- `active_on(engine, user_id, day) -> PlanView | None`: for `/objectifs` and the day panel.
- `plans_between(connection, user_id, first, last) -> list[PlanView]`: connection-level, used by G1 together with `domain.plan_on`.
- `day_plan(engine, user_id, local_date, eaten: Amounts) -> DayPlanView(plan: PlanView | None, judgements: tuple[Judgement, ...])`:
  - one read of the plan covering `local_date`, then `judge(plan.targets, eaten)`;
  - `eaten` is `DayView.totals`, so the day's entries are not read again;
  - E1 will call `judge` with `energy=` itself, or extend `day_plan` with an `energy` argument.

**`services/exclusions.py`** (new):
- `ExclusionForm(food_id: int | None, term, kind)`.
- `ExclusionView`: id, food id, food name, archived, `is_recipe`, term, kind.
- `list_exclusions(engine, user_id)`.
- `create(engine, user_id, form, now) -> int`: the food must be the user's (`NotFoundError` otherwise). An archived food may be excluded. Taken ids and terms are read from `storage.live`.
- `set_kind(engine, user_id, exclusion_id, raw_kind)`.
- `delete(engine, user_id, exclusion_id, now)`: soft delete.
- `search_foods(engine, user_id, query)`: `services/foods.search`, recipes included.
- `matches(connection, user_id, food_ids) -> dict[int, Match]`: connection-level, and **the one place that tells whether a food is excluded**:
  1. read the live exclusions (none → `{}`, one query);
  2. read `storage/recipes.ingredient_ids(food_ids)`;
  3. read `storage/foods.labels_of` for the foods and their ingredients;
  4. call `domain.exclusions.match` per food.

  At most four queries, whatever the number of ids.

**`services/food_log`** (extended, additive fields with default `None`, set last):
- `EntryView.exclusion: Match | None`, set in `_entry_views` through `exclusions.matches` (one more call per day read);
- `LoggableFood.exclusion`, set in `_loggable` (recent foods and search results);
- `EntryFormView.exclusion`, set in `entry_form`.

`add_entries` is **not** changed. A refused food is logged like any other: not blocked (criterion 3). A1 gets the warnings for its drafts from `exclusions.matches` too.

`day_totals` is not changed: exclusions are not needed for a range.

**`services/goals`** (extended): `new_form` and `create` call `goals.check_creatable` (§1).

### 6. Web (French paths, English functions)

Every write is JSON through `json-enc`. A refusal re-renders its fragment with `200` (D-050); a failure shows the D-053 slot. Ids go through `RowId` / `row_id`; dates through `parse_day`.

**Day view** (`web/routes/food_log.day_panels`, extended without touching `food_log_day.html`):
- it appends `DayPanel("food_log_plan.html", {"plan": nutrition_plans.day_plan(engine, user, view.date, view.totals)})` after the totals panel;
- the panel is re-rendered out of band after every add, edit and delete, like the totals, through the existing `panels` loop in `food_log_changed.html`.

Content, laid out by the ui-designer:
- with a plan:
  - the plan's name or period, linking to `/plans/{id}`;
  - one row per judged nutrient: label, eaten / target (« 1 640 / 2 200 kcal »), and the state text with its amount: « restant 560 kcal », « dépassé de 120 kcal », « 12 g sous le plafond », « plafond dépassé de 8 g », « manque 10 g », « minimum atteint »;
  - « partiel » when the value is partial;
  - the over-cap state uses the warning tone (token only); `exceeded` stays neutral;
- without a plan: « Aucun plan pour ce jour » and a link « Définir un plan » → `/plans/nouveau`.

A past or future day shows the plan that covers it (criterion 2).

**Exclusion warnings in the day view** (templates of N3, extended):
- `food_log_meal.html`: an entry row whose `exclusion` is set carries a tag « Refusé » / « À limiter » and, when `via` is set, « contient : {ingredient} » in its muted line.
- `food_log_results.html` (recent foods and search) and `food_log_entry_form.html` show the same tag before logging, so the warning is visible **when adding**.
- `add_entry` (`POST /nutrition/{date}/entrees`): when the new entry's `exclusion` is set, the `#annonce` text gets the warning suffix (`food_log.added_excluded.<kind>`, for example « Ajouté : … Attention : aliment refusé. »). The tagged row shows in the section. The status code and the write are unchanged.

**Plans** — `web/routes/nutrition_plans.py`:

| Method, path | Function | Answer |
|---|---|---|
| `GET /plans` | `plans_page` | `plans.html`: current, upcoming, past plans; primary « Nouveau plan »; a link to `/exclusions` |
| `GET /plans/nouveau` | `new_plan` | `plan_new.html` with `plan_form.html`, prefilled (`new_form`), with the « closes the current plan » note when it applies |
| `POST /plans` | `create_plan` | body `{name?, start, end?, energy, protein?, carbohydrate?, sugars?, fat?, saturated_fat?, fibre?, salt?}` (built with `create_model` from `metrics.NUTRIENTS`, like `FoodBody`). Success: `HX-Redirect: /plans/{id}`; refusal: form `200`, messages by field (`plan_overlap` on start) |
| `GET` / `PATCH /plans/{id}` | `plan_page` / `update_plan` | `plan.html`: period and targets (form in edit mode); saved → slot « Modifications enregistrées. » |
| `GET /plans/{id}/suppression` (`?annuler=1`) | `confirm_delete_plan` | the `confirm_delete.html` pattern |
| `DELETE /plans/{id}` | `delete_plan` | soft; `HX-Redirect: /plans?supprime=1` |

The `/plans` prefix does not collide with `/nutrition/{date}`. `nutrient_body` (the `create_model` helper) is shared with `routes/foods`: the developer moves it to `web/forms` rather than copying it.

**Exclusions** — `web/routes/exclusions.py`:

| Method, path | Function | Answer |
|---|---|---|
| `GET /exclusions` | `exclusions_page` | `exclusions.html`: refused then limited, each row with its food (« Archivé » / « Recette » tags) or term, a kind switch and « Retirer »; below, the add form: a food search (`hx-get /exclusions/recherche?q=`), a free-term field and the kind choice |
| `GET /exclusions/recherche?q=` | `search_foods` | `exclusion_results.html`: each result a form posting `{food_id, kind}` |
| `POST /exclusions` | `create_exclusion` | body `{food_id?, term?, kind}` → the list fragment `exclusions_list.html` + `#annonce`; refusal `200` |
| `PATCH /exclusions/{id}` | `update_exclusion` | `{kind}` → the list fragment |
| `DELETE /exclusions/{id}` | `delete_exclusion` | soft → the list fragment, announced. No confirmation: reversible by adding it again |

**Goals** (`web/routes/goals`): the chooser's « Nutrition » family links to `/plans`. `/objectifs` renders the current plan in the nutrition section (`nutrition_plans.active_on(today)`).

**Display** (`web/display.Display`, extended):
- `plan_target(key, value)`: « 2 200 kcal », « ≤ 50 g », « ≥ 30 g », through `metric_value` and `comparator` of `ROLE_COMPARATOR`;
- `plan_period(start, end)`: « du 01/01/2027 au 31/03/2027 », « depuis le 01/01/2027 »;
- `plan_title(plan)`: the name, else the period;
- `judgement(j)`: the state text with its amount, through `metric_value`;
- `exclusion_kind(key)`, and `exclusion_tag(match)` (with « contient : … »).

**Strings**: new keys in `locales/fr.json`, all additive:
- the prefixes `plan.*`, `plans.*`, `exclusion.*`, `exclusions.*`, `judgement.<state>`, `exclusion_kind.<key>`, `food_log.added_excluded.<kind>`, `goals.nutrition_plan*`;
- errors `catalog.error.`: `plan_overlap`, `end_before_start`, `nutrition_in_plan`, `exclusion_target_required`, `exclusion_target_both`, `exclusion_taken`, `out_of_range_energy`, `out_of_range_nutrient`.

No existing string changes.

### 7. Export, backup, restore

- **Export** needs no code. `nutrition_plan` and `food_exclusion` are exported in JSON and CSV through `storage/export.exported_columns`. `format_version` stays 1; `schema_revision` announces the tables (D-072).
- `tests/support/populated.py` gains:
  - a closed plan and an open-ended plan with every target;
  - a soft-deleted plan;
  - a food exclusion (refused), a term exclusion (limited) and a soft-deleted exclusion.
- **Backup / restore**: unchanged. The extra test revision is already derived from the head (N3). Tests that pin the head move from `0005` to `0006`; the developer greps for `"0005"` in `tests/`, as N3 listed.

### 8. Error handling

- Refused input: the form is re-rendered `200` with a message per field and the first invalid field focused. Nothing is written; the successor close and the insert share one transaction.
- `plan_overlap` sits under the start field. The plans page lists every plan's period, so the conflict is visible.
- An unknown, foreign or soft-deleted plan or exclusion, or a forged `food_id`, gives a 404 (`NotFoundError`).
- An exclusion of an archived food is kept and shown with « Archivé ». It still matches past entries of that food.
- A day with no plan has no judgement. A plan with only energy shows one row.
- An exclusion never blocks a write: `add_entries`, A1 and the recipe editor are not changed.

### Reused (responsibility map) and new rows

Reused:
- `domain/foods.Nutrients`, `Amounts`, `nutrient_kind`;
- `domain/metrics` (`get`, `check_value`, `NUTRIENTS`);
- `domain/catalog` validators;
- `domain/timestamps.parse_day`, `domain/text.normalise`;
- `storage/foods.nutrients_of` / `nutrient_values`, `storage/schema.nutrient_columns`;
- `services/foods.search`;
- `services/food_log.day` (its `totals`), `day_totals`, `web/routes/food_log.day_panels`;
- `Display.metric_value` / `comparator` / `amount`, `confirm_delete.html`, `_form_status.html`, `_fields.html`.

New map rows:

| Responsibility | Implementation |
|---|---|
| Nutrition plan rules: draft, roles per nutrient, non-overlap and successor close, plan of a day, judging a day's amounts against targets (energy target as a parameter for E1) | `domain/nutrition_plans` (`plan_draft`, `ROLES`, `to_close`, `check_no_overlap`, `plan_on`, `judge`) |
| Food exclusion rules: draft, term matching, match of a food and its ingredients | `domain/exclusions` (`exclusion_draft`, `term_matches`, `match`) |
| Nutrition plan queries | `storage/nutrition_plans` |
| Food exclusion queries | `storage/exclusions` |
| Names and aliases of given foods; live ingredient ids of recipes | `storage/foods.labels_of`, `storage/recipes.ingredient_ids` |
| Nutrition plan operations; the plan of a day judged; plans over a range (G1) | `services/nutrition_plans` (`day_plan`, `active_on`, `plans_between`) |
| Whether foods are excluded (the one reader) | `services/exclusions.matches` |
| Plan and exclusion routes | `web/routes/nutrition_plans`, `web/routes/exclusions` |
| Plan target, period, title; judgement and exclusion texts | `web/display.Display.plan_target`, `plan_period`, `plan_title`, `judgement`, `exclusion_tag` |
| Pydantic body with one string per nutrient | `web/forms.nutrient_body` (moved from `routes/foods`) |

Changed rows:
- « Nutrient columns of a table » adds « (`positive=` for plan targets) ».
- The goal rules row adds « `check_creatable`: nutrition goals are plans, D-151 ».

## Rejected options

- **Standalone C1 nutrition goals next to plans**: two sources of truth for the daily target, and G1 would have to choose which one counts.
- **Plan targets as `goal` rows with a `nutrition_plan_id`** (the C1 note's example):
  - `status`, `deadline` and `name` per target are meaningless;
  - the goal pages, status and delete would need plan special cases;
  - the user would choose a comparator per target although the roadmap fixes the roles (targets, caps, a minimum).
- **A `nutrition_plan_target` row table** (key, comparator, value): N1 already rejected it for foods (D-120) for the same reasons: a pivot per read and no per-key check. The nutrient columns and `Nutrients` are reused as they are.
- **A comparator per target chosen by the user**: more form and more states for no stated need. The roles come from the roadmap's wording.
- **Overlap refused with no successor rule**: changing a plan would then always take two edits (end the old plan, then create). The successor close is the common case, explicit on the form and reversible.
- **Plan versions, or freezing past judgements**: stored derived values or copies (invariant 9). A successor plan keeps the past when wanted, as D-141 does for recipes.
- **A database exclusion constraint on periods**: not portable (a Postgres `EXCLUDE` has no SQLite equivalent).
- **Blocking a refused food**: the roadmap says warn, not block. A1 and back-filling must stay possible.
- **Exact whole-word term matching**: « porc » would miss « porcs ». For a refused food a missed match is worse than a false warning.
- **A stored normalised term**: D-056 normalises on read. A single user has few exclusions.
- **Exclusion checks inside `add_entries`**: it would mix a warning into the commit path. The views carry it instead, and the write stays unchanged.
- **Daily target stored per day**: invariant 9. E1 computes it.

## Impacts

- **Decisions** (written in `docs/decisions.md`):
  - D-150: `nutrition_plan` table and rules;
  - D-151: plan targets are the nutrition goals (supersedes D-103 for the nutrition family; default, to confirm);
  - D-152: judging a day (roles, states, partial, the `energy` parameter for E1, the plan of the day; nutrition target ranges, default, to confirm);
  - D-153: exclusions;
  - D-154: pages, routes, the day panel, revision `0006`.
- **Migration** `0006_nutrition_plans.py` creates both tables and their indexes; the downgrade drops them. The head becomes `0006`.
- **Docs**:
  - `docs/architecture.md`: a « Nutrition plans and exclusions » flow line and the map rows above;
  - package `CLAUDE.md` of `domain`, `storage`, `services` and `web`;
  - `docs/ui-spec.md` (ui-designer, « N4 — »);
  - `CHANGELOG.md`.
- **Compatibility**:
  - `EntryView`, `LoggableFood` and `EntryFormView` gain defaulted fields;
  - `nutrient_columns` gains a keyword with a default;
  - nutrition goals get ranges, so an existing development row outside them stays stored and is refused only if edited (the D-114 rule).
- **Layering**: no new package.

## Test plan

| Criterion | Tests |
|---|---|
| A 2 200 kcal plan with a 50 g sugar cap shows « restant », and an over-cap state when exceeded | **Unit** `tests/unit/test_nutrition_plans.py::test_judge_*`: targets energy 2 200, sugars 50 000 mg; eaten energy 1 640, sugars 20 000 → energy `remaining` 560, sugars `under_cap` 30 000; eaten sugars 58 000 → `over_cap` 8 000; energy 2 300 → `exceeded` 100; a partial `over_cap` stays `over_cap` with `partial=True`; `energy=2 750` overrides the plan's 2 200 (E1 hook); keys without a target are absent. **Integration** `tests/integration/test_n4_done_when.py` (TestClient, paired device, clock fixed): `POST /plans {start: today, energy: "2200", sugars: "50"}`; create a food with 400 kcal and 25 g sugars per 100 g; `POST /nutrition/{today}/entrees` 100 g → the answer's out-of-band plan panel shows « 400 / 2 200 kcal » and the « restant » text with 1 800 kcal, and sugars under the cap with 25 g left; add 200 g more → sugars show the over-cap text (« plafond dépassé de 25 g ») and its state class. Same through `GET /nutrition/{today}` |
| Two plans cannot overlap; a past day is judged against the plan active that day | **Unit**: `to_close`: no overlap → None; inside an open-ended earlier plan → that plan; inside a closed plan, or before an open plan's start, or overlapping two → `plan_overlap`; equal starts → `plan_overlap`; `check_no_overlap` on edit (no auto close); adjacent periods (end D, start D+1) allowed; `plan_on` at both bounds and the open end. **Integration** `test_n4_done_when.py`: plan A from D−30, open; `POST /plans` B from D−10 → A's `end_date` = D−11 in the database, B open; `POST /plans` C from D−20 → `200`, message « plan_overlap », no row; `PATCH` B's start to D−15 → refused; log entries on D−20 and D−5 with different totals; `GET /nutrition/{D−20}` shows A's energy target, `/nutrition/{D−5}` shows B's; a day before A shows « Aucun plan pour ce jour »; soft-deleting B makes D−5 planless and lets a new plan take its period. **Service** `tests/integration/test_nutrition_plans_service.py`: `plans_between` returns A and B for the range, and `plan_on` picks per day |
| Logging a refused food shows a warning but is not blocked | **Unit** `tests/unit/test_exclusions.py`: `term_matches` (prefix tokens, accents and case through `normalise`, multi-word contiguous, no match across non-consecutive tokens); `match` by food id, by alias, through an ingredient (`via` set), refused over limited, direct over ingredient. **Integration** `test_n4_done_when.py`: `POST /exclusions {food_id: lentils, kind: refused}`; the add panel results (`GET …/recherche?repas=lunch&q=lent`) tag it « Refusé »; `POST /nutrition/{today}/entrees` with its chip → `200`, the entry row exists in the database, the section shows the tag, `#annonce` holds the warning suffix, and the totals and plan panels include it. A term exclusion « porc » (limited) tags a recipe containing « Lardons fumés » (alias « porc fumé »), with « contient : Lardons fumés »; a soft-deleted exclusion tags nothing |

Other tests:
- `tests/unit/test_nutrition_plans.py`:
  - `plan_draft`: valid; energy missing (`required`); `bad_date`; `end_before_start`; a target typed « 50 » g → 50 000 mg; `too_many_decimals`; out of range low and high for energy and a nutrient; name too long; several problems at once;
  - `ROLES` keys equal `metrics.NUTRIENTS`.
- `tests/unit/test_metrics.py` (extended): nutrition ranges and codes. `tests/unit/test_goals.py`: `check_creatable` refuses each nutrition metric and accepts body and performance metrics.
- `tests/unit/test_exclusions.py`: `exclusion_draft` (required, both, taken by id and by normalised term, `invalid_choice`, term too long).
- `tests/integration/test_nutrition_plans_service.py`:
  - create, update, delete (soft, row kept);
  - foreign id → `NotFoundError`;
  - `new_form` prefill and the close note;
  - `day_plan` without a plan;
  - `active_on` at the bounds.
- `tests/integration/test_exclusions_service.py`:
  - create by food (foreign food 404), by term;
  - `set_kind`, delete (soft);
  - `matches` returns `{}` with no exclusion, and is checked in at most four queries on 50 ids (`sqlalchemy` event counter).
- `tests/integration/test_goals_service.py` (extended): `create` / `new_form` of `nutrition.energy` refused; an existing nutrition goal row is still updated, closed and deleted.
- `tests/integration/test_migrations.py`:
  - head `0006`; upgrade from empty equals `create_all`; down to `0005` and back keeps the food log;
  - the database refuses: a plan without energy, a target `0`, `end_date < start_date`, an exclusion with both or neither target, an unknown kind.
- `tests/integration/test_nutrition_plan_routes.py` and `test_exclusion_routes.py`: every route's success and refusal fragments; 404 for unknown, foreign and deleted ids; `/plans` is not caught by `/nutrition/{date}`; JSON-only writes. `test_goal_routes`: the chooser links to `/plans`, and `/objectifs` shows the current plan.
- `tests/integration/test_food_log_routes.py` (extended): the plan panel is out of band after add, edit and delete; the day view without a plan.
- `tests/integration/test_food_log_performance.py`: unchanged thresholds. The simulated year gains one plan per quarter and ten exclusions, so the day view's median under 1 s now includes the plan panel and `matches`.
- Export: the existing « every column » and round-trip tests through the enlarged `populated.py`.
- `tests/e2e/test_nutrition_plans.py`: at 360 and 1280 px, light and dark, no horizontal scroll on `/plans`, the plan form, `/exclusions` and the day view with the plan panel (eight rows) and a tagged entry; targets ≥ 48 px; no inline script or style, no external resource. The web audits (status slot, strings from `fr.json`) cover the new templates.

## Commit plan

Footer `Milestone: N4`; each commit green.

1. `docs(docs): add the N4 design note and decisions D-150 to D-154`.
2. `feat(domain): add nutrition plan and exclusion rules`: `domain/nutrition_plans`, `domain/exclusions`, `vocabulary`, `metrics` ranges, `goals.check_creatable`, unit tests, `domain/CLAUDE.md`.
3. `feat(storage): add nutrition plan and exclusion tables (revision 0006)`: schema, `nutrient_columns(positive=)`, migration, `storage/nutrition_plans`, `storage/exclusions`, `foods.labels_of`, `recipes.ingredient_ids`, head pins, migration tests.
4. `feat(nutrition): add nutrition plans and the day plan panel`: services, routes, templates, display, strings, goals integration, tests.
5. `feat(nutrition): add food exclusions and logging warnings`: services, `food_log` view fields, routes, templates, strings, `populated.py`, tests.
6. `docs(docs): close milestone N4`: `docs/architecture.md`, `CHANGELOG.md`.

## UI design

Mirrored in `docs/ui-spec.md` « N4 — » (exact French strings and `fr.json` keys live there, once). Roadmap N4, brief §4.4 / §4.6 / §8: no approval needed. No new dependency, script, colour, token or breakpoint (40rem, 64rem). One new file, `pages/plans.css`; plan panel and tags go in `pages/food_log.css`. No header link added (default 8 stands): `/plans` is reached from the day view panel and « Objectifs »; `/exclusions` from `/plans` and from the tag's explanation line.

### Tasks and decisions

- **Where am I against my plan?** (phone, between meals): « can I still eat this, how much is left? ». Needs per nutrient: eaten, target, the remaining or excess amount, in one glance; energy first.
- **Be warned, not stopped** (phone): « this food is on my refused list, do I still log it? ». Needs the tag before the tap (results, quantity form), never an extra tap on the frequent path.
- **Set or change a plan** (desktop): « from when, which targets? ». Needs the period, eight targets with their role, and what happens to the current plan.
- **Maintain exclusions** (desktop): add by food or free term, switch refused / limited, remove.

### Day view plan panel (`food_log_plan.html`, `section.panel#jour-plan`, out of band after each write)

```
360 px                               1280 px (right column, under the totals)
+-------------------------------+    +----------------------------+
| Plan du jour             (h2) |    | Plan du jour               |
| Maintien 2027 (link)          |    | Maintien 2027              |
| Énergie    1 640 / 2 200 kcal |    | Énergie 1 640 / 2 200 kcal |
|  Restant : 560 kcal           |    |  Restant : 560 kcal        |
| Protéines     82 / 120 g      |    | …                          |
|  Restant : 38 g               |    | Autres nutriments v        |
| Glucides …  Lipides …         |    |  Sucres  58 / 50 g         |
| Autres nutriments v           |    |  [!] Plafond dépassé : 8 g |
|  Sucres        58 / 50 g      |    | Modifier les plans · Exclusions
|  ! Plafond dépassé : 8 g      |    +----------------------------+
| Plans · Exclusions            |
+-------------------------------+
```

- **Structure.** `h2` « Plan du jour »; under it the plan's title as `a` to `/plans/{id}` (`Display.plan_title`, 48 px target). `ul.plan-rows` of `li.plan-row[data-state]`, one per judged nutrient, `NUTRIENTS` order. Each row: line 1 the label left and « eaten / target » right (`show.nutrient` values, unit once: « 1 640 / 2 200 kcal », tabular, right-aligned); line 2 the state text (`Display.judgement`), muted `--text-sm`, with « partiel » appended when partial. A caps and minimum row writes its role in the target: « 58 / ≤ 50 g », « 12 / ≥ 30 g » (`Display.plan_target`), so the role is read, not guessed.
- **Not colour only.** Every state has its own words (listed in Strings). `over_cap` additionally: a `⚠` glyph before the text (`aria-hidden`), semibold text, a 4 px left border in `--color-danger`, text colour `--color-text` (the red is decoration, contrast of the text unchanged). `exceeded` (energy, macros) stays neutral: no border, no glyph (D-152). `below_minimum` and `minimum_met` are neutral; a minimum not yet reached mid-day is not an alarm.
- **Length.** Up to eight rows exceed the panel contract (about 8 rows on the phone). Energy, protein, carbohydrate, fat show; the others (sugars, saturated fat, fibre, salt) sit in `<details>` « Autres nutriments » (same label as the totals), **open by default when any of them is `over_cap`**, so a broken cap is never hidden. A plan with only energy shows one row and no details.
- **Footer.** One line, two `a.inline-link`: « Gérer les plans » → `/plans`, « Aliments exclus » → `/exclusions`.
- **No plan** (`day_plan.plan is None`): `p.muted` « Aucun plan pour ce jour. » and a `a.button` « Définir un plan » → `/plans/nouveau?debut={date}` (start prefilled with the viewed day; `new_form` accepts it, else today).
- **Past and future days** show the plan covering that day; the title then reads its period, so the user sees which plan judges the day.
- **Out of band.** `#jour-plan` is part of `#jour-panneaux` through `day_panels`; replaced after every add, edit and delete like the totals. No focus change, no announcement of its own (the existing `#annonce` message stands).
- **Style.** `.plan-rows` (no bullets, row gap `--space-3`), `.plan-row` grid label | value, `.plan-row__state` muted `--text-sm`, `.plan-row[data-state="over_cap"]` border-left `--color-danger` and `font-weight: 600`; `.panel` reused.

### Exclusion warnings

- **Tag.** `span.tag.tag--warn` after the name: « Refusé » (`refused`) or « À limiter » (`limited`). `tag--warn` = text colour, 1 px `--color-danger` border (no fill); « À limiter » keeps the plain `.tag` look (softer). When `via` is set, the muted line carries « contient : Lardons fumés ». In an entry summary the tag sits with the other tags; the summary's aria-label (`food_log.entry_aria`) gains the suffix « , aliment refusé » through `food_log.entry_excluded.<kind>`.
- **When adding (results).** The tag shows in `food_log_results.html` next to the name inside `.row__title`; chips are unchanged and still log in one tap (never blocking). Chip `aria-label` gains the suffix « . Aliment refusé » (`food_log.chip_excluded.<kind>`), so a screen reader hears the warning before the tap.
- **When adding (quantity form).** `food_log_entry_form.html` shows, under the `h3`, `p.warning` (`role="note"`, not `alert`: no interruption): « Aliment refusé. Vous pouvez l’ajouter quand même. » / « Aliment à limiter. » + « contient : … » when via, and `a.inline-link` « Voir les exclusions ». « Ajouter » is unchanged.
- **After logging.** `#annonce`: « Ajouté : Lentilles vertes, un bol, 200 g, Déjeuner. Attention : aliment refusé. » (`food_log.added_excluded.refused|limited` appended). The row shows its tag in the section. Status code and write unchanged.

### Plans `/plans` (`plans.html`)

```
360 px                                  1280 px
| Plans                       (h1)|     | Plans                       [Nouveau plan] |
| [Nouveau plan]                  |     | En cours                                   |
| En cours                   (h2) |     |  Maintien 2027  depuis le 01/01/2027  2 200 kcal |
| > Maintien 2027                 |     | À venir ...   Passés ...                   |
|   depuis le 01/01/2027          |     | Aliments exclus (link)                     |
|   2 200 kcal                    |
| À venir / Passés                |
| Aliments exclus                 |
```

- `.page-head` h1 « Plans » + primary « Nouveau plan ». Three `section`s in order « En cours », « À venir », « Passés » (a section with no plan is omitted; « Passés » closed list is not folded). `ul.rows` of `a.row.row--plan` (whole row 48 px): title (name else period), muted period « du 01/01/2027 au 31/03/2027 » / « depuis le 01/01/2027 », energy right (tabular). Phone: title, then muted period and energy on one line, no ellipsis; from 40rem a grid title | period | energy.
- Empty: `.empty` « Aucun plan. » + « Un plan fixe vos cibles par jour : énergie, protéines, plafonds de sucres et de sel, minimum de fibres. » + primary « Nouveau plan ».
- Below the lists `a.inline-link` « Aliments exclus » → `/exclusions`. `?supprime=1`: `p.form-status[data-kind=ok][role=status]` « Plan supprimé. ».

### Plan form (`/plans/nouveau`, `/plans/{id}`; `plan_new.html`, `plan.html`, `plan_form.html`)

- `<form id="plan-formulaire" class="form" hx-post="/plans" (edit: hx-patch) hx-target="this" hx-swap="outerHTML" hx-disabled-elt="#plan-formulaire button">`, slot first. Fields in order: « Nom » `plan-nom` (optional, `maxlength="60"`, hint « Facultatif. Sans nom, la période sert de titre. »); « Début » `plan-debut` (`type="date"`, `required`); « Fin » `plan-fin` (`type="date"`, optional, hint « Laissez vide pour un plan sans fin. »).
- **Successor note** (`p.notice`, `aria-live` not used, plain text rendered by the server): when `new_form` found an open-ended plan to close, « Le plan en cours (depuis le 01/01/2027) se terminera le 31/12/2026. » placed under « Fin ». The hint under « Début » says generally « Un plan en cours sans date de fin se termine la veille du nouveau. ». The rule applies on submit with the typed start, so the note is a preview of the default start.
- `fieldset` « Cibles par jour » (`legend`), one `.field` per nutrient in `NUTRIENTS` order: label « Énergie (kcal) » (required, no « facultatif »), « Protéines (g) », « Glucides (g) », « Lipides (g) », « Sucres (g) », « Acides gras saturés (g) », « Fibres (g) », « Sel (g) »; each `inputmode="decimal"`, hint = its role: « Cible », « Plafond : à ne pas dépasser », « Minimum : à atteindre » (`plan.role.target|cap|minimum`), and « facultatif » via `optional()`. A blank optional target means no target. Order: targets first (energy, protein, carbohydrate, fat), then caps and minimum; the fixed order is the data order, the roles read from the hints. Prefilled from `new_form`. One column; from 40rem two columns for the eight (`.plan-targets` grid), DOM order unchanged.
- Actions: primary « Créer le plan » (create) / « Enregistrer » (edit), « Annuler » → `/plans`. Success: `HX-Redirect: /plans/{id}`; edit saved: slot « Modifications enregistrées. ». Refusal `200`, message under the field (`plan_overlap` under « Début » : « Ces dates chevauchent un autre plan. Terminez-le ou changez les dates. »; `end_before_start` under « Fin »; range errors under the target), first invalid field `autofocus`, typed values kept, `aria-invalid` + `aria-describedby` as `_fields.html`.
- Edit page note (muted): « Modifier ce plan change le jugement des jours déjà passés. Pour changer les cibles à partir d’une date, créez un plan qui commence ce jour-là. » (default 5, D-150).
- **Delete** (`plan.html`, section « Suppression », the `confirm_delete.html` pattern): « Supprimer le plan » → confirm « Supprimer le plan {title} ? Les journées passées ne seront plus jugées. Les aliments saisis restent. » (the plan row is kept, soft). Confirm `button--danger` « Supprimer », « Annuler » (`?annuler=1`). Success → `/plans?supprime=1`. Not a « Clore » button: ending a plan is setting « Fin » in the form.

### Exclusions `/exclusions` (`exclusions.html`, `exclusions_list.html`, `exclusion_results.html`)

```
360 px
| Aliments exclus             (h1)|
| Un aliment refusé ou à limiter  |
| affiche un avertissement ; il   |
| n’est jamais bloqué.            |
| Refusés                    (h2) |
|  Lardons fumés   [À limiter v]  |
|                    [Retirer]    |
| À limiter                  (h2) |
|  « porc » (mot)  [Refusé v] ... |
| Ajouter une exclusion      (h2) |
|  Rechercher un aliment [_____]  |
|  Ou un mot : [________]         |
|  Type (•Refusé)(À limiter)      |
|  [Ajouter le mot]               |
```

- Intro `p.muted`: « Un aliment refusé ou à limiter affiche un avertissement dans le journal. Il n’est jamais bloqué. » Two lists, « Refusés » then « À limiter » (`exclusions_list.html`, `div#exclusions-liste[data-request-scope]`, slot first, `hx-target="#exclusions-liste"`); a list with none shows muted « Aucun. ». Row (`li.field-row`): the food name (tags « Archivé » / « Archivée », « Recette ») or the term as « mot : porc », then `.actions--inline`: kind switch and « Retirer ». The kind switch is a native `<select class="input">` labelled (visually-hidden label) « Type de {target} » with « Refusé » / « À limiter », `hx-patch` on `change` (no button; 48 px); « Retirer » `button` `hx-delete`, `aria-label` « Retirer l’exclusion {target} », no confirmation (reversible by adding again). Writes announce: « Exclusion ajoutée : Lardons fumés, refusé. », « Type changé : Lardons fumés, à limiter. », « Exclusion retirée : Lardons fumés. ». Focus after remove: the list's `h2` (`tabindex="-1"`); after a kind change: the same select.
- **Add by food**: search `input#exclusion-recherche` type search, label « Rechercher un aliment ou une recette », hint « Nom ou alias, par ex. « lardons ». », `hx-get="/exclusions/recherche"`, `input changed delay:200ms`, target `#exclusion-resultats`. Each result row is a `<form hx-post="/exclusions">` with hidden `food_id`, the name (« Recette » tag), and two submit buttons « Refuser » (`name="kind" value="refused"`) and « À limiter » (`value="limited"`), 48 px, `aria-label` « Refuser {food} » / « Limiter {food} ». One tap, no keyboard beyond the search. No match: « Aucun aliment ne correspond à « {query} ». ». `exclusion_taken` under the row: « Déjà dans la liste. ».
- **Add by word**: `form` with « Mot » `exclusion-mot` (`maxlength="60"`, hint « Un mot ou une expression, par ex. « porc » : il correspond aussi à « porcs » et aux recettes qui en contiennent. »), fieldset « Type » radio `.chips` « Refusé » (default) / « À limiter », primary « Ajouter le mot ». Refusal under the field: `exclusion_target_required` « Cherchez un aliment ou tapez un mot. », `exclusion_taken`.
- States: loaded; both empty (`.empty` « Aucune exclusion. » + the intro); archived food kept with its tag; request failure in the slot (D-053).

### Goals page change (`goals.html`, `goal_new.html`)

- `/objectifs`, « Nutrition » family: always rendered (even with no goal). A `div.plan-today` : the plan active today as one `a.row.row--goal` (title, period, then « 2 200 kcal · ≤ 50 g sucres · ≥ 30 g fibres », wrapped, no ellipsis) with the tag « En cours »; none: muted « Aucun plan en cours. » + `a.inline-link` « Définir un plan » → `/plans/nouveau`; always a link « Tous les plans » → `/plans`. Legacy nutrition goals follow as before. The page-level empty state (`any_goal` false) still applies when there is no goal in any family and no plan: the Nutrition section shows only inside the plan state.
- Chooser: the « Nutrition » family shows one `a.row` « Définir un plan nutritionnel » → `/plans/nouveau` in place of metric rows, with the muted line « Les cibles nutritionnelles se règlent dans un plan. ». A `?metrique=nutrition.*` request shows the chooser (architect §1); no error message.

### Keyboard and focus order

Day view: … totals panel, plan panel (plan title link, « Autres nutriments » when closed, « Gérer les plans », « Aliments exclus »), meals. Plan form: skip link, header, Nom, Début, Fin, the eight targets, « Créer le plan », « Annuler ». `/exclusions`: search, results (per result: « Refuser », « À limiter »), the lists (select, « Retirer » per row), word field, type chips, « Ajouter le mot ». Every focus target after a swap is named above; none falls to `body`.

### Accessibility and checks

Labels on every field (visible, except the kind selects which have a visually-hidden label); errors tied by `aria-describedby`; slot and `#annonce` live regions as before; warnings are `role="note"` (never `alert`); no state carried by colour alone (words, glyph, border). Light and dark: tokens only (`--color-danger` 4.5:1 on `--color-bg` and `--color-surface` in both schemes, already checked in L1a). 360 and 1280 px: no horizontal scroll on `/plans`, the plan form, `/exclusions` and the day view with eight plan rows and tagged entries; targets ≥ 48 px (rows, selects, « Refuser » / « À limiter », chips, summaries); focus ring visible on every control. No inline script or style, no external resource.

### Strings

All keys additive in `locales/fr.json`; the full table is in `docs/ui-spec.md` « N4 — Strings ». No existing string changes.
