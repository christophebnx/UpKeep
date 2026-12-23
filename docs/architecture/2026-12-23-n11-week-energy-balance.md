# N11 — Week energy balance chart (design note)

Status: APPROVED FOR AUTONOMOUS MODE. Implements roadmap « Release 2.5.0 » → N11. New decisions D-400 to D-405 (range D-400–D-409). No decision is superseded, no stored or exported format changes, no Alembic revision, no data at risk; the user-visible behaviour is the one the roadmap describes. Choices marked « default, to confirm » are reversible without migration and are listed in `docs/progress.md` by the main session.

**Defaults to confirm by the user** (all reversible by code, text or CSS):
1. **Wording « Restant / Dépassé », not « Excédent / Déficit »** (D-402): the reference is the plan's target, not the expenditure; N8 keeps « Excédent / Déficit » for the balance against expenditure on the goal page.
2. **Placement** (D-400): the section « Bilan de la semaine » is the first section of `/macros/semaine/{monday}`, before « Énergie ».
3. **Cumulative line breaks on an uncounted day** (D-401): `gaps: true`, as N8; the running sum resumes on the next counted day.
4. **Zero grid line emphasised** on every chart with `zero` (D-403).

## Context

Request (2026-12-23): on the « Macros » week page, a chart like the day's but for the whole week, to judge the energy surplus or deficit over a longer period and see whether a day above target is compensated by days below.

Current state (read in the code):
- `services/macros.week_macros(engine, user_id, monday)` → `MacrosWeek(monday, days: 7 × DayMacros, totals: {key: PeriodTotal}, …)`, one read through `nutrition_days_in` (D-331). `DayMacros.judgements["energy"]` holds the day's eaten and **raised** target (plan + exercise net, D-087) and `partial`; `eaten` is None without entries; `complete` is the N3 mark.
- `domain/macros.period_total` (D-332, D-372) sums eaten and target over the counted days (an entry and a target for the key) and judges the sums with `nutrition_plans.judge`; `daily_average(total)` gives the average per counted day, judged the same way. The private `_counted(key, day)` is the counted-day rule.
- `web/charts.category_json` + `CategorySeries(label, kind, unit_kind, values, texts, open)`; kinds `bars`, `target`, `line`, `points`. `CategorySeries` has **no** `gaps` field (only `chart_json` has, N8).
- `static/js/progress-chart.js` already draws a `line` dataset inside a bar chart (per-dataset `type`), honours `gaps: true` (`spanGaps: false`), `open[i]` hollow bars, `zero` (`beginAtZero`) and negative ticks (`number()` keeps the sign). Nothing to add for the data shown; only the zero line emphasis (D-403).
- `Display.signed_kcal(kcal)` (N8: « +400 », « −1 400 », « 0 », grouped), `Display.judgement`, `macro_day_label`, `weekday`, `macro_basis`, `state_text`; the template partial `_macro_basis.html` (basis and exclusion lines).
- `domain/forecast.cumulative_balance` (N8) is **not** reusable: its counted-day rule is « complete, known intake, an expenditure » and it sums eaten − expenditure; N11's rule is D-332's (entry + target, open days counted) and it sums eaten − target. Different responsibility, different numbers.

## Chosen design

### 1. Domain — `domain/macros.py` (pure, D-401)

```python
@dataclass(frozen=True)
class DayGap:
    """One day of a period against its target for one macro: eaten − target when the day counts
    (D-332), else None; the running sum of the counted days up to it (None on an uncounted day)."""

    local_date: date
    gap: int | None
    cumulative: int | None
    open: bool  # counted and not marked complete (N3): drawn hollow
    partial: bool  # the key is incomplete that day


def running_gaps(key: str, days: Sequence[DayMacros]) -> tuple[DayGap, ...]:
    """Each day's gap (eaten − target, positive above the target) and the running sum from the
    first day, over the counted days only (`_counted`, the D-332 rule). An uncounted day has
    neither, and the sum continues unchanged after it."""
```

- Sign: **gap = eaten − target**, positive above the target (« Dépassé »), negative below (« Restant »). Exact integers (canonical kcal for energy; the function is generic over the key, N11 uses `"energy"`).
- The last non-None `cumulative` equals `period_total(key, days).judgement.eaten − .target` by construction (same counted days, same judgements): pinned by a unit test. The week figures are **not** recomputed: they are `period_total` and `daily_average`, reused.
- A not-complete day is counted (D-332) and flagged `open`; a day without entries or without an energy target is uncounted (gap and cumulative None, « empty, not zero »).

### 2. Services — none changed

