# N5 — Overlapping nutrition plans, default plan and progress bars (design note)

Status: APPROVED FOR AUTONOMOUS MODE once the A2 note is built (N5 is built after A2a and A2b). The two choices that change documented behaviour (plans may overlap, a default plan) are user decisions of 2026-12-17; the rest are defaults, to confirm. New decisions D-213 to D-218 (written in `docs/decisions.md`). D-213 supersedes the non-overlap clause and the automatic successor rule of D-150; D-215 refines D-151, D-152, D-175 and D-183; D-218 refines D-200 and D-154. One additive migration (`0011`), no row deleted or rewritten except the backfilled default flag; the export keeps `format_version` 2 (one new column, announced by `schema_revision`, D-072).

**As built (deviations from the text below)**: `storage.nutrition_plans.insert(connection, user_id, draft, created_at)` takes no `is_default` (the flag is set only by `set_default`); `periods` takes no `except_id`; `delete(engine, user_id, plan_id, now, today)`; the « Chevauche : » label is the locale key `plan.overlaps_label` (no `plan.overlaps`); `is_default` is the last column of `nutrition_plan`; `HX-Current-URL` is honoured only when parseable, same-origin and this day's page (D-226); the close label follows `?debut=` and is re-evaluated at submit (D-227).

**Defaults to confirm** (reversible; the main session lists them under user validations in `docs/progress.md`):
1. **One default plan overall**, not one per date range (D-214). The default only matters on days where several plans overlap.
2. **Judging plan of a day** (D-215): the default plan when it covers the day; otherwise, among the plans covering the day, the one with the latest start, then the highest id (the most recent plan wins, as the old successor rule did).
3. **Successor close becomes an explicit choice** (D-213): on creation only, a checkbox « Terminer le plan … la veille », checked by default when the plan judging the new start is open-ended and starts before it. When the closed plan was the default, the new plan becomes the default in the same transaction.
4. **Default on delete** (D-214): deleting the default plan makes another live plan the default: the judging plan of today among the rest, else the live plan with the latest start (then highest id). The confirmation names it.
5. **First plan and migration** (D-214): the first live plan is the default automatically; the migration marks, per user, the live plan with the latest start (then highest id). Before N5 no live plans overlap, so this changes no judgement.
6. **Bar scale** (D-217): the track spans 0 to 150 % of the target in 5 % steps (31 classes), the target marker fixed at two thirds of the track, a « beyond the scale » end mark over 150 %.
7. **Day view select** (D-216): shown only when at least two plans cover the viewed day. A shown plan that does not judge the day gets its energy target adjusted by the same exercise energy as the judging plan (base + exercise net, D-175).
8. **Edits are no longer refused for overlap** (D-213): a plan's period can be edited freely; editing still re-judges past days (D-150 default 5 unchanged).
9. **N5 belongs to release 2.1.0, after A2b** (D-218).

## Context

Request (user, 2026-12-17): in the nutrition day view, show the day's consumption against the plan graphically, with progress bars for the consumed nutrients. When several plans cover the same period, add a « default » plan and a select box to change the plan shown.

User decisions (2026-12-17):
- Plans may overlap; exactly one plan is « par défaut ». The default plan is used for the judgement, « Objectifs », adherence (G1), the energy target (E1) and forecasts. The day view's select changes only which plan is **displayed** (a view choice, no write).
- Progress bars for every nutrient with a target in the displayed plan, not only the four macros, keeping the roles and states of D-152 visible.

Current state (after A2b, schema head `0010`):
- `domain/nutrition_plans`: `Period(id, start, end)`, `overlapping`, `to_close` (creation: closes one earlier open-ended plan, else `plan_overlap`), `check_no_overlap` (edit), `plan_on` (« at most one plan covers a day »), `judge`, `ROLES`.
- `services/nutrition_plans`: `create` (with `to_close`), `update` (with `check_no_overlap`), `delete`, `active_on`, `plans_between`, `day_plan(engine, user, date, eaten, *, energy=None) -> DayPlanView(plan, judgements)`.
- Callers of `plan_on`: `services/energy.days_energy` (E1 target), `services/goal_progress._adherence`, `goals_overview` (the plan of today on « Objectifs »), `services/nutrition_plans.active_on` and `new_form`. Every one of them must use the same « judging plan » rule.
- `web/routes/food_log.day_panels` builds the totals, energy and plan panels; writes re-render them out of band through `food_log_changed.html`.
- `food_log_plan.html`: rows of label, « eaten / target », state text; the four macros visible, the other nutrients in `<details>` (open when a cap is broken).
- CSP (D-034): no `style=` attribute. The history week chart already draws bars with width classes (`week-chart__bar--0` … `--7`, `pages/history.css`).

