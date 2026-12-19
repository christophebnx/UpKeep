# N8 — Logged energy balance on the goal page (design note)

Status: APPROVED FOR AUTONOMOUS MODE. Implements roadmap N8 (release 2.3.0) as written, with the user's choices of 2026-12-19 (7 700 kcal per kg from `domain/forecast`, one value, no setting; body goals only; only complete days count). No decision is superseded. No migration, no new table or column, nothing stored (invariant 9, D-085): the Alembic head is unchanged. New decisions D-340 to D-346 in `docs/decisions.md`.

**Defaults to confirm** (reversible; the main session lists them under user validations):
1. **Goal start** = the local date (calendar time zone, D-065) of the goal's `created_at`; there is no start field (D-341).
2. **Range end**: today for an active goal, the local date of `status_changed_at` for a closed one (reached / abandoned); **today is in the range only once it counts** (complete with data); an uncounted today is neither drawn nor listed as « non compté » (D-341).
3. **A complete day with no entry counts** (eaten 0 kcal): « complete » is the user's fact (N3), as in G1's recent rate (D-342).
4. **Measured baseline**: the value as of the start day (B1 « now » rule: trend from two days, else raw); when no reading exists up to the start, the first reading inside the range (D-344).
5. **Fat mass** is computed from weight and body fat as of each day (`body.composition`); shown only when both exist at the baseline and later (D-344).
6. **Shown for `body.weight` and `body.body_fat` goals** (the catalogue has no fat-mass metric; the roadmap's « fat mass » is the derived one); girth, performance and nutrition goals show nothing (D-340).

## Context

Request: on the page of a body goal, show what the log says since the goal started: the cumulative energy balance of the counted days (intake minus expenditure), converted to an estimated fat change at 7 700 kcal/kg, next to the measured weight change (and fat-mass change when known), as a text summary and a chart.

Roadmap criteria (N8): a goal started 4 weeks ago with 20 complete days at −700 kcal shows « −14 000 kcal ≈ −1,8 kg » and the chart against the measured weight; incomplete days and days without energy data are excluded and counted; no entries shows an empty state; numbers match each day's energy panel; performance over a year < 1 s.

Current state (read in the code):
- `services/food_log.day_totals_in(connection, user_id, first, last)` → `DayTotals(amounts, complete, entry_count)` per date, empty days included (four queries).
- `services/energy.days_energy(connection, user_id, first, last)` → `DayEnergy` per date (five queries; `expenditure = round(sedentary + exercise net)`, None without a basal; `missing`).
- `domain/energy.balance(eaten_kcal, expenditure)` = eaten − expenditure, negative a deficit, None without an expenditure.
- `services/goal_progress._recent_balances(totals, days)` holds today the « counted day » rule (complete, `"energy" not in amounts.incomplete`, expenditure known) privately.
- `domain/forecast.KCAL_PER_KG = 7700`; `domain/indicators.half_up`; `domain/body.value_on`, `composition`, `rounded_to_step`; `services/body.series_in` → `DailySeries(days, trend)`.
- `web/charts.chart_json` aligns series on the union of their dates; `progress-chart.js` always draws with `spanGaps: true`.
- `GET /objectifs/{id}` renders `goal.html` from `goal_progress.goal_page`; the « Progression » section is `goal_progress.html`.

## Chosen design

### 1. Domain (pure)

**`domain/forecast.py` (+)** — the owner of the 7 700 kcal rule gains the logged-balance accounting (exact, `Fraction`, one rounding at output):
- Reasons: `COUNTED`, `INCOMPLETE` (day not marked complete, with or without entries), `NO_INTAKE` (marked complete but its energy is partial: `"energy" in amounts.incomplete`), `NO_EXPENDITURE` (no basal: weight or profile missing, E1).
- `BalanceDay(local_date: date, complete: bool, eaten_kcal: int | None, expenditure: int | None)` (`eaten_kcal` None when the day's energy is incomplete).
- `day_reason(day) -> str` and `day_balance(day) -> int | None`: `energy.balance(eaten, expenditure)` for a counted day, else None. **The one counted-day rule**: `services/goal_progress._recent_balances` is rewritten to call it (no behaviour change for G1).
- `estimated_fat_g(kcal: int) -> int`: `half_up(Fraction(kcal × 1000, KCAL_PER_KG))`, signed (−14 000 → −1 818).
- `BalancePoint(local_date, day_kcal, cumulative_kcal, estimated_g)` (counted days only); `CumulativeBalance(points: tuple[BalancePoint, ...], uncounted: Mapping[str, int] (reason → days), total_kcal: int, estimated_g: int)` with `counted` (= `len(points)`) and `uncounted_total`.
- `cumulative_balance(days: Sequence[BalanceDay]) -> CumulativeBalance`: days ascending; the cumulative sum of whole-kcal day balances (exact integers, the same numbers as each day's panel), `estimated_g` from the cumulative kcal at each point (never summed from rounded grams). No day → zeros, empty.

**`domain/body.py` (+)** — measured change, next to `value_on` and `composition`:
- `Change(baseline: Point, points: tuple[Point, ...])` (each point: date, signed grams vs the baseline).
- `weight_changes(days, trend, first: str, last: str) -> Change | None`: baseline = `value_on(days, trend, first)`, else the first daily point in `[first, last]` (its `value_on`); points = `value_on(…, d) − baseline` for every date `d` in `(baseline date, last]` that has a reading; None without a baseline.
- `fat_mass_changes(weight_days, weight_trend, fat_days, fat_trend, first, last) -> Change | None`: the same over the dates with a weight or body-fat reading, value = `composition(value_on(weight), value_on(fat)).fat_g`, a date skipped while either is unknown.
- One private helper `_changes(dates, value_at, first)` serves both (no copy).

### 2. Services

**`services/goal_progress.py` (+)**:
- `BalanceRow(local_date: date, reason: str, eaten_kcal: int | None, expenditure: int | None, point: BalancePoint | None)` — one row of the data table.
- `GoalBalance(first: date, last: date | None, balance: CumulativeBalance, weight: Change | None, fat: Change | None, rows: tuple[BalanceRow, ...])` (`last` None when the range is empty: a goal created today with today not counted; rows newest first).
- `goal_balance(engine, user_id, goal_id, today: date, tz: tzinfo) -> GoalBalance | None`: one `db.read_transaction`; `goal_service.goal_in` (`NotFoundError` as G1); None when the metric is not in `body.TREND_METRICS`. Range: `first` = local date of `created_at` (`domain.sessions.local_start(from_text(...), tz)`), `end` = today, or the local date of `status_changed_at` for a closed goal, capped at today; `first > end` → empty. Reads once: `food_log.day_totals_in(first, end)`, `energy_service.days_energy(first, end)`, `body_service.series_in(connection, user_id)` (weight and body fat). Builds `BalanceDay`s (`eaten_kcal` = `amounts.values["energy"]` unless `"energy"` is incomplete), drops today when it does not count (default 2), then `forecast.cumulative_balance`, `body.weight_changes`, `body.fat_mass_changes`. About 12 statements whatever the range.
- `goal_page` is unchanged (signature and snapshot); the page calls `goal_balance` too (a second read snapshot; single user, no consistency risk).

### 3. Web

- `GET /objectifs/{id}` (`routes/goals.goal_page`): adds `balance` (`goal_balance(..., requests.today(request), requests.tz(request))`) to the context. `goal.html` includes a new section `goal_balance.html` (`id="objectif-bilan"`) after « Progression », only when `balance` is not None. `PATCH /objectifs/{id}/statut` re-renders it out of band (the range end moves with the status); `PATCH /objectifs/{id}` does not (start and metric are fixed).
- `GET /api/objectifs/{id}/bilan` (new, `routes/goals`): `charts.chart_json` of the three series below; 404 for an unknown, foreign or deleted goal and for a non-eligible metric; the `/api/` origin check and `no-store` apply as for `/api/corps/graphique`.
- Section content (ui-designer finalises texts and layout):
  - Summary (signs with U+2212 / « + », kcal grouped through `units.format(ENERGY)` (D-200), kg to 0,1 through `Display.mass`): deficit « Déficit cumulé : −14 000 kcal ≈ −1,8 kg de gras estimé », surplus « Excédent cumulé : +3 000 kcal ≈ +0,4 kg de gras estimé », zero « Bilan cumulé : 0 kcal ». Below: « sur 20 jours comptés du 21/11 au 19/12 ».
  - « jours non comptés » note when any: « 8 jours non comptés : 6 non marqués complets, 1 énergie partielle, 1 sans dépense (poids ou profil manquant) » (zero reasons omitted; links « Ouvrir le journal » `/nutrition`, and E1's `_energy_notes.html` links when `NO_EXPENDITURE` days exist).
  - Measured line: « Mesuré : poids −1,2 kg (tendance) · masse grasse −0,9 kg » between the baseline date and the last point date; without a weight change « Pas assez de pesées sur la période » (link `/corps`); the fat part only when `fat` exists.
  - `<details>` « Comment c’est calculé »: day balance = mangé − dépensé (E1); only complete days with known intake and expenditure count; 7 700 kcal ≈ 1 kg de gras; measured values are the trend (B1).
  - Chart (`figure` / `canvas[data-chart-src]` / `[data-chart-error]` as on `body.html`; Chart.js and `progress-chart.js` loaded in `{% block scripts %}` only when drawn): drawn when the range has at least two days and at least one counted day. Accessible data table in a `<details>`: every day of the range, newest first: date, mangé, dépensé, bilan du jour, cumul kcal, estimé kg, poids mesuré kg, masse grasse kg; an uncounted day shows its reason instead of numbers.
  - Empty state (no counted day): « Aucun jour complet depuis le début de l’objectif. » + link to `/nutrition`; the measured line is still shown when it exists.
- **Chart JSON** (all series `units.WEIGHT`, grams → kg, display step 100 g through `step_of`; axis « Variation (kg) », unit kg):
  1. `goal.balance.estimate` — line, the cumulative estimate on counted days, **gaps** on uncounted days;
  2. `goal.balance.weight` — line, measured weight change on reading days (spans gaps);
  3. `goal.balance.fat` — line, fat-mass change, only when `fat` exists.
  The x axis is **every day of the range** so an uncounted run shows as a break.
- **`web/charts.py` (small, additive; N7-safe)**: `aligned(series, dates=None)` and `chart_json(..., dates: Sequence[str] | None = None, gaps: Collection[str] = ())` — `dates` given: the axis is those dates (default: the union, unchanged); a series whose key is in `gaps` gets `"gaps": true` in its JSON (absent otherwise: existing JSON byte-identical).
- **`static/js/progress-chart.js` (one line)**: `spanGaps: item.gaps !== true`.
- **`web/display.Display` (+)**: `signed_mass(grams)` (the existing private `_signed_mass` made public, `coherence_change` keeps calling it), `signed_kcal(kcal)`, `balance_summary(balance)`, `balance_uncounted(balance)`, `balance_measured(weight, fat)`, `balance_reason(reason)`. No conversion in templates.
- `pages/goals.css` only (tokens): `.goal-balance`, chart box reused from `.chart` rules of `components.css` / `progress.css` as `body.html` does (the ui-designer decides whether `goal.html` loads `progress.css` or the needed rules move; no rename). `web/navigation.py` untouched.
- Locale keys (`fr.json` and `docs/ui-spec.md` « N8 — Strings », final texts by the ui-designer): `goal.balance.title`, `.deficit`, `.surplus`, `.even`, `.counted_range`, `.uncounted` (+ `.one` / `.other`), `.reason.incomplete`, `.reason.no_intake`, `.reason.no_expenditure`, `.measured`, `.measured_fat`, `.no_weighing`, `.empty`, `.how`, `.chart_axis`, `.chart_intro`, `.chart_error`, `.series.estimate`, `.series.weight`, `.series.fat`, table column keys.

### 4. Data, errors

- No schema change, no migration, nothing stored; export and restore unchanged.
- Missing data is a state: no counted day (empty state), no reading (no measured line), no basal (`NO_EXPENDITURE` days). Unknown, foreign or deleted goal → 404 page / 404 JSON. A non-eligible goal has no section and its chart URL is 404.
- Soft-deleted entries, sessions, readings and plans never count (every reused reader filters them).

## Rejected options

- **A setting for kcal per kg, or a second constant**: user choice, one value (`forecast.KCAL_PER_KG`).
- **Counting incomplete days (or interpolating them)**: under-counts intake; the user chose complete days only (default kept, reasons counted).
- **Range ending yesterday always**: would hide a today already marked complete; including an incomplete today would inflate « non comptés » every morning. Today only when it counts.
- **Summing per-day rounded grams**: drifts; grams come from the cumulative kcal once per point.
- **Raw last weighing for the measured change**: noisy (± 1 kg water); the goal's current value already uses the B1 trend rule, so the comparison uses it too.
- **Storing daily balances or a cumulative cache**: invariant 9, D-085.
- **A new chart script or a second chart builder**: D-068 and invariant 2; two optional keys and one line suffice.
- **Folding the balance into `goal_page`'s tuple**: changes three call sites and the snapshot shape for a block only one route renders; a separate read is simpler and isolated from N6 / N7 merges.
- **The counted-day rule in `domain/energy`**: the rule exists for the forecast (G1 recent rate) and now for the cumulative estimate; both are forecast concerns, and `forecast` owns 7 700 kcal/kg.
- **Showing it on girth goals or on the « Corps » page**: user choice, body goal page only.

## Impacts

- **Decisions**: D-340 to D-346 appended to `docs/decisions.md`; nothing superseded. D-342 makes G1's private recent-day rule a shared domain rule (no behaviour change).
- **Responsibility map** (`docs/architecture.md`, documentation step): « Counted day, cumulative logged balance, kcal → estimated fat » → `domain/forecast.day_reason` / `day_balance` / `cumulative_balance` / `estimated_fat_g`; « Measured weight and fat-mass change since a date » → `domain/body.weight_changes` / `fat_mass_changes`; « Goal energy balance (page and chart) » → `services/goal_progress.goal_balance`; chart builder line gains `dates` / `gaps`.
- **Package docs**: `domain/CLAUDE.md` (`forecast`, `body` rows), `services/CLAUDE.md` (`goal_progress` row), `web/CLAUDE.md` (`routes/goals`, `charts`, `progress-chart.js`, `goal_balance.html`, `display`).
- **`docs/ui-spec.md`**: « N8 — » section and strings by the ui-designer. **`CHANGELOG.md`**: Unreleased (2.3.0).
- **Merge with N6 / N7**: only additive keywords in `web/charts.py`, one line in `progress-chart.js`; N8 reads `day_totals_in` and `days_energy` unchanged (N6 keeps grams as the stored fact, so totals stay compatible).

## Test plan

| Criterion | Tests |
|---|---|
| Counted-day rule and conversion | **Unit** `tests/unit/test_forecast.py`: `day_reason` / `day_balance` per reason; `estimated_fat_g(-14_000) == -1_818`, `(7_700) == 1_000`, half up at .5; `cumulative_balance` of 20 days at −700 → `total_kcal == -14_000`, `estimated_g == -1_818`, 20 points; mixed with 3 incomplete, 1 partial, 1 without expenditure → counts per reason; empty → zeros; points cumulative and ascending |
| G1 unchanged | existing `test_goal_progress` / `test_g1_done_when` green after `_recent_balances` calls `forecast.day_balance` |
| Measured change | **Unit** `tests/unit/test_body.py`: baseline from a reading before `first` (trend), else the first in range; raw with a single day; points only on reading days in `(baseline, last]`; `fat_mass_changes` through `composition`, skipped while body fat unknown; None without data |
| Chart builder additive | **Unit** `tests/unit/test_charts.py`: without `dates` / `gaps` the JSON equals the current output (snapshot of an existing case); with `dates`, `labels` cover every date and missing values are `null`; `gaps` sets `"gaps": true` on that series only |
| Done when: « −14 000 kcal ≈ −1,8 kg » and chart | **Integration** `tests/integration/test_n8_done_when.py` (TestClient, fixed clock): profile, daily weights, goal `body.weight` with `created_at` 28 days ago; 20 complete days whose eaten kcal = that day's `services.energy.day_energy(...).expenditure − 700` (quick entries); 3 days not complete, 1 complete day with a food of unknown energy; today not complete → the page shows « −14 000 kcal ≈ −1,8 kg » (catalog formatting, U+202F), « 20 jours », « 4 jours non comptés » with the reasons, the measured weight line; `GET /api/objectifs/{id}/bilan` has one label per day of the range (today excluded), the estimate series `gaps: true` with `null` on the 4 uncounted days and −1,8 at the end, the weight series |
| Numbers match each day's panel | same test: for every counted row, `day_kcal == eaten − services.energy.day_energy(engine, user, day).expenditure`; the data table cell equals the day view's energy panel values |
| No expenditure, empty, scope | Integration: no weight before a day → `NO_EXPENDITURE` counted; no entries at all → empty state, no canvas; goal created today → empty state; closed goal → range ends at the status date; girth or `e1rm` goal → no section and `/api/objectifs/{id}/bilan` 404; foreign / deleted 404; `PATCH …/statut` re-renders `#objectif-bilan` out of band |
| Nothing stored | Integration: `goal_balance` issues no `INSERT` / `UPDATE` and fewer than 20 statements (event counter, as G1) |
| Performance | **Performance** `tests/integration/test_goal_balance_performance.py` (`pytest.mark.timing`, `real_fsync`, modelled on `test_goals_performance.py`): `support.history.build(engine, tracking=True)` + `support.food_log.build(engine)` + daily weights and weekly body fat over 365 days, profile, open-ended plan, weight goal created 365 days ago; `GET /objectifs/{id}` and `GET /api/objectifs/{id}/bilan` each median of 30 < 1 s after one untimed call; statement count of `goal_balance` < 20. Command added to `CLAUDE.md` |
| Browser | `tests/e2e/test_goals_progress.py` extended (Chromium and WebKit, 360 / 1280 px, light / dark): the balance section and the chart reach `data-chart-state="ready"`; no horizontal scroll; no inline script or style; no external resource |

## UI design (ui-designer, 2026-12-19)

Autonomous mode: choices marked « default, to confirm ». No new dependency, script, colour, token, breakpoint or stylesheet; no approval needed beyond the architect's (D-340 to D-346).

### Task and decision

On a body goal page the user asks: « Mon déficit enregistré explique-t-il ce que la balance montre ? » The decision: keep the plan, or fix the log (days not marked complete, missing weight) before trusting the trend. Order: verdict sentence, estimated vs measured, what was left out and why, then the chart for the shape over time, then the day table for checking. Read-only: no form, no non-GET request, no live region (the section is swapped out of band only by a status change).

### Placement

`goal.html`: `goal_progress.html`, then `goal_balance.html` (`section.section#objectif-bilan`, `aria-labelledby="objectif-bilan-titre"`), then the form. Only for `body.weight` and `body.body_fat`. `{% block scripts %}` loads Chart.js and `progress-chart.js` only when the chart is drawn. `goal.html` also loads `progress.css` (default, to confirm: the chart box, legend and data-table rules stay where `body.html` already uses them, nothing moves or is renamed); the new rules go in `goals.css`.

### Layout (360 px, one column; 1280 px: same column, `max-width: var(--text-max)` for text and facts, chart and table full width of the main column)

```
Bilan énergétique                                  <h2>
Déficit cumulé : −14 000 kcal ≈ −1,8 kg de gras estimé     (figure, large)
sur 20 jours comptés du 21/11 au 19/12             (muted)

Estimé (bilan du journal)        −1,8 kg           dl.goal-facts
Mesuré, poids (tendance)         −1,2 kg
Mesuré, masse grasse             −0,9 kg           (only when known)
entre le 21/11 et le 18/12                         (muted, the measured span)

8 jours non comptés : 6 non marqués complets,      p.goal-balance__note
1 énergie partielle, 1 sans dépense.
Ouvrir le journal   [E1 links if no expenditure]

—— Légende: ▬ Estimé  ▬ Poids mesuré  ▬ Masse grasse
[ chart: Variation (kg), one point per day, break on uncounted days ]
Évolution depuis le 21/11, 28 jours.
▸ Voir les valeurs en tableau                      details.chart-data
▸ Comment c’est calculé                            details.goal-how
```

Wording of the three kinds of line follows D-343. The headline sentence and the `dl` repeat the estimate on purpose: the sentence is the verdict (what the log says in kcal), the `dl` is the comparison in one unit (kg). The headline wraps naturally at 360 px (`overflow-wrap: anywhere`).

### Components reused

`.section`, `h2`, `.energy-remaining` (large figure, as G1), `.goal-facts` (right-aligned tabular), `.muted`, `.inline-link`, `.goal-how` (the `<details>`), `.chart-figure` / `.chart` / `.chart__error` / `.chart-legend` / `.chart-data` / `.data-table` (progress.css / components.css, as `body.html`), `_energy_notes.html` links. New in `goals.css` (tokens only): `.goal-balance__note` (small, muted-free text, margin), `.goal-balance__reason` (uncounted cell text, muted, italic not used), nothing else. Table wrapper is the existing `.chart-data` scroll container, so 8 columns never scroll the page at 360 px (the wrapper scrolls horizontally inside itself, first column sticky is not used: default, to confirm).

### States

1. **Counted days, measured known**: as above.
2. **Surplus**: « Excédent cumulé : +3 000 kcal ≈ +0,4 kg de gras estimé ». **Zero**: « Bilan cumulé : 0 kcal » (no « ≈ » part).
3. **Empty (no counted day)**: no figure, no `dl` estimate row, no chart, no table toggle. Text « Aucun jour complet depuis le début de l’objectif. » then « Compléter le journal » (link `/nutrition`). When uncounted days exist, the « jours non comptés » note still shows (it says why). The measured rows still show when they exist (title « Mesuré, … » rows only).
4. **No measured weight change**: row « Mesuré, poids » shows « Pas assez de pesées sur la période » (muted) with link « Ajouter une pesée » (`/corps`); the fat row is omitted.
5. **Chart**: drawn when the range has at least two days and one counted day; otherwise no canvas and no legend. Loading: `.chart` hidden until `data-chart-state="ready"` (as body). Error: `[data-chart-error]` shown, « Le graphique n’a pas pu être chargé. Les valeurs sont dans le tableau. » Series: estimate (accent line, markers, **broken** across uncounted days), weight (second chart colour and shape, spans gaps), fat mass (third, only when known). Legend items carry colour and marker shape, not colour alone. The caption states the range; the canvas has `role="img"` labelled by title and caption.
6. **Closed goal**: same section, the range ends at the status date; the caption says « jusqu’au 05/12 » through the same range text (no extra key).
7. **Success/error of a status change**: the section is swapped out of band; nothing to announce (not a user action on it).

### Data table (`details.chart-data`, closed by default)

Caption (visually hidden) « Bilan et mesures par jour ». Columns: Date (row header), Mangé (kcal), Dépensé (kcal), Bilan du jour (kcal), Cumul (kcal), Estimé (kg), Poids (kg), Masse grasse (kg); units in the header via `progress.col.with_unit`; numbers right-aligned, tabular, U+2212 and « + » signs, U+202F grouping. Every day of the range, newest first. An uncounted day: Date, then one cell `colspan` over the kcal and estimate columns with its reason (« Non marqué complet », « Énergie partielle », « Sans dépense »), the measured cells still filled on reading days. Missing value: « — ». Numbers equal the day's energy panel (test in the plan).

### Keyboard and focus

Document order = visual order: heading, figure, facts, note links, legend, chart (not focusable), the two `<summary>` (48 px, native Enter / Space), links. No focus management, no trap. Visible focus from the base styles.

### Behaviour at 360 and 1280 px

360: one column, no horizontal page scroll (checked by the e2e extension), chart height as on body, the table scrolls inside its wrapper, summaries and links at least 48 px. 1280: text blocks capped at `--text-max`, the chart uses the column width like the body chart; no side-by-side layout (nothing earns it).

### Strings (`locales/fr.json`, final; additive)

| Key | Text |
|---|---|
| `goal.balance.title` | Bilan énergétique |
| `goal.balance.deficit` | Déficit cumulé : {kcal} kcal ≈ {mass} de gras estimé |
| `goal.balance.surplus` | Excédent cumulé : {kcal} kcal ≈ {mass} de gras estimé |
| `goal.balance.even` | Bilan cumulé : 0 kcal |
| `goal.balance.counted_range` | sur {count} jours comptés du {first} au {last} (`.one`: sur 1 jour compté le {first}) |
| `goal.balance.row_estimate` | Estimé (bilan du journal) |
| `goal.balance.row_weight` | Mesuré, poids (tendance) |
| `goal.balance.row_fat` | Mesuré, masse grasse |
| `goal.balance.measured_span` | entre le {first} et le {last} |
| `goal.balance.no_weighing` | Pas assez de pesées sur la période |
| `goal.balance.add_weighing` | Ajouter une pesée |
| `goal.balance.uncounted.one` | 1 jour non compté : {reasons}. |
| `goal.balance.uncounted.other` | {count} jours non comptés : {reasons}. |
| `goal.balance.reason.incomplete` | {count} non marqués complets (`.one`: 1 non marqué complet) |
| `goal.balance.reason.no_intake` | {count} énergie partielle (`.one` and `.other` identical) |
| `goal.balance.reason.no_expenditure` | {count} sans dépense (poids ou profil manquant) |
| `goal.balance.open_log` | Ouvrir le journal |
| `goal.balance.empty` | Aucun jour complet depuis le début de l’objectif. |
| `goal.balance.complete_log` | Compléter le journal |
| `goal.balance.how` | Comment c’est calculé |
| `goal.balance.how_day` | Bilan d’un jour = mangé − dépensé, comme dans le panneau énergie du jour. |
| `goal.balance.how_counted` | Seuls les jours marqués complets, avec une énergie connue et une dépense calculable, sont comptés. |
| `goal.balance.how_fat` | 7 700 kcal ≈ 1 kg de gras : une estimation, pas une mesure. |
| `goal.balance.how_measured` | Les valeurs mesurées sont la tendance (au moins deux pesées), comparée à la valeur du premier jour. |
| `goal.balance.chart_error` | Le graphique n’a pas pu être chargé. Les valeurs sont dans le tableau. |
| `goal.balance.chart_span` | Évolution depuis le {first}, {count} jours. |
| `goal.balance.chart_axis` | Variation (kg) |
| `goal.balance.series.estimate` | Estimé |
| `goal.balance.series.weight` | Poids mesuré |
| `goal.balance.series.fat` | Masse grasse |
| `goal.balance.table_toggle` | Voir les valeurs en tableau |
| `goal.balance.table_caption` | Bilan et mesures par jour |
| `goal.balance.col.date` / `.eaten` / `.spent` / `.day` / `.cumul` / `.estimate` / `.weight` / `.fat` | Date / Mangé / Dépensé / Bilan du jour / Cumul / Estimé / Poids / Masse grasse |
| `goal.balance.row.incomplete` / `.no_intake` / `.no_expenditure` | Non marqué complet / Énergie partielle / Sans dépense |

`goal.balance.how` duplicates `goal.how` text: reuse `goal.how` instead and drop `goal.balance.how` (invariant 2). Plural handling follows the existing `.one` / `.other` convention of the catalog. The signs and units inside `{kcal}` and `{mass}` come from `Display.signed_kcal` / `signed_mass`. Chart intro key from the architect's list is dropped: the caption (`chart_span`) is the intro.
