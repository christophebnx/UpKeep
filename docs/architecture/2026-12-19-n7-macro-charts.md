# N7 — Macro charts: eaten against available (design note)

Status: APPROVED FOR AUTONOMOUS MODE. Implements roadmap « Release 2.3.0 » → N7. New decisions D-330 to D-335 (range D-330–D-339). No decision is superseded, no stored or exported format changes, no Alembic revision, no data at risk; every user-visible behaviour is in the roadmap (page « Macros », day and week views, menu entry, link from the day view). The coordinating session runs in autonomous mode: the choices below marked « default, to confirm » are listed in `docs/progress.md` by the main session.

**Defaults to confirm by the user** (reversible without migration):
1. **Remaining / excess wording** (D-331): the page reuses the plan panel's texts, « 1 800 / 2 500 kcal » and « Restant : 700 kcal » / « Dépassé de 200 kcal » (`plan.progress`, `judgement.*`), not a new « 700 kcal restantes » wording, so the page and the day view say exactly the same thing.
2. **Week total rule** (D-332): per macro, the week's eaten and target sums run over the « counted days » only: days with at least one entry and a target for that macro that day. Days without entries and days without a plan (or without that macro's target) are left out of both sums and named under the total; days not marked complete are counted and their number is said.
3. **Day chart in percent of the target** (D-333): one horizontal bar chart, a bar per macro at « eaten / target » in percent, the target marked at 100 %; the absolute numbers are in the text rows, tooltips and table. A day without a plan has no chart (eaten only, in the rows).
4. **Not-complete days drawn hollow** (D-334): in the week charts a day not marked complete (N3) is a bar with an outline and no fill, and its tooltip title and table row say « non terminée ».
5. **Paths** (D-330): `/macros` (today), `/macros/{date}`, `/macros/semaine` (this week), `/macros/semaine/{monday}`; a non-Monday week date redirects to its Monday.

## Context

Request: show the macros eaten (energy, protein, carbohydrate, fat) against what the day allows, the plan's targets with the energy target raised by the day's net exercise kcal, for one day and for a Monday-to-Sunday week, on a page « Macros » of the « Progression » menu, linked from the « Nutrition » day view (user request, 2026-12-19).