## Chosen design

### 1. Rules (domain, pure)

**`domain/nutrition_plans`** (changed):

- `Period(id, start, end, is_default: bool = False)`; `covers(day)` unchanged.
- `overlapping(start, end, others)` stays (used to show overlaps on the plans pages).
- `to_close` and `check_no_overlap` are **removed** (D-213); the code `plan_overlap` is no longer raised.
- `plan_on[T: PeriodLike](plans, day) -> T | None` keeps its name and callers but changes its rule (D-215): among the plans covering `day`, the one whose `period.is_default` is true; else the one with the latest `start`, then the highest `id`. Because every caller already goes through it, E1, G1, « Objectifs », the home summary and forecasts follow the default without other code (invariant 2).
- `plans_on[T: PeriodLike](plans, day) -> list[T]` (new): every plan covering `day`, the judging plan first, then by start descending, then id descending. It feeds the day view's select.
- `successor_of(start, plans) -> Period | None` (new, replaces `to_close`): the judging plan of `start` (through `plan_on`) when it is open-ended and starts strictly before `start`; else None. This is the plan the creation form offers to end on `day_before(start)`.
- `next_default(plans, today, removed_id) -> Period | None` (new): the default after removing `removed_id`: `plan_on` of `today` among the remaining plans with no default flag set, else the remaining plan with the latest start, then highest id; None when none remains.
- Progress bar geometry (D-217), pure and integer:
  - `BAR_SCALE_PERCENT = 150`, `BAR_STEP_PERCENT = 5`, `BAR_STEPS = 30` (150 / 5), `TARGET_STEP = 20` (100 / 5).
  - `Bar(step: int, beyond: bool)`.
  - `bar(judged: Judgement) -> Bar`: `raw = indicators.rounded_ratio(eaten × 20, target)` (half up, the existing rounding); then
    - `eaten == 0` → step 0;
    - `0 < eaten < target` → `clamp(raw, 1, 19)`, so a non-zero amount is visible and a bar under the target never reaches the marker;
    - `eaten == target` → 20;
    - `eaten > target` → `clamp(raw, 21, 30)`, so a bar over the target always passes the marker;
    - `beyond = eaten × 100 > target × 150`.
  The bar therefore never contradicts the state text (same comparison as `_state`).

**`domain/energy`** (changed, no behaviour change): `target_of(plan_base: int | None, exercise_net: int) -> int | None` = `None if plan_base is None else plan_base + exercise_net`. `day_energy` calls it instead of its inline sum, and the day view uses it for a shown plan that is not the judging one (D-216). One implementation of « target = base + exercise net » (D-175).

### 2. Data (revision `0011_nutrition_plan_default.py`, `down_revision = "0010"`; D-214)

Postgres-compatible, literal SQL, imports neither `schema` nor `domain`.

| Change | Detail |
|---|---|
| Column `nutrition_plan.is_default` | Boolean, `NOT NULL`, `server_default` false. Added with `op.add_column` (no table rebuild) |
| Index `uq_nutrition_plan_one_default` | `UNIQUE (user_id) WHERE is_default AND deleted_at IS NULL` (`sqlite_where` and `postgresql_where`, the pattern of `uq_session_one_open` and the device name index) |
| Backfill | `UPDATE nutrition_plan SET is_default = TRUE WHERE deleted_at IS NULL AND id = (SELECT p.id FROM nutrition_plan p WHERE p.user_id = nutrition_plan.user_id AND p.deleted_at IS NULL ORDER BY p.start_date DESC, p.id DESC LIMIT 1)` |
| Downgrade | refused (`MigrationError`-style `RuntimeError` with a readable message, the A2b `0010` pattern) while two live plans of a user share a day, since `0010` code assumes no overlap; else drop the index, then the column (batch mode for SQLite) |

« At most one live default per user » is enforced by the index; « exactly one while live plans exist » is kept by the services (create, delete, set default all run in one `BEGIN IMMEDIATE` transaction; single user, no race). A soft-deleted default keeps its flag (history unchanged, invariant 8); the partial index ignores it.

`storage/schema.nutrition_plan` gains the column and the index. `storage/nutrition_plans` (no rule):
- `insert(..., is_default: bool)`;
- `periods(...)` and the rows of `list_live` / `between` / `get` carry `is_default`;
- `set_default(connection, user_id, plan_id)`: clears the flag of the user's live plans, then sets it on `plan_id` (clear first, so the partial index never sees two);
- `clear_default(connection, user_id)` is not needed: `set_default` and `soft_delete` cover every path.

