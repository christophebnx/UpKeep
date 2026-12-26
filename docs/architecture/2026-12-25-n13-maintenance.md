# N13 — Nutrition against the maintenance level (design note)

Status: APPROVED FOR AUTONOMOUS MODE. Implements roadmap N13 (release 2.6.0) as described there; no documented decision is superseded, no stored format changes. Items marked « default, to confirm » in D-420 to D-429 are reversible by code or text, without migration.

## Context

Request (user, 2026-12-25): wherever the « Macros » pages chart what was eaten against the plan's target, also show it against the estimated maintenance level.

Maintenance is E1's day expenditure, `DayEnergy.expenditure` (D-087, D-175: basal × sedentary factor + the day's net exercise kcal; a measured session value replaces its estimate). It exists for energy only. It is already read for every day of a « Macros » range: `services/macros._period` / `day_macros` → `services/nutrition_days.nutrition_days_in` → `services/energy.days_energy` (five queries for any range), and carried in `NutritionDay.energy`. `services/macros.macros_of` drops it today: `DayMacros` holds eaten, complete and judgements only.

Charts concerned (all in `web/routes/macros.py`, drawn by `static/js/progress-chart.js`):

| Chart | Today | Builder |
|---|---|---|
| N7 day (`/api/macros/jour/{date}`) | horizontal bars, % of target, target marker at 100 % | `day_chart` |
| N7 week, energy (`/api/macros/semaine/{monday}?nutriment=energy`) | bar per day (kcal) and a target marker per day | `week_chart` |
| N11 « Bilan de la semaine » (`…/bilan`) | bar per counted day = eaten − target, running sum line | `balance_chart` |
| N12 « Avancement de la semaine » (`…/avancement`) | horizontal bars, % of week target, target at 100 %, « Prévu à ce jour » points | `progress_chart` |

The same day balance against expenditure is already shown in two places: the « Énergie du jour » panel of the day log (« Dépense totale », « Bilan : déficit de 350 kcal », `food_log_energy.html`: eaten − expenditure, partial energy included and flagged) and the N8 goal balance (`forecast.day_reason` / `day_balance`: complete days with a known intake and an expenditure, D-342).

## Chosen design

### Decisions in short (full text in `docs/decisions.md`, D-420 to D-429)

