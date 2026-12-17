# G1 — Goal progress and forecast (design note)

Status: IMPLEMENTED (commits 645e280, c9ef9bb). Deviations from the design below, as built:
- Units trim trailing zeros: « 100 kg », not « 100,0 kg » (wireframes and examples below show the design-time text). Kcal are written without a thousands separator, 7700 included.
- Saving a goal or changing its status refreshes « Progression » out of band (`goal_progress.html` with `oob`, from `goal_form.html` and `goal_status.html`).
- `services/goal_progress.goal_page(engine, user_id, goal_id, today)` returns the goal detail, progress and reliability in a single snapshot (the route no longer reads the goal twice).
- `Rate.rounded_kcal_per_day` and `Eta.weeks_min` / `weeks_max` are properties of `domain/forecast`, used by `Display`.
- `.goal-flag` has the same style as `.rm-flag`.

Original status: APPROVED FOR AUTONOMOUS MODE (brief §10). Implements roadmap G1 and brief §1 (the three daily questions), §4.3 (performance goal semantics), §4.6 (forecast) and §8 (goals page under 1 s, every derived number explained). No decision is superseded; D-185 refines D-176 (the home page, which E1 left unchanged « until G1 adds its goal summary »). No migration, no new table or column, no stored value (invariant 9, D-085): the head stays `0008`. New decisions D-180 to D-185, recorded in `docs/decisions.md`.

**Defaults to confirm** (reversible; the main session lists them under user validations):
1. **Minimum of complete days** for the recent average: **7** of the last 14 (D-181, D-182).
2. **Uncertainty band**: the daily rate ± **25 %**, giving the earliest and latest dates (D-181).
3. **ETA only for `body.weight` goals** in 2.0. Body fat, girths and performance goals show their current value and gap, no date (D-181).
4. **ETA horizon** capped at **730 days**: beyond, « plus de deux ans au rythme actuel » (D-181).
5. **Reached target ≠ reached status**: a goal whose current value meets its target is tagged « Cible atteinte » with a hint; its status is never changed automatically (D-180).
6. **1RM goal value**: the RM table's 1RM row as shown on the progress page, measured wins (D-069), even when a later estimate is higher (it is shown beside, flagged) (D-180).
7. **Adherence**: an energy / macro target is « tenu » within ± 10 % of the day's target; caps and minimums are strict; days whose outcome a partial total leaves uncertain are left out (D-183).
8. **Home page**: the three-question summary sits **below** the session start / resume block, which stays first (D-061 tap counts unchanged) (D-185).

## Context

Request: show, for every goal, its current value computed from stored facts, the distance to its target and, for weight goals, an ETA as a range with a reliability indicator; extend « Objectifs » with it and add to the home page a summary answering the brief's three daily questions: **where am I against my goals, what did I eat and burn today, and when will I get there at this pace** (brief §1).

Acceptance criteria (roadmap G1):
- « 85 kg » shows the trend weight, the remaining kg and an ETA range from the plan's deficit (or the recent average balance when enough complete days exist); with fewer than the documented minimum of complete days, the ETA says it is unreliable. Reliability = complete days in the last 14.
- « 10 km en 1 h » reads the best qualifying set (distance ≥ 10 km); a 5 km run does not count.
- « développé couché 100 kg » shows measured vs estimated with the formula (D-069).
- Nutrition adherence goals (the active plan, D-151).
- The goals page renders under 1 s (median) on one simulated year.

Current state (checked in the code at head `0008`):
- C1: `domain/goals` (`grouped`, `GoalLike`), `services/goals` (`GoalView`, `goals_page(engine, user_id)`, `active_goals_in(connection, user_id, metric_keys)`), `storage/goals.list_live`; `web/routes/goals.goals_page` renders `goals.html` with `goals.goals_page` + `nutrition_plans.active_on` (two transactions). C1 performance semantics (C1 note §« Performance semantics »): `e1rm` = 1RM measured wins (D-069), `best_distance` = longest counted set, `best_pace` = fastest counted set whose distance ≥ `min_distance_m`.
- B1: `services/body.series_in(connection, user_id) -> dict[str, DailySeries]` (weight and body fat), `DailySeries.now` / `.on(day)` over `domain/body.value_on` (trend once two days exist, else the raw day), `domain/body.daily_values`, `trend`, `rounded_to_step`; `storage/body.readings(connection, user_id, metric_key)`.
- L5: `domain/indicators` (`LoggedSet.counted`, `pace_s_per_km`, `best_estimate`, `rm_table`, `RmRow.shown_g`, `rm_test_measures`, `formula_of`, private `_best_of` / `_per_set`), `services/progress` (private `_formula`, `_history`, `_rm_view`, `_exercise`), `storage/sessions.record_history(connection, user_id, exercise_id)` (work and RM-test sets of live sessions), `storage/rm.measured_of`.
- N3: `services/food_log.day_totals(engine, user_id, first, last) -> dict[date, DayTotals(amounts, complete, entry_count)]`, its own transaction (`engine.begin`).
- N4: `services/nutrition_plans.plans_between(connection, …)`, `active_on(engine, …)`, `domain/nutrition_plans.plan_on`, `judge(targets, eaten, *, energy=None) -> tuple[Judgement, ...]`, `ROLES`, states.
- E1: `services/energy.days_energy(connection, user_id, first, last) -> dict[date, DayEnergy]` (five queries for any range; `DayEnergy.expenditure`, `target`, `plan_base`, `exercise_net`, `basal`), `domain/energy.balance(eaten_kcal, expenditure)`.
- `/` (`web/routes/home.home`) renders `home.html` from `services/sessions.start_page`; `local_today(request)` in `web/routes/history`.

