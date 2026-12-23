# N12 — Week progress against the planned targets (design note)

Status: APPROVED FOR AUTONOMOUS MODE. Implements roadmap « Release 2.5.0 » → N12. New decisions D-410 to D-416 (range D-410–D-419), drafted below for the documentation agent to copy into `docs/decisions.md`. No decision is superseded (D-410 is a different indicator from D-332, see there), no stored or exported format changes, no Alembic revision, no data at risk; the behaviour is the one the roadmap describes. Choices marked « default, to confirm » are reversible by code or text.

**Defaults to confirm by the user:**
1. **Week target = every day of the week that has a target**, past, today and future, with eaten 0 on a day without entries (D-410). The energy target of a past day or today is raised by its logged exercise, a future day counts the plan's base target, so the energy denominator grows when a session is logged (D-411).
2. **Days without a target are left out of both sums** (eaten on them is not counted, and named) (D-410).
3. **« Prévu à ce jour » marker** per bar, current week only: the share of the week target belonging to the ended days (days before today, plus today once marked complete, N3) (D-412).
4. **Placement**: second section, after « Bilan de la semaine » (N11) and before « Énergie » (D-413).
5. **Text « 8 400 / 14 700 kcal · 57 % »** (roadmap form, new key), while the day chart keeps « 1 800 / 2 500 kcal (72 %) » (D-414).

## Context

Request (2026-12-23, roadmap N12): on the « Macros » week page, a bar chart showing, for the energy and each macro, the share of the week's planned target already eaten.

Current state (read in the code):
- `services/nutrition_days.nutrition_days_in` judges **every** day of the range that a plan covers, entries or not (`judge(plan.targets, total.amounts, energy=days[day].target)`): a future or unlogged day has a judgement for each planned nutrient, with eaten 0. The energy target is `DayEnergy.target` = plan base + the day's net exercise kcal (D-087, D-175); a day with no session yet (every future day) has the base target. A day without a plan has no judgements.
- `services/macros.week_macros` → `MacrosWeek(days: 7 × DayMacros, totals: PeriodTotal per macro)`. `DayMacros.judgements[key]` carries eaten, the (raised) target and `partial`; `eaten` is None without entries.
- `domain/macros`: `period_total` (D-332: counted days only, an entry **and** a target), private `_sum_judgement(key, days)` (sums targets and eaten of the given days, judges them with `nutrition_plans.judge`), `percent_tenths`, `percent`, `running_gaps` (N11).
- `web/routes/macros.day_chart` already draws exactly the needed shape for one day: horizontal bars at `percent_tenths(eaten, target)` (`units.PERCENT`), a `target` series at `FULL` (100 %), texts through `plan_progress`, `horizontal=True`; no maximum on the value axis, so a bar past 100 % is drawn in full (D-333).
- `static/js/progress-chart.js` draws `bars`, `target` (line marker, rotated when horizontal) and `points` (shape marker, no line) in one horizontal bar chart; markers above bars (`order`, D-403). Nothing to add.

D-332 rejected « summing the target over all seven days » **for the week total**, whose question is « over the days I logged, am I on target? ». N12 asks another question, « how much of the week's plan have I eaten so far? », whose denominator is by definition the whole week's plan. Both stay: `PeriodTotal` unchanged, a new indicator beside it.

## Chosen design

### 1. Domain — `domain/macros.py` (pure)

```python
@dataclass(frozen=True)
class WeekProgress:
    """One macro over a week against the whole week's plan (D-410 to D-412): `judgement` of the sums
    over every day with a target for `key` (None when no day has one), `expected` the target of the
    ended days (None when `today` is not in the period), the days with a target and those without."""

    key: str
    judgement: Judgement | None
    expected: int | None
    planned_days: int
    without_target: tuple[date, ...]


def week_progress(key: str, days: Sequence[DayMacros], today: date) -> WeekProgress:
    """Eaten so far against the sum of the targets of every day of `days` that has one for `key`
    (past, today and future; a day without entries adds its target and eats 0). A day ends before
    `today`, or on `today` once marked complete; `expected` sums the ended days' targets."""
```