Current state:
- **Day totals**: `services/food_log.day_totals_in(connection, user_id, first, last)` → `DayTotals(amounts, complete, entry_count)` per date, empty days included, quick entries counted, one rounding per day (D-145). The day view reads `food_log.day(...).totals` (same `domain.food_log` totals rule).
- **Targets**: `services/nutrition_plans.plans_between` + `domain.nutrition_plans.plan_on` / `judge(targets, eaten, *, energy=)`; `Judgement(key, role, target, eaten, state, amount, partial)`.
- **Energy target**: `services/energy.days_energy(connection, user_id, first, last)` → `DayEnergy.target` = plan base + exercise net (None without a plan, D-087, D-175).
- **Day view**: `web/routes/food_log.day_panels` computes `energy_service.day_energy(...)` then `nutrition_plans.day_plan(engine, user, day, view.totals, energy=energy.target)`; `food_log_plan.html` shows `show.plan_progress(judged)` and `show.judgement(judged)`.
- **G1** (`services/goal_progress._window_in` / `_adherence`) already batches `day_totals_in` + `days_energy` + `plans_between` over a window and judges each complete day with `plan_rules.judge(plan.targets, totals[day].amounts, energy=energy[day].target)`: the same composition N7 needs.
- **Charts**: `web/charts.chart_json` (date axis built from the series' points: a day without a point is absent from the axis), `domain/indicators.Series` / `Point`, kinds `line` and `points`; `static/js/progress-chart.js` draws a `line` chart; `units.chart_number` knows no `NUTRIENT` (mg). The data-table fallback lives in the progress and body templates (`<details class="chart-data">`, `.data-table`).
- **Week**: `domain/indicators._monday(day)` (private, consistency weeks).
- **Navigation**: `web/navigation.MENUS` (U2, D-260), « Progression » holds Progression, Objectifs, Corps.

## Chosen design

### 1. Shared read — new `services/nutrition_days.py` (D-331)

One responsibility: « each day of a range with its totals, energy, plan and judgement, in one read on the caller's connection ». It is the composition G1 already does inline; extracting it lets N7 reuse it instead of copying it (invariant 2). It cannot live in `services/nutrition_plans` (`services/energy` imports `nutrition_plans`: cycle) nor in `services/food_log` (no plan or energy there).

```python
@dataclass(frozen=True)
class NutritionDay:
    local_date: date
    totals: DayTotals  # food_log.DayTotals (amounts, complete, entry_count)
    energy: DayEnergy  # energy.days_energy's value of that day
    plan: PlanView | None  # plan_rules.plan_on(plans, day)
    judgements: tuple[Judgement, ...]  # () without a plan


def nutrition_days_in(connection, user_id: int, first: date, last: date) -> dict[date, NutritionDay]:
    """Every day of first..last: food_log.day_totals_in, energy.days_energy, nutrition_plans.plans_between
    (one each), then per day plan_rules.judge(plan.targets, totals.amounts, energy=energy.target)."""
```

About 10 queries for any range (4 + 5 + 1), as G1 today. **G1 refactor** (same commit, no behaviour change): `goal_progress._window_in` reads its window through `nutrition_days_in` (its `totals`, `energy` and the plan of today come from it; `_Window.plans` is dropped or derived), `_adherence` judges nothing itself and takes `day.judgements` of the complete days with a plan. Existing G1 tests stay green unchanged. The day view (`routes/food_log.day_panels`, `day_plan`) is **not** changed: `routes/food_log.py` is beside N6's work and `day_plan` is the one-day form of the same `judge` call; the equality of the two paths is pinned by a test (section Test plan), and R5's audit may fold `day_plan` onto `nutrition_days_in`.

### 2. Domain — new `domain/macros.py` (pure, D-332, D-333)

- `MACROS = ("energy", "protein", "carbohydrate", "fat")`: the four macros of the page, in display order (a subset of `metrics.NUTRIENTS`; all `TARGET` role in `nutrition_plans.ROLES`).
- `percent_tenths(eaten: int, target: int) -> int`: eaten / target in tenths of a percent, half up through `indicators.rounded_ratio(eaten * 1000, target)`; a target of 0 cannot occur (`check_value` refuses it) and is a programming error. 1 800 / 2 500 → 720 (72,0 %).
- `DayMacros(local_date, eaten: Amounts | None, complete: bool, judgements: Mapping[str, Judgement])` (`eaten` None when the day has no entry: « empty, not zero »).
- `WeekTotal(key, judgement: Judgement | None, eaten_only: int | None, partial: bool, counted: int, open_days: int, without_entries: tuple[date, ...], without_target: tuple[date, ...])` and `week_total(key, days: Sequence[DayMacros]) -> WeekTotal` (D-332): counted days = `eaten is not None and key in judgements`; `judgement` = `nutrition_plans.judge(Nutrients.from_mapping({key: Σ judgement.target}), Amounts({key: Σ judgement.eaten}, incomplete))` (the one judgement rule reused on sums; the energy sums already hold each day's raised target), None when no day is counted; `eaten_only` = Σ eaten over the days with entries when no day is counted but some have entries (a week without a plan shows eaten only); `partial` when the key is incomplete on a counted day (or, for `eaten_only`, on a day with entries); `open_days` = counted days not marked complete; the two exclusion lists, ascending.
- `week_of(day) -> tuple[date, ...]`: the seven dates Monday..Sunday of `day`'s ISO week, through `indicators.monday` (the private `_monday` made public, one week rule; the caller passes the local date in `calendar.time_zone`, D-065).

### 3. Services — new `services/macros.py`

One `db.read_transaction` per call, `today` passed in, nothing written:
- `day_macros(engine, user_id, local_date) -> MacrosDay`: `nutrition_days_in(day, day)`; `MacrosDay(day: DayMacros, plan: PlanView | None, energy: DayEnergy, previous, next)` (neighbours None at `date.min` / `date.max`, as `food_log.day`).
- `week_macros(engine, user_id, monday) -> MacrosWeek`: `nutrition_days_in(monday, monday + 6)`; `MacrosWeek(monday, days: tuple[DayMacros, ...] (7), totals: Mapping[str, WeekTotal], previous_monday, next_monday)`. A date that is not a Monday is a `ValueError` (the route redirects before).
- Chart data are built by the web layer from these views (no second service read path; the JSON routes call the same two functions).

### 4. Web — new `web/routes/macros.py` (D-330)

| Method and path | Does |
|---|---|
| `GET /macros` | today's day view (`requests.today`) |
| `GET /macros/{date}` | `macros_day.html`; invalid date → 404 (`parse_day`, as `routes/food_log._day`) |
| `GET /macros/semaine` | this week's view (Monday of `requests.today`) |
| `GET /macros/semaine/{date}` | `macros_week.html` when `date` is a Monday; another valid date → 303 to its Monday; invalid → 404 |
| `GET /api/macros/jour/{date}` | the day chart JSON (`charts.category_json`, horizontal percent bars); `/api/` origin check and `no-store` as every `/api/` route (D-047) |
| `GET /api/macros/semaine/{monday}?nutriment=` | one week chart JSON per macro; `nutriment` not in `MACROS` or a non-Monday → 404 |

**Day view** (`macros_day.html`): h1 « Macros », day title (`show.day_title`), day navigation (previous / « Aujourd'hui » / next, the `.day-nav` pattern of the food log) and links « Voir la semaine » (`/macros/semaine/{monday}`) and « Journal du jour » (`/nutrition/{date}`). One row per macro of `MACROS` (`<ul>`): label (`show.plan_label`), then
- with a target: `show.plan_progress(judged)` (« 1 800 / 2 500 kcal ») and `show.judgement(judged)` (« Restant : 700 kcal »), « partiel » (`food_log.partial`) when `judged.partial`;
- no target (no plan, or the plan has none for that macro): eaten only, `show.amount(key, amounts)` (+ « partiel ») and « Pas de cible »;
- no entry that day: « — » eaten, targets still shown with « Rien de saisi ce jour. ».
A day not marked complete shows a muted line « Journée non marquée terminée ». The energy row says how the target was raised when `energy.exercise_net > 0` (« dont 300 kcal d'exercice », `show.kcal`). Then the chart (only when the day has a plan): figure, legend « Mangé » / « Cible », canvas `data-chart-src="/api/macros/jour/{date}"`, error text, `<details class="chart-data">` table (Nutriment, Mangé, Cible, Écart: the same texts). No plan: `plan.none_day` and the `plan.define` button (`/plans/nouveau?debut={date}`), reused keys.

**Week view** (`macros_week.html`): heading « Semaine du 14/12 au 20/12 », navigation « Semaine précédente » / « Cette semaine » / « Semaine suivante » (links, no script), then one section per macro: h2 label, the week total line (`show.plan_progress` / `show.judgement` of `WeekTotal.judgement`, or eaten only, « partiel »), the basis line (« Sur 5 jours avec saisie et cible · 1 journée non terminée »; excluded days named: « Sans saisie : sam., dim. », « Sans plan : lun. »), the chart (canvas `data-chart-src="/api/macros/semaine/{monday}?nutriment={key}"`) and its table: Jour (link to `/macros/{date}`), Mangé, Cible, Écart, État (« terminée » / « non terminée » / « sans saisie »; « partiel » appended). Scripts are loaded when at least one chart is drawn (`{% block scripts %}`, as `progress.html` / `body.html`); a macro with no entry all week and no target shows a muted line instead of its chart.

**Navigation and link** (D-335): `web/navigation.MENUS` « Progression » gains `_link("macros", "/macros", "nav.macros")` after « Corps » (the `/macros` prefix covers `/macros/…`; `/api/macros/…` never renders a header). The « Nutrition » day view links to the page from the plan panel `food_log_plan.html` (line `plan-links`: one more `.inline-link` « Graphiques des macros » → `/macros/{view.date}`); no change to `food_log_day.html`, `food_log_entry_form.html`, recipe templates or `routes/food_log.py` (N6 is editing beside them). The panel is re-rendered on every write with `view` in its context, so the link stays.

**Display** (`web/display.py`, thin wrappers on `fr.json`): `macro_day_label(date_text)` (« lun. 14/12 », `weekday` + `short_date`), `macro_basis(total)`, `macro_excluded(dates)`. Everything else reuses `plan_label`, `plan_progress`, `judgement`, `amount`, `kcal`, `day_title`, `short_date`.

### 5. Chart JSON and script (D-334)

`web/charts.py` gains, beside the unchanged `chart_json` (its frame part — `group`, `decimal`, `unit`, `axis`, `tooltip`, `scale`, `step` — is factored into a private `_frame` both call, and `_series_json` is reused):

```python
@dataclass(frozen=True)
class CategorySeries:
    label: str
    kind: str                         # "bars" | "target" (also "line" | "points")
    unit_kind: str                    # domain.units kind of the values
    values: Sequence[int | None]      # canonical, one per label; None = no bar / no marker
    texts: Sequence[str | None] | None = None   # tooltip texts; default units.column_number
    open: Sequence[bool] | None = None          # per value: drawn hollow (day not complete)

def category_json(show, catalog, *, labels, titles, series, axis_key, unit_key, horizontal=False) -> dict
```

Shape (week, energy; `null` = nothing drawn, never 0):

```json
{"group": " ", "decimal": ",", "unit": "kcal", "axis": "Énergie", "tooltip": "{label} : {value} kcal",
 "scale": "count", "step": null, "index_axis": "x", "zero": true,
 "titles": ["lun. 14/12", "mar. 15/12 · non terminée", "…"], "labels": ["lun. 14/12", "…"],
 "series": [
  {"label": "Mangé", "kind": "bars", "values": [1800.0, 2100.0, null, …], "texts": ["1 800", "2 100", null, …],
   "open": [false, true, false, …]},
  {"label": "Cible", "kind": "target", "values": [2500.0, 2200.0, 2200.0, …], "texts": ["2 500", …]}]}
```

Day chart: `index_axis: "y"`, labels = the four macro names, unit `""`, axis « % de la cible », scale `decimal`, bars = `percent_tenths` through `units.chart_number(PERCENT)`, texts = « 1 800 / 2 500 kcal (72 %) » (`show.plan_progress` + percent), target series = 100 for each macro with a target, `null` otherwise (and its bar `null`).

`domain/units.chart_number` gains `NUTRIENT` → grams (`round(value / 1000, 1)`); `charts.SCALES` gains `NUTRIENT: "decimal"` (energy stays `count`).

`static/js/progress-chart.js` (extended, no parallel script; still no text, no rule, no conversion): chart `type` is `"bar"` when a series has kind `bars`, each dataset gets its own `type` (`bar` for `bars`, `line` otherwise); kind `target` is a `line` dataset with `showLine: false`, `pointStyle: "line"`, a wide `pointRadius` and `rotation: 90` when `index_axis` is `"y"`; `indexAxis` from `index_axis` (absent → `"x"`); the value axis (`y`, or `x` when horizontal) gets `beginAtZero` when `zero` and carries the title and ticks; a bar whose `open[i]` is true gets a transparent fill and the series colour as border (per-point `backgroundColor` array). Colours stay tokens (`--chart-1` bars, `--chart-2` targets by series index). CSP unchanged: no inline style or script, Chart.js already vendored, the canvas is sized by the CSSOM.

### 6. Error handling

Read-only page: an invalid date → 404 page; unknown nutrient or non-Monday on the JSON → 404 JSON; a chart fetch failure shows `[data-chart-error]` and the table stays (the table is server-rendered, so the page reads without scripts). Nothing is written.

### Responsibility map — new and changed rows

| Responsibility | Implementation |
|---|---|
| Each day of a range with totals, energy, plan and judgement (one read; N7 and G1) | `services/nutrition_days.nutrition_days_in` (new) |
| Macro rules: the four macros, percent of a target, week total over counted days, the week of a day | `domain/macros` (new); week start `domain/indicators.monday` (made public) |
| Macro page views (day, week) | `services/macros` (new) |
| Macro routes (day, week, chart JSON) | `web/routes/macros` (new) |
| Chart JSON shape: date series (progress, body) and category bars with targets (macros) | `web/charts.chart_json`, `web/charts.category_json` (row extended) |

Reused, not copied: `food_log.day_totals_in`, `energy.days_energy`, `nutrition_plans.plans_between`, `domain.nutrition_plans.plan_on` / `judge` / `Judgement`, `domain.foods.Amounts` / `Nutrients`, `indicators.rounded_ratio`, `units.chart_number` / `column_number`, `Display.plan_label` / `plan_progress` / `judgement` / `amount` / `kcal` / `day_title` / `weekday` / `short_date`, `requests.today`, `domain.timestamps.parse_day`, `progress-chart.js`, the progress / body chart markup and `.data-table`, `.day-nav`.

## Rejected options

- **A second composition of totals + energy + plans in `services/macros`**: G1 already has it; copying would be a second implementation (invariant 2). Extracting `nutrition_days_in` costs one refactor of G1.
- **Changing `routes/food_log.day_panels` now**: same numbers, but a parallel milestone (N6) is editing that area; a test pins the equality instead.
- **Week charts through `chart_json` with all seven dates**: its axis is derived from the points (an empty day vanishes) and its labels are dates only; the day chart's categories are macros, not dates. A small `category_json` beside it shares the frame and series code.
- **A separate `macros-chart.js`**: a parallel script for the same Chart.js drawing; extending `progress-chart.js` keeps one script.
- **Native `<meter>` / CSS bars for the day**: cannot mark the target and an excess cleanly, and the roadmap asks for Chart.js with the same data table.
- **Day chart in absolute units, one chart per macro**: four charts for four bars on a phone; the percent chart compares the four at a glance, the numbers stay in the rows.
- **Week target sum over all seven days**: an unlogged or future day would show a large « remaining »; over days with a plan only but every eaten day: eats without a target inflate the sum.
- **Zero for days without entries**: the roadmap asks for empty (`null`), and a zero would read as a fasting day.
- **One JSON for the four week charts**: the script draws one canvas per URL; four small cached-free reads stay far below 1 s.

## Impacts

- Decisions (new, none superseded): D-330 (page, paths, views, redirect, bounds), D-331 (one computation: `nutrition_days_in`, G1 refactor, reused texts « default, to confirm »), D-332 (week total over counted days « default, to confirm », week Monday–Sunday in the calendar zone), D-333 (day chart in percent of the target « default, to confirm »), D-334 (chart JSON: `category_json`, kinds `bars` / `target`, `open`, `index_axis`, `zero`, `NUTRIENT` grams; hollow not-complete days « default, to confirm »), D-335 (menu entry « Macros » in Progression and the plan-panel link). Refine D-068, D-087, D-145, D-150, D-175, D-180, D-260.
- No migration, no schema, no export change (`format_version` unchanged), nothing stored (invariant 9).
- Docs: `docs/architecture.md` (map rows above, flow « Macros »), `CLAUDE.md` of `domain` (`macros`, `indicators.monday`, `units.chart_number`), `services` (`nutrition_days`, `macros`, `goal_progress` row), `web` (`routes/macros`, `charts`, `navigation`, templates, `pages/macros.css`, `progress-chart.js` row), `docs/ui-spec.md` « N7 — Macros » (ui-designer), `CHANGELOG.md`, the `CLAUDE.md` performance command line for the new test.
- Shared files kept additive for N6: `fr.json` (new `macros.*`, `nav.macros` keys only), `food_log_plan.html` (one link), `navigation.py` (one link), `architecture.md`, `CHANGELOG.md`.
- Layering: `domain/macros` imports only `domain` modules; `services/nutrition_days` imports services and domain; `tests/unit/test_layering.py` unchanged.

## Test plan

### « Done when » → tests

| Criterion | Tests |
|---|---|
| Plan 2 200 kcal / 150 g, day 1 800 kcal / 120 g + a 300 kcal session → 1 800 vs 2 500 kcal, 120 vs 150 g, remaining text with thousands separator | Integration `tests/integration/test_n7_done_when.py`: plan through `services/nutrition_plans.create`, a quick entry 1 800 kcal / 120 g (N5), a closed session whose `DayEnergy.exercise_net == 300` (asserted first). `GET /macros/{day}` contains « 1 800 / 2 500 kcal » (U+202F), « Restant : 700 kcal », « 120 / 150 g », « Restant : 30 g »; `GET /api/macros/jour/{day}` energy bar 72.0, target 100, text « 1 800 / 2 500 kcal (72 %) ». |
| Numbers equal the « Nutrition » day view and plan panel (one computation) | Same file: for the acceptance day and for a day with a recipe, food entries and a partial food, `services/macros.day_macros(...).day.judgements` equals `nutrition_plans.day_plan(engine, user, day, food_log.day(...).totals, energy=energy.day_energy(...).target).judgements` field by field; the plan-panel texts of `GET /nutrition/{day}` appear verbatim on `GET /macros/{day}`. |
| Week: seven days, totals vs sum of targets, moves between weeks; a day without plan shows eaten only | Same file: plan covering Tue–Sun only, entries Mon–Fri, Thu not complete. `GET /api/macros/semaine/{monday}?nutriment=energy`: 7 labels, `values[5]` and `[6]` `null`, target `values[0]` `null`, `open[3]` true, others false; titles of Thu end « non terminée ». Page: week total over Tue–Fri (4 counted days, 1 non terminée), « Sans saisie : sam., dim. », « Sans plan : lun. »; Monday's row shows eaten only. Previous / next links point to `monday ∓ 7`; `GET /macros/semaine/{wednesday}` → 303 to its Monday; `/macros/semaine` → this week. |
| Under 1 s for a year of data | `tests/integration/test_macros_performance.py` (`timing`, as `test_body_performance.py`): a year of daily entries (food and quick), a plan per quarter, three sessions a week, daily weights; median of 10 < 1 s for `GET /macros/{day}`, `GET /api/macros/jour/{day}`, `GET /macros/semaine/{monday}` and each of the four week JSONs. |
| Browser checks at 360 and 1280 px | `tests/e2e/test_macros_pages.py` (Chromium; WebKit when installed): day and week pages, light and dark; no horizontal scroll; every target ≥ 48 px; each canvas `data-chart-state="ready"`; no inline script or style, no external resource; « Progression » → « Macros » in two taps; the plan-panel link reaches `/macros/{date}`. |
| Chart JSON and the empty, partial and no-plan cases | Below. |

### Other tests

- `tests/unit/test_macros.py`: `percent_tenths` (1 800 / 2 500 → 720; half up at .05; above 100 %); `week_total`: all days counted; a day without entries excluded and listed; a day without plan excluded and listed; protein target missing on one plan day; partial union; `open_days`; no counted day but entries → `eaten_only`; no entries at all → both None; energy sums use each judgement's raised target; `week_of` for a Monday, a Sunday, across a year end.
- `tests/unit/test_indicators.py`: `monday` (public) unchanged behaviour.
- `tests/unit/test_units.py`: `chart_number(NUTRIENT, 120_000) == 120.0`, `12_345 → 12.3`.
- `tests/unit/test_charts.py`: existing `chart_json` outputs unchanged; `category_json` keys (`index_axis`, `zero`), `null` kept, `open` passed through, `texts` override, default texts through `column_number`, horizontal flag, empty series list.
- `tests/unit/test_navigation.py`: `/macros`, `/macros/2026-12-19`, `/macros/semaine/2026-12-14` → `Current("progress", "macros")`; `/api/macros/…` → None.
- `tests/integration/test_nutrition_days.py`: `nutrition_days_in` over a range (judgements, `plan` None, totals of empty days, energy target); G1 suite (`test_goal_progress*`) green unchanged after the refactor; query count bounded (no per-day query).
- `tests/integration/test_macros_routes.py`: every route; invalid date 404; unknown `nutriment` 404; non-Monday JSON 404; `/api/` origin check and `no-store`; empty day (no entry: « Rien de saisi ce jour. », no bars); partial day (« partiel » on the row and in the table); day without plan (no canvas, `plan.none_day`, eaten only); week without any plan (eaten-only totals, target series all `null`); week with no entry and no plan (no chart, muted line); `date.min` / `date.max` neighbours.
- Template audits (every string from `fr.json`, no inline style / script) cover the new templates automatically.
- Front: `progress-chart.js` changes checked by the e2e (bars, target markers, hollow bars) and the existing progress / body e2e stay green.

## Commit plan

Branch: the session's designated branch. Footer `Milestone: N7`. Each commit green.

1. `refactor(services): share the judged nutrition days of a range` — `services/nutrition_days.py`, `goal_progress` on it, `indicators.monday` public, tests, `services/CLAUDE.md`, decision D-331.
2. `feat(web): add bar and target kinds to the shared chart JSON` — `domain/units.chart_number` `NUTRIENT`, `web/charts.category_json`, `progress-chart.js`, unit tests, D-334.
3. `feat(nutrition): add the Macros page, day and week` — `domain/macros.py`, `services/macros.py`, `web/routes/macros.py`, templates, `pages/macros.css`, `navigation.py`, `food_log_plan.html` link, `display.py`, `fr.json`, integration / performance / e2e tests, `docs/ui-spec.md` « N7 », `domain` / `web` `CLAUDE.md`, D-330, D-332, D-333, D-335.
4. `docs(docs): close milestone N7` — `docs/architecture.md`, `CHANGELOG.md`, root `CLAUDE.md` command line for the performance test.

## New French strings (keys for `web/locales/fr.json`; the ui-designer finalises texts)

`nav.macros` (« Macros »), `macros.title`, `macros.see_week` (« Voir la semaine »), `macros.see_day`, `macros.journal_link` (« Journal du jour »), `macros.no_target` (« Pas de cible »), `macros.no_entries` (« Rien de saisi ce jour. »), `macros.day_open` (« Journée non marquée terminée »), `macros.exercise_part` (« dont {kcal} d'exercice »), `macros.week_heading` (« Semaine du {first} au {last} »), `macros.prev_week`, `macros.this_week`, `macros.next_week`, `macros.week_total` (« Total de la semaine »), `macros.week_basis` (« Sur {count} jours avec saisie et cible »), `macros.week_open_days` (« {count} journée(s) non terminée(s) »), `macros.week_without_entries` (« Sans saisie : {days} »), `macros.week_without_target` (« Sans plan : {days} »), `macros.week_nothing`, `macros.state.complete` / `open` / `empty`, `macros.chart.eaten` (« Mangé »), `macros.chart.target` (« Cible »), `macros.chart.percent_axis` (« % de la cible »), `macros.chart.day_label` (« {weekday} {date} »), `macros.chart.open_title` (« {date} · non terminée »), `macros.chart.text` (« {progress} ({percent} %) »), `macros.chart.error`, `macros.chart.table_toggle`, `macros.column.day` / `nutrient` / `eaten` / `target` / `gap` / `state`, `plan.macros_link` (« Graphiques des macros »). Reused: `plan.progress`, `judgement.*`, `plan.nutrient.*`, `food_log.partial`, `plan.none_day`, `plan.define`, `food_log.prev` / `next` / `today`, `progress.chart_tooltip`, unit keys.

## UI design

Author: ui-designer, 2026-12-19, autonomous mode. Choices marked « default, to confirm » are reversible by text or CSS only. No new dependency, script, colour, token or breakpoint (Chart.js and `progress-chart.js` already shipped). New file `static/css/pages/macros.css`, tokens only.

### Task and decision

Task: « Where am I against what I can eat today, and how was my week? ». Decisions: eat more or less for the rest of the day (day view, read in a few seconds on a phone, after a meal), and judge whether the week held (week view, mostly desktop). Order: numbers in text first (they carry the decision), chart second (the shape), data table last (the accessible equivalent). Read-only page: no input, no keyboard, no confirmation.

### Day view `/macros/{date}` (`macros_day.html`)

```
360 px                               1280 px (one column, max-width as the other pages)
Macros                               Macros                    [< Veille][Aujourd'hui][Lendemain >]
Sam. 19 décembre 2026                Sam. 19 décembre 2026     Voir la semaine · Journal du jour
[<][Aujourd'hui][>]
Voir la semaine · Journal du jour    Énergie       1 800 / 2 500 kcal   Restant : 700 kcal
                                       dont 300 kcal d'exercice
Énergie                              Protéines     120 / 150 g          Restant : 30 g
 1 800 / 2 500 kcal                  Glucides      ...
 Restant : 700 kcal                  Lipides       ...
 dont 300 kcal d'exercice            Journée non marquée terminée
Protéines                            [ bar chart, 4 horizontal bars, ~240 px high ]
 120 / 150 g   Restant : 30 g        Mangé (bar) / Cible (marker)
...                                  > Voir les données (table)
[chart 100% wide, 220 px]
> Voir les données
```

- Rows reuse `.plan-rows` / `.plan-row` (label | value | state; stacked label/value/state at 360 px, grid from 40rem as the N4 panel) so the page reads like the day view panel. Value right-aligned, tabular figures.
- Row states: with target = `plan_progress` + `judgement` (+ « partiel » `.partial`; `over_cap` never occurs, macros are targets; an excess stays neutral, D-152, with the word « Dépassé de … » carrying it, not colour). No target: eaten only + `.muted` « Pas de cible ». No entry: « — » for eaten, targets shown, one `p.muted` « Rien de saisi ce jour. » above the rows, no chart bars.
- Day not complete: `p.muted` « Journée non marquée terminée » under the rows (shown only when the day has entries).
- Chart (only with a plan and at least one entry): horizontal bars in percent of the target, marker at 100 %, axis title « % de la cible ». Bars over 100 % simply pass the marker. Height set through the CSSOM by the script (4 bars: about 220 px at 360 px, 260 px at 1280 px; default, to confirm). Legend `.chart-legend`: « Mangé » (item 1, bar swatch), « Cible » (item 2, marker swatch).
- Table under the chart in `<details class="chart-data">`, closed: columns Nutriment | Mangé | Cible | Écart, same texts as the rows (« Restant : 700 kcal » in Écart), numbers right-aligned.
- No plan: no chart; `plan.none_day` and the `.button` `plan.define`; the rows show eaten only with « Pas de cible ».
- Day navigation reuses the `.day-nav` markup and `food_log.prev/next/today` keys (links, `aria-label` with the target date as the food log does). Neighbours absent at `date.min` / `date.max`: the link is omitted.

### Week view `/macros/semaine/{monday}` (`macros_week.html`)

```
360 px                                  1280 px
Macros                                  Macros
Semaine du 14/12 au 20/12               Semaine du 14/12 au 20/12   [<Précédente][Cette semaine][Suivante>]
[< Semaine précédente]
[Cette semaine]                          Énergie
[Semaine suivante >]                     Total de la semaine  7 400 / 8 800 kcal   Restant : 1 400 kcal
                                         Sur 4 jours avec saisie et cible · 1 journée non terminée
Énergie                                  Sans saisie : sam., dim. · Sans plan : lun.
Total de la semaine                      [ 7 bars + 7 target markers, 260 px ]
 7 400 / 8 800 kcal                      > Voir les données (Jour | Mangé | Cible | Écart | État)
 Restant : 1 400 kcal                    Protéines ... (same block x4, in MACROS order)
 Sur 4 jours avec saisie et cible
 · 1 journée non terminée
 Sans saisie : sam., dim.
 Sans plan : lun.
[chart 100% wide, 240 px]
> Voir les données
```

- One `<section aria-labelledby>` per macro with `h2`; the four sections stack on both widths (a chart needs the width; no two-column grid, default, to confirm). Week navigation is three `.button` links (48 px) in a `<nav aria-label>`; at 360 px they wrap, previous / this week / next in that order; « Cette semaine » is `aria-current` and omitted-as-link (plain disabled-looking text is avoided: it is shown as the current item with `aria-current="page"`) when the shown week is this one.
- Chart: 7 category labels « lun. 14/12 » at 1280 px; at 360 px the script shows labels as « lun. » only via `maxRotation 0` and auto-skip off is avoided: labels are `lun.`-style short (`weekday` abbreviation, no date) in the axis and the full « lun. 14/12 » in the tooltip title (`titles`). Hence `labels` = short weekday, `titles` = « lun. 14/12 » (+ « · non terminée »). The `macros.chart.day_label` key is for the tooltip title and the table; the axis label key is `macros.chart.axis_day` (« {weekday} »).
- Bars `--chart-1` filled; a day not complete: same bar hollow (transparent fill, 2 px border, `--chart-1`); day without entry: no bar (empty, not zero); target: short horizontal marker per day in `--chart-2`, absent for a day without target (no plan or no target for that macro). Not colour only: the hollow style, the legend (« Mangé », « Mangé, journée non terminée », « Cible ») and the table « État » column carry the meaning. The legend gains the hollow item only when at least one day is open.
- Table: `Jour` (row header, link to `/macros/{date}` as `.inline-link`, « lun. 14/12 »), `Mangé`, `Cible`, `Écart`, `État` (« terminée », « non terminée », « sans saisie »; « partiel » appended in `.partial`). Empty cells show « — », never 0. `Écart` reuses `judgement` text (« Restant : … » / « Dépassé de … »), « — » without target.
- Macro with no entry all week and no target: no chart, one `p.muted` « Rien de saisi cette semaine. » (`macros.week_nothing`), the table is dropped. Macro with entries but no target all week: chart with bars only (no target series), total line = eaten only + « Pas de cible ».
- Week total line: `plan_progress` + `judgement` of `WeekTotal.judgement`; partial adds « partiel »; no counted day but entries: eaten only (`show.amount`). Basis line wording from `macro_basis` (singular and plural by count: « 1 jour », « 4 jours »; « 1 journée non terminée », « 2 journées non terminées »), the exclusion lines `p.muted` only when non-empty.

### States (both views)

- Loading: the table and texts are server-rendered, so the page is complete without scripts; the canvas container is `hidden` until the script draws (as `progress.html`), no spinner.
- Chart error: `[data-chart-error]` « Le graphique n’a pas pu être chargé. Les données restent dans le tableau. » (role unchanged: static text revealed, as the progress page); table stays.
- Empty: day with no entry (above), week with none (muted line per macro; if all four are empty, one `p.muted` « Rien de saisi cette semaine. » replaces the four sections and the scripts are not loaded). Future day or week: same empty states, no special case.
- Success: not applicable (read only). Error pages: 404 page for an invalid date.

### Accessibility and focus

- Heading order `h1` Macros, `h2` per macro (week) / « Graphique » `h2` (day, visually shown « Mangé et cible en % »; default, to confirm). Canvas `role="img"` with `aria-labelledby` the `h2` and a `figcaption` summary (day: « Mangé en pourcentage de la cible, quatre nutriments »; week: « Mangé par jour et cible par jour »), the data table is the accessible equivalent. Contrast: `--chart-1` / `--chart-2` are ≥ 4.5:1 on both themes (tokens.css); hollow border 2 px.
- Tab order: day navigation, « Voir la semaine », « Journal du jour », (rows are text), `<summary>` of the table, table links (week). Visible focus from the existing `:focus-visible` rule. Links ≥ 48 px (`.button`, `.inline-link` get the existing min-height; table links in cells are 48 px high rows).
- Sections are `<ul>` / `<table>` with `<caption class="visually-hidden">` (`macros.chart.table_caption`). No colour-only meaning anywhere (see above).
- 360 px: no horizontal scroll; the table's `.data-table` wrapper is the last fallback, the five week columns fit with the short « Jour » cell « lun. 14/12 » and `State` text wrapping.

### Navigation, links

- Header: « Progression » menu gains « Macros » after « Corps » (`nav.macros`); current page highlighting through the existing `Current("progress", "macros")`.
- `food_log_plan.html`: in `p.plan-links` a third link `<a class="inline-link" href="/macros/{{ view.date.isoformat() }}">` « Graphiques des macros » placed first: « Graphiques des macros · Gérer les plans · Aliments exclus ». It shows with and without a plan. Nothing else in the Nutrition templates changes (`food_log_entry_form.html` and recipe templates are N6's).

### Style (`pages/macros.css`, loaded as the other page sheets; tokens only)

`.macros-head` (title + nav, wraps), `.macro-section` (spacing between sections), `.macro-total` (large tabular value line, weight 600, no new size: the existing `--font-size-lg` step), `.macro-basis` (muted small), `.chart--macro-day` and `.chart--macro-week` (heights above, set through the stylesheet's `min-height`, the script sets the CSSOM height as for the other charts), reuse of `.plan-rows`, `.plan-row`, `.day-nav`, `.chart-legend`, `.chart-data`, `.data-table`, `.partial`, `.muted`. The legend hollow swatch: transparent background, 2 px `--chart-1` border. Checked at 360 and 1280 px, light and dark.

### New fr.json keys (additive; texts final unless « default, to confirm »)

| Key | Text |
|---|---|
| `nav.macros` | Macros |
| `macros.title` | Macros |
| `macros.see_week` | Voir la semaine |
| `macros.see_day` | Voir le jour |
| `macros.journal_link` | Journal du jour |
| `macros.no_target` | Pas de cible |
| `macros.no_entries` | Rien de saisi ce jour. |
| `macros.day_open` | Journée non marquée terminée |
| `macros.exercise_part` | dont {kcal} d’exercice |
| `macros.day_chart_heading` | Mangé et cible en % |
| `macros.day_chart_summary` | Mangé en pourcentage de la cible, pour chaque nutriment. |
| `macros.week_chart_summary` | Mangé par jour et cible par jour. |
| `macros.week_heading` | Semaine du {first} au {last} |
| `macros.week_nav` | Navigation entre les semaines |
| `macros.prev_week` | Semaine précédente |
| `macros.this_week` | Cette semaine |
| `macros.next_week` | Semaine suivante |
| `macros.week_total` | Total de la semaine |
| `macros.week_basis.one` / `.other` | Sur {count} jour avec saisie et cible / Sur {count} jours avec saisie et cible |
| `macros.week_open_days.one` / `.other` | {count} journée non terminée / {count} journées non terminées |
| `macros.week_without_entries` | Sans saisie : {days} |
| `macros.week_without_target` | Sans plan : {days} |
| `macros.week_nothing` | Rien de saisi cette semaine. |
| `macros.state.complete` | terminée |
| `macros.state.open` | non terminée |
| `macros.state.empty` | sans saisie |
| `macros.chart.eaten` | Mangé |
| `macros.chart.eaten_open` | Mangé, journée non terminée |
| `macros.chart.target` | Cible |
| `macros.chart.percent_axis` | % de la cible |
| `macros.chart.axis_day` | {weekday} |
| `macros.chart.day_label` | {weekday} {date} |
| `macros.chart.open_title` | {date} · non terminée |
| `macros.chart.text` | {progress} ({percent} %) |
| `macros.chart.error` | Le graphique n’a pas pu être chargé. Les données restent dans le tableau. |
| `macros.chart.table_toggle` | Voir les données |
| `macros.chart.table_caption` | Mangé et cible, avec l’écart. |
| `macros.column.day` / `nutrient` / `eaten` / `target` / `gap` / `state` | Jour / Nutriment / Mangé / Cible / Écart / État |
| `plan.macros_link` | Graphiques des macros |

Reused: `plan.progress`, `judgement.*`, `plan.nutrient.*`, `food_log.partial`, `plan.none_day`, `plan.define`, `food_log.prev` / `next` / `today`. The architect's list keys `macros.chart.error` / `table_toggle` keep their names; `.one` / `.other` pairs follow the plural convention already in `fr.json` (the developer adapts to the existing plural helper, as other `count` strings do). The chart JSON texts (labels, titles, tooltips) come from these keys through `Display`, never from the script.