## Chosen design

### 1. Domain (pure)

**`domain/indicators.py` (+, the records module)** — two set selectors next to `pace_s_per_km`, built on the existing private `_counted`:
- `best_pace_set(sets: Iterable[LoggedSet], min_distance_m: int) -> LoggedSet | None`: among counted sets with `distance_m >= min_distance_m` and a duration, the one with the lowest `pace_s_per_km`; the earliest on a tie (history order, like `_best_of`). A 5 km set never qualifies for a 10 000 m minimum.
- `longest_set(sets: Iterable[LoggedSet]) -> LoggedSet | None`: the counted set with the largest `distance_m` (> 0), earliest on a tie.
They return the set (not a `Best`) so the page can show its distance, duration and date.

**`domain/goal_progress.py` (new)** — the current value of a goal and its distance to the target; nothing read, nothing stored.
- Basis keys: `TREND`, `RAW`, `MEASURED`, `ESTIMATED`, `BEST_SET`, `DAYS_AVERAGE`, `NONE`.
- `Gap(amount: int, met: bool)`; `gap(comparator: str, current: int, target: int) -> Gap`: `at_most` → `max(0, current − target)`, `at_least` → `max(0, target − current)`; `met` iff 0. One rule for every metric (pace in s/km is `at_most`).
- `GoalProgress(goal_id, current: int | None, as_of: str | None, basis: str, gap: Gap | None, rm: RmRow | None, estimate: Estimate | None, best_set: LoggedSet | None, eta: Eta | None, days: NutritionDays | None)`.
- `body_progress(goal_id, comparator, target, days: Sequence[Point], trend: Sequence[Point], today: str, *, trended: bool) -> GoalProgress`: weight and body fat (`trended`): `body.value_on(days, trend, today)`, basis `TREND` when the point comes from the trend else `RAW`; girths: the last daily value, basis `RAW`. No point → basis `NONE`, no gap.
- `e1rm_progress(goal_id, target, rows: Sequence[RmRow], estimate: Estimate | None) -> GoalProgress`: a strength exercise passes `rm_table` rows; the row `n == 1` gives `current = row.shown_g`, basis `MEASURED` when `row.measured` else `ESTIMATED`, `as_of` the measurement's or the source set's date; `rm` keeps the row (measured value, estimate, `flagged`). Another category (D-069: measured RMs are strength-only) passes no rows and `best_estimate(...)`: basis `ESTIMATED`. Neither → `NONE`.
- `pace_progress(goal_id, target, min_distance_m, sets) -> GoalProgress` (through `best_pace_set`; current = its pace, basis `BEST_SET`), `distance_progress(goal_id, target, sets)` (through `longest_set`). No qualifying set → `NONE` (the page says « aucune série d’au moins 10 km »; it also covers an exercise whose field was removed after the goal was set, C1).
- Adherence (D-183): `TARGET_TOLERANCE_PERCENT = 10`; `on_target(j: Judgement) -> bool | None` (role `target`: `|eaten − target| ≤ target × 10 %`; `cap`: `under_cap`; `minimum`: `minimum_met`; a partial judgement returns None unless its outcome is already certain: `exceeded` beyond the tolerance, `over_cap`, `minimum_met`); `NutrientAdherence(key, role, met: int, judged: int)`; `adherence(days: Sequence[Sequence[Judgement]]) -> tuple[NutrientAdherence, ...]` in `metrics.NUTRIENTS` order, a key judged on no day left out.
- Legacy C1 nutrition goals (D-151 kept them): `NutritionDays(met: int, judged: int, average: int | None)`; `nutrition_goal_progress(goal_id, key, comparator, target, days: Sequence[Amounts]) -> GoalProgress`: over the given complete days whose key is known, the average eaten (half up, `indicators.rounded_ratio`) as `current`, basis `DAYS_AVERAGE`, and the days meeting the comparator.