### 3. Services (`services/nutrition_plans`, one transaction each)

- `PlanView` gains `is_default: bool`; `period` carries it.
- `PlanForm` gains `make_default: bool = False` and `close_previous: bool = False`.
- `PlansPage` gains `judging_today: PlanView | None` and `overlaps: Mapping[int, tuple[PlanView, ...]]` (for each plan, the live plans sharing a day with it, through `overlapping`; one read, computed in memory).
- `new_form(engine, user_id, start) -> PlanFormView`: `closes` / `closes_end` come from `successor_of(start, periods)`; new field `first_plan: bool` (no live plan: the new plan will be the default, the checkbox is not shown).
- `create(engine, user_id, form, now) -> int` (D-213, D-214), one transaction:
  1. `plan_draft` (unchanged);
  2. `closing = successor_of(draft.start, periods) if form.close_previous else None` (with the typed start; nothing to close → ignored, no error);
  3. `set_end(closing.id, day_before(start))` when closing;
  4. `default = no live plan, or form.make_default, or (closing is the default)`;
  5. `insert(..., is_default=False)` then `set_default(new_id)` when `default`.
  No overlap is refused any more.
- `update(...)`: `check_no_overlap` removed; the flag is never changed by the form.
- `set_default(engine, user_id, plan_id)` (new): 404 for unknown, foreign or deleted; idempotent.
- `delete(engine, user_id, plan_id, now)`: when the plan is the default, `next_default(periods, today, plan_id)` gets the flag in the same transaction; `today` is now passed in. `delete_preview(engine, user_id, plan_id, today) -> PlanView | None` (new): the plan that would become the default, for the confirmation text.
- `active_on` unchanged in code (now the judging plan through `plan_on`).
- `day_plan(engine, user_id, local_date, eaten, *, energy: DayEnergy | None = None, shown_id: int | None = None) -> DayPlanView`:
  - one read (`plans_between(day, day)`), then `choices = plans_on(plans, day)`, `judging = choices[0] if choices else None`;
  - `plan` = the choice whose id is `shown_id`, else `judging` (an unknown, foreign, deleted or non-covering id is ignored silently: a view choice, never an error);
  - `judge(plan.targets, eaten, energy=energy_rules.target_of(plan.targets.energy, energy.exercise_net) if energy else None)`; for the judging plan this equals `energy.target`, as today;
  - `DayPlanView(plan, judgements, judging, choices)`; property `is_judging = plan is judging`.
  The `energy=` argument changes type from `int | None` (the target) to the day's `DayEnergy`, so a shown plan gets its own adjusted target. The one caller (`day_panels`) is updated.

`services/energy.days_energy`, `services/goal_progress` (`_adherence`, `goals_overview`, `home_summary`) and `new_form` need no code change: they call `plan_on`, which is now the judging rule. A test pins each of them on overlapping plans.

### 4. Web

**Day view** (`web/routes/food_log`):
- `GET /nutrition/{date}?plan={id}`: the page; `day_panels(request, view)` reads the shown plan id through `shown_plan_id(request)` and passes it to `day_plan(shown_id=)`.
- `GET /nutrition/{date}/plan?plan={id}` → `show_plan` (new): the plan panel fragment `food_log_plan.html` with `HX-Replace-Url: /nutrition/{date}?plan={id}` (or without the query when the judging plan is chosen); a navigation (no `HX-Request`) → 303 to the page with the same query (the `…/ajout` pattern). No write, so no JSON body.
- `shown_plan_id(request) -> int | None` (new, private to the module): the `plan` query parameter on a GET; on a write, the `plan` parameter of the `HX-Current-URL` header when its path is `/nutrition/{date}` of the same day. Parsed through `forms.row_id` semantics (not an integer or out of range → None, never a 4xx: a stale URL must not break a food write). Because the select replaces the URL, every later write (add, edit, delete, complete) re-renders the out-of-band plan panel with the plan the user chose, without touching any write form or body.
- The energy panel keeps showing the judging plan's target (the judgement); only the plan panel follows the select.

**Plan panel** (`food_log_plan.html`, changed; UI needs in §7):
- select of the covering plans, only when `choices` has two or more;
- when the shown plan is not the judging plan, a line naming the judging plan;
- one row per judgement, every nutrient with a target (unchanged set), each row gaining a bar;
- `Display.plan_bar(judged) -> str`: the class list `plan-bar__fill plan-bar__fill--{step}` plus `plan-bar__fill--beyond` (from `domain.bar`); `Display.plan_choice(plan)` (« Maintien 2027 (par défaut) »).

