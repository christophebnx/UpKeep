# N10 — Day log by day, week and month (design note)

Status: APPROVED FOR AUTONOMOUS MODE. Implements roadmap « Release 2.4.0 » → N10. New decisions D-370 to D-376 (range D-370–D-379). No decision is superseded; D-332 and D-330 are extended (the N7 week total becomes a period total, same rule). No stored or exported format changes, no Alembic revision, nothing written, no data at risk. Every user-visible behaviour is in the roadmap (switch, week, month, read only, links to the day and to « Macros »). The choices marked « default, to confirm » are listed in `docs/progress.md` by the main session.

**Defaults to confirm by the user** (all reversible without migration):
1. **Paths** (D-370): `/nutrition/semaine` and `/nutrition/semaine/{date}` (non-Monday → 303 to its Monday), `/nutrition/mois` and `/nutrition/mois/{YYYY-MM}` (anything else → 404, a full date included).
2. **Switch** (D-371): « Jour · Semaine · Mois » links under the h1 of the three views; the switch keeps the period of the shown day (the anchor rule below).
3. **Average** (D-372): the daily average divides the period total's sums by its counted days (D-332), so « Moyenne par jour » says « 1 850 / 2 300 kcal · Restant : 450 kcal » over the days that have an entry and a target; without any counted day, the eaten sum is divided by the days with entries.
4. **Summary of all four macros** (D-373, D-374): week and month both show the total and daily average of energy, protein, carbohydrate and fat (the roadmap names energy for the month; the four cost nothing more).
5. **Month cell** (D-374): day number, the day's energy eaten as a number without unit (« 1 850 »), and its state as a mark plus hidden text; no target in the cell; days of the neighbouring months are blank, not links.

## Context

Request: give the food log (« Journal », `/nutrition/{date}`) a week and a month view beside today's day view, read only, linking each day to its day view and to the « Macros » page (user request, 2026-12-20).

Current state:
- **Day view**: `web/routes/food_log.py` `GET /nutrition` (today) and `GET /nutrition/{day_text}` (`food_log_day.html`, `.day-nav`, date picker), panels from `services/nutrition_days.nutrition_day` (D-320). Other `/nutrition/...` routes: GET `/{date}/ajout|recherche|saisie|rapide|plat`, POST `/{date}/entrees|rapides|plats|complet`, PATCH / DELETE `/entrees/{id}`, `/rapides/{id}`, DELETE `/{date}/complet`. No GET route has a fixed first segment after `/nutrition/`.
- **One read of a range**: `services/nutrition_days.nutrition_days_in(connection, user_id, first, last)` (D-331), about ten queries whatever the range.
- **N7 week**: `services/macros.week_macros(engine, user_id, monday)` → `MacrosWeek(monday, days: tuple[DayMacros, ...], totals: {key: WeekTotal}, previous_monday, next_monday)`; `macros_of(NutritionDay) -> DayMacros`; `domain/macros.week_total(key, days)` already takes any `Sequence[DayMacros]` (nothing in it is week-specific) and judges the sums through `nutrition_plans.judge`. `macros_week.html` shows the total, the basis line (`Display.macro_basis`) and the excluded days (`macro_excluded`); `_macro_cells.html` holds `eaten_text`, `target_text`, `gap_text`.
- **Display**: `weekday`, `short_date`, `month("YYYY-MM")`, `day_title`, `macro_day_label`, `plan_progress`, `judgement`, `nutrient`, `number`.
- **Dates**: `domain/timestamps.parse_day` (the one day parser), `domain/indicators.monday`, `domain/macros.week_of`.
- **Navigation**: `web/navigation.current` uses the longest prefix; `/nutrition` already marks « Journal » for any `/nutrition/...` path.

## Chosen design

### 1. Domain — extend `domain/macros.py` (pure; D-372, D-374, D-375)