**`domain/forecast.py` (new)** — the 7 700 kcal rule, reliability, rate and ETA (D-181, D-182). Exact arithmetic (`Fraction`), days rounded up once.
- Constants: `KCAL_PER_KG = 7700`, `WINDOW_DAYS = 14`, `MIN_COMPLETE_DAYS = 7`, `BAND_PERCENT = 25`, `MAX_ETA_DAYS = 730`.
- `window(today: date) -> tuple[date, date]`: `(today − 13, today)`.
- `Reliability(complete: int, window: int, minimum: int)` with `sufficient`; `reliability(complete_days: Iterable[date], today: date) -> Reliability`: complete days inside `window(today)` (today counts only once marked complete).
- `RECENT`, `PLAN`; `Rate(kcal_per_day: Fraction, source: str, days: int, reliable: bool)` (signed: negative is a deficit).
- `rate(recent: Sequence[int], planned: int | None, reliability: Reliability) -> Rate | None`: with `reliability.sufficient` and at least `MIN_COMPLETE_DAYS` recent balances → their mean, `RECENT`, `reliable=True`; else `planned` → `PLAN`, `reliable = reliability.sufficient` (in practice False: the ETA says it is unreliable); else None.
- ETA states: `REACHED`, `NO_VALUE`, `NO_RATE`, `WRONG_WAY` (zero, or a balance in the wrong direction for the comparator), `TOO_FAR` (latest date beyond `MAX_ETA_DAYS`), `RANGE`.
- `Eta(state, remaining_g: int, kcal_needed: int, rate: Rate | None, days_min: int | None, days_max: int | None, earliest: date | None, latest: date | None, deadline_kcal_per_day: int | None)`.
- `eta(current_g: int | None, target_g: int, comparator: str, rate: Rate | None, today: date, deadline: date | None) -> Eta`: `remaining_g = gap(...)`; `kcal_needed = remaining_g × 7 700 / 1 000`; `days_min = ⌈kcal_needed / (|rate| × 1,25)⌉`, `days_max = ⌈kcal_needed / (|rate| × 0,75)⌉`; dates `today + days`. With a deadline in the future and a range, `deadline_kcal_per_day` = the signed daily balance that would meet it (`kcal_needed / days to deadline`, rounded half up), shown when the latest date is after the deadline.