**Plans** (`web/routes/nutrition_plans`, changed):

| Method, path | Function | Change |
|---|---|---|
| `GET /plans` | `plans_page` | tag « Par défaut » on the default; tag « Utilisé aujourd'hui » on the judging plan of today when several plans are current; per row, « Chevauche : … » when it overlaps others |
| `GET /plans/nouveau` | `new_plan` | checkbox `make_default` (hidden and replaced by a note for the first plan), checkbox `close_previous` (shown and checked when `closes` is set) with the existing « se terminera le … » text |
| `POST /plans` | `create_plan` | body gains `make_default`, `close_previous` (json-enc checkbox values read through `forms.checked`); `plan_overlap` is never returned |
| `GET` / `PATCH /plans/{id}` | `plan_page` / `update_plan` | the page shows « Plan par défaut » or the action below, and the overlapping plans; the edit form is unchanged and no longer refuses overlaps |
| `POST /plans/{id}/defaut` | `set_default_plan` (new) | JSON body `{}`; answers the plan's default section `plan_default.html` with the saved slot and `#annonce`; 404 unknown, foreign, deleted |
| `GET /plans/{id}/suppression` | `confirm_delete_plan` | the confirmation names the plan that becomes the default (`delete_preview`) |
| `DELETE /plans/{id}` | `delete_plan` | passes `today` (`local_today`) |

**« Objectifs »** (`goals.html`, nutrition family): the plan row is the judging plan of today (same call); it gains the « Par défaut » tag when it is the default and, when other plans also cover today, a muted line « N autres plans couvrent aujourd'hui » linking to `/plans`. Adherence is unchanged in code (judging plan per day).

**Strings**: new keys in `locales/fr.json` (`plan.default*`, `plan.shown*`, `plan.overlaps*`, `plan.close_previous*`, `plan.bar*`, `goals.nutrition_other_plans`); `catalog.error.plan_overlap` and the old successor hint « Un plan en cours sans date de fin se termine la veille du nouveau » are removed (no longer true). The ui-designer writes the exact texts in `docs/ui-spec.md` « N5 — ».

### 5. Export, backup, restore

- The export needs no code: `nutrition_plan.is_default` is exported by `storage/export.exported_columns`; `format_version` stays 2 (additive, as A2), `schema_revision` names `0011`.
- `tests/support/populated.py`: two overlapping live plans (one default), plus the existing closed and soft-deleted plans; the D-191 check covers the column (a boolean is never `NULL`).
- Backup and restore are unchanged; a 2.0 or 2.1-A2 snapshot is upgraded by `migrate` (backfill). Tests pinning the head move from `0010` to `0011` (grep `"0010"` in `tests/`).

### 6. Error handling

- A `?plan=` value that is not a live plan of the user covering the day is ignored: the judging plan is shown, status 200.
- `POST /plans/{id}/defaut` on an unknown, foreign or deleted plan → 404 (`NotFoundError`).
- Deleting the last live plan leaves no default (nothing to judge); the next plan created becomes the default.
- A day covered by no plan: unchanged (« Aucun plan pour ce jour »).
- Nothing about a food write changes: the panel choice never blocks or alters a write; a malformed `HX-Current-URL` is ignored.

### 7. UI needs for the ui-designer (`docs/ui-spec.md` « N5 — », not written here)