- **Rename `week_total` → `period_total(key, days)` and `WeekTotal` → `PeriodTotal`** (same body, same rule, D-332), and add one field `entry_days: int` (days of the period with at least one entry; needed by the eaten-only average). Callers updated in the same commit: `services/macros`, `web/display.macro_basis` (type hint), `tests/unit/test_macros.py`. No alias kept: one name per responsibility.
- **`DailyAverage(key, judgement: Judgement | None, eaten_only: int | None, partial: bool, days: int)`** and **`daily_average(total: PeriodTotal) -> DailyAverage | None`**:
  - counted days exist: eaten = `rounded_ratio(total.judgement.eaten, total.counted)`, target = `rounded_ratio(total.judgement.target, total.counted)`, `judgement` = `nutrition_plans.judge(Nutrients.from_mapping({key: target}), Amounts({key: eaten}, partial keys))` (the one judgement rule, so the texts are the plan panel's), `days = counted`;
  - no counted day but entries: `eaten_only = rounded_ratio(total.eaten_only, total.entry_days)`, `days = entry_days`;
  - no entry: None.
  `partial` is the total's. Half up through `indicators.rounded_ratio` (one rounding, from the exact sums).
- **Month calendar** (the caller passes local dates, D-065):
  - `month_of(first: date) -> tuple[date, ...]`: every date of the month of `first` (`first.replace(day=1)` onward until the month changes; 9999-12 ends on `date.max` without overflow).
  - `month_weeks(first: date) -> tuple[tuple[date | None, ...], ...]`: the month as rows of seven, Monday first (`indicators.monday`), `None` for the days of the neighbouring months (4 to 6 rows).
  - `period_anchor(days: Sequence[date], today: date) -> date`: `today` when it lies in the period, else its first day. The switch and « Jour » links use it (D-371).
- `week_of` and `MACROS` unchanged.

### 2. Domain — `domain/timestamps.parse_month(text) -> date | None` (D-370)

The one month parser beside `parse_day`: ASCII `YYYY-MM`, exactly seven characters, month 01–12, year 0001–9999 → the first day of the month; anything else (including a full date or « 2026-1 ») → None.

### 3. Services — extend `services/macros.py` (D-375)

- Private `_period(engine, user_id, first, last) -> tuple[tuple[DayMacros, ...], dict[str, PeriodTotal]]`: one `db.read_transaction`, `nutrition_days_in(first, last)`, `macros_of` per day, `period_total` per macro. `week_macros` is rewritten on it (no behaviour change).
- `MacrosMonth(first, days: tuple[DayMacros, ...], weeks: tuple[tuple[DayMacros | None, ...], ...], totals: Mapping[str, PeriodTotal], previous_month: date | None, next_month: date | None)` and **`month_macros(engine, user_id, first) -> MacrosMonth`**: `first` must be the 1st of a month (`ValueError` otherwise; the route only passes `parse_month` results); reads `month_of(first)` only (the blank cells are not read); `weeks` maps `month_weeks` onto the days; neighbours None at 0001-01 and 9999-12.
- Averages are not stored in the views: the web layer calls `daily_average(total)` (pure, cheap), so the Macros week page is untouched.
- No new service module: the Journal week **is** `week_macros` (same totals as the Macros week by construction, the roadmap's equality criterion), and the month is its sibling. Rejected `services/food_log_periods` (a second home for the same composition).

### 4. Web — new `web/routes/food_log_periods.py` (D-370, D-373, D-374)

Read only, thin (request → `services.macros` → page). Its router is included in `web/app.py` **before** `food_log.router`, so the bare `/nutrition/semaine` and `/nutrition/mois` win over `/nutrition/{day_text}` (which would otherwise answer 404 through `parse_day`). Paths with a second segment never collide: no GET of `food_log` has the shape `/nutrition/{x}/{date}`; a write to `/nutrition/semaine/...` still falls through to `food_log` by method and is refused there as an invalid date (404), as today.

| Method and path | Does |
|---|---|
| `GET /nutrition/semaine` | this week (Monday of `requests.today`) |
| `GET /nutrition/semaine/{date}` | `food_log_week.html` when `date` is a Monday; another valid date → 303 to its Monday; invalid → 404; a week ending past `date.max` → 404 (`OverflowError`, as `routes/macros._week`) |
| `GET /nutrition/mois` | this month |
| `GET /nutrition/mois/{YYYY-MM}` | `food_log_month.html`; `parse_month` None → 404 |

**Switch** (D-371): a partial `_food_log_switch.html` (`<nav aria-label>` with three links, the current one `aria-current="page"` and not a link), included under the h1 of `food_log_day.html` (one line added; nothing else of the day view changes), `food_log_week.html` and `food_log_month.html`. Targets: from a day `d`: week `/nutrition/semaine/{monday(d)}`, month `/nutrition/mois/{d:%Y-%m}`; from a week or a month: « Jour » → `/nutrition/{anchor}`, and the other period from the anchor (`period_anchor(days, today)`). One tap reaches each view.

**Week view** (`food_log_week.html`): h1 « Journal », switch, heading « Semaine du 14/12 au 20/12 » and the week navigation (reused markup and keys of `macros_week.html`: `macros.week_heading`, `prev_week`, `this_week`, `next_week`, `week_nav`; « Cette semaine » → `/nutrition/semaine`). Then:
- **Days**: one row per day, Monday to Sunday: « lun. 14/12 » (`macro_day_label`) as a link to `/nutrition/{date}`; energy as `eaten / target` when the day has an energy target (`plan_progress` of the day's judgement, « 1 800 / 2 500 kcal ») else eaten only (`eaten_text`), « — » without entries; the three macros eaten in one muted line (« P 120 g · G 200 g · L 60 g », known keys, « partiel » marks; a new `Display.day_macros_line(amounts)` reusing the private `_quick_macros` builder of `set_macros`, `food_log.quick_macro` key); the state (« terminée » / « non terminée » / « sans saisie »: `macros.state.*`).
- **Summary** (partial `_food_log_period_summary.html`, shared with the month): for each of `MACROS`, « Total » (`plan_progress` + `judgement` of `PeriodTotal.judgement`, or eaten only + « Pas de cible ») and « Moyenne par jour » (`DailyAverage` the same way), then the basis and exclusion lines (`macro_basis`, `macro_excluded`: the N7 texts, so the two pages read alike). No entry all week: one muted line « Rien de saisi cette semaine. » (`macros.week_nothing`) instead of the summary.
- **Link**: « Graphiques des macros » → `/macros/semaine/{monday}` (`plan.macros_link`, reused).

**Month view** (`food_log_month.html`): h1, switch, heading « Décembre 2026 » (`show.month`), navigation « Mois précédent » / « Ce mois-ci » / « Mois suivant » (links; the current month as `aria-current`). Then:
- **Grid**: a `<table>` (caption visually hidden) with seven weekday column headers (`show.weekday` of a Monday..Sunday, `abbr`), one row per `MacrosMonth.weeks` row. A day cell is a link to `/nutrition/{date}` whose content is the day number, the energy eaten as a number (`show.number`, grouped, no unit; « — » without entries; a « partiel » energy shows « ~ » before the number, default, to confirm) and a state class (`--complete`, `--open`, `--empty`); its accessible name is complete (« mar. 15/12 : 1 850 kcal, non terminée », key `food_log.month_cell`). Today's cell has `aria-current="date"`. A blank cell (neighbouring month) is an empty `<td>`.
- **Summary**: the shared partial (total and daily average over the month's counted days, four macros); no entry all month: « Rien de saisi ce mois-ci. ».
- **Link**: « Graphiques des macros » → `/macros/semaine/{monday(anchor)}` (the Macros page has no month).
- 360 px: the grid spans the full viewport width (negative inline margin of the page padding), about 51 px per column, cells at least 56 px high, so every link is at least 48 × 48 px; numbers in tabular figures at the small font step. The ui-designer settles the marks, sizes and wording.

**Display** additions (thin `fr.json` wrappers): `day_macros_line(amounts)`, `month_cell(day: DayMacros)` (accessible name), `period_state(day)` (the state key of a day, also used by the week rows; `macros_week.html` may switch to it in the same commit to keep one mapping).

### 5. Error handling

Read only, nothing written. Invalid date or month → 404 page; non-Monday week → 303; a week or month outside the calendar → 404 (week) or the neighbour link omitted (month). A future day, week or month shows its empty states, no special case.

### Responsibility map — new and changed rows

| Responsibility | Implementation |
|---|---|
| Macro rules: the four macros, percent, total over the counted days of any period, its daily average, week and month calendars, the anchor day of a period | `domain/macros` (`period_total` replaces `week_total`; `daily_average`, `month_of`, `month_weeks`, `period_anchor` new) |
| Parse a local month `YYYY-MM` | `domain/timestamps.parse_month` (new, beside `parse_day`) |
| Macro views of a day, a week and a month (Macros page and Journal periods) | `services/macros` (`month_macros` new, `_period` shared) |
| Journal week and month pages, the day / week / month switch | `web/routes/food_log_periods` (new), `_food_log_switch.html`, `_food_log_period_summary.html` |

Reused, not copied: `nutrition_days_in`, `macros_of`, `week_macros`, `nutrition_plans.judge`, `indicators.monday` / `rounded_ratio`, `Display.weekday` / `short_date` / `month` / `macro_day_label` / `macro_basis` / `macro_excluded` / `plan_progress` / `judgement` / `number`, `_macro_cells.html`, `.day-nav` / week-nav markup, `requests.today`, `routes/macros._week`'s overflow handling (pattern).

## Rejected options

- **A new `services/food_log_periods`** or a Journal-specific totals function: the Journal week would then compute what `week_macros` computes; the roadmap asks for equal numbers, which only one path guarantees.
- **Keeping `week_total` and adding a `month_total`**: two names for one rule; an alias `week_total = period_total` keeps two names for one thing.
- **Average over seven (or the month's) days**: an unlogged day would halve the average; over days with entries regardless of target: mixes days the total does not count, so total ÷ average would not give the counted days.
- **Reading the whole grid (with the neighbouring months' days)**: those cells would show numbers that the month total ignores; blank cells are clearer and the read stays the month.
- **Only routes with a date (`/nutrition/semaine/{monday}`, no bare path)**: avoids the include order, but a typed `/nutrition/semaine` would 404 while `/macros/semaine` works; the include order is pinned by a test instead.
- **A redirect for a full date on `/nutrition/mois/{date}`**: no link produces it; strict 404 keeps one month format.
- **Putting the new routes in `routes/food_log.py`**: the file already holds the day view and every write (≈ 740 lines); the periods are a separate read-only concern with their own templates.
- **Charts on the Journal periods**: the roadmap keeps charts on « Macros »; the views link to it.
- **A month list layout at 360 px instead of a grid**: the roadmap asks for a calendar grid; it fits with full-width columns.

## Impacts

- Decisions (new): D-370 (paths, module, include order, redirects, 404s), D-371 (switch and anchor rule), D-372 (period total and daily average), D-373 (week view), D-374 (month view and cell), D-375 (domain and service interfaces), D-376 (read and performance). Extended, not superseded: D-330 (the Macros week shares `_period`), D-332 (the rule now named `period_total`, applied to months), D-146 (the Journal gains two views).
- No migration, no schema, no export change, nothing stored (invariant 9).
- Docs: `docs/architecture.md` (map rows, flow « Journal »), `domain/CLAUDE.md` (`macros`, `timestamps`), `services/CLAUDE.md` (`macros`), `web/CLAUDE.md` (`routes/food_log_periods`, templates, `display` helpers, `app.py` include order), `docs/ui-spec.md` « N10 — Journal semaine et mois » (ui-designer), `CHANGELOG.md`, root `CLAUDE.md` command line for the performance test.
- Shared files kept additive for N9 / R6: `fr.json` (new keys only), `food_log_day.html` (one include line), `app.py` (one include), `display.py` (new methods; `macro_basis` hint renamed).
- Layering: `domain/macros` imports `domain` only; `tests/unit/test_layering.py` unchanged.

## Test plan

### « Done when » → tests

| Criterion | Tests |
|---|---|
| The switch reaches the three views in one tap; week and month navigate and open a day | `tests/integration/test_n10_done_when.py`: from `GET /nutrition/2026-12-16` the switch links `/nutrition/semaine/2026-12-14` and `/nutrition/mois/2026-12`; from those pages « Jour » links `/nutrition/{anchor}` (today when inside, else the first day); week previous / next `monday ∓ 7`, month previous / next (`2026-11`, `2027-01`; across a year end); every day row and month cell links `/nutrition/{date}`. E2e below clicks them. |
| Totals and averages match the day view and the Macros week | Same file: plan Tue–Sun, food and quick entries (one partial food) Mon–Fri, Thu not complete, a 300 kcal session. The week page's four totals are the texts of `GET /macros/semaine/{monday}` verbatim (same `PeriodTotal`); each day row's energy equals the day view's totals panel and plan panel texts for that day; the average equals `round_half_up(total sums / counted)` checked by hand (e.g. 7 400 / 8 800 over 4 → « 1 850 / 2 200 kcal »); the month total over December equals the sum of its weeks' counted days computed independently from `nutrition_days_in`. |
| Performance under 1 s for a month over a year of data | `tests/integration/test_food_log_periods_performance.py` (`timing` marker, beside `test_macros_performance.py`, same fixture builder): a year of daily food and quick entries, a plan per quarter, three sessions a week, daily weights; median of 10 < 1 s for `GET /nutrition/mois/{month}` and `GET /nutrition/semaine/{monday}`; plus a statement count bound (no per-day query). |
| 360 px | `tests/e2e/test_food_log_periods.py` (Chromium; WebKit when installed): week and month at 360 and 1280 px, light and dark; no horizontal scroll; every link ≥ 48 px (month cells included); no inline script or style, no external resource; switch day → week → month → day in one tap each; a month cell opens its day view. |

### Other tests

- `tests/unit/test_macros.py`: `period_total` (all existing `week_total` cases, renamed; a 31-day sequence; `entry_days`); `daily_average` (counted days, rounding half up at .5, partial carried, eaten-only over entry days, no entry → None, judgement state equals `judge` on the averages); `month_of` (28, 29, 30, 31 days, 0001-01, 9999-12 without overflow); `month_weeks` (a month starting on Monday: 4 or 5 rows; starting on Sunday: 6 rows; blanks None); `period_anchor` (today inside, before, after).
- `tests/unit/test_timestamps.py`: `parse_month` accepts `2026-12`, `0001-01`, `9999-12`; refuses `2026-13`, `2026-00`, `2026-1`, `2026-12-01`, `０２０２-12` (non-ASCII digits), empty, `0000-01`.
- `tests/integration/test_macros_service.py` (existing N7 tests): `week_macros` unchanged after the `_period` refactor; `month_macros` (days count, blanks, totals, neighbours None at the calendar ends, non-first-day `ValueError`).
- `tests/integration/test_food_log_periods_routes.py`: every route 200; `/nutrition/semaine` and `/nutrition/mois` not shadowed by `/nutrition/{date}` (include order); non-Monday 303; invalid week date, `/nutrition/mois/2026-13`, `/nutrition/mois/2026-12-01` → 404; `/nutrition/semaine/9999-12-27` → 404; empty week and empty month (muted line, no summary); a week without any plan (eaten-only totals and averages, « Pas de cible »); partial marks in rows and cells; `navigation.current` marks « Journal » on both paths (`tests/unit/test_navigation.py`).
- The existing day view tests stay green with the switch added; template audits (strings from `fr.json`, no inline style or script) cover the new templates automatically.

## Commit plan

Branch: the session's designated branch. Footer `Milestone: N10`. Each commit green.

1. `refactor(domain): generalise the macro week total to any period` — `period_total` / `PeriodTotal` (+ `entry_days`), `daily_average`, `month_of`, `month_weeks`, `period_anchor`, `timestamps.parse_month`; `services/macros._period`, `month_macros`; callers and tests; `domain` and `services` `CLAUDE.md`; D-372, D-375.
2. `feat(web): add the week and month views of the day log` — `routes/food_log_periods.py`, `app.py` include, templates (`food_log_week.html`, `food_log_month.html`, `_food_log_switch.html`, `_food_log_period_summary.html`), one include line in `food_log_day.html`, `pages/food_log.css` additions, `display.py`, `fr.json`, integration / performance / e2e tests, `docs/ui-spec.md` « N10 », `web/CLAUDE.md`; D-370, D-371, D-373, D-374, D-376.
3. `docs(docs): close milestone N10` — `docs/architecture.md`, `CHANGELOG.md`, root `CLAUDE.md` performance command.

## New French strings (keys for `web/locales/fr.json`; the ui-designer finalises texts)

`food_log.view_nav` (« Vue du journal »), `food_log.view.day` (« Jour »), `food_log.view.week` (« Semaine »), `food_log.view.month` (« Mois »), `food_log.month_nav` (« Navigation entre les mois »), `food_log.prev_month` (« Mois précédent »), `food_log.this_month` (« Ce mois-ci »), `food_log.next_month` (« Mois suivant »), `food_log.period.total` (« Total »), `food_log.period.average` (« Moyenne par jour »), `food_log.period.days_heading` (« Jours »), `food_log.period.summary_heading` (« Total et moyenne »), `food_log.month_nothing` (« Rien de saisi ce mois-ci. »), `food_log.month_caption` (« Énergie mangée chaque jour de {month} »), `food_log.month_cell` (« {date} : {energy}, {state} »), `food_log.month_partial_mark` (« ~ »). Reused: `food_log.title`, `food_log.partial`, `food_log.quick_macro`, `macros.week_heading`, `macros.week_nav`, `macros.prev_week` / `this_week` / `next_week`, `macros.week_nothing`, `macros.week_basis.*`, `macros.week_open_days.*`, `macros.week_without_entries` / `week_without_target`, `macros.no_target`, `macros.state.*`, `macros.chart.day_label`, `plan.progress`, `judgement.*`, `plan.nutrient.*`, `plan.macros_link`, `history.month_heading`, `date.weekday.*`.

## UI design

Autonomous mode; every point marked « default, to confirm » is reversible by text or CSS. No new dependency, script, colour, token or breakpoint. No inline style or script (D-034). The ids are layout only; strings below are final unless the developer finds a clash with an existing key.

### Task and decision

Review: « Did I eat as planned this week / this month, and which day do I want to open or fix? » Read only, desktop or phone, no time pressure. Decision: open a day (link), or move to another period. Information in order: where am I (period heading), how did the period go (total and average against the target), which days are missing or open (rows, cells). Logging stays on the day view; nothing here edits.

### Switch « Jour · Semaine · Mois » (`_food_log_switch.html`)

Placement: directly under the h1 « Journal » on the three views, above the period heading and its navigation. Look: three equal links in one row (`.view-switch`, flex, gap `--space-2`, `<nav aria-label="Vue du journal">`, a `<ul>` is not needed). Each is 48 px high (`--target-min`), centred text, `--radius-md`, 1 px `--color-border`. The current view is not a link: a `<span aria-current="page">` with `--color-surface` background, bold weight and a 3 px `--color-accent` bottom border (state carried by weight and border, not by colour alone). Links: transparent background, accent text, same focus ring as `.button`. Native links, no tabs role (these are page navigations, not a tablist).

```
360 px                               1280 px (content column, left aligned, max 30rem)
Journal                              Journal
[ Jour ][ Semaine ][ Mois ]          [ Jour ][ Semaine ][ Mois ]
```

On the day view the line is added between the h1 and `.day-layout` (one include line); the day panels, `.day-nav` and the date picker are untouched.

### Week view (`food_log_week.html`)

```
360 px
Journal
[ Jour ][ Semaine* ][ Mois ]
Semaine du 14/12 au 20/12
[‹ Semaine précédente]
[Cette semaine]   (span, aria-current when current)
[Semaine suivante ›]
+---------------------------------------+
| Jour            | Énergie et macros   |
| lun. 14/12      |   1 800 / 2 500 kcal|
| terminée        | P 120 g · G 200 g · L 60 g |
| mar. 15/12      |            1 200 kcal|
| non terminée    | P 80 g · G 110 g · L 40 g  |
| mer. 16/12      |                   —  |
| sans saisie     |                      |
 ...
+---------------------------------------+
Total et moyenne                       (h2)
Énergie                                (h3)
 Total             7 400 / 8 800 kcal
                   Restant : 1 400 kcal
 Moyenne par jour  1 850 / 2 200 kcal
                   Restant : 350 kcal
 Sur 4 jours avec saisie et cible · 1 journée non terminée
 Sans saisie : sam., dim.
Protéines ... Glucides ... Lipides ... (same block)
[Graphiques des macros]

1280 px: same single column, max 40rem; the nav buttons sit on one row (reuse `.week-nav`).
```

- **Table** `<table class="data-table period-days">`, visually hidden `<caption>` « Énergie et macros mangés chaque jour de la semaine », `<thead>` with `<th scope="col">` « Jour » and « Énergie et macros » (`.num`). Two columns at every width (no breakpoint: nothing to hide, no horizontal scroll at 360 px).
- **Row**: `<th scope="row">` holds the day link (`.inline-link`, `display:inline-flex; align-items:center; min-height:var(--target-min)`, so the row is 48 px or more) « lun. 14/12 », and under it the state in muted text (`.muted`): « terminée » / « non terminée » / « sans saisie ». `<td class="num">` holds line 1: energy (`eaten / target` when an energy target exists, else eaten only, « — » without entries; « partiel » tag as in `eaten_text`), line 2 (`.muted`, left of the numbers is not needed, right-aligned like the cell): « P 120 g · G 200 g · L 60 g », absent without entries. Tabular figures from `.num`.
- **Today** row: the day link gets `aria-current="date"` (text « lun. 14/12 » stays; a muted « aujourd’hui » is not added, default, to confirm).
- **Empty week**: rows stay (each « — », « sans saisie »: they are the way to the days); under the table, instead of the summary, `<p class="muted">Rien de saisi cette semaine.</p>`.
- **Summary** (`_food_log_period_summary.html`, shared): `<section aria-labelledby>` h2 « Total et moyenne », then per macro (`MACROS` order) an h3 (`plan_label`) and a `<dl class="period-summary">` with two pairs: `<dt>` « Total » / `<dd>` value (`macro-total__value`) and `<dd class="muted">` judgement; `<dt>` « Moyenne par jour » / value and judgement. Without a target: eaten only and « Pas de cible » in the judgement place. Eaten-only average (no counted day): the value and `Sur {count} jour(s) avec saisie`. Then the N7 basis and exclusion lines (`macro-basis muted`), once after the energy block only if identical for all macros is NOT assumed: they are printed per macro, exactly as `macros_week.html` does (same texts, default). Reuse `.macro-total`, `.macro-total__value/__state`, `.macro-basis`: `macros.css` is loaded by both new pages in addition to `food_log.css`.
- **Link**: « Graphiques des macros » (`.button`) at the end, to `/macros/semaine/{monday}`.

### Month view (`food_log_month.html`)

```
360 px (grid full viewport width, 7 columns of ~51 px)
Journal
[ Jour ][ Semaine ][ Mois* ]
Décembre 2026
[‹ Mois précédent]  [Ce mois-ci]  [Mois suivant ›]   (wrap on two lines at 360 px)
 lun mar mer jeu ven sam dim
 [  ][  ][ 1 ][ 2 ][ 3 ][ 4 ][ 5 ]
        1850 ...
 each cell:  15        <- day number (muted, small)
            1 850      <- energy, tabular, small
              ✓        <- state mark
 ...
 ✓ terminée · … non terminée · — sans saisie   (muted legend)
Total et moyenne  (shared summary, four macros)
[Graphiques des macros]
```

- **Grid**: `<table class="month-grid">`, `table-layout: fixed; width: 100%`, visually hidden caption « Énergie mangée chaque jour de décembre 2026 ». `<thead>` seven `<th scope="col">` with `<abbr title="lundi">lun.</abbr>`-style short names (`show.weekday`, the title is the full weekday from `date.weekday.*`; if no full-name key exists, drop the `abbr`, default). Rows from `MacrosMonth.weeks`.
- **Cell**: `<td>` holds one `<a class="month-cell month-cell--complete|--open|--empty">` filling the cell (`display:flex; flex-direction:column; align-items:center; justify-content:space-between; min-height:3.5rem` (56 px, ≥ 48 px); the cell is ≥ 48 px wide at 360 px: 360 / 7 = 51 px). Content, all `aria-hidden="true"`: day number (`font-size` the small step, `--color-muted`), energy as `show.number` (small step, tabular figures, `~` prefix when partial, nothing but « — » when no entry), state mark. Beside it a `<span class="visually-hidden">` with the full accessible name (`food_log.month_cell`: « mar. 15/12 : 1 850 kcal, non terminée », or `food_log.month_cell_empty`: « mar. 15/12 : sans saisie »). The link name is therefore the hidden text, and a screen reader never reads the bare « 1 850 ».
- **Marks** (never colour alone): complete `✓`; open `…`; empty `—` in place of the energy and no mark. Complete cells have a 3 px `--color-accent` bottom border, open cells a 3 px dashed `--color-border` bottom border, empty cells none; all cells have a `--color-divider` hairline. Hover and focus: the global focus ring (`outline: 3px solid var(--color-focus)`, offset `-3px` so it is not clipped by the neighbouring cell).
- **Today**: `aria-current="date"` on the link; 2 px `--color-accent` outline inset and the number bold.
- **Blank cells** (neighbouring months): empty `<td>` with `--color-surface` background, no link, no text, no tab stop.
- **Full width at 360 px**: the table sits in the page padding box; a `.month-grid` negative inline margin equal to the page padding (default `--space-4`, as the other full-bleed tables if one exists in `components.css`; otherwise keep the padding and cells are ~44 px wide with 3.5 rem height: this is below 48 px wide, so the negative margin is required, default, to confirm). From 40rem the grid is capped at `max-width: 40rem`, margin 0, cells 3.5 rem high.
- **Legend**: one muted line under the grid (`food_log.month_legend`), outside the table.
- **Empty month**: the grid stays (days are links), the summary is replaced by `<p class="muted">Rien de saisi ce mois-ci.</p>`.
- **Navigation**: `<nav aria-label="Navigation entre les mois">` reusing `.week-nav` rules (flex, wrap, 48 px buttons): « Mois précédent » link, « Ce mois-ci » (span `aria-current="page"` when shown, else a link to `/nutrition/mois`), « Mois suivant » link. Omitted neighbour at calendar ends.
- **Link**: « Graphiques des macros » to the Macros week of the anchor day.

### States

| State | Week | Month |
|---|---|---|
| Entries, plan | rows, summary with judgements | grid, summary |
| Entries, no plan | rows eaten only, « Pas de cible », averages eaten only | same |
| No entry | rows « — », line « Rien de saisi cette semaine. » | grid blank marks, line « Rien de saisi ce mois-ci. » |
| Day incomplete | state « non terminée », counted as excluded by the basis line | dashed mark, `…` |
| Partial food | « partiel » beside the energy | `~` before the number |
| Future period | as no entry | as no entry |
| Invalid / out of calendar | 404 page; non-Monday 303 | 404 page |
| Loading / error | none: server-rendered, no htmx on these pages; the global error page covers a failure | same |

### Keyboard and focus order

Skip link, header menus, h1, switch (3 stops, the current one is not a stop), period navigation, then week: day links top to bottom, summary has no stops, « Graphiques des macros »; month: day links in reading order (Monday to Sunday, row by row; blank cells skipped), legend, link. No focus is moved by a page change (full navigation, the browser restarts at the top). The focus ring is the global one.

### Strings (`fr.json`; the architect's list plus these)

Architect's keys unchanged (`food_log.view_nav`, `view.day/week/month`, `month_nav`, `prev_month`, `this_month`, `next_month`, `period.total`, `period.average`, `period.days_heading`, `period.summary_heading`, `month_nothing`, `month_caption`, `month_cell`, `month_partial_mark`). `food_log.period.days_heading` (« Jours ») is used as the visually hidden h2 of the day table (week) so the page has a heading before the table (default).

Added keys:
- `food_log.week_caption` « Énergie et macros mangés chaque jour de la semaine »
- `food_log.period.column_day` « Jour »; `food_log.period.column_energy` « Énergie et macros »
- `food_log.month_cell_empty` « {date} : sans saisie »
- `food_log.month_legend` « ✓ terminée · … non terminée · — sans saisie »
- `food_log.month_mark.complete` « ✓ », `food_log.month_mark.open` « … » (marks are strings from the catalog, aria-hidden)
- `food_log.period.average_entry_days.one` « Sur {count} jour avec saisie », `.other` « Sur {count} jours avec saisie »
- `food_log.period.macros_line` is not needed: `day_macros_line` reuses `food_log.quick_macro.*` (their leading « · » is trimmed by the helper).

### Style changes (`pages/food_log.css`, tokens only; `macros.css` also linked)

New classes: `.view-switch` (+ `__link`, `__current`), `.period-days` (row link sizing; `th[scope=row]` left aligned, `td` right aligned, the second line `.period-days__macros` muted and small), `.period-summary` (dl grid: label left, values right, `dd` margin 0), `.month-grid`, `.month-cell` (+ `--complete`, `--open`, `--empty`, `__day`, `__energy`, `__mark`). `.week-nav` is defined in `macros.css`: either load it on both pages (chosen, no move) or move it later. Reused: `.day-title`, `.data-table`, `.num`, `.muted`, `.partial`, `.macro-total*`, `.macro-basis`, `.inline-link`, `.visually-hidden`, `.button`. Checked at 360 and 1280 px, light and dark, contrast ≥ 4.5:1 on muted text over `--color-surface` (blank cells carry no text).

### Defaults to confirm (UI)

Two-column week table with macros under the energy; hidden « Jours » h2; per-macro basis lines (no merged line); marks `✓` / `…` / `—` with a bottom border; `~` for a partial energy; legend line text; negative inline margin for the month grid at 360 px; no « aujourd’hui » text on the today row.