`services/macros.week_macros` already returns everything (`days`, `totals["energy"]`). The route calls `running_gaps("energy", week.days)` (domain, pure) as it calls `period_total` results today. No new query.

### 3. Web

**Chart JSON** (D-400): `GET /api/macros/semaine/{monday}/bilan` in `web/routes/macros.py`, beside `week_chart_json`; non-Monday or invalid date → 404 (`_monday`), week past the calendar → 404 (`_week`); `/api/` origin check and `no-store` as every `/api/` route (D-047). Built by a new `balance_chart(request, week)`:

```json
{"…frame…": "", "unit": "kcal", "axis": "Écart à la cible", "scale": "count", "index_axis": "x", "zero": true,
 "labels": ["lun.", "mar.", "…"], "titles": ["lun. 14/12", "mar. 15/12 · non terminée", "…"],
 "series": [
  {"label": "Écart du jour", "kind": "bars", "values": [600.0, -300.0, null, -500.0, …],
   "texts": ["+600", "−300", null, "−500", …], "open": [false, true, false, false, …]},
  {"label": "Cumul depuis lundi", "kind": "line", "values": [600.0, 300.0, null, -200.0, …],
   "texts": ["+600", "+300", null, "−200", …], "gaps": true}]}
```

- Labels and titles: the week chart's (`macros.chart.axis_day`, `_week_titles`); the label list moves into a private `_week_labels(request, show, days)` shared by `week_chart` and `balance_chart` (no copy).
- Texts through `Display.signed_kcal` (the tooltip pattern appends « kcal »). Unit kind `units.ENERGY` (`scale` `count`), unit key `unit.kcal`, axis key `macros.balance.axis`.

**`web/charts.CategorySeries`** gains `gaps: bool = False`; `_category_series_json` writes `"gaps": true` only when set (existing JSON unchanged; same key as `chart_json`, D-345). Script unchanged for this.

**Page** (`macros_week.html`, context from `_week_context`): new section `#bilan-semaine` (h2 « Bilan de la semaine ») first, shown whenever `any_data`:
- With at least one counted energy day (`totals["energy"].judgement` not None): legend (« Écart du jour », « Écart du jour, journée non terminée » when an open day exists, « Cumul depuis lundi »), canvas `data-chart-src="/api/macros/semaine/{monday}/bilan"` (the chart is drawn from one counted day: a single bar and point still answer the question), error text, figcaption; then the figures:
  - week: `macros.balance.week.<state>` with `kcal` = `show.kcal(judgement.amount)` and `signed` = `show.signed_kcal(eaten − target)`: « Sur la semaine : 400 kcal au-dessus de la cible (+400 kcal) »-style texts finalised by the ui-designer within the « Restant / Dépassé » family (state = the `PeriodTotal.judgement.state`, `remaining` or `exceeded`);
  - average: the same with `daily_average(total)` (« par jour compté »);
  - « partiel » when `total.partial`; the basis and exclusion lines through `_macro_basis.html` with the energy total (« Sur 5 jours avec saisie et cible · 1 journée non terminée », « Sans saisie : sam., dim. », « Sans plan : lun. »).
  - data table `<details class="chart-data">`: Jour (link `/macros/{date}`), Écart (kcal, signed), Cumul (kcal, signed), État (`show.state_text`, « partiel » appended); « — » on uncounted days.
- No counted energy day (entries but no plan, or a plan but no entries): no chart, one muted line `macros.balance.none` (« Aucun jour avec saisie et cible d'énergie cette semaine. »). Week with no data at all: the section is not shown (the page's `macros.week_nothing` stays).
- `any_chart` also becomes true when the balance chart is drawn (scripts loaded).