1. **Bar** in each `li.plan-row`: a decorative `span.plan-bar` (`aria-hidden="true"`) holding `span.plan-bar__fill plan-bar__fill--{0..30}` and a target marker (CSS pseudo-element at `calc(100% * 2 / 3)`, fixed since the scale is fixed). Widths: 31 rules in `pages/food_log.css`, `width: calc(100% * N / 30)` (the week-chart technique, D-034). The text (« 1640 / 2200 kcal », state, « partiel ») stays the accessible content, unchanged. Rejected for the ui-designer's information: `<meter>` / `<progress>` (WebKit cannot draw a target marker or an overflow part on them, styling needs vendor pseudo-elements, and a screen reader would read a second, rounder value beside the text).
2. **States in the bar, never by colour alone** (D-152 roles): fill colour by `data-state` / role with tokens only: `over_cap` in `--color-danger` plus the existing ⚠ glyph and border; `exceeded` neutral (perhaps the part past the marker in a second neutral tone); `minimum_met` vs `below_minimum` distinguishable by the marker being passed; `partial` a hatched or lighter fill, with the « partiel » word kept; `--beyond` an end mark (for example a notch or « › ») at the track's end.
3. **Layout**: with bars, decide whether the « Autres nutriments » `<details>` stays (every nutrient keeps its bar inside it; still open when a cap is broken) at 360 px; at 1280 px the panel sits in the right column. No horizontal scroll at 360 px; bar height and marker visible in light and dark.
4. **Select** above the rows, only when two or more plans cover the day: a native `<select>` in a GET `<form action="/nutrition/{date}">` with `name="plan"`, `hx-get="/nutrition/{date}/plan"`, `hx-trigger="change"`, `hx-target="#jour-plan"`, `hx-swap="outerHTML"`, a visible label (for example « Plan affiché »), options « title (par défaut) » first as the judging plan; 48 px target; focus kept on the select after the swap (`autofocus` on the re-rendered select, the N4 kind-switch pattern); a submit button for a navigation without htmx is optional (the route answers a navigation with a 303).
5. **Not the judging plan**: a `p.notice` under the select: « Affichage seulement : la journée est jugée avec « {plan par défaut ou plan utilisé} ». ».
6. **Plans list and plan page**: the « Par défaut » tag, « Utilisé aujourd'hui », « Chevauche : … » (titles, links); the « Définir comme plan par défaut » button (`hx-post`, slot first) and its saved state; the create form's two checkboxes and the first-plan note; the delete confirmation naming the next default.
7. **« Objectifs »**: the tag and the « autres plans » line on the nutrition plan row.
8. **Keyboard and focus**: select → rows → links; after `POST …/defaut`, focus on the section heading; announcements in `#annonce` (« Plan par défaut : … »).

### Reused (responsibility map) and new rows

Reused: `domain/nutrition_plans.judge`, `ROLES`, `overlapping`, `day_before`; `domain/indicators.rounded_ratio`; `storage/foods.nutrients_of`; `services/food_log.day` totals; `web/routes/food_log.day_panels` and the out-of-band panels loop; `web/forms.checked`, `row_id`; `confirm_delete.html`, `_form_status.html`; the class-step bar technique of the history week chart.

Changed map rows:
- « Nutrition plan rules »: `to_close` / `check_no_overlap` replaced by `successor_of`, `next_default`; `plan_on` is **the judging plan of a day** (default first, D-215); add `plans_on`, `bar` (progress bar step, D-217).
- « Nutrition plan operations »: add `set_default`, `delete_preview`; `day_plan` returns the shown and judging plans and the choices.
- E1 energy rules: add `target_of` (the one « base + exercise net »).

New row:

| Responsibility | Implementation |
|---|---|
| The plan shown on the day view (query or current URL), its fragment | `web/routes/food_log.shown_plan_id`, `show_plan` |

## Rejected options

- **One default per date range or a priority number per plan**: more form and more rules; with « default if it covers, else the most recent », a single flag already answers every overlap the user described (a temporary plan inside a long one, either way round).
- **Judging every overlapping plan, or the strictest of them**: the user chose one judging plan.
- **Keeping the automatic successor close**: with overlaps allowed it would silently end a plan the user may want to keep beside a temporary one. **Dropping it entirely**: the common « new targets from this date » case would then take two steps. An explicit, pre-checked checkbox keeps one step and makes the effect visible.
- **Fallback to the oldest covering plan, or to no plan when the default does not cover the day**: the oldest is usually the one being replaced; no plan would leave covered days unjudged.
- **Storing the shown plan (setting, cookie)**: the user asked for a view choice; a query parameter is shareable, needs no write and dies with the page.
- **Carrying the shown plan in every write body or in an inherited `hx-include` / `hx-headers`**: touches every food-log form and body model (or needs an out-of-band attribute update); `HX-Current-URL` is sent by htmx on every request and already reflects `HX-Replace-Url`.
- **A panel that re-fetches itself after each write (`HX-Trigger` event)**: one more request and a second energy computation per write, and the N4 out-of-band mechanism would be split in two.
- **`<meter>` or `<progress>` bars**: see §7 item 1. **CSS `attr()` widths**: typed `attr()` is not supported by iPhone Safari. **Inline `style="width:…"`**: forbidden by the CSP (D-034). **SVG with a width attribute**: works without CSP issues but adds a second drawing technique for one panel; the class steps already exist.
- **A scale of 0–100 % with the overflow clipped**: an exceeded energy or a broken cap would look like « reached ». **A scale fitted per row to max(eaten, target)**: the marker would move from row to row, and comparing rows at a glance would be lost.
- **No partial unique index (app check only)**: the index costs nothing, is portable (SQLite and Postgres partial indexes) and has a precedent.