- **D-420** Maintenance = `DayEnergy.expenditure`, energy only; `DayMacros` gains `expenditure`; no new read.
- **D-421** Wording: « Maintenance », defined once per section as the day's estimated total expenditure (the « Dépense totale » of the Énergie panel); against maintenance the words are the day view's « déficit / excédent / à l'équilibre »; against the target « Restant / Dépassé » stay.
- **D-422** Counted days against maintenance on the « Macros » week: the D-332 family (an entry and an expenditure; open days counted, drawn hollow; partial flagged), each day `energy.balance(eaten, expenditure)`; N8's stricter rule stays N8's.
- **D-423** Today and future days: as D-411 (today's expenditure includes the exercise logged so far; a future day has its sedentary expenditure only, no exercise).
- **D-424** N7 day chart: a « Maintenance » point on the energy row at expenditure ÷ target; the day page's energy row gains a maintenance line, with or without a plan.
- **D-425** N7 week energy chart: a « Maintenance » point per day with an expenditure.
- **D-426** N11: a two-chip switch « Cible » / « Maintenance » (`?reference=cible|maintenance`), one reference drawn at a time; the figures above the chart always give both balances.
- **D-427** N12: a « Maintenance » point on the energy row at the week's summed expenditure ÷ week energy target, shown only when every day with an energy target has an expenditure.
- **D-428** Series slots: eaten 0, target 1, « Prévu à ce jour » 2, maintenance 3 (all-null padding), so maintenance is always the triangle in `--chart-4`; `progress-chart.js` unchanged.
- **D-429** Nothing stored, no migration, no export change; no added statement; the macros performance test is extended with a profile so expenditure exists.

### Domain (`src/upkeep/domain/macros.py`, pure)

- `DayMacros` gains `expenditure: int | None = None` (last field, default keeps every existing constructor valid). None = no basal that day (no weight on or before it, or profile incomplete without body fat, D-175).
- `TARGET = "target"`, `MAINTENANCE = "maintenance"`, `REFERENCES = (TARGET, MAINTENANCE)`: the two references a gap is measured against (English keys; the URL values are mapped in `web`).
- `running_gaps(key, days, reference=TARGET)` (extended, not copied): the counted test and the day gap go through one private `_reference_gap(key, day, reference) -> int | None`:
  - `TARGET`: unchanged (D-401: an entry and a judgement for `key`; gap = judged eaten − judged target).
  - `MAINTENANCE` (only with `key == "energy"`, else `ValueError`): the day counts when it has an entry and an expenditure; gap = `domain.energy.balance(eaten.values["energy"], expenditure)`, the one balance rule (the number the Énergie panel's « Bilan » shows). `open` and `partial` as for the target.
  - Default argument keeps every current caller and test unchanged.
- `MaintenanceTotal(balance, average, counted, open_days, partial, without_entries, without_expenditure)` and `maintenance_total(days)`: built **from** `running_gaps("energy", days, MAINTENANCE)` (balance = last cumulative, never a second sum); `average = indicators.rounded_ratio(balance, counted)` (one rounding, D-372's divisor: the counted days); `without_expenditure` = days with an entry and no expenditure; `balance` and `average` None when no day counts.
- `WeekMaintenance(expenditure, planned_days, without_expenditure)` and `week_maintenance(days)`: over the days with an energy judgement (the days `week_progress("energy", …)` sums, D-410), `expenditure` = Σ their expenditure, None when any of them has none (then `without_expenditure` names them).
- `domain/macros` imports `domain/energy` (domain → domain, allowed; no cycle: `energy` imports only `body`, `units`, `catalog`, `indicators`, `profile`, `provenance`, `timestamps`, `vocabulary`).

No change to `period_total`, `daily_average`, `week_progress`, `plan_coverage`, `forecast.*`.

### Services (`src/upkeep/services/macros.py`)

- `macros_of(found)` passes `found.energy.expenditure` into `DayMacros`. That is the whole service change: `day_macros`, `week_macros`, `month_macros` keep their signatures and their one read (`nutrition_days_in`). The N10 Journal week and month read the same object and ignore the field.

### Web (`src/upkeep/web/routes/macros.py`, `display.py`, templates, `fr.json`)

- `REFERENCE_PARAMS = {"cible": TARGET, "maintenance": MAINTENANCE}` (French URL values, English keys).
- `day_chart`: when the day has an energy judgement, an entry and an expenditure, the series become `[eaten bars, target, empty points, maintenance points]`; the maintenance series has one value, on the energy row, `percent_tenths(expenditure, target)`, text « 2 100 / 2 450 kcal (86 %) » (eaten / maintenance, percent of maintenance eaten; key `macros.maintenance.chart_text`). Otherwise the JSON is today's.
- `week_chart(…, "energy")`: when at least one day of the week has an expenditure, a fourth series (slot 3) of maintenance points per day (`None` without), texts « 2 450 kcal »; slot 1 (target) is emitted even when all null, slot 2 is an all-null `points` series. Protein, carbohydrate and fat charts unchanged.
- `balance_chart(request, week, reference=TARGET)`: the same two series built from `running_gaps("energy", week.days, reference)`; the axis key is `macros.balance.axis` (« Écart à la cible ») or `macros.maintenance.axis` (« Écart à la maintenance »); bar label `macros.maintenance.gap`. `GET /api/macros/semaine/{monday}/bilan?reference=` : absent or `cible` → target (today's JSON byte for byte), `maintenance` → maintenance, anything else → 404 (P1's rule for an unknown key).
- `progress_chart`: when `week_maintenance(week.days).expenditure` is known and the week has an energy target, a slot-3 maintenance point on the energy row at `percent_tenths(Σ expenditure, week energy target)`, text « 16 800 kcal · 114 % » (`macros.maintenance.week_text`); slot 2 padded when « Prévu à ce jour » is absent.
- One private helper `_slots(eaten, target, expected, maintenance)` pads missing slots with all-null series of the right kind; used by the three percent / week builders (invariant 2: one ordering rule).
- Page contexts:
  - Day: `maintenance` (expenditure or None) and `maintenance_balance = energy.balance(eaten kcal, expenditure)` when there are entries; the energy row shows « Maintenance : 2 450 kcal · déficit de 350 kcal » (`Display.balance_text`, existing), or « Sans maintenance (poids ou profil manquant) » when None (D-421); shown with or without a plan.
  - Week: `_balance_context(week, reference)` adds `maintenance = maintenance_total(week.days)`, `offered` (references with at least one counted day, target first) and `shown` (the requested reference when offered, else the first offered); the chips only when both are offered (links `?reference=…#bilan-semaine`, `aria-current` on the shown one; the « Corps » / P1 `.chart-switch` pattern). The two figure pairs are always shown when they exist: target (« Semaine : restant 400 kcal (écart −400 kcal) », unchanged) and maintenance (« Semaine : déficit de 2 100 kcal (bilan −2 100 kcal) » / « Par jour compté : … », new `Display.maintenance_gap(scope, total)` built on `balance_text`), each with its own basis (« Sur 5 jours avec saisie et maintenance ») and the open-day count; « Sans maintenance (poids ou profil manquant) : lun. » when `without_expenditure`.
  - Week progress: `maintenance` (the `WeekMaintenance`) and a text row on the energy line « Maintenance de la semaine : 16 800 kcal · mangé 50 % »; when `without_expenditure`, a named line instead of the marker. On the current week, one note: the maintenance of today counts the exercise logged so far, the coming days count none (D-423), next to `macros.progress.energy_note`.
- The data tables gain the maintenance numbers where a chart has them (day and progress tables: a spanning « Maintenance » row after « Énergie »; week energy: a second three-column table; balance table: four columns unchanged). Final layout and texts: see « UI design ».
- `fr.json` keys under `macros.maintenance.*`; `docs/ui-spec.md` sections N7, N11, N12 gain an « N13 » subsection (ui-designer).
- `static/js/progress-chart.js`: no change. `points` in vertical and horizontal bar charts, all-null series and the ring over bars already exist (N12). CSP unchanged.

### Responsibilities

Reused: `nutrition_days_in` (D-331, the one read), `energy.balance` (the one balance rule), `running_gaps` (the one gap and running-sum rule, extended by a reference), `percent_tenths` / `percent`, `rounded_ratio`, `category_json` / `CategorySeries`, `Display.balance_text` / `signed_kcal` / `kcal`, `_week_labels` / `_week_titles`, `_percent_series`, `_macro_basis.html` pattern, `.chart-switch`.
New: `MaintenanceTotal` / `maintenance_total`, `WeekMaintenance` / `week_maintenance`, the `reference` keyword, `routes/macros._slots`, `Display.maintenance_gap`. Add them to the `domain/macros` row of the responsibility map in `docs/architecture.md` and to `src/upkeep/domain/CLAUDE.md`, `services/CLAUDE.md` (`macros_of`), `web/CLAUDE.md` (`routes/macros`).

### Data format and errors

No migration, no new table or column, no export change (invariant 9). A day without expenditure is never 0 and never estimated: it has no maintenance value and is named. A bad `?reference=` on the page falls back to the first offered reference; on the JSON it is a 404. No write path is touched.

## Rejected options

- **N8's counted-day rule (`forecast.day_reason`) for the « Macros » week.** It drops days not marked complete and days with a partial energy, so switching « Cible » → « Maintenance » would remove today and any open day from a chart where the target view draws them hollow, and the week page would hold two different day sets. The arithmetic per day is the same (`energy.balance`), so every day N8 counts shows the same number in both places; when every day of the week with entries is complete with a known energy, the week sum equals N8's over the same days (pinned by a test). N8 keeps its stricter rule for its long-range fat estimate.
- **Both references as series on one N11 chart** (14 bars and two lines over 7 days at 360 px): unreadable, and two zero-based scales of different meaning overlap. A toggle keeps one chart, one axis.
- **Maintenance as a second « Énergie » row on the N7 day chart and N12** (« Énergie / maintenance » as a fifth category): two energy bars with different denominators read as two nutrients; a marker on the same bar shows where maintenance sits relative to the target, which is the question.
- **A `target`-kind (line) marker for maintenance**: same shape as the plan target, distinguishable by colour only (WCAG 1.4.1). `points` gives a different shape.
- **A maintenance summed over the planned days that have one (N12) when some lack it**: the marker would sit against a target that includes days it does not cover. All-or-nothing, named, is honest; the case is rare (no weight before the day).
- **Reading expenditure separately (`services/energy.days_energy` called again by `services/macros`)**: a second read of what `nutrition_days_in` already holds.
- **A new `services/maintenance` module or a stored daily maintenance**: no new use case, and invariant 9.
- **Counting future days in the N11 maintenance view as their sedentary expenditure**: a day without entries is not a deficit (D-332).

## Impacts

- Decisions D-420 to D-429 added (`docs/decisions.md`, section « Release 2.6.0 »); they refine D-175, D-331, D-332, D-333, D-334, D-401, D-402, D-410, D-411, D-414 and supersede none.
- Docs: `docs/architecture.md` responsibility map, the three package `CLAUDE.md` files, `docs/ui-spec.md` (ui-designer), `CLAUDE.md` release paragraph, `CHANGELOG.md`, `docs/progress.md`.
- Compatibility: every existing chart JSON is unchanged when the user has no expenditure (no weight); with one, the N7 day, N7 week energy and N12 JSON gain padded series (tests that assert the full series list of those charts are updated); the N11 JSON without `?reference` is unchanged.

## Test plan

### Unit (`tests/unit/test_macros.py`, domain)

- `running_gaps("energy", days, MAINTENANCE)`: gap = eaten − expenditure on a day with entry and expenditure; None on a day without entries, a day without expenditure, a future day; running sum skips them and resumes unchanged; `open` on a day not marked complete; `partial` when energy is incomplete (still counted). A day with a target but no expenditure counts for `TARGET`, not for `MAINTENANCE`, and the reverse.
- `running_gaps("protein", days, MAINTENANCE)` raises `ValueError`; default `reference` gives today's results (existing tests stay green unmodified).
- `maintenance_total`: balance = last cumulative; average half up over counted days with a negative balance (−701 / 2 → −350, the `rounded_ratio` rule), positive and zero; `without_expenditure` lists only days with entries; no counted day → balance and average None.
- `week_maintenance`: sums only days with an energy judgement (a day with expenditure but no plan is ignored); a planned day without expenditure → `expenditure` None and named; no plan → `planned_days` 0, None.
- A week whose target is below maintenance: the N12 marker percent > 1000 tenths; the N7 day marker > 1000.

### Integration (`tests/integration/`)

- `services/macros`: `macros_of` carries `energy.expenditure` (a day with weight and profile, a day before the first weight → None, a future day → sedentary expenditure, no exercise); `day_macros` / `week_macros` statement count unchanged (count statements over a week and over a month before and after: equal).
- Equality with the Énergie day view: for a day with sessions and a partial energy, the macros day maintenance balance equals `food_log_energy.html`'s « Bilan » (same `nutrition_day`), and the maintenance equals its « Dépense totale ».
- Equality with N8: a weight goal started on a Monday, every day of the week complete with known energy → `goal_balance` daily balances equal the week's maintenance gaps and its cumulative at Sunday equals `maintenance_total.balance`; with one open day, N8 leaves it out and the macros week counts it hollow (documented difference).
- Routes (`test_macros_routes.py`): `/api/macros/jour/{d}` with expenditure → four series, slot 3 `points` with one non-null value at the energy index, text « 2 100 / 2 450 kcal (86 %) » (U+202F grouping); without weight → today's two series. Week energy chart: slot 3 per-day points, protein chart unchanged. `/bilan` without param = previous JSON, `?reference=cible` identical, `?reference=maintenance` gaps from expenditure and axis « Écart à la maintenance », `?reference=autre` 404, non-Monday 404. `/avancement`: marker at Σ expenditure ÷ week target, absent when a planned day lacks expenditure, slot 2 padded when not the current week.
- Week page: both figure pairs; chips only when both references are offered, `aria-current` on the shown one; `?reference=maintenance` draws the maintenance canvas URL; fallback when only maintenance is offered (no plan in the week); « Sans maintenance … » line names the days; current-week note present only on the current week. Day page: maintenance line with and without a plan, « Sans maintenance » line without weight.
- CSP and template audits (no inline script or style) stay green; `fr.json` keys all used.

### End to end (`tests/e2e`, Chromium and WebKit, 360 × 800)

- A day with target 2 000 kcal below maintenance 2 450 kcal: the day chart draws (`data-chart-state="ready"`), the legend shows Mangé, Cible, Maintenance; no horizontal scroll of the page.
- The week page: tap « Maintenance » in « Bilan de la semaine », the page lands on `#bilan-semaine` with the maintenance chart ready; chips at least 48 × 48 px hit area; both figure lines visible without overflow.
- « Avancement de la semaine » draws the maintenance point; legend wraps without overflow.

### Performance (`tests/integration/test_macros_performance.py`, D-429)

- `fill` adds a profile (height, birth date, sex) so every day has an expenditure, and a session a week so exercise net is non-zero.
- Paths added: `/api/macros/semaine/{week}/bilan?reference=maintenance`, `/macros/semaine/{week}?reference=maintenance`; existing paths now carry the maintenance series. Each median of 10 < 1 s over a year.
- The expenditure comes from the single `nutrition_days_in` read (`days_energy`: five queries for any range); a statement-count assertion on `week_macros` guards against an N+1.

## UI design

### Task and decision

| Screen | Task | Decision it serves | Needed to make it |
|---|---|---|---|
| Day | see today against maintenance | eat more or stop, knowing whether the day is a real deficit | maintenance, signed gap in words |
| Bilan de la semaine | see the week's balance | adjust the rest of the week | both balances in figures; one chart, one reference |
| Avancement, « Énergie » | see where maintenance sits against the plan | judge how ambitious the plan is | a marker on the existing bar, its number |

Read only. No input, no confirmation, no new JavaScript, dependency, colour, token or breakpoint.

### Marker

- One marker everywhere: filled **triangle**, `--chart-4` (light `#9c2f8f`, dark `#f08ad8`), slot 3 (D-428). Target stays the orange line, « Prévu à ce jour » the green square: shape and colour both differ (WCAG 1.4.1), and every value is also in text.
- Legend: `<li class="chart-legend__item chart-legend__item--4">` (▲, already in `progress.css`). No CSS.
- Over a bar it keeps the surface-colour ring of N12 (D-414). Where target and maintenance coincide, the target line crosses the triangle; both shapes stay recognisable and the text gives both numbers.
- A legend item is rendered only when its series has a value: « Maintenance » only with a marker, and « Cible » in the week « Énergie » legend only with at least one target (today it is unconditional).

### Day page, 360 px (1280 px: same single column, rows and chart wider)

```
| Énergie              1 800 / 2 500 kcal     |
|   Restant : 700 kcal                        |
|   Maintenance : 2 150 kcal ·                |
|   déficit de 350 kcal                       |
|   dont 300 kcal d’exercice                  |
| Protéines ... Glucides ... Lipides ...      |
| Maintenance : dépense totale estimée du     |  muted, small (.macro-basis)
| jour, repos et exercice.                    |
| Journée non marquée terminée                |
| ## Mangé et cible en %                      |
| ■ Mangé  ▬ Cible  ▲ Maintenance             |
| Énergie   ███████▒▒▒▒▲▒▒|                   |
| Protéines ██████████     |                  |
| Le triangle marque la maintenance.          |  caption, appended
| ▸ Voir les données                          |
```

- The maintenance line is a `.plan-row__state` of the energy row, after the target judgement, before « dont … d’exercice ». It does not depend on a plan. « partiel » follows the gap when the eaten energy is incomplete.
- Without entries: « Maintenance : 2 150 kcal ». Without expenditure: « Sans maintenance (poids ou profil manquant) », and no definition line.
- Table: one extra row directly after « Énergie », only with an expenditure: `<th scope="row">Maintenance</th><td colspan="3" class="num">2 150 kcal · déficit de 350 kcal</td>` (the amount alone without entries). A fifth column would not fit 328 px.

### Week page: « Bilan de la semaine », 360 px (same at 1280 px, chart taller)

```
| ## Bilan de la semaine                      |
| Par rapport à la cible            (h3)      |
| Semaine : restant 400 kcal (écart −400 kcal)|  large
| Par jour compté : restant 80 kcal (...)     |
| Sur 5 jours avec saisie et cible · 1 ...    |
| Sans saisie : sam., dim.                    |
| Par rapport à la maintenance      (h3)      |
| Semaine : déficit de 2 100 kcal             |  large
| (bilan −2 100 kcal)                         |
| Par jour compté : déficit de 420 kcal (...) |
| Sur 5 jours avec saisie et maintenance · ...|
| Maintenance : dépense totale estimée, ...   |
| [ Cible ]  [ *Maintenance* ]                |  .chart-switch, 48 px
| ■ Écart du jour  □ ...  ◆ Cumul depuis lundi|
| [ chart of the shown reference ]            |
| caption                                     |
| ▸ Voir les données                          |
```

- The two figure blocks keep the same order whatever the chip: target first. The chips sit under the figures, next to what they change (chart, caption, table, not the figures).
- The h3 titles appear when a maintenance block or line is shown; otherwise the section is today's. They use `.macro-balance__reference`.
- « Sans saisie » and « Sans plan » lines stay in the target block and are not repeated. « Sans maintenance (poids ou profil manquant) : {days} » closes the maintenance block.
- Chips: `<nav class="chart-switch" aria-label="Référence du graphique">` with two `a.button`, `aria-current="true"` on the shown one, exactly the P1 markup. `href="/macros/semaine/{monday}?reference=cible#bilan-semaine"` / `?reference=maintenance#bilan-semaine`. The URL keeps the state. Rendered only when both references have a counted day.
- With one offered reference, its chart is drawn without chips; the block of the other shows its empty text.
- Maintenance view: same legend and table columns as the target view (Jour, Écart (kcal), Cumul (kcal), État). The day's maintenance amount is in the « Énergie » section table, not a fifth column here. `data-chart-src` ends in `/bilan?reference=maintenance`; the target view keeps today's URL.

### Week page: « Avancement de la semaine »

- Energy row, last `.plan-row__state`: « Maintenance de la semaine : 16 800 kcal · mangé 50 % ». When a planned day has no expenditure: « Sans maintenance (poids ou profil manquant) : {days} » instead, no marker, no legend item, no table row.
- Current week with the marker: `macros.maintenance.energy_note` **replaces** `macros.progress.energy_note` (one note, not two near-identical ones).
- Legend adds « ▲ Maintenance » after « Prévu à ce jour »; caption adds `macros.maintenance.mark_week`.
- Table: one row directly after « Énergie »: th « Maintenance », one td spanning the other columns (`colspan` 3, or 4 with « À ce jour »): « 16 800 kcal · 114 % de la cible · mangé 50 % ».

### Week page: « Énergie » section

- Legend: « ■ Mangé », « □ … », « ▬ Cible » (if any target), « ▲ Maintenance ». Caption: today's text followed by `macros.maintenance.mark_day`.
- Table: the existing five columns are unchanged. A **second** table follows it inside the same `<details>`, only when a day has an expenditure: Jour (link to the day) | Maintenance | Bilan. « Maintenance » is « 2 150 kcal » or « — »; « Bilan » is « déficit de 350 kcal » (« partiel » when incomplete) or « — » without entries or expenditure. A sixth column would force a sideways scroll at 360 px; three columns do not. Same `.data-table` in its own `.data-table__scroll` region, `aria-labelledby` its hidden caption.
- Protein, carbohydrate and fat sections unchanged.

### States

| State | Day | Bilan | Avancement / Énergie |
|---|---|---|---|
| Empty week or no entry and no plan | today's text, plus the maintenance line on the day | no section in an empty week | unchanged |
| No plan, expenditure known | line and definition, no chart | target block: today's « Aucun jour avec saisie et cible … »; maintenance block and chart, no chips | Avancement unchanged (« Aucun plan … »); Énergie has bars and triangles |
| No entry, expenditure known | amount only | « Aucun jour avec saisie et maintenance cette semaine. » when the target side has days | marker as usual |
| No expenditure on any day | « Sans maintenance … » | « Sans maintenance … : {days} », no chips | no marker, no second table |
| Some days without expenditure | n/a | those days « — », named | no triangle and « — » on those days; Avancement: named line, no marker |
| Open day | unchanged | hollow bar in both views | unchanged |
| Partial energy | « partiel » after the gap | « partiel » after both figures and in the table | « partiel » in « Bilan » |
| Current week, future days | as D-423 | never counted | triangle per day; note on Avancement |
| Loading / chart failure | today's `.chart` behaviour: message, figures, chips and tables stay | same | same |

If neither reference has a counted day, the balance section shows both empty texts (or the « Sans maintenance » line) and no chips, chart or table. Success and input errors: none (read only).

### Keyboard, focus, accessibility

- The only new focusable elements are the two chips and the day links of the second table. Order: week navigation, chips, « Voir les données », table links, then « Avancement », then the macro sections. Day page: unchanged.
- A chip is a plain link: Enter follows it, the fragment brings the section into view; no focus script, global focus ring.
- Gap direction is always in words (« déficit », « excédent ») or a sign, never colour. Chart captions name the triangle; tables give every drawn value. No live region (full page load).
- No horizontal scroll at 360 px: figure lines wrap, chips wrap, spanning cells wrap.

### Strings (`fr.json`)

| Key | Text |
|---|---|
| `macros.maintenance.label` | Maintenance |
| `macros.maintenance.definition` | Maintenance : dépense totale estimée, repos et exercice. |
| `macros.maintenance.day_definition` | Maintenance : dépense totale estimée du jour, repos et exercice. |
| `macros.maintenance.day_amount` | Maintenance : {kcal} |
| `macros.maintenance.day_line` | Maintenance : {kcal} · {balance} |
| `macros.maintenance.table_value` | {kcal} · {balance} |
| `macros.maintenance.none` | Sans maintenance (poids ou profil manquant) |
| `macros.maintenance.none_days` | Sans maintenance (poids ou profil manquant) : {days} |
| `macros.maintenance.chart_text` | {eaten} / {maintenance} ({percent} %) |
| `macros.maintenance.week_text` | {kcal} · {percent} % |
| `macros.maintenance.mark` | Le triangle marque la maintenance. |
| `macros.maintenance.mark_day` | Le triangle marque la maintenance du jour (dépense totale estimée). |
| `macros.maintenance.mark_week` | Le triangle marque la maintenance de la semaine (dépense totale estimée). |
| `macros.maintenance.reference_target` | Par rapport à la cible |
| `macros.maintenance.reference_maintenance` | Par rapport à la maintenance |
| `macros.maintenance.week` | Semaine : {balance} (bilan {signed} kcal) |
| `macros.maintenance.average` | Par jour compté : {balance} (bilan {signed} kcal) |
| `macros.maintenance.basis.one` | Sur {count} jour avec saisie et maintenance |
| `macros.maintenance.basis.other` | Sur {count} jours avec saisie et maintenance |
| `macros.maintenance.no_counted` | Aucun jour avec saisie et maintenance cette semaine. |
| `macros.maintenance.switch` | Référence du graphique |
| `macros.maintenance.axis` | Écart à la maintenance |
| `macros.maintenance.gap` | Écart du jour |
| `macros.maintenance.summary` | Barre au-dessus de zéro : excédent sur la maintenance ; en dessous : déficit. La ligne cumule les jours comptés. |
| `macros.maintenance.table_caption` | Écart à la maintenance par jour et cumul depuis lundi, en kcal. |
| `macros.maintenance.days_caption` | Maintenance et bilan par jour. |
| `macros.maintenance.progress_line` | Maintenance de la semaine : {kcal} · mangé {percent} % |
| `macros.maintenance.progress_value` | {kcal} · {target_percent} % de la cible · mangé {percent} % |
| `macros.maintenance.energy_note` | La cible d’énergie et la maintenance incluent l’exercice enregistré ; les jours à venir sont comptés sans exercice. |

Reused: `macros.chart.target` (chip « Cible »), `macros.chart.eaten*`, `macros.balance.gap_open`, `.cumulative`, `.column.*`, `macros.week_open_days.*` (after the basis, joined by « · »), `macros.column.day`, `energy.balance` (column « Bilan »), `energy.deficit` / `surplus` / `balanced`, `food_log.partial`. `{kcal}` carries its unit (`Display.kcal`), `{balance}` is `Display.balance_text`, `{signed}` is `signed_kcal`, `{days}` is `macro_excluded`. In `chart_text`, `{eaten}` is the grouped number without unit and `{maintenance}` carries it.

### Style (`pages/macros.css`, tokens only)

```
.macro-balance__reference {
  margin: var(--space-3) 0 0;
  color: var(--color-muted);
  font-size: var(--text-sm);
}
```

Nothing else: `.chart-switch`, legend item 4, `.data-table`, `.macro-basis` exist.