Wording choice (D-402): **« Restant / Dépassé »** (N7's `judgement.*` family, `PeriodTotal.judgement.state`) rather than N8's « Excédent / Déficit ». N8 measures eaten against **expenditure**, so its « déficit » means fat loss; here the reference is the **plan target**, which may itself be a deficit (cut) or a surplus (bulk). Calling a day under a cut target a « déficit » would mix the two meanings on two pages. The chart uses signed numbers (+ above target, − below), consistent with `signed_kcal` of N8.

**Script** (`progress-chart.js`, D-403): the value axis grid colour becomes scriptable when `zero` is set: the tick at 0 uses `--color-muted` (stronger), others `--color-divider`. Formatting only, no rule, no text; existing N7 charts (all ≥ 0) only see their base line slightly stronger.

**Display**: no new helper beyond texts; `signed_kcal`, `kcal`, `judgement` reused. If templates need the state-keyed text, one thin `Display.balance_gap(judged, signed)` (`macros.balance.week.<state>` / `average.<state>`), because templates cannot build dynamic keys (as D-374).

### 4. Error handling

Read only. Invalid or non-Monday date on the JSON → 404 JSON; chart fetch failure → `[data-chart-error]`, the table stays (server-rendered). Nothing written.

### Responsibility map — changed rows

| Responsibility | Implementation |
|---|---|
| Macro rules (… + per-day gap to target and running sum over the counted days, N11) | `domain/macros.running_gaps` / `DayGap` (row extended) |
| Category chart JSON (… + `gaps` on a category series) | `web/charts.CategorySeries.gaps` (row extended) |
| Macro routes (… + week balance chart JSON) | `web/routes/macros.balance_chart`, `GET /api/macros/semaine/{monday}/bilan` |

Reused, not copied: `services/macros.week_macros`, `nutrition_days_in`, `domain/macros.period_total` / `daily_average` / `_counted`, `nutrition_plans.judge`, `charts.category_json`, `progress-chart.js`, `Display.signed_kcal` / `kcal` / `macro_day_label` / `state_text` / `macro_basis`, `_macro_basis.html`, `.chart-legend`, `.chart-data`, `.data-table`.

## UI design

Task: judge whether the week is above or below the energy target, and whether days above are compensated by days below. Decision served: eat more, less or the same over the coming days. Needed, in this order: the week's net figure, then the day-by-day shape and the running sum, then what was counted, then the exact values.

No new dependency, colour, token, breakpoint or stylesheet. Read only: no form, no confirmation.

### Layout, 360 px

```
Macros
Semaine du 14/12 au 20/12
[‹ Semaine précédente] [Cette semaine]

## Bilan de la semaine
Semaine : dépassé de 400 kcal          <- large, semibold
(écart +400 kcal)                         (one sentence, wraps)
Par jour compté : dépassé de 80 kcal
(écart +80 kcal)
Sur 5 jours avec saisie et cible · 1 journée non terminée
Sans saisie : sam., dim.
■ Écart du jour  □ Écart du jour, journée non terminée
◆ Cumul depuis lundi
 Écart à la cible
 +600 | █  ◆
 +300 | █     ◆
    0 |=█==□=====█==█=====   <- stronger zero line
 -300 |    □     █  █
       lun. mar. mer. jeu. ven. sam. dim.
Barre au-dessus de zéro : au-dessus de la cible ; …
▸ Voir les données

## Énergie                                (unchanged)
```

Table, open:

```
Jour        Écart (kcal)  Cumul (kcal)  État
lun. 14/12          +600          +600  terminée
mar. 15/12          −300          +300  non terminée
mer. 16/12             —             —  sans saisie
```

### Layout, 1280 px

```
Macros
Semaine du 14/12 au 20/12
[‹ Semaine précédente] [Cette semaine] [Semaine suivante ›]

## Bilan de la semaine
Semaine : dépassé de 400 kcal (écart +400 kcal)
Par jour compté : dépassé de 80 kcal (écart +80 kcal)
Sur 5 jours avec saisie et cible · 1 journée non terminée
Sans saisie : sam., dim.
■ Écart du jour   □ … journée non terminée   ◆ Cumul depuis lundi
[ chart, full content width, 16.25rem high                          ]
Barre au-dessus de zéro : …
▸ Voir les données
```

The figures come **above** the chart (not under it as sketched in section 3 and worded in D-402): the answer is readable without scrolling or reading a chart, as in each macro section of the same page and in N8.

### Components and reuse

- `section.section.macro-section#bilan-semaine`, `aria-labelledby="titre-bilan"` on its `h2`.
- Week sentence `p.macro-balance`, average `p.macro-balance__average`; « partiel » as `span.partial` at the end of each when `total.partial`. `Display.balance_gap(scope, judged)` (`scope` = `week` or `average`) builds both (`kcal` = `show.kcal(amount)`, `signed` = `show.signed_kcal(eaten - target)`).
- `_macro_basis.html` with `total` = the energy total; `ul.chart-legend`; `figure.chart-figure` > `div.chart.chart--macro-week` > `canvas role="img" aria-labelledby="titre-bilan resume-bilan"`; `details.chart-data` > `.data-table__scroll[role=region][tabindex=0]` > `table.data-table`.

### States

| State | Display |
|---|---|
| No data at all in the week | No section; `macros.week_nothing` as today. |
| Data but no counted energy day | `h2`, muted `macros.balance.none`, the `without_entries` / `without_target` lines of `_macro_basis.html` (they say why). No figures, legend, chart or table. |
| One or more counted days | Full section. With one day the bar and point coincide; no special text. |
| Exactly on target | « restant 0 kcal (écart 0 kcal) » (state `remaining`, from `judge`); no bar visible, the point sits on the zero line, table « 0 ». |
| Uncounted day | No bar, no point, line broken; « — » in both table columns; « État » says « sans saisie », or « terminée » / « non terminée » when only the plan is missing (named in « Sans plan »). |
| Day not marked complete (counted) | Hollow bar, its legend entry (only when such a day is counted), tooltip title « mar. 15/12 · non terminée », table « non terminée ». |
| Partial energy | « partiel » after both sentences and after the day's state in the table. |
| Loading | The existing chart behaviour; figures and table are already in the page. |
| Chart failure / no script | `macros.chart.error`; figures and table stay. |
| Success | Not applicable (nothing written). |

### Colour and accessibility

- Positive and negative bars share `--chart-1`. **No red or green**: above target may be wanted (bulk). The sign is told by the position against the zero line, the signed number (tooltip, table), the words « restant » / « dépassé » and the figcaption.
- Cumulative: `--chart-2` line with `rectRot` point markers (legend « ◆ », class `chart-legend__item--2` without modifier). Bar legend: `--1` with `--bar` (« ■ ») and `--hollow` (« □ »). Shape differs, so no series is told by colour alone.
- Hollow bar: transparent fill, 2 px `--chart-1` border (existing `open`). Series colours are at least 4.5:1 on the background in both themes; the zero line in `--color-muted` is above 3:1.
- **Line over bars** (default, to confirm; needed, not in section 3 or D-403): the vendored Chart.js draws the first dataset on top, so the bars would hide the cumulative line and its points. In `progress-chart.js` `datasets()`, set `order: bars ? 1 : 0`. This also puts the N7 target markers above the bars.
- The canvas is not focusable; the table is its full equivalent. Focus order: week navigation, « Voir les données », the table region and day links when open, then the « Énergie » section. Global focus ring; summary and day links 48 px.
- Numbers right-aligned, tabular figures (`.num`). No horizontal scroll at 360 px (four columns; the existing `.macros-page .data-table` rules let « État » wrap).

### Exact strings (`locales/fr.json`, additive)

| Key | French |
|---|---|
| `macros.balance.title` | Bilan de la semaine |
| `macros.balance.week.remaining` | Semaine : restant {kcal} (écart {signed} kcal) |
| `macros.balance.week.exceeded` | Semaine : dépassé de {kcal} (écart {signed} kcal) |
| `macros.balance.average.remaining` | Par jour compté : restant {kcal} (écart {signed} kcal) |
| `macros.balance.average.exceeded` | Par jour compté : dépassé de {kcal} (écart {signed} kcal) |
| `macros.balance.none` | Aucun jour avec saisie et cible d’énergie cette semaine. |
| `macros.balance.axis` | Écart à la cible |
| `macros.balance.gap` | Écart du jour |
| `macros.balance.gap_open` | Écart du jour, journée non terminée |
| `macros.balance.cumulative` | Cumul depuis lundi |
| `macros.balance.summary` | Barre au-dessus de zéro : au-dessus de la cible ; en dessous : sous la cible. La ligne cumule les jours comptés. |
| `macros.balance.table_caption` | Écart à la cible par jour et cumul depuis lundi, en kcal. |
| `macros.balance.column.gap` | Écart (kcal) |
| `macros.balance.column.cumulative` | Cumul (kcal) |

Reused: `macros.column.day`, `macros.column.state`, `macros.state.*`, `food_log.partial`, `macros.week_basis.*`, `macros.week_open_days.*`, `macros.week_without_entries`, `macros.week_without_target`, `macros.chart.axis_day`, `day_label`, `open_title`, `error`, `table_toggle`, `unit.kcal`. Tooltip: the existing series pattern (« Écart du jour : +600 kcal »).

### Style (`pages/macros.css`)

```css
.macro-balance { margin: var(--space-2) 0 0; font-size: var(--text-lg); font-weight: var(--weight-semibold); font-variant-numeric: tabular-nums; }
.macro-balance__average { margin: var(--space-1) 0 0; font-variant-numeric: tabular-nums; }
```

Chart size: `.chart--macro-week` (15rem; 16.25rem from 64rem).

## Rejected options

- **Reusing `forecast.cumulative_balance`** (N8): its counted rule (complete days with an expenditure) and its reference (expenditure) differ; adapting it would change G1 and N8 or add a mode flag to a rule that is not the same responsibility.
- **Balance against expenditure (E1) on the week page**: the roadmap fixes the plan target; N8 already shows the expenditure balance on the goal page.
- **Recomputing the week total from the bars**: a second sum path; the total and average are `period_total` / `daily_average`, and a test pins that the cumulative ends on the total.
- **Zero for uncounted days / a continuous line through them** (`spanGaps`): reads as « on target » or hides that the day was not counted; D-332's « empty, not zero ».
- **Leaving out not-complete days**: the four macro totals of the same page count them (D-332); the balance would not end on the energy total shown just below.
- **Balance on the Journal week (`/nutrition/semaine`)**: the request names the macros chart view; the Journal week links to it already (D-373).
- **A second JSON key such as `zero_line`**: an extra contract for a pure styling effect that suits every `zero` chart.

## Impacts

- Decisions D-400 to D-405 (new, none superseded); they refine D-330, D-332, D-334, D-343, D-345 and D-372.
- No migration, no schema, no export change; nothing stored (invariant 9).
- Docs: `docs/architecture.md` (map rows), `src/upkeep/domain/CLAUDE.md` (`macros` row), `src/upkeep/web/CLAUDE.md` (`charts`, `routes/macros`, `progress-chart.js` rows), `docs/ui-spec.md` « N11 — Bilan de la semaine » (ui-designer), `CHANGELOG.md`, root `CLAUDE.md` performance command comment (adds the balance JSON).
- `fr.json` additive: `macros.balance.title` (« Bilan de la semaine »), `.axis` (« Écart à la cible »), `.gap` (« Écart du jour »), `.gap_open` (« Écart du jour, journée non terminée »), `.cumulative` (« Cumul depuis lundi »), `.week.remaining` / `.week.exceeded`, `.average.remaining` / `.average.exceeded`, `.none`, `.summary` (figcaption), `.table_caption`, `.column.gap` / `.column.cumulative`; reused `macros.chart.*`, `macros.column.day` / `state`, `food_log.partial`, `unit.kcal`.

## Test plan

| Criterion | Tests |
|---|---|
| A week with one day in surplus and others in deficit shows the bars and a cumulative line ending at the week's net balance | `tests/integration/test_n11_done_when.py`: plan 2 000 kcal Mon–Sun, quick entries Mon 2 600, Tue 1 700 (not complete), Wed none, Thu 1 800, Fri 1 900 (Mon complete…). `GET /api/macros/semaine/{monday}/bilan`: bars `[600, -300, null, -200, -100, null, null]`, `open[1]` true, line `[600, 300, null, 100, 0, null, null]`, `gaps` true, texts « +600 », « −300 »; last non-null line value = week `PeriodTotal` eaten − target (0 here; a second case ends at −400). |
| Figures match the day pages | Same file: for each counted day the bar's amount equals the `GET /macros/{date}` « Restant : … » / « Dépassé de … » amount; a day with a 300 kcal session raises that day's target (bar = eaten − 2 300). The page shows the week and average texts with the energy basis line and the exclusions (« Sans saisie : mer., sam., dim. »). |
| Unit | `tests/unit/test_macros.py`: `running_gaps` all counted; uncounted day in the middle (None, sum continues); first day uncounted; no counted day (all None); open and partial flags; generic key (protein); last cumulative == `period_total` eaten − target over random weeks. `tests/unit/test_charts.py`: `CategorySeries(gaps=True)` → `"gaps": true`, default JSON unchanged (existing N7 outputs byte-equal). |
| Routes and states | `tests/integration/test_macros_routes.py`: JSON 404 for invalid date, non-Monday, past-calendar week; `/api/` origin check, `no-store`; week with entries but no plan → no canvas, `macros.balance.none`; empty week → no section; a partial energy day → « partiel » in the table and the figures. |
| Performance | `tests/integration/test_macros_performance.py`: add `GET /api/macros/semaine/{monday}/bilan` to the timed URLs (median of 10 < 1 s over a year of data); the week page stays under 1 s with the new section. |
| Browser 360 / 1280 px | `tests/e2e/test_macros_pages.py`: the balance canvas reaches `data-chart-state="ready"`, bars below zero visible, no horizontal scroll, targets ≥ 48 px, no inline script or style, light and dark. |

Template audits (every string from `fr.json`, no inline style) cover the changed template automatically.

## Commit plan

Footer `Milestone: N11`. 1. `feat(domain): compute the running gap to a macro target` (domain + unit tests, D-401). 2. `feat(web): add the week energy balance chart to Macros` (charts `gaps`, route, template, CSS, script zero line, `fr.json`, integration / performance / e2e tests, ui-spec, CLAUDE.md rows, D-400, D-402–D-405). 3. `docs(docs): close milestone N11`.