## Impacts

- **Decisions**: D-213 (overlaps allowed; successor close optional, creation only; supersedes parts of D-150), D-214 (default flag, revision `0011`, backfill, delete rule), D-215 (judging plan rule; refines D-151, D-152, D-175, D-183), D-216 (day view shown plan, fragment route, `HX-Current-URL`, shown plan's energy), D-217 (progress bars), D-218 (plans pages and routes; N5 in 2.1.0 after A2b; refines D-154, D-200).
- **Migration** `0011_nutrition_plan_default.py`; the head becomes `0011`.
- **Docs**: `docs/architecture.md` (map rows above, the « Nutrition plans » flow line: « the judging plan of a day is the default when it covers it »), `docs/roadmap.md` (an N5 section under release 2.1.0 after A2b), `docs/progress.md`, `docs/ui-spec.md` (ui-designer, « N5 — »), package `CLAUDE.md` of `domain`, `storage`, `services`, `web` (module tables: `nutrition_plans` rows, `energy.target_of`, `food_log` routes, migration list), `CHANGELOG.md` (2.1.0).
- **Compatibility**: `Period` gains a defaulted field; `day_plan(energy=)` changes type (one caller); `DayPlanView` gains fields; `to_close`, `check_no_overlap` and the `plan_overlap` string disappear (their tests are replaced). Judgement of existing data is unchanged (no overlaps exist before N5).
- **Layering**: no new package; `domain/nutrition_plans` imports `domain/indicators` (domain to domain).
- **Performance**: no new query on the day view (`day_plan` already reads the covering plans once); the bar is arithmetic per row.

## Test plan

| Criterion | Tests |
|---|---|
| Two plans may cover the same day; exactly one is the default and judges the days it covers | **Unit** `tests/unit/test_nutrition_plans.py`: `plan_on` with overlaps → the default when it covers; default not covering → latest start, then highest id on equal starts; one plan → that plan; none → None. `plans_on` order (judging first). `successor_of`: open-ended judging plan starting before → it; starting the same day, closed, or none → None; with two open-ended plans → the judging one. `next_default`: today's judging plan among the rest, else latest start, else None. **Integration** `tests/integration/test_n5_done_when.py` (TestClient, paired device, clock fixed): plan A (2200 kcal, open, from D−30) is the default automatically; `POST /plans` B (1800 kcal, D−10 to D+10, `close_previous` false, `make_default` false) → `HX-Redirect` to B, A still open; `GET /nutrition/{D}` judges against A (2200) and shows a select with A then B; `POST /plans/{B}/defaut` → `GET /nutrition/{D}` judges against B; D+20 (B does not cover) judges against A; the energy panel target, `/objectifs` plan row and adherence follow the same plan (pinned through `services/energy.days_energy` and `goal_progress.goals_overview`) |
| The select only changes the displayed plan | `GET /nutrition/{D}?plan={B}` while A is default → the plan panel shows 1800 kcal and the « affichage seulement » notice naming A; the energy panel target still uses A; `GET /nutrition/{D}/plan?plan={B}` with `HX-Request` → the fragment and `HX-Replace-Url: /nutrition/{D}?plan={B}`; without `HX-Request` → 303; `?plan=` foreign, deleted, non-covering or `abc` → A shown, 200. A `POST /nutrition/{D}/entrees` with `HX-Current-URL: http://testserver/nutrition/{D}?plan={B}` → the out-of-band plan panel shows B with the new totals; with a URL of another day or no header → A. Nothing is written by the select (row counts unchanged) |
| A bar for every nutrient with a target, states visible, no inline style | **Unit** `bar`: 0 → 0; 1 kcal of 2200 → 1; 99 % → 19; 100 % → 20; 101 % → 21; 150 % → 30 not beyond; 151 % → 30 beyond; 400 % → 30 beyond; caps and minimum use the same geometry. **Integration**: a plan with all eight targets → eight rows, each with `plan-bar__fill--N` matching `bar`; an over-cap sugar row keeps `data-state="over_cap"`, the ⚠ glyph and the « plafond dépassé » text; a partial row keeps « partiel ». **Web audit**: `pages/food_log.css` defines `.plan-bar__fill--0` … `--30` and `--beyond` (a test reads the file); no `style=` in any rendered page (existing audit) |
| Successor and default rules on create, edit, delete | **Service** `tests/integration/test_nutrition_plans_service.py`: first plan default; `close_previous` with an open default predecessor → predecessor ended the day before and the new plan default; `close_previous` with nothing to close → ignored; `make_default` moves the flag; an edit making two plans overlap is accepted; deleting the default moves the flag to today's judging plan, else the latest start; deleting the last plan leaves none; `set_default` foreign or deleted → `NotFoundError`; at most one live default after every operation (query) |
| Migration | `tests/integration/test_migrations.py`: head `0011`; upgrade from empty equals `create_all`; from `0010` with three live plans of one user and one deleted → only the latest-start live plan is default; the database refuses a second live default (`IntegrityError`) but accepts a second default that is soft-deleted; downgrade to `0010` refused with overlapping live plans, accepted otherwise and keeps the rows |

Other tests:
- `tests/unit/test_energy.py`: `target_of`; `day_energy` unchanged results.
- `tests/integration/test_nutrition_plan_routes.py`: create with both checkboxes; `POST /plans/{id}/defaut` success fragment, 404s, JSON only; plans page tags and « Chevauche » text; delete confirmation names the next default; `plan_overlap` never appears.
- `tests/integration/test_goal_routes.py`: the « Par défaut » tag and the « autres plans » line on `/objectifs`.
- `tests/integration/test_food_log_performance.py`: the simulated year gains an open-ended default plan overlapping the quarterly plans; the day view median stays under 1 s (`timing`, D-197), with the select and eight bars.
- Export: the « every column » and round-trip tests through the enlarged `populated.py`.
- `tests/e2e/test_nutrition_plans.py` (extended): 360 and 1280 px, light and dark, no horizontal scroll on the day view with the select and eight bars, bars visible in WebKit (iPhone Safari engine); changing the select swaps the panel, keeps focus on it and updates the URL; after adding an entry the panel still shows the chosen plan; targets ≥ 48 px; no inline script or style.

## Commit plan

Footer `Milestone: N5`; each commit green.

1. `docs(docs): add the N5 design note and decisions D-213 to D-218`.
2. `feat(domain): judge a day with the default plan and add bar steps`: `domain/nutrition_plans` (`Period.is_default`, `plan_on`, `plans_on`, `successor_of`, `next_default`, `bar`; `to_close` / `check_no_overlap` removed), `domain/energy.target_of`, unit tests, `domain/CLAUDE.md`.
3. `feat(storage): add the default plan flag (revision 0011)`: schema, migration with backfill and guarded downgrade, `storage/nutrition_plans`, head pins, migration tests, `storage/CLAUDE.md`.
4. `feat(nutrition): allow overlapping plans with a default plan`: services, plans routes and templates, « Objectifs » tag, strings, `populated.py`, tests.
5. `feat(nutrition): show plan progress bars and choose the shown plan`: `day_plan`, `day_panels`, `show_plan`, `shown_plan_id`, `food_log_plan.html`, CSS, display helpers, strings, tests, e2e.
6. `docs(docs): close milestone N5`: `docs/architecture.md`, roadmap, progress, `CHANGELOG.md`.

## UI design

Full spec and string table: `docs/ui-spec.md`, « N5 — ». No approval needed: the overlap, default plan and bars are user decisions of 2026-12-17 (D-213 to D-218). No dependency, script, token, colour or breakpoint; additions to `pages/food_log.css` and `pages/plans.css` only.

**Task and decision.** Day view: « Am I on track today, nutrient by nutrient, against which plan? » at a glance, on a phone, at a meal. Plans pages: « which plan judges my days, and do two plans clash? ». Rare, deliberate acts (set default, close the previous plan) stay one step, with the effect written next to the control.

**Layout, day plan panel** (`section.panel#jour-plan`), 360 px (1280 px: same panel in the right column, rows unchanged):

```
Plan du jour
Plan affiché  [Maintien 2027 (par défaut)  v]      <- only if >= 2 plans cover the day
Affichage seulement : la journée est jugée avec « Maintien 2027 ».   <- only if shown != judging
Sèche été                                           <- link to the plan
Énergie                         1640 / 2200 kcal
[██████████████|····]  <- track 0-150 %, marker at 2/3
Restant : 560 kcal
Protéines                          92 / 140 g
[█████████|·····|····]
Restant : 48 g
...
Autres nutriments  (details; open when a cap is broken)
⚠| Sucres                        58 / ≤ 50 g
 | [█████████████████|███]  (danger fill and track border)
 | Plafond dépassé : 8 g
Gérer les plans · Aliments exclus
```

Row = `li.plan-row[data-state][data-partial]`, grid `label | value`, then the bar (full width), then the state line. DOM order: label, value, bar, state. Bar: `span.plan-bar[aria-hidden=true]` > `span.plan-bar__fill.plan-bar__fill--{0..30}[.plan-bar__fill--beyond]`. The accessible content is the unchanged text.

**Bar (tokens only).** Track 10 px high, 1 px `--color-border`, `--color-bg` background, `--radius-sm`, `position: relative`. Fill `--color-accent`, width `calc(100% * N / 30)` per class (31 rules). Target marker: 2 px `--color-text` bar at `left: calc(100% * 2 / 3)`, 4 px taller than the track, above the fill (pseudo-element of the track). States are never colour only:
- `over_cap`: fill and track border `--color-danger`; the existing ⚠, 4 px left border, semibold state text.
- `exceeded` (target), `under_cap`, `remaining`: neutral accent fill; the marker passed is the cue, the text says « Dépassé de ».
- `below_minimum` vs `minimum_met`: same fill; marker not reached vs passed; the text says « Manque » / « Minimum atteint ».
- `partial` (`data-partial="true"`): fill hatched (`repeating-linear-gradient` of `--color-accent` and `--color-bg`), and the word « partiel » kept.
- `--beyond`: a notched end (pseudo-element, `clip-path` chevron in `--color-bg`) at the track end; the text already says the excess.
- `forced-colors`: fill `Highlight`, marker `CanvasText` (one media block), so the bar survives high contrast.
Light and dark come from the tokens (accent ≥ 3:1 on both backgrounds, non-text contrast).

**Select** (only with two or more covering plans): `<form class="plan-switch" method="get" action="/nutrition/{date}" hx-get="/nutrition/{date}/plan" hx-trigger="change" hx-target="#jour-plan" hx-swap="outerHTML">`, visible `<label for="plan-affiche">`, native `<select id="plan-affiche" name="plan">` (judging plan first, « titre (par défaut) » when it is the default), 48 px high, full width at 360 px. Without JS: `<noscript>` submit button « Afficher » (GET, page reloads with `?plan=`). With htmx: the re-rendered select carries `autofocus` so focus stays on it. The select writes nothing; no status slot needed (GET).

**States.** Plan: bars as above. No plan: unchanged « Aucun plan pour ce jour. ». One plan: no select, no notice. Shown plan not judging: the notice. Stale `?plan=`: judging plan shown, no message. Loading: htmx default (the old panel stays until the swap, under 1 s); error: the request-errors script (`<body data-not-saved>` slot is not used by a GET: the panel stays and `#annonce` says the generic error).

**Keyboard, focus.** Tab: select, plan link, rows are not focusable, « Autres nutriments » summary, footer links. After a select change focus stays on the select. `#annonce` after the swap: « Plan affiché : {title}. » (new key `plan.shown_announced`).

**Plans list and plan page.** List rows: tags « Par défaut » (`.tag`, accent border) and « Utilisé aujourd’hui » (plain `.tag`, only when several plans are current), and under the period, when overlapping, `p.muted` « Chevauche : A, B » (titles as links). Plan page: section `#plan-defaut` (h2 « Plan par défaut »): if default, text « Ce plan est le plan par défaut. » ; else the button « Définir comme plan par défaut » (`hx-post`, status slot first) and the hint; saved answer replaces the section, focus on its h2, `#annonce` « Plan par défaut : {title}. ». Overlaps listed there when any. Delete confirmation adds « Le plan par défaut sera « {title} ». » when the plan is the default and another remains.
**Create form:** after « Fin », two checkboxes (native, 48 px rows): « Terminer le plan {title} la veille, le {end} » (checked, shown only when `closes`; hint « Décochez pour garder les deux plans en parallèle. »; the checkbox follows the start date on reload only, as `closes` is computed server-side from `?debut=`; a changed start is re-evaluated on submit, so the effect text is also repeated in the success state), and « Définir comme plan par défaut » (unchecked; for the first plan replaced by the note « Ce premier plan sera le plan par défaut. »). « Objectifs » plan row: « Par défaut » tag and, when others cover today, a muted link line to `/plans`.

**Reuse.** `.panel`, `.plan-rows`, `.plan-row`, `.tag`, `.notice`, `.field`/`.input` select styling, `confirm_delete.html`, `_form_status.html`, week-chart class-step technique. New classes: `.plan-bar*`, `.plan-switch`.