- Sums through the existing private `_sum_judgement(key, planned)` where `planned = [d for d in days if key in d.judgements]` (one sum rule, one `judge`). Unit test pins that a day without entries judges eaten 0 and not partial; if not, `_sum_judgement` is not changed and the developer says so.
- `partial` comes from the judgement (a planned day whose `key` is incomplete).
- `expected`: None when `today not in` the dates (past and future weeks); else the sum of `judgements[key].target` of planned days with `local_date < today`, or `== today` and `complete`. The ratios are `percent_tenths` / `percent` (reused) at the caller, as `day_chart` does.
- `today` is passed in (the route's `requests.today`, `calendar.time_zone`, D-065); no clock read.

### 2. Services — none changed

`week_macros` already holds everything; the route calls `week_progress(key, week.days, today)` per key of `MACROS`, as it calls `running_gaps`. No new query.

### 3. Web — `web/routes/macros.py`, templates, `fr.json`

**Shared bars** (invariant 2): the bar, text and 100 % marker construction of `day_chart` moves into a private `_percent_series(request, show, judged: Mapping[str, Judgement | None], text_key)` → `(bars, texts, marks)`, called by `day_chart` (key `macros.chart.text`, output unchanged, pinned by the existing tests) and by the new `progress_chart`.

**Chart JSON** (D-413): `GET /api/macros/semaine/{monday}/avancement` → `progress_chart(request, week, today)`; invalid date, non-Monday, past-calendar week → 404 (`_monday`, `_week`); `/api/` origin check and `no-store` (D-047).

```json
{"…frame…": "", "axis": "% de la cible", "index_axis": "y", "zero": true,
 "labels": ["Énergie", "Protéines", "Glucides", "Lipides"], "titles": ["…same…"],
 "series": [
  {"label": "Mangé", "kind": "bars", "values": [571.4, 640.0, 520.0, 1080.0],
   "texts": ["8 400 / 14 700 kcal · 57 %", "…", "…", "756 / 700 g · 108 %"]},
  {"label": "Cible de la semaine", "kind": "target", "values": [1000, 1000, 1000, 1000]},
  {"label": "Prévu à ce jour", "kind": "points", "values": [428.6, 428.6, 428.6, 428.6],
   "texts": ["6 300 kcal · 43 %", "…"]}]}
```

- A nutrient without a week target: `null` bar, marker and point (nothing drawn), as D-334.
- The `points` series only when `expected` is not None and above 0 for some nutrient (current week, at least one day ended); `null` where 0. Shape differs from the 100 % line marker and the bar, so not told by colour alone.
- No value-axis maximum: a bar past 100 % is drawn to its length (D-333 behaviour, existing script).

**Page** (`macros_week.html` includes a new partial `_macro_progress.html`; context `progress` from `_week_context`: one `WeekProgress` per macro plus `is_this_week`): section `#avancement-semaine`, h2 « Avancement de la semaine », shown whenever `any_data`, after `_macro_balance.html`:
- At least one macro with a week target: one text row per macro, `show.plan_label(key)` then `macros.progress.text` (« 8 400 / 14 700 kcal · 57 % ») with « partiel »; a macro without target « Pas de cible » (`macros.no_target`, reused). Then the basis lines: `macros.progress.basis` (« Cible de la semaine : {count} jours avec plan ») and, when some days lack a plan, `macros.progress.without_target` (« Sans plan, non comptés : lun., mar. »); on the current week `macros.progress.energy_note` (« L'énergie prévue inclut l'exercice déjà enregistré ; les jours à venir comptent la cible de base. »). Legend (bars ■, « Cible de la semaine » line marker, « Prévu à ce jour » point when drawn), canvas `data-chart-src`, error text, figcaption; data table `<details class="chart-data">`: Nutriment, Mangé, Prévu, %, and on the current week « À ce jour » (%), « — » where no target.
- No macro with a week target (no plan covers any day): no chart, muted `macros.progress.none` (« Aucun plan ne couvre cette semaine. »).
- Nothing eaten but a plan: full section, bars of 0 % (eaten 0 is a fact here, not an empty day), markers drawn.
- No data at all: no section (`macros.week_nothing` stays). `any_chart` is also true when the progress chart is drawn.

Final wording, layout at 360 / 1280 px and states: ui-designer, in `docs/ui-spec.md` « N12 — Avancement de la semaine ».

### 4. Error handling

Read only, nothing written. Bad dates → 404 JSON; chart fetch failure → `[data-chart-error]`, text rows and table stay (server-rendered).

### Responsibility map — changed rows

| Responsibility | Implementation |
|---|---|
| Macro rules (… + eaten against the whole week's plan and the ended days' share, N12) | `domain/macros.week_progress` / `WeekProgress` (row extended) |
| Macro routes (… + week progress chart JSON) | `web/routes/macros.progress_chart`, `GET /api/macros/semaine/{monday}/avancement`; `_percent_series` shared with `day_chart` |

Reused, not copied: `week_macros`, `nutrition_days_in`, `_sum_judgement`, `judge`, `percent_tenths` / `percent`, `FULL`, `category_json` / `CategorySeries` (no change), `progress-chart.js` (only the point border of section « UI design »), `Display.plan_label` / `plan_progress` / `nutrient` / `macro_day_label`, `.chart-legend`, `.chart-data`, `.data-table`.

## Decisions (drafts for `docs/decisions.md`, section « Week progress against the planned targets (N12, …) »)

**D-410 — Week progress of a macro = eaten ÷ week target, where the week target sums the target of every day of the week that has one for that macro (past, today, future) and eaten sums what was eaten on those same days (0 on a day without entries, a day not marked complete counts). Days without a target are left out of both sums and named. Rule: `domain/macros.week_progress(key, days, today)` → `WeekProgress`, judged by `_sum_judgement` (`nutrition_plans.judge`).** Default, to confirm. Refines D-332 without superseding it: `PeriodTotal` answers « on the logged days, am I on target? », this answers « how much of the week's plan is eaten? ». Rejected: eaten over all days with entries (eaten on a day without a plan would count against a plan that does not cover it), counted days only (the denominator would grow with logging, the share would never show what is left of the week).

**D-411 — The energy target of each day is N7's (D-087, D-331): a past day or today raised by its logged exercise, a future day the plan's base target; the week energy target therefore grows when a session is logged, and the page says so.** Default, to confirm. Rejected: base targets only (the percent would not match the day pages, a roadmap criterion), a forecast of future sessions.

**D-412 — On the current week only, a « Prévu à ce jour » marker per bar sits at the ended days' share of the week target: a day has ended when it is before `today` (`calendar.time_zone`, D-065) or is today and marked complete (N3). Not shown on past weeks (the 100 % mark says it) nor on future weeks, nor where the share is 0.** Default, to confirm. Rejected: days ended ÷ 7 (wrong when a plan starts mid-week or a training day raises the energy target), a time-of-day fraction of today (needs `now` and reads oddly before a meal).

**D-413 — « Avancement de la semaine » (`#avancement-semaine`) is the second section of `/macros/semaine/{monday}`, after « Bilan de la semaine » (D-400) and before « Énergie »; chart JSON at `GET /api/macros/semaine/{monday}/avancement` (404 as D-400, `/api/` origin check, `no-store`), built by `web/routes/macros.progress_chart` from the same `week_macros` read; no service change.** Default, to confirm (placement).

**D-414 — The chart is the day chart's shape (D-333) over the week: horizontal bars in percent of the week target, a `target` marker at 100 %, a `points` marker for « Prévu à ce jour », no axis maximum (past 100 % drawn in full); texts « 8 400 / 14 700 kcal · 57 % » (`macros.progress.text`, numbers grouped, U1); `_percent_series` is shared with `day_chart`. `web/charts` is unchanged; `progress-chart.js` only rings points drawn over bars with the surface colour.** Default, to confirm: the « · » text form here while the day chart keeps « (72 %) ».

**D-415 — States: no plan on any day of the week → no chart, a muted line; a plan but nothing eaten → 0 % bars with their markers; no data at all → no section.**

**D-416 — Nothing is stored, no migration, no export change (invariant 9); the week page and the progress JSON each render under 1 s (median of 10) over a year of data (`tests/integration/test_macros_performance.py` extended).**

## UI design

Task: during or after a week, see how much of the week's plan is already eaten, per macro. Decision served: eat more or less of one macro over the remaining days. Needed, in order: eaten against the week target with the percent, then what the plan expected by now, then what the figures count, then the shape and the exact values. Read only: no form, no confirmation. No new dependency, script, colour, token, breakpoint or stylesheet.

This section fixes the wording and takes precedence over section 3 where they differ (row days, figcaption sentence for the marker, table column « Cible », legend swatch).

### Placement

`section.section.macro-section#avancement-semaine`, after `#bilan-semaine`, before « Énergie » (D-413, default, to confirm). Heading `h2#titre-avancement` « Avancement de la semaine ».

### Layout, 360 px (current week, Wednesday not yet complete)

```
## Avancement de la semaine
Énergie                  8 400 / 14 700 kcal · 57 %
Prévu à ce jour : 6 300 kcal · 43 %
Protéines                     640 / 1 050 g · 61 %
Prévu à ce jour : 450 g · 43 %
Glucides                              (same shape)
Lipides                           Pas de cible
Cible de la semaine : 7 jours avec plan
La cible d'énergie inclut l'exercice enregistré ;
les jours à venir sont comptés sans exercice.
■ Mangé  ▬ Cible de la semaine
▪ Prévu à ce jour
 Énergie   |████████▪██    ┃
 Protéines |████████▪███   ┃
 Glucides  |███████ ▪      ┃
 Lipides   |
            0       50     100   % de la cible
Part de la cible de la semaine déjà mangée. Le trait
marque 100 %. Le petit carré marque la part prévue à
ce jour.
▸ Voir les données
```

A value too long for one line beside its label wraps inside the right column (`.plan-row` grid, `minmax(0, 1fr) auto`); no horizontal scroll.

Past 100 % (the axis grows, the 100 % mark moves left, nothing is clipped, no colour change):

```
 Lipides   |██████████████┃██        108 %
```

### Layout, 1280 px

```
## Avancement de la semaine
Énergie                                          8 400 / 14 700 kcal · 57 %
Prévu à ce jour : 6 300 kcal · 43 %
(three more rows)
Cible de la semaine : 7 jours avec plan
La cible d'énergie inclut l'exercice enregistré ; les jours à venir sont comptés sans exercice.
■ Mangé   ▬ Cible de la semaine   ▪ Prévu à ce jour
[ chart, full content width, 16.25rem high                                     ]
Part de la cible de la semaine déjà mangée. Le trait marque 100 %. …
▸ Voir les données
```

### Components and reuse

- Rows: `ul.plan-rows.macros-rows[aria-labelledby=titre-avancement]` > `li.plan-row` with `.plan-row__label` (`show.plan_label`), `.plan-row__value`, `.plan-row__state` (as the day page). No `data-state` (no coloured border).
- `.plan-row__value`: `macros.progress.text` with `plan_progress(judgement)` and `percent`. `.partial` « partiel » after it.
- State lines, only when they apply: `macros.progress.expected_line` (value `show.nutrient(key, expected)`, percent of the week target; only when `expected` > 0); `macros.progress.row_days` when this macro has fewer planned days than the count of the basis line.
- No « Restant » / « Dépassé de » here: « Bilan de la semaine » just above states it over counted days only, and two different « restant » figures would be read as an error.
- Basis: `p.macro-basis.muted`; the count is the days with a target for at least one of the four macros. Then `without_target` (only when some days have none), then `energy_note` (current week with an energy target only).
- `ul.chart-legend`: `--1 --bar` (« ■ »), `--2 --mark` (« ▬ »), `--3 --point` (« ▪ », only when the marker is drawn). `figure.chart-figure` > `div.chart.chart--macro-day` (four horizontal bars: same size as the day chart) > `canvas role="img" aria-labelledby="titre-avancement resume-avancement"`; `p.chart__error`; `figcaption#resume-avancement.muted`.
- `details.chart-data` > `.data-table__scroll[role=region][tabindex=0][aria-labelledby=donnees-avancement]` > `table.data-table`, `th scope="row"` = macro name.

Table, current week (five columns; past and future weeks, or no day ended: no « À ce jour »):

```
Nutriment   Mangé        Cible          %     À ce jour
Énergie     8 400 kcal   14 700 kcal    57 %  43 %
Lipides     300 g        —              —     —
```

Numbers in `.num` cells (right-aligned, tabular). Eaten and target through `show.nutrient` / `show.plan_target`. « Cible » (not « Prévu ») so that it is not confused with « Prévu à ce jour ». A macro without target keeps its eaten value only if the server holds one for planned days; otherwise « — ».

### States

| State | Display |
|---|---|
| No data at all in the week | No section; `macros.week_nothing` as today. |
| Entries, no day with a macro target | `h2`, muted « Aucun plan ne couvre cette semaine. ». No rows, legend, chart or table. |
| Plan, nothing eaten (includes a future week) | Full section, « 0 / 14 700 kcal · 0 % », no visible bar, 100 % marks drawn. |
| One macro without target | Row « Pas de cible », no bar or mark, « — » in the table. |
| Some days without plan | « Sans plan, non comptés : lun., mar. » |
| Current week, no day ended | No marker, legend entry, marker sentence, state line or « À ce jour » column. |
| Past or future week | Same: no « Prévu à ce jour » anywhere; no `energy_note`. |
| Past 100 % | Bar drawn in full past the mark; « 108 % » in the row and table. |
| Partial | « partiel » after the row value and after the table's eaten value. |
| Loading | Existing chart behaviour; rows and table are already in the page. |
| Chart failure / no script | `macros.chart.error`; rows and table stay. |
| Success | Not applicable (nothing written). |

### Accessibility, keyboard, colour

- The rows are the primary text equivalent, readable without the chart; the table repeats them. The canvas is not focusable and is labelled by the heading and the figcaption.
- Focus order: week navigation, Bilan (its summary, then table), « Voir les données » of this section, its table region when open, then « Énergie ». Global focus ring; the summary is 48 px (existing). No other control.
- Colours are the existing tokens, so light and dark follow: bars `--chart-1`, 100 % mark `--chart-2` (as on the day and week charts), marker `--chart-3` (third series, `rect` shape) with a 2 px `--color-surface` border so it stands out on the bar it sits on (green on blue alone is about 1.3:1). No red or green. No meaning by colour alone: a long bar, a vertical line and a small square differ by shape; the legend swatches differ by shape or size, the figcaption names the square, and every value is in text.

### Exact strings (`locales/fr.json`, additive)

| Key | French |
|---|---|
| `macros.progress.title` | Avancement de la semaine |
| `macros.progress.text` | {progress} · {percent} % |
| `macros.progress.expected_text` | {value} · {percent} % |
| `macros.progress.expected_line` | Prévu à ce jour : {value} · {percent} % |
| `macros.progress.target` | Cible de la semaine |
| `macros.progress.expected` | Prévu à ce jour |
| `macros.progress.basis.one` | Cible de la semaine : {count} jour avec plan |
| `macros.progress.basis.other` | Cible de la semaine : {count} jours avec plan |
| `macros.progress.row_days.one` | Cible sur {count} jour |
| `macros.progress.row_days.other` | Cible sur {count} jours |
| `macros.progress.without_target` | Sans plan, non comptés : {days} |
| `macros.progress.energy_note` | La cible d’énergie inclut l’exercice enregistré ; les jours à venir sont comptés sans exercice. |
| `macros.progress.none` | Aucun plan ne couvre cette semaine. |
| `macros.progress.summary` | Part de la cible de la semaine déjà mangée. Le trait marque 100 %. |
| `macros.progress.summary_expected` | Le petit carré marque la part prévue à ce jour. |
| `macros.progress.table_caption` | Mangé, cible de la semaine et part mangée, par nutriment. |
| `macros.progress.column.percent` | % |
| `macros.progress.column.expected` | À ce jour |

Reused: `macros.chart.eaten`, `percent_axis`, `error`, `table_toggle`, `macros.column.nutrient` / `eaten` / `target`, `macros.no_target`, `food_log.partial`, `plan.nutrient.*`. `macros.progress.column.planned` of section « Impacts » is not needed. Tooltip: existing pattern (« Mangé : 8 400 / 14 700 kcal · 57 % », « Prévu à ce jour : 6 300 kcal · 43 % »). Numbers grouped by the existing formatters (U1).

### Style (`pages/macros.css`)

```css
.chart-legend__item--point::before { content: "▪" / ""; }
```

```css
.macros-page .macro-progress-table td:nth-child(n + 4) { white-space: nowrap; }
```

The percent cells of this table stay on one line at 360 px; so that the five columns still fit, the « Mangé » and « Cible » cells take a breaking space before their unit (the template replaces the non-breaking one), so « 14 000 » and « kcal » may stack. In `progress-chart.js`, a `points` series of a chart with bars takes a `--color-surface` border (no business rule).

## Rejected options

- **Reusing `PeriodTotal` as the denominator**: D-332's counted days exclude unlogged and future days; the share would read about 100 % all week.
- **Days ended ÷ 7 as one shared marker**: see D-412.
- **Embedding the chart data in the page**: N7 and N11 fetch JSON from `/api/`; one pattern.
- **A new chart kind or a JSON key for the elapsed marker**: `points` already draws a shaped marker in a horizontal bar chart.
- **Clipping at 100 % or a stacked « over » segment**: hides how far past the plan the week is; the plain longer bar and the « 108 % » text say it.

## Impacts

- Decisions D-410 to D-416 (new, none superseded).
- No migration, no schema, no export change.
- Docs: `docs/architecture.md` (map rows), `src/upkeep/domain/CLAUDE.md` (`macros` row), `src/upkeep/web/CLAUDE.md` (`routes/macros` row, templates), `docs/ui-spec.md` (ui-designer), `CHANGELOG.md`, root `CLAUDE.md` macros performance comment (adds the progress JSON).
- `fr.json` additive: `macros.progress.title`, `.text`, `.expected_text`, `.target` (« Cible de la semaine »), `.expected` (« Prévu à ce jour »), `.basis.one` / `.other`, `.without_target`, `.energy_note`, `.none`, `.summary`, `.table_caption`, `.column.planned`, `.column.percent`, `.column.expected`; reused `macros.chart.eaten`, `percent_axis`, `error`, `table_toggle`, `macros.column.nutrient` / `eaten`, `macros.no_target`, `food_log.partial`.

## Test plan

| Criterion | Tests |
|---|---|
| Unit | `tests/unit/test_macros.py`: `week_progress` with a plan on 7 days and entries on 3 (eaten = the 3 days, target = 7 × base); a training day raises only that day's energy target; plan starting Thursday (`planned_days` 4, `without_target` Mon–Wed, eaten on Mon not summed); no plan (judgement None); empty-entry day eats 0, not partial; partial key; `expected` None for a past and a future week, ended days before `today` plus `today` only when complete; overflow (eaten > target → state `exceeded`, percent > 1000). |
| Done when: bars match the day pages, past 100 % shown | `tests/integration/test_n12_done_when.py`: plan 2 000 kcal / 150 g protein Mon–Sun, `today` = Wednesday (clock injected), entries Mon 2 400 + session 300 kcal, Tue 1 800, protein 400 g by Tue (400 / 1 050 g, 38 %). `GET /api/macros/semaine/{monday}/avancement`: energy text « 4 200 / 14 300 kcal · 29 % » (Mon target 2 300 as on `GET /macros/{mon}`), a separate case (protein target 30 g a day, 300 g eaten against 210 g, 143 %) puts the protein bar above 100 %, « Prévu à ce jour » at the Mon + Tue targets' share; marking Wednesday complete moves the marker; the page shows the same texts and table. |
| Routes and states | `tests/integration/test_macros_routes.py`: JSON 404 for invalid date, non-Monday, past-calendar week; origin check, `no-store`; no `points` series on a past and a future week; no plan → no canvas, `macros.progress.none`; plan without entries → 0 % bars; nutrient without target → `null`; empty week → no section; `day_chart` JSON byte-equal after the `_percent_series` extraction. |
| Performance | `tests/integration/test_macros_performance.py`: add `/api/macros/semaine/{monday}/avancement` to the timed URLs (median of 10 < 1 s over a year); the week page stays under 1 s. |
| Browser 360 / 1280 px | `tests/e2e/test_macros_pages.py`: the progress canvas reaches `data-chart-state="ready"`, a bar past 100 % visible, no horizontal scroll at 360 px, targets ≥ 48 px, light and dark, no inline script or style. |

## Commit plan

Footer `Milestone: N12`. 1. `feat(domain): compute a macro's progress against the week plan` (domain + unit tests). 2. `feat(web): add the week target progress chart to Macros` (route, shared `_percent_series`, partial, CSS if any, `fr.json`, integration / performance / e2e tests, ui-spec, CLAUDE.md rows). 3. `docs(docs): close milestone N12` (decisions, roadmap, progress, changelog).