Worked figures (unit tests): trend 100 kg, goal ≤ 85 kg → 15 000 g, 115 500 kcal. Plan base 1 700 kcal, expenditure 2 232 (E1's Katch-McArdle example, rest day) → planned balance −532 → 174 to 290 days, `PLAN`, unreliable with 3 complete days. Nine complete days averaging −632 → `RECENT`, 147 to 244 days, reliable.

### 2. Services

**`services/goal_progress.py` (new)** — one `db.read_transaction` per call (one snapshot), `today` passed in, nothing written.
- `GoalsOverview(groups: list[GoalGroup[GoalView]], progress: Mapping[int, GoalProgress], reliability: Reliability, plan: PlanView | None, adherence: tuple[NutrientAdherence, ...], adherence_days: int)`.
- `goals_overview(engine, user_id, today: date) -> GoalsOverview`: replaces the two calls of `web/routes/goals.goals_page`. Progress is computed for **active** goals only (closed goals keep the C1 row).
- `goal_progress(engine, user_id, goal_id, today) -> tuple[GoalView, GoalProgress, Reliability]` for the goal page (any status; unknown, foreign or deleted → `NotFoundError` through `services/goals`).
- `HomeSummary(goals: tuple[tuple[GoalView, GoalProgress], ...], today: TodayView, eta_goal: tuple[GoalView, GoalProgress] | None, reliability: Reliability)`; `TodayView(eaten: Amounts, complete: bool, energy: DayEnergy, remaining: int | None)` (`remaining = target − eaten kcal`, None without a plan).
- `home_summary(engine, user_id, today) -> HomeSummary`: the active body and performance goals in goal order; the first active `body.weight` goal carries the ETA.
- Private `_progress_in(connection, user_id, goals: Sequence[GoalView], today) -> dict[int, GoalProgress]` is the one assembly, with **batched reads bounded by the 14-day window, never by history length per day**:
  1. body: `services/body.series_in(connection, user_id, keys)` once for the body metrics of the goals (two queries for weight and fat, one per girth metric used);
  2. performance: per **distinct** exercise of the goals, `services/progress.history_in` once (one `record_history` query); strength exercises of `e1rm` goals add `services/progress.rm_rows_in` (one `measured_of` query); the formula once (`services/progress.formula_in`);
  3. window (only when a weight goal, a legacy nutrition goal, a plan in the window or the home summary needs it): `food_log.day_totals_in(connection, user_id, first, today)` (three queries), `energy.days_energy(connection, user_id, first, today)` (five queries), `nutrition_plans.plans_between(connection, user_id, first, today)` (one query).
  4. rate: recent balances = `energy.balance(totals.amounts.values["energy"], day.expenditure)` for each window day that is complete, has no unknown energy (`"energy" not in amounts.incomplete`) and has an expenditure; planned balance = `energy.balance(today_energy.target, today_energy.expenditure)` when both exist (target − expenditure = plan base − sedentary kcal; the day's exercise cancels out). Then `forecast.rate`, `forecast.eta` per weight goal (current = `body_progress`'s exact value).
  5. adherence: for each complete window day with a plan (`plan_on`), `judge(plan.targets, totals.amounts, energy=day_energy.target)` → `goal_progress.adherence`.
  About 15–20 queries for a page, whatever the length of history; the per-set work is one pass over each goal exercise's history (the L5 progress page does the same per exercise, D-071).

**Reused, made public (no second implementation)**:
- `services/food_log.day_totals_in(connection, user_id, first, last)`; `day_totals` becomes its wrapper in its own transaction (the `add_entries_in` pattern, D-164).
- `services/progress.formula_in(connection, user_id)` (the current `_formula`), `history_in(connection, user_id, exercise_id) -> tuple[LoggedSet, ...]` (the current `_history`), `rm_rows_in(connection, user_id, exercise_id, history, formula) -> tuple[RmRow, ...]` (the table part of `_rm_view`, which then calls it).
- `services/body.series_in(connection, user_id, metric_keys=TREND_METRICS)`: an optional parameter; trend computed only for `body.TREND_METRICS` (girths keep `trend=()`).
- `services/goals.live_goals_in(connection, user_id) -> list[GoalView]` (the read of `goals_page` and `active_goals_in`, which call it).

### 3. Web

- `web/routes/goals.goals_page`: `goal_progress.goals_overview(engine, user, today)`; `goals.html` rows of active goals gain the current value with its basis word, the gap (« reste 15,0 kg » / « Cible atteinte »), and for weight the ETA range or its state and « peu fiable » when unreliable; a reliability line under the h1 (« 9 jours complets sur 14 »). The « Nutrition » family's plan row gains the adherence over the window (« Énergie : 6 jours sur 9 dans la cible … »). The row stays one link (C1); the explanation lives on the goal page.
- `GET /objectifs/{id}` (`goal.html`): a « Progression » section before the form (`goal_progress.html`) showing how each number was obtained: trend vs latest reading and their dates (B1 rule); 1RM measured value and date, estimate with the formula name and source set (« 5 × 85 kg le 12/11, Epley »), the « estimation au-dessus du dernier test » flag, a link to `/progression/{exercise_id}`; the qualifying set (distance, duration, date) and the minimum distance; for weight: remaining × 7 700 kcal/kg = kcal, the rate and its source (« bilan moyen −632 kcal/j sur 9 jours complets » or « déficit prévu par le plan »), the band ± 25 %, the reliability and minimum, the deadline requirement; links to `/nutrition` and `/plans`.
- `GET /` (`home.html`): `goal_progress.home_summary` adds `home_summary.html` below the start / resume block: « Mes objectifs » (active body and performance goals: title, current, gap; link « Objectifs »), « Aujourd’hui » (eaten, burned = expenditure, target, remaining; « partiel » when energy is incomplete; link to today's `/nutrition`), « À ce rythme » (the first weight goal's ETA and the reliability; « Aucun objectif de poids » otherwise). Empty states link to `/objectifs/nouveau` and `/plans`.
- No new route, no non-GET request, no script, no chart. `pages/goals.css`, `pages/home.css` extended with tokens only.
- `web/display.Display` (+): `goal_current(goal, progress)` (value at the display step through `derived_metric_value` for trends, `metric_value` otherwise), `goal_gap`, `progress_basis`, `eta_text` (range « entre le 3 mars et le 20 avril 2027 » and « dans 25 à 42 semaines », or the state), `eta_how`, `rate_text`, `reliability`, `adherence_text`. Reused: `metric_value`, `derived_metric_value`, `formula`, `rm_origin`, `rate`, `set_text`, `short_date`, `month`, `kcal`, `goal_title`, `goal_target`.

**Locale keys** (`fr.json`, final texts by the ui-designer, added to `docs/ui-spec.md` « G1 — Strings »): `goal.progress.title`, `goal.progress.current`, `goal.progress.remaining`, `goal.progress.target_met`, `goal.progress.target_met_hint`, `goal.progress.no_value`, `goal.progress.no_qualifying_set`, `goal.progress.see_progress`, `goal.basis.trend`, `goal.basis.raw`, `goal.basis.measured`, `goal.basis.estimated`, `goal.basis.estimate_flagged`, `goal.basis.best_set`, `goal.basis.days_average`, `forecast.eta_range`, `forecast.eta_weeks`, `forecast.state.reached`, `forecast.state.no_value`, `forecast.state.no_rate`, `forecast.state.wrong_way`, `forecast.state.too_far`, `forecast.source.recent`, `forecast.source.plan`, `forecast.rule`, `forecast.band`, `forecast.unreliable`, `forecast.deadline_needs`, `reliability.text`, `reliability.hint`, `adherence.title`, `adherence.text`, `adherence.none`, `adherence.rule`, `home.summary.goals`, `home.summary.today`, `home.summary.eta`, `home.summary.eaten`, `home.summary.burned`, `home.summary.target`, `home.summary.remaining`, `home.summary.no_goal`, `home.summary.no_weight_goal`, `home.summary.no_plan`.

### 4. Data, errors

- No schema change, no migration, nothing stored; the export is unchanged.
- Missing data is a state, never an error: no reading (`NONE`), no qualifying set, no plan and too few complete days (`NO_RATE`), no expenditure (E1 missing weight or profile: the planned and recent rates are unavailable, the page links to `/corps` and `/reglages`).
- A soft-deleted session, set, entry, plan or reading never counts (every reused reader already filters it).

## Rejected options

- **Storing progress, rates or ETAs** (a snapshot table, a cached ETA): invariant 9, D-085.
- **ETA from the weight trend's slope**: it is the adaptive TDEE the brief leaves to 2.x; brief §4.6 asks for the energy balance and the 7 700 kcal rule.
- **ETA for body fat through constant lean mass**: a model assumption the brief does not state; B1's coherence check already gives the fat to lose. Reversible (default 3).
- **A single date**: D-087 rejects it; the range is the band on the rate.
- **Recent balance over every day of the window**: incomplete days under-count intake (brief §4.6: excluded from averages).
- **Recomputing per day over a year** (`days_energy` over 365 days for each request): the window is 14 days; history length only affects the per-exercise set pass and the body series, both linear and already measured by L5 and B1.
- **Changing a goal's status automatically when the target is met**: the status is the user's fact (C1, D-103); a weight trend can cross back.
- **Per-goal queries for the window** (N+1): one window read serves every goal.
- **A G1 panel on the day view**: the day view already answers « what did I eat and burn »; the summary goes on `/` as the roadmap says. Reversible.
- **Copying `_history` / `_rm_view` / `day_totals`' body into the new service**: invariant 2; they become connection-level public functions.
- **The 1RM goal read as max(measured, estimate)**: contradicts D-069 (measured wins); the estimate is shown and flagged.

## Impacts

- **Decisions**: D-180 to D-185 (below, appended to `docs/decisions.md`). D-185 refines D-176 (`/` gains the summary). No superseded decision.
- **Responsibility map** (`docs/architecture.md`, by the documentation step): « Goal current value, gap, adherence » → `domain/goal_progress`; « 7 700 kcal rule, reliability, rate, ETA range » → `domain/forecast`; « Best qualifying pace set, longest set » → `domain/indicators.best_pace_set`, `longest_set`; « Goal progress, goals overview, home summary » → `services/goal_progress`; « Food totals of a range on a caller's connection » → `services/food_log.day_totals_in`; « Formula, history and RM rows on a caller's connection » → `services/progress.formula_in`, `history_in`, `rm_rows_in`; « Live goals on a caller's connection » → `services/goals.live_goals_in`; « Goal progress, ETA, reliability and adherence texts » → `web/display.Display.goal_current` …; a « Goals » flow line update (C1 line gains G1).
- **Package docs**: `domain/CLAUDE.md` (two new modules, `indicators` additions), `services/CLAUDE.md` (`goal_progress`, the `*_in` functions), `web/CLAUDE.md` (`routes/goals`, `routes/home`, new templates `goal_progress.html`, `home_summary.html`).
- **`docs/ui-spec.md`**: « G1 — » sections by the ui-designer (goals list rows, goal page section, home summary, strings).
- **`CHANGELOG.md`**: Unreleased (2.0.0) entry.
- **Compatibility**: every reused function keeps its signature; `series_in` gains an optional parameter; `day_totals` and `_rm_view` keep their behaviour.
- **Layering**: no new package; `services/goal_progress` imports `domain` and other `services` (as `services/energy` does).

## Test plan

| Criterion | Tests |
|---|---|
| « 85 kg »: trend weight, remaining kg, ETA range from the plan's deficit; recent average with enough complete days; unreliable below the minimum | **Unit** `tests/unit/test_forecast.py`: `reliability` counts only days in `[today−13, today]`; `rate` with 3 balances and a planned −532 → `PLAN`, unreliable; with 9 balances averaging −632 → `RECENT`, reliable; neither → None. `eta(100 000, 85 000, "at_most", …)` → 115 500 kcal, 174–290 days (plan) / 147–244 (recent), dates from `today`; current ≤ target → `REACHED`; positive or zero rate → `WRONG_WAY`; gain goal (`at_least`) with a surplus → `RANGE`; 731 days → `TOO_FAR`; `deadline_kcal_per_day`. **Unit** `tests/unit/test_goal_progress.py`: `body_progress` returns the trend (basis `TREND`) from two days, raw with one, `NONE` with none; girth = last daily value. **Integration** `tests/integration/test_g1_done_when.py` (TestClient, fixed clock): daily weights over 30 days ending near 100 kg, body fat 31 %, profile, plan base 1 700 from D−30, goal « 85 kg »; 3 complete days → `/objectifs` shows the trend (« 100,0 kg »), « reste 15,0 kg », a date range and « peu fiable » with « 3 jours complets sur 14 »; mark 9 days complete at about 1 600 kcal → the range changes and the goal page says « bilan moyen … sur 9 jours complets » and no longer « peu fiable »; no plan and 3 days → `NO_RATE` text |
| « 10 km en 1 h » reads the best qualifying set; a 5 km run does not count | **Unit** `tests/unit/test_indicators.py`: `best_pace_set` over a 5 km set at 5:00/km and a 10 km set at 6:10/km with a 10 000 m minimum → the 10 km set; a warm-up 12 km set at 5:30 ignored; a set without duration ignored; tie → earliest; `longest_set`. **Integration**: a cardio exercise with distance and duration, sessions with a 5 km / 25:00 set and a 10 km / 61:40 set, goal `best_pace` ≤ 6:00 over 10 km → current « 6:10 /km », « reste 0:10 /km », the qualifying set's date on the goal page; deleting the 10 km session → « aucune série d’au moins 10 km » |
| « développé couché 100 kg »: measured vs estimated with the formula | **Unit** `e1rm_progress`: rows with a measured 1RM 95 kg and an estimate 99,2 kg (5 × 85 kg, Epley) later → current 95 000, basis `MEASURED`, `rm.flagged`; without measurement → 99 200, `ESTIMATED`; a kettlebell exercise (no rows) → `best_estimate`. **Integration**: strength exercise, work set 5 × 85 kg, manual RM 95 kg on an earlier date, goal `e1rm` 100 kg → goal page shows « 95,0 kg mesuré le … », « estimé 99,2 kg (Epley) : 5 × 85 kg le … » and the flag; `PATCH /reglages` to Brzycki changes the estimate text, not the measured value |
| Nutrition adherence | **Unit** `on_target` per role and the partial rules; `adherence` counts; `nutrition_goal_progress` (legacy row). **Integration**: plan 2 200 kcal and sugars ≤ 50 g, five complete days (two over the sugar cap, one at 2 500 kcal) → the Nutrition family shows « Énergie : 4 jours sur 5 », « Sucres : 3 jours sur 5 »; an incomplete day is not counted; the energy target of a training day includes its exercise (E1) |
| Home summary answers the three questions | **Integration** `tests/integration/test_home_routes.py` (extended): with goals, a plan, today's entries and a session → `/` shows the start or resume block first, then the goals with current values, today's eaten / burned / target / remaining, and the weight ETA with reliability; empty database → the empty-state links; L4 start and resume tests unchanged |
| Goals page under 1 s (median) on one simulated year | **Performance** `tests/integration/test_goals_performance.py` (`real_fsync`, pattern of `test_energy_performance.py`): `tests/support/history.build(engine, tracking=True)` + `tests/support/food_log.build(engine)` + daily weights and weekly body fat over 365 days, profile, an open-ended plan, ten of the last 14 days complete, goals: weight, body fat, waist, `best_pace` on the run (10 km), `best_distance`, `e1rm` on the bench and on the squat; `GET /objectifs`, `GET /objectifs/{weight goal}` and `GET /` each median of 30 < 1 s (after one untimed call). A query counter asserts `goals_overview` issues fewer than 30 statements |
| Nothing stored | **Integration**: `goals_overview` and `home_summary` issue no `INSERT` / `UPDATE` (event counter, as E1) |

Other tests: `services/food_log.day_totals_in` equals `day_totals` on the same range; `services/progress` tests stay green after the `*_in` extraction; `tests/unit/test_layering.py` unchanged; `tests/e2e/test_goals_progress.py` (Chromium and WebKit, 360 / 1280 px, light / dark): `/objectifs`, a goal page with the « Progression » section, `/` with the summary; no horizontal scroll, targets ≥ 48 px, no inline script or style, no external resource. `tests/e2e/test_nutrition_plan_pages.py` is not touched.

## UI design

No approval needed: roadmap G1, brief §1, §4.3, §4.6, §8 and D-185. No new dependency, script, chart, colour, token, breakpoint or stylesheet (rules added to `pages/goals.css` and `pages/home.css`, tokens only). Reversible defaults are marked « default ».

### 1. Tasks and decisions

- `/objectifs` (desktop or phone, read-only scan): « am I on track on each goal? » Decision: keep the plan or change it. Needs per row: current value, what remains, a date range only for weight, a warning when the range is shaky.
- `/objectifs/{id}` « Progression »: « why does it say that? » Decision: trust the date or log more days / change the plan. Needs: each number with its origin, in the order the number is built.
- `/` (phone, between sets or at home, often before a session): the three questions at a glance, never ahead of the start / resume block (D-185, D-061 tap counts unchanged). Read-only, no input, no request.

### 2. `/objectifs` rows (`goals.html`, `goal_row` macro, active goals only)

Row stays one 48 px link (C1). A third line `.goal__progress` is added inside `.goal__main`.

```
360 px                                   1280 px
Mes objectifs  [Ajouter]                 Objectifs                    [Ajouter]
9 jours complets sur 14                  9 jours complets sur 14 (minimum 7)
-- Corps --                              -- Corps --
+--------------------------------+       +-----------------------------------------------------------+
| Poids ≤ 85 kg                  |       | Poids ≤ 85 kg     tendance 100,0 kg · reste 15,0 kg  ≤ 85 kg  avant le 01/09 |
| 100,0 kg (tendance)            |       |                   entre le 3 mars et le 20 avril 2027        |
| reste 15,0 kg                  |       |                   [peu fiable]                               |
| entre le 3 mars et le 20 avril |       +-----------------------------------------------------------+
| [peu fiable]  ≤ 85 kg · avant… |
+--------------------------------+
```

- Line 1 (existing): title, tags. Line 2 `.goal__progress`: « {current} ({basis}) », then « reste {gap} » or the tag « Cible atteinte ». Line 3 (weight goals only): the ETA text from `show.eta_text`; tag « peu fiable » (`.tag`, text, not colour alone) when `reliable` is false. Target and deadline keep their existing columns (from 40 rem the grid is unchanged; `.goal__progress` spans column 1).
- Reliability line under the h1: `<p class="muted">` « 9 jours complets sur 14 » (shown only when a weight goal or a plan exists), hint in the same paragraph from 40 rem: « (minimum 7) ».
- Nutrition family: the active plan row gains one line `.goal__progress`: « Énergie : 4 jours sur 5 dans la cible · Sucres : 3 jours sur 5 » (one `adherence.text` per nutrient, joined by « · », wraps at 360 px). No complete judged day: « Aucun jour complet à juger. » (`adherence.none`).
- Closed goals, goals with state `NONE`: no line 2 progress; `NONE` prints « Aucune valeur » (`goal.progress.no_value`) muted. Performance without qualifying set: « Aucune série d’au moins 10 km ».
- ETA states (muted line 3): « Cible déjà atteinte », « Pas assez de données pour estimer une date », « Le bilan va dans le mauvais sens », « Plus de deux ans au rythme actuel ».
- Focus order unchanged (rows in DOM order, then plan link). Accessible name of the row is its full text, so order of lines is the reading order.

### 3. `/objectifs/{id}` « Progression » (`goal_progress.html`, included in `goal.html` between the h1 and the form; `section.section` with `h2`)

Layout: one column up to 64 rem (`max-width: var(--text-max)`), same at 1280 px (the form below keeps its width). Facts as `dl.goal-facts` (grid label | value, value right-aligned, tabular figures; stacked label above value is not needed, labels are short). Each block ends with the way the number was obtained as plain text, then a native `<details>` « Comment c’est calculé » for the rule (closed by default; the key numbers stay visible, the rule is one tap away).

```
Progression
 Poids ≤ 85 kg
 Valeur actuelle         100,0 kg          <- big figure (energy-remaining style)
 Tendance, 14/12         100,0 kg   (dernier relevé 100,4 kg le 15/12)
 Reste                    15,0 kg   [Cible atteinte]  (when met, with hint)
 Date estimée   entre le 3 mars et le 20 avril 2027  (dans 25 à 42 semaines)
                [peu fiable]  3 jours complets sur 14, minimum 7
 Pour tenir le 01/09 il faudrait un bilan de −572 kcal/j        (only if latest > deadline)
 v Comment c’est calculé
     Reste 15,0 kg × 7 700 kcal/kg = 115 500 kcal.
     Rythme : déficit prévu par le plan, −532 kcal/j      | bilan moyen −632 kcal/j sur 9 jours complets
     Fourchette : rythme ± 25 %.
     Fiabilité : jours complets des 14 derniers jours, au moins 7.
     Saisir les jours dans Nutrition · Gérer le plan
```

- **Body goal**: trend value and date vs latest reading and date (B1 rule, `provenance` untouched); girths: « Dernier relevé ».
- **1RM**: `Valeur actuelle` « 95,0 kg mesuré le 03/11 »; line « Estimé 99,2 kg (Epley) : 5 × 85 kg le 12/11 » with the flag `.goal-flag` « estimation au-dessus du dernier test » (text, bordered, not colour alone); link « Voir la progression » to `/progression/{exercise_id}`. Without measure: « 99,2 kg estimé (Epley) » and the source set. Non-strength: estimate only.
- **Pace / distance**: qualifying set « 10,0 km en 1:01:40 le 12/11 » (`show.set_text`), « Distance minimale : 10 km », current « 6:10 /km », « reste 0:10 /km ». None: « Aucune série d’au moins 10 km. ».
- **Legacy nutrition goal**: « Moyenne 1 950 kcal sur 9 jours complets », « 5 jours sur 9 dans la cible ».
- **Plan adherence** (goal page of a plan is `/plans/{id}`, untouched; adherence also shown on the weight goal page? no): only on `/objectifs` (default).
- No chart, no request: the section is static HTML; reachable by keyboard through its links and the `<details>` summary (48 px, native).
- Closed goals show the section too (any status); Cible atteinte hint: « La cible est atteinte. Le statut ne change pas tout seul : marquez l’objectif atteint si vous le souhaitez. » (links to the status section anchor `#objectif-statut-titre`).

### 4. Home summary (`home_summary.html`, below the start / resume block)

Three `section.summary` blocks, each `aria-labelledby` an `h2`. On the resume page the `main--message main--nav` centering and `.resume { flex: 1 }` stay: the summary follows the resume block and scrolls below the fold on phones (default; the primary action stays first and visible).

```
360 px                               1280 px (max-width var(--text-max), left aligned, as start / resume)
[ start / resume block ]
Mes objectifs
 Poids ≤ 85 kg                       Same single column; each block a bordered
 100,0 kg · reste 15,0 kg            .summary panel; from 64 rem the three
 Squat 1RM 100 kg                    blocks sit in a 3-column grid.
 95,0 kg · reste 5,0 kg
 Tous les objectifs  (link)
Aujourd’hui
 Mangé 1 450 kcal [partiel]
 Dépensé 2 232 kcal
 Cible 1 700 kcal
 Reste 250 kcal
 Voir le journal (link /nutrition)
À ce rythme
 Poids ≤ 85 kg
 entre le 3 mars et le 20 avril 2027
 [peu fiable] 3 jours complets sur 14
```

- « Mes objectifs »: one line pair per active body / performance goal (`goal_title`, current + gap), max all active goals in goal order; link « Tous les objectifs » (48 px `.inline-link`).
- « Aujourd’hui »: `dl.goal-facts` Mangé / Dépensé / Cible / Reste (« Dépassé de » when negative); « partiel » beside Mangé when energy is incomplete; without plan « Aucun plan pour aujourd’hui. » + link « Définir un plan » (`/plans/nouveau`); without expenditure the Dépensé value is « — » and a muted « Poids ou profil manquant » with links « Saisir un poids » (`/corps`) / « Compléter le profil » (`/reglages`) reused from E1 notes. Link « Ouvrir le journal » to `/nutrition`.
- « À ce rythme »: ETA text of the first weight goal and reliability; no weight goal: « Aucun objectif de poids. » + link « Définir un objectif » (`/objectifs/nouveau`).
- Empty (no goals): « Mes objectifs » shows « Aucun objectif. » and the link.
- Heading levels: resume has the h1; summary blocks are `h2`. On the start page the h1 is in `home_start_form.html`; unchanged.
- Focus order: start / resume controls, then the three links in page order. No live region (static page).

### 5. Components and CSS

Reused: `.page-head`, `.section`, `.rows` / `.row` / `.row--goal`, `.goal__main`, `.row__meta`, `.tag`, `.muted`, `.inline-link`, `.energy-remaining` (+ `__label`) for the current value, native `<details>`, E1 `_energy_notes.html` for missing weight / profile.
New (tokens only, in `goals.css`; `home.html` loads `goals.css` too): `.goal__progress` (flex-wrap column, `--text-sm`, tabular figures), `.goal-facts` (`dl`, grid `minmax(0,1fr) auto`, rows separated by the existing border token, dd right-aligned tabular), `.goal-flag` (inline, `--color-warn` text on neutral background with a 1 px border; contrast ≥ 4.5:1 in light and dark as the existing `.rm-flag`), `.goal-how` (list inside `<details>`, as `.energy-how`). In `home.css`: `.summary` (flex column, gap `--space-4`, `max-width: var(--text-max)`, margin-top `--space-6`, border-top 1 px), 3-column grid from 64 rem with `max-width: none`. No colour carries meaning alone (every state has words). Light and dark through existing tokens. No horizontal scroll at 360 px: values use `overflow-wrap: anywhere`; long ETA strings wrap.

### 6. States

| State | Display |
|---|---|
| Loading | none (server-rendered, one request) |
| No goals | existing C1 empty state; home « Aucun objectif. » |
| Reading missing | « Aucune valeur » + link « Saisir un poids » (`/corps`) |
| Unreliable ETA | range + tag « peu fiable » + « 3 jours complets sur 14, minimum 7 » |
| No rate | « Pas assez de données pour estimer une date » + links Nutrition, Plans |
| Target met | tag « Cible atteinte », status untouched |
| Error | the global error page (`error.html`); no partial render |
| Success | n/a (read-only) |

### 7. Strings (`fr.json`, added with `docs/ui-spec.md` « G1 — Strings »)

| Key | Text |
|---|---|
| `goal.progress.title` | Progression |
| `goal.progress.current` | Valeur actuelle |
| `goal.progress.remaining` | reste {amount} |
| `goal.progress.target_met` | Cible atteinte |
| `goal.progress.target_met_hint` | La cible est atteinte. Le statut ne change pas tout seul : marquez l’objectif atteint si vous le souhaitez. |
| `goal.progress.no_value` | Aucune valeur |
| `goal.progress.no_qualifying_set` | Aucune série d’au moins {distance}. |
| `goal.progress.see_progress` | Voir la progression |
| `goal.basis.trend` / `.raw` | {value} (tendance) / {value} (dernier relevé) |
| `goal.basis.measured` | {value} mesuré le {date} |
| `goal.basis.estimated` | {value} estimé ({formula}) : {set} le {date} |
| `goal.basis.estimate_flagged` | estimation au-dessus du dernier test |
| `goal.basis.best_set` | {set} le {date} |
| `goal.basis.days_average` | Moyenne {value} sur {days} jours complets |
| `forecast.eta_range` | entre le {earliest} et le {latest} |
| `forecast.eta_weeks` | dans {min} à {max} semaines |
| `forecast.state.reached` | Cible déjà atteinte |
| `forecast.state.no_value` | Aucune valeur pour estimer une date |
| `forecast.state.no_rate` | Pas assez de données pour estimer une date |
| `forecast.state.wrong_way` | Le bilan va dans le mauvais sens |
| `forecast.state.too_far` | Plus de deux ans au rythme actuel |
| `forecast.source.recent` | bilan moyen {rate} sur {days} jours complets |
| `forecast.source.plan` | déficit prévu par le plan : {rate} (excédent prévu pour une prise) |
| `forecast.rule` | Reste {remaining} × 7 700 kcal/kg = {kcal}. |
| `forecast.band` | Fourchette : rythme ± 25 %. |
| `forecast.unreliable` | peu fiable |
| `forecast.deadline_needs` | Pour tenir le {date}, il faudrait un bilan de {rate}. |
| `reliability.text` | {complete} jours complets sur {window} |
| `reliability.hint` | minimum {minimum} |
| `adherence.title` | Jours dans la cible |
| `adherence.text` | {nutrient} : {met} jours sur {judged} |
| `adherence.none` | Aucun jour complet à juger. |
| `adherence.rule` | Dans la cible : à ± 10 % de la cible ; plafond et minimum stricts ; jours complets seulement. |
| `goal.how` | Comment c’est calculé |
| `home.summary.goals` / `.today` / `.eta` | Mes objectifs / Aujourd’hui / À ce rythme |
| `home.summary.eaten` / `.burned` / `.target` / `.remaining` | Mangé / Dépensé / Cible / Reste |
| `home.summary.all_goals` / `.open_log` | Tous les objectifs / Ouvrir le journal |
| `home.summary.no_goal` | Aucun objectif. |
| `home.summary.no_weight_goal` | Aucun objectif de poids. |
| `home.summary.no_plan` | Aucun plan pour aujourd’hui. |

Reused: `energy.over`, `food_log.partial`, `plan.define`, `goal.status_heading`, `goals.add`, E1 note keys. Plural handling: « 1 jour complet » is produced by the Display helper (two keys `.one` / `.other` where the count can be 1, `reliability.text`, `adherence.text`).

### 8. Checks for review

360 and 1280 px, light and dark; no horizontal scroll; every link and summary ≥ 48 px; ETA and « peu fiable » readable without colour; no inline style, script or external resource (D-034); Playwright `tests/e2e/test_goals_progress.py` as in the test plan.
