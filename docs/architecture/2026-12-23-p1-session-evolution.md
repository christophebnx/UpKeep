# P1 — Sets, reps and variables over time (design note)

Status: APPROVED FOR AUTONOMOUS MODE. Implements roadmap « Release 2.5.0 » → P1 (user request of 2026-12-23). New decisions D-380 to D-386 (range D-380–D-389). No decision is superseded, no stored or exported format changes, no Alembic revision (invariant 9), no data at risk; every user-visible behaviour is the one the roadmap describes. Choices marked « default, to confirm » are reversible without migration and are listed by the main session in `docs/progress.md`.

**Defaults to confirm by the user** (all reversible by code or text only):
1. **Counted sets** (D-381): « work sets » are read as the counted sets of D-064 (work and RM-test sets, warm-ups excluded), the same sets as records, volume and the history's « séries comptées ».
2. **Series offered** (D-382): Séries, Répétitions (total), Répétitions (meilleure série), Charge max, Durée totale, Distance totale, then one per numeric variable; no « Volume » series (the strength data table already has it).
3. **A setting changed within a day** (D-383): the day's point is the value of the day's last row (latest session start, then row); the earlier values of that day are not charted, the session detail keeps them.
4. **Chips are links** (D-380): `?serie=` reloads the page at `#evolution-seances` (the « Corps » chart switch pattern, B1), no htmx, no script.
5. **Data table of the shown series only** (D-385): two columns (Date, value), readable at 360 px.

## Context

Request: « dans la vue progression de sport, je voudrais un graphique d'évolution des reps/sets et variables si définies. graph par exo pour commencer » — on the progress page of one exercise, chart how its sets, reps and linked variables evolve, one point per day.

Current state:
- `GET /progression/{id}` (`web/routes/progress.exercise_progress`, `progress.html`) shows last performance, RM (strength), one chart « Évolution » of the main indicator (D-068) with its data table, and records. The chart JSON is `GET /api/progression/{id}` (`charts.chart_json`), drawn by `static/js/progress-chart.js`.
- `services/progress._facts` reads, in one `db.read_transaction`: the exercise, `history_in` (one `record_history` query: live work and RM-test sets of live sessions as `indicators.LoggedSet`, with `session_id`, `local_date`, `set_id`), the formula, `exercise_fields(connection, id)[0]` (measure fields only; `[1]` holds the setting fields and is already computed) and the RM view.
- `LoggedSet` carries the core quantities only. Variable values live in `set_value` (scope `set`, per set) and `exercise_setting` (scope `setting`, per session row); `storage/sessions.values_of(connection, set_ids)` reads set values by set id; no query reads an exercise's settings across sessions (`last_settings` keeps only the latest per variable).
- `domain/indicators.main_series` builds one `Point` per local date through the private `_daily(sets, value, combine)`; `Series(key, unit_kind, points, kind, load_g)`.
- `units.chart_number` / `column_number` ignore a `decimal` variable's scale; `charts.chart_json` resolves the axis and unit from catalog keys only (a variable's label and free unit are user text).
- The « Corps » page already switches its one chart by `?metrique=` links with `aria-current` and falls back to the first available metric (B1).

## Chosen design

### 1. Domain — new `domain/evolution.py` (pure, D-381 to D-383)

One responsibility: « the per-day evolution series of one exercise's counted sets and numeric variables ». It is a new module rather than more of `indicators` (already 760 lines) and imports `domain.indicators`, `domain.sessions` (`SessionField`, `VARIABLE_PREFIX` via `variable_field`) and `domain.units` only.

```python
SETS = "sets"
TOTAL_REPS = "total_reps"
BEST_REPS = "best_reps"
TOP_LOAD = "top_load"
TOTAL_DURATION = "total_duration"
TOTAL_DISTANCE = "total_distance"
CORE_SERIES: tuple[str, ...] = (SETS, TOTAL_REPS, BEST_REPS, TOP_LOAD, TOTAL_DURATION, TOTAL_DISTANCE)


@dataclass(frozen=True)
class SettingFact:
    """One stored setting of a session row, in history order (session start, session id, row id)."""

    session_id: int
    local_date: str  # the session's local date, YYYY-MM-DD
    variable_id: int
    value: int | str


def evolution_series(
    sets: Iterable[LoggedSet],
    quantities: Collection[str],
    measures: Sequence[SessionField],
    settings: Sequence[SessionField],
    set_values: Mapping[int, Mapping[int, int | str]],
    setting_facts: Sequence[SettingFact],
) -> tuple[Series, ...]:
    """The evolution series of an exercise (D-382, D-383), one point per local date, in the order
    CORE_SERIES then the variable fields in display order (measures, then settings); series without
    points are left out."""


def chosen(series: Sequence[Series], key: str | None) -> Series | None:
    """The series of `key`, else the first one; None when there is none (page fallback, D-380)."""
```

Rules (counted sets only: `LoggedSet.counted`, warm-ups never, D-381; several sessions on one local date merge into one point, D-068):

| Key | Offered when | Day value | `unit_kind` |
|---|---|---|---|
| `sets` | always (any counted set) | number of counted sets | `int` |
| `total_reps` | `"reps" in quantities` | Σ reps of the sets holding reps | `int` |
| `best_reps` | `"reps" in quantities` | max reps of one set | `int` |
| `top_load` | `"weight" in quantities` | max weight of one set (the heaviest set) | `weight` |
| `total_duration` | `"duration" in quantities` | Σ durations | `duration` |
| `total_distance` | `"distance" in quantities` | Σ distances | `distance` |
| `var_<id>` (scope `set`) | a field of `measures` with a `variable_id` and `kind.numeric` | max of the day's values over counted sets holding an `int` value (`set_values[set_id][variable_id]`) | `field.kind.kind`, `scale` = `field.kind.scale` |
| `var_<id>` (scope `setting`) | a field of `settings` with a `variable_id` and `kind.numeric` | the value of the **last** `SettingFact` of that variable on that date (input order), counting only facts whose `session_id` holds a counted set of the exercise | idem |

A day without a value for a series has no point (never 0). Enum, bool and text fields are left out (`kind.numeric` is False). Variables archived or unlinked since are left out (only the exercise's live fields are passed, as on the session page). The key of a variable series is the field's form name (`SessionField.name`, `domain.sessions.variable_field`), so it is stable, English and already validated by `sessions.is_set_field`.

`domain/indicators` changes (same commit):
- `Series` gains `scale: int | None = None` (a `decimal` variable's scale) and `variable_id: int | None = None`; existing series are unchanged (defaults).
- `_daily` becomes public `daily(sets, value, combine)` (the one per-day combination rule; `main_series` and `evolution_series` both call it). `_add` stays private; `evolution` passes `operator.add` / `max`.

`domain/units` changes:
- `chart_number(kind, value, *, scale=None)`: `DECIMAL` → `round(value / 10**scale, scale)` (scale None or 0 → the integer as float); other kinds unchanged.
- `column_number(kind, value, *, scale=None)`: passes `scale` to `format` (a `decimal` keeps its zeros, « 7,50 »).

### 2. Storage — one new query in `storage/sessions.py`

```python
def settings_history(connection, user_id: int, exercise_id: int) -> list[tuple[int, str, int, StoredValue]]:
    """Every stored setting of the exercise's rows in the user's non-deleted sessions, as
    (session_id, local_date, variable_id, value), by session `started_at`, session id, then row id."""
```

Join `exercise_setting` → `session_exercise` (`exercise_id`, index of 0004) → `session` (`_live_session(user_id)`), values through the existing private `_stored`. No rule decided here. `last_settings` is not reused: it keeps only the latest value per variable across sessions (a different responsibility).

Set values reuse `values_of(connection, [item.set_id for item in history])` (one query, whatever the history; about 2 600 ids for three years of a strength exercise).

### 3. Services — `services/progress.py` (extended, no new module)

```python
@dataclass(frozen=True)
class Evolution:
    """The « Évolution des séances » data of an exercise (P1): its series and, per variable id,
    the live field that labels and formats a variable series; `setting_ids` are the variables
    that are settings."""

    series: tuple[Series, ...]
    variables: Mapping[int, FieldInfo]
    setting_ids: frozenset[int] = frozenset()


def _evolution_in(connection, user_id: int, facts: _Logged) -> Evolution:
    """values_of(history set ids) + settings_history (two queries), then domain.evolution.evolution_series."""


def evolution_data(engine, user_id: int, exercise_id: int) -> Evolution:
    """The evolution series of the exercise (the JSON route), one read transaction."""
```

- `_Logged` (exercise, fields, settings, history; read by `_logged`) is what the evolution needs; `_Facts` extends it with the formula and the RM view. `settings` comes from the one `exercise_fields(connection, exercise_id)` call (no extra query).
- `ProgressView` gains `evolution: Evolution`; `exercise_progress` computes it in its read transaction.
- Query count per page: the L5 set plus two (`values_of`, `settings_history`), constant whatever the history (D-384). `chart_data` (main chart JSON) is unchanged and does not read the evolution.

### 4. Web

**Routes** (`web/routes/progress.py`):

| Method and path | Does |
|---|---|
| `GET /progression/{id}?serie=<key>` | the page (existing route, new optional query `serie`); unknown or absent key → the first offered series (`evolution.chosen`), never an error |
| `GET /api/progression/{id}/seances?serie=<key>` | the chart JSON of one evolution series (`charts.chart_json`, one series); `serie` absent or not an offered key → 404; unknown or foreign exercise → 404; `/api/` origin check and `no-store` (D-047) |

`serie` values: `sets`, `total_reps`, `best_reps`, `top_load`, `total_duration`, `total_distance`, `var_<variable id>`.

Page context adds `shown` (the chosen `Series` or None) and `evolution_chart = {"days", "first", "last"}` of `shown`. The `scripts` block loads Chart.js and `progress-chart.js` when `chart.days >= 2 or evolution_chart.days >= 2`.

**Chart JSON**: `charts.chart_json` gains keyword-only `axis_text: str | None = None` and `unit_text: str | None = None` (used instead of `catalog.text(axis_key)` / `catalog.text(unit_key)` when given: a variable's label and free unit are user text). `_frame` takes the resolved axis and unit texts; `chart_json` and `category_json` resolve their keys before calling it. `axis_key` and `unit_key` have defaults (`""`, `None`): a caller gives a key or a text. `charts.SCALES` gains `units.DECIMAL` → `"decimal"`. `_series_json` passes `item.scale` to `chart_number` / `column_number`. Shape unchanged (one series, `kind` `line`, labels « 03/11 », titles, tooltip texts from the server). Axis and unit per series:

| Key | Axis | Unit |
|---|---|---|
| `sets` | `progress.axis.sets` (new) | none |
| `total_reps`, `best_reps` | `progress.axis.reps` | none |
| `top_load` | `progress.axis.weight` | `unit.kg` |
| `total_duration` | `progress.axis.duration` | none (m:ss ticks, D-068) |
| `total_distance` | `progress.axis.distance` | `unit.km` |
| `var_<id>` | the field label (`axis_text`) | `Display.unit(kind, field.unit)` for `int` / `decimal` / `weight` / `distance`, none for `duration` (`unit_text`) |

**Script**: `static/js/progress-chart.js` is **not changed** (a second canvas with its own `data-chart-src` is already supported; no text, no rule).

**Template** (`progress.html`, in `progress__main`, a new `<section id="evolution-seances" aria-labelledby="seances-titre">` after « Évolution » and before « Records »):
1. h2 `progress.evolution.heading` (« Évolution des séances »), muted intro `progress.evolution.intro`.
2. Chips `<nav class="chart-switch" aria-label="{progress.evolution.switch}">`, one `<a class="button" href="/progression/{id}?serie={key}#evolution-seances">` per series with `aria-current="true"` on the shown one (the B1 switch pattern, see « UI design »), only when ≥ 2 series.
3. ≥ 2 days: `<figure class="chart-figure">` with `<canvas data-chart-src="/api/progression/{id}/seances?serie={key}" role="img" aria-labelledby="seances-titre seances-resume">`, `[data-chart-error]` (`progress.chart_error`), figcaption `seances-resume`: `progress.chart_span` + `progress.evolution.latest` (« Dernière valeur : 12 rép. »); a setting series adds `progress.evolution.setting_note`, a set variable `progress.evolution.set_value_note`. One day: `progress.chart_one_point`. No series: muted `progress.evolution.empty`, no chips, no table.
4. `<details class="chart-data">` (`progress.data_toggle`) with a two-column table of the shown series, newest first: Date (`show.local_date`) and the value (`Display.evolution_value`), caption `progress.evolution.data_caption`.

**Display** (`web/display.py`, thin wrappers on `fr.json`, `EVOLUTION_KEYS` map key → label key):
- `evolution_label(series, evolution) -> str` (chip, tooltip label, column header: `progress.evolution.series.<key>` or the variable's label);
- `evolution_value(series, value, evolution) -> str` (with unit: `cell` for core series, through `series_value`, whose `display.SUM_SERIES` holds `total_duration` (compact); `field_value(evolution.variables[id], value)` for a variable, so scale, free unit and decimal zeros are the session page's);
- `evolution_axis(series, evolution) -> str` and `evolution_unit(series, evolution) -> str | None` (the table above).

**CSS**: one shared `.chart-switch` in `components.css` (« UI design », Style).

### 5. Error handling

Read only, nothing written. Unknown or foreign exercise: 404 page / 404 JSON (`NotFoundError`). Page with an unknown `serie`: the first series (no error, the link may be stale after a field is removed). JSON with an unknown `serie`: 404, the figure shows `[data-chart-error]` and the table stays server-rendered.

### Responsibility map — new and changed rows

| Responsibility | Implementation |
|---|---|
| Per-day evolution series of an exercise's counted sets and numeric variables (sets, reps, top load, duration and distance totals, set-value day max, setting of the day's last row), the chosen series | `domain/evolution` (new): `evolution_series`, `chosen`, `SettingFact`, keys |
| Per-day combination of set values (max or sum per local date) | `domain/indicators.daily` (made public) |
| Chart numbers and data-table numbers, now with a `decimal` scale | `domain/units.chart_number`, `column_number` (row extended) |
| Every stored setting of an exercise's rows across live sessions | `storage/sessions.settings_history` (new) |
| Progress operations (row extended): the evolution of the page and of its JSON | `services/progress.Evolution`, `_evolution_in`, `evolution_data`, `ProgressView.evolution` |
| Chart JSON shape (row extended): axis and unit texts given directly | `web/charts.chart_json(axis_text=, unit_text=)` |
| Evolution labels, values, axis and unit texts | `web/display.Display.evolution_label`, `evolution_value`, `evolution_axis`, `evolution_unit` |
| Evolution chart JSON route | `web/routes/progress` `GET /api/progression/{id}/seances` |

Reused, not copied: `services/progress.history_in`, `services/sessions.exercise_fields` / `FieldInfo`, `storage/sessions.values_of`, `domain/sessions.SessionField` / `variable_field`, `indicators.LoggedSet` / `Series` / `Point`, `charts.chart_json` / `aligned`, `units.chart_duration_step`, `Display.cell` / `field_value` / `unit` / `local_date` / `short_date`, `progress-chart.js`, the progress chart markup, `.chart-data`, `.data-table`, the « Corps » chip switch (now `.chart-switch` in `components.css`), `progress.chart_span` / `chart_one_point` / `chart_error` / `data_toggle` / `col.date` / `axis.*` / `chart_tooltip` keys.

## Rejected options

- **Variable values on `LoggedSet`** (a `values` mapping filled by `history_in`): every reader of `history_in` (G1, records, RM) would pay a second query for values it ignores.
- **Extending `domain/indicators`**: same responsibility family, but a 760-line module; a separate module that reuses `Series`, `Point` and `daily` keeps one implementation per rule.
- **All series on one chart, or one chart per series**: mixed scales mislead (roadmap); a dozen canvases on a phone is too long.
- **htmx swap of the section with `hx-push-url`**: smoother but adds a fragment route, focus handling and history restore for a read-only switch; the `?metrique=` links of « Corps » already work, without script.
- **A setting's day value as the maximum, or every value drawn**: a machine setting's maximum means nothing; several points per date break the one-point-per-day axis. The last row's value is what the next session's prefill carries (D-062).
- **Data table with every series as a column**: up to eight columns at 360 px; the table is the accessible equivalent of the chart shown.
- **A new storage join for set values by exercise**: `values_of` over the history ids already does it in one query.
- **Charting archived or unlinked variables**: their label and unit are still readable, but the session page hides them too; kept for later if asked.
- **RM-test sets left out of « Séries »**: the history list, records and volume count them (D-064); leaving them out would make the numbers differ from the history.

## Impacts

- Decisions (new, none superseded): D-380 (section, paths, `serie`, chips, fallback, JSON 404), D-381 (counted sets, one point per local date), D-382 (series offered), D-383 (variables: set max, setting last row, numeric only), D-384 (computed on read, interfaces, no migration), D-385 (one series shown, caption, single-day and empty states, table of the shown series), D-386 (performance). Refine D-032, D-054, D-062, D-064, D-068, D-071.
- No migration, no schema, no export change (`format_version` unchanged), nothing stored (invariant 9). Layering: `domain/evolution` imports domain modules only.
- Docs: `docs/architecture.md` (flow « Progress », map rows above), `domain/CLAUDE.md` (`evolution`, `indicators.daily`, `Series.scale` / `variable_id`, `units` scale), `storage/CLAUDE.md` (`settings_history`), `services/CLAUDE.md` (`progress` row), `web/CLAUDE.md` (`routes/progress`, `charts`, `display`, `progress.html`), `docs/ui-spec.md` « L5 — Progress of an exercise » → « P1 — Évolution des séances » (ui-designer), root `CLAUDE.md` performance command line, `CHANGELOG.md`.

## Test plan

### « Done when » → tests

| Criterion | Tests |
|---|---|
| Reps-and-weight exercise shows sets, total reps, best set reps and load | `tests/integration/test_p1_done_when.py`: a strength exercise, two sessions on two days (day 1: warm-up 10 × 40 kg, 8 × 60, 8 × 62,5, RM test 1 × 80; day 2: 6 × 70, 5 × 70) plus a second session on day 2 (4 × 72,5). `GET /api/progression/{id}/seances?serie=sets` values `[3, 3]`; `total_reps` `[17, 15]`; `best_reps` `[8, 6]`; `top_load` `[80.0, 72.5]` with tooltip texts « 80 » / « 72,5 » and unit « kg »; the page shows four chips in order and the `sets` chip `aria-current` by default. |
| Linked numeric variable shown | Same file: a set variable « Kettlebell » (`weight`) and a setting variable « Siège » (`int`) and a `decimal` variable (scale 1, unit « cran ») linked; the set variable's series is the day max; the setting's series is the day's last row value when two sessions on one day carry 4 then 6 (→ 6); the decimal reads `7.5` in `values` and « 7,5 » in `texts`, the axis is the variable label and the unit « cran »; an enum and a bool variable have no chip. |
| Cardio shows duration and distance | Same file: a cardio exercise with two runs on one day → `total_duration` sum in seconds, `total_distance` sum in km; scale `duration` with a step. |
| Values match the session detail and history | Same file: for each day, `sets` equals the « séries comptées » of the history items of that day (summed), `top_load` and `best_reps` equal the max over the session detail's work and RM-test rows. |
| Under 1 s over three years | `tests/integration/test_exercise_evolution_performance.py` (`timing`, as `test_progress_performance.py`): `tests/support/history.build(engine, tracking=True, weeks=156)` (new `weeks` keyword, default 52, so existing tests are unchanged: 624 sessions, about 15 000 sets); median of 10 < 1 s each for `GET /progression/{squat}?serie=var_<resistance>`, `GET /api/progression/{squat}/seances?serie=sets`, `GET /api/progression/{squat}/seances?serie=var_<resistance>`, `GET /api/progression/{press}/seances?serie=var_<seat>` (setting) and `GET /api/progression/{run}/seances?serie=total_distance`. |
| Browser at 360 px | `tests/e2e/test_progress_evolution.py` (Chromium; WebKit when installed): 360 and 1280 px, light and dark; both canvases `data-chart-state="ready"`; tapping a chip reloads at `#evolution-seances` with the new chip `aria-current` and a ready chart; no horizontal page scroll; chips ≥ 48 px; no inline script or style, no external resource; the existing progress e2e stays green. |

### Other tests

- `tests/unit/test_evolution.py`: each core series (warm-ups excluded, RM tests counted, two sessions on one date merged, a day without the quantity has no point, quantity absent from the exercise → no series); set variable day max, sets without the value ignored, a text value ignored; setting: last fact of the date wins, a fact of a session without a counted set ignored, two variables independent; enum / bool / text fields left out; order of series; `chosen` (known key, unknown → first, empty → None).
- `tests/unit/test_indicators.py`: `daily` (public) behaves as `_daily`; `main_series` outputs unchanged; `Series` defaults.
- `tests/unit/test_units.py`: `chart_number(DECIMAL, 75, scale=1) == 7.5`, scale None / 0; `column_number(DECIMAL, 750, scale=2) == "7,50"`; other kinds unchanged.
- `tests/unit/test_charts.py`: `axis_text` / `unit_text` override the keys; `scale` reaches `values` and `texts`; existing `chart_json` and `category_json` outputs unchanged.
- `tests/unit/test_display.py`: `evolution_label`, `evolution_value` (count, kg, compact duration total, km, decimal variable with free unit), `evolution_axis`, `evolution_unit`.
- `tests/integration/test_sessions_storage.py` (or the storage test of `sessions`): `settings_history` order (start, session id, row id), deleted sessions excluded, other user's rows excluded.
- `tests/integration/test_progress_service.py`: `exercise_progress(...).evolution` and `evolution_data` equal; query count of `exercise_progress` bounded and independent of the number of sessions (10 vs 100 sessions).
- `tests/integration/test_progress_routes.py`: `?serie=` unknown → first chip current (200); JSON without `serie` or with an unknown key → 404; foreign exercise 404; `/api/` origin check and `no-store`; exercise without counted sets → `progress.evolution.empty`, no chips, no canvas; one day → `progress.chart_one_point` and the table; scripts loaded when either chart has two days.
- Template audits (strings from `fr.json`, no inline style or script) cover the new markup automatically.

## Commit plan

Branch: the session's designated branch. Footer `Milestone: P1`. Each commit green.

1. `refactor(domain): share the per-day series rule and chart a decimal scale` — `indicators.daily`, `Series.scale` / `variable_id`, `units.chart_number` / `column_number` scale, `charts.chart_json` `axis_text` / `unit_text` and `_frame`, unit tests.
2. `feat(progress): chart sets, reps and variables per session day` — `domain/evolution.py`, `storage/sessions.settings_history`, `services/progress` evolution, route, template, `display.py`, `fr.json`, `components.css`, `tests/support/history.py` `weeks`, unit / integration / performance / e2e tests, `docs/ui-spec.md`, package `CLAUDE.md` files, D-380 to D-386.
3. `docs(docs): close milestone P1` — `docs/architecture.md`, `CHANGELOG.md`, root `CLAUDE.md` performance command line.

## New French strings (keys for `web/locales/fr.json`; the ui-designer finalises texts)

| Key | Text (proposed) |
|---|---|
| `progress.evolution.heading` | Évolution des séances |
| `progress.evolution.intro` | Une valeur par jour d’entraînement : séries de travail et tests RM, échauffements exclus. |
| `progress.evolution.switch` | Valeur affichée |
| `progress.evolution.series.sets` | Séries |
| `progress.evolution.series.total_reps` | Répétitions (total) |
| `progress.evolution.series.best_reps` | Répétitions (meilleure série) |
| `progress.evolution.series.top_load` | Charge max |
| `progress.evolution.series.total_duration` | Durée totale |
| `progress.evolution.series.total_distance` | Distance totale |
| `progress.axis.sets` | Séries |
| `progress.evolution.latest` | Dernière valeur : {value}. |
| `progress.evolution.setting_note` | Réglage : valeur de la dernière séance du jour. |
| `progress.evolution.set_value_note` | Valeur la plus haute du jour. |
| `progress.evolution.empty` | Aucune série de travail enregistrée pour cet exercice. |
| `progress.evolution.data_caption` | {series} par jour, du plus récent au plus ancien |

Reused: `progress.chart_span`, `progress.chart_one_point`, `progress.chart_error`, `progress.data_toggle`, `progress.col.date`, `progress.chart_tooltip`, `progress.axis.reps` / `weight` / `duration` / `distance`, `unit.kg`, `unit.km`, the `session.set.*` / unit keys behind `Display.cell` and `field_value`.

## UI design

Covered by roadmap P1 and D-380 to D-386 (autonomous mode); no further approval needed. No new dependency, script, colour, token or breakpoint.

### Task and decision

Outside a session (desktop, sometimes the phone at the gym): « am I doing more sets, reps, load or time than before? » to decide whether to raise the load or volume. Needed: which value is shown, its curve, the latest value, the exact figures on demand. It sits after the main chart (the strength question stays first) and before « Records ».

### Layout

```
360 px                               1280 px (.progress__main, right 2/3)
+----------------------------------+ | Évolution des séances                                        |
| Évolution des séances        h2  | | Une valeur par jour d’entraînement : séries de travail et …  |
| Une valeur par jour              | | [Séries][Répétitions (total)][Répétitions (meilleure série)] |
| d’entraînement : …               | | [Charge max][Siège]                                          |
| [[Séries]] [Répétitions (total)] | |  +--------------------------------------------------------+  |
| [Répétitions (meilleure série)]  | |  | chart, 20rem                                           |  |
| [Charge max] [Siège]             | |  +--------------------------------------------------------+  |
| +------------------------------+ | | 12 jours, du 05/09/2026 au 03/11/2026. Dernière valeur : 3.  |
| | chart, 15rem                 | | | ▸ Voir les données                                           |
| +------------------------------+ | 
| 12 jours, du … au … .            |   Open data table (both widths):
| Dernière valeur : 3.             |   | Date       |      Charge max |
| ▸ Voir les données       48 px   |   | 03/11/2026 |           80 kg |
+----------------------------------+
```

`[[…]]` = the shown chip. Chips wrap, never scroll sideways; a chip is as wide as its text, at least 48 × 48 px, gap `--target-gap`. A long variable label wraps inside its chip (`max-width: 100%; overflow-wrap: anywhere`).

### Structure

`<section class="section" id="evolution-seances" aria-labelledby="seances-titre">`, in this order:

1. `<h2 id="seances-titre">` « Évolution des séances ».
2. `<p class="muted chart-note">` intro.
3. `<nav class="chart-switch" aria-label="Valeur affichée">` of `<a class="button">` links, only with two series or more; `aria-current="true"` on the shown one. Order: core series in `CORE_SERIES` order, then variables (measures, then settings).
4. `<h3 id="seances-serie">` with the shown series label: `class="visually-hidden"` when the chips are there (the current chip already shows it), visible when there is a single series (otherwise nothing names the curve above the chart).
5. Two days or more: the L5 `.chart-figure`; canvas `aria-labelledby="seances-titre seances-serie seances-resume"`; `<figcaption id="seances-resume">` = `progress.chart_span`, `progress.evolution.latest`, then the setting or set-variable note. No legend (one series).
6. `<details class="chart-data">`, closed, summary `progress.data_toggle`; `.data-table` in `.data-table__scroll` (`role="region" tabindex="0" aria-labelledby="seances-legende"`), `<caption id="seances-legende" class="visually-hidden">`; `th scope="col"` « Date » and the series label (`class="num"`); `th scope="row"` date, `td class="num"`, newest first. The cell carries the unit (`Display.evolution_value`), so the header never does.

### Labels, units and formats

| Series | Chip / h3 / column | Axis title | Value in cell, caption, tooltip |
|---|---|---|---|
| `sets` | Séries | Séries | « 3 » |
| `total_reps` | Répétitions (total) | Répétitions | « 17 » |
| `best_reps` | Répétitions (meilleure série) | Répétitions | « 8 » |
| `top_load` | Charge max | Charge (kg) | « 72,5 kg » |
| `total_duration` | Durée totale | Durée | « 30 min » (tooltip and ticks `m:ss` / `h:mm:ss`) |
| `total_distance` | Distance totale | Distance (km) | « 5,2 km » |
| `var_<id>` | the variable label | the variable label | `field_value`: « 7,5 cran », « 80 kg », « 1:35 », « 6 » |

Tooltip line `progress.chart_tooltip` (« {label} : {value} {unit} », unit dropped when there is none). A variable's axis title is its label alone; its unit appears in the tooltip, cells and caption.

### States

| State | What the user sees |
|---|---|
| Two days or more | h2, intro, chips, chart, caption, « Voir les données » |
| One day of the shown series | chips; muted `.chart-note` « Une seule journée enregistrée : le graphique apparaîtra dès la deuxième. Dernière valeur : 3. » plus the setting / set note; table with one row; no canvas |
| No series (no counted set) | h2 and muted « Aucune série de travail enregistrée pour cet exercice. »; no intro, chips, h3, chart, table |
| Single series | no chips; visible h3 |
| Loading | the empty chart box, sized by CSS (no shift, no spinner) |
| JSON or Chart.js failed | « Graphique indisponible. Les données restent consultables ci-dessous. »; caption and table stay |
| JavaScript off | caption and table; chips work (plain links) |
| Unknown or stale `serie` | first series shown, its chip current, no message |
| Success | none to announce: read only; the current chip is the feedback |

### Keyboard, focus, accessibility

- Tab order: after the « Évolution » table summary, the chips left to right, the table summary, the scroll region (table open), then the records. h3 and canvas take no stop.
- Enter or tap on a chip loads the page at `#evolution-seances`; the browser moves the navigation starting point there, so the next Tab reaches the first chip. No `autofocus`, no live region.
- Current chip: 2 px accent border, bold and underline, plus `aria-current`; not colour alone. Focus ring as every `.button`.
- One curve (`--chart-1`, circles), so no legend; the table is its text equivalent.
- Contrast and dark mode come from the existing tokens.

### Strings

The « New French strings » table below is final as proposed (no key added, renamed or removed). `latest` is followed by no unit of its own: `{value}` comes from `Display.evolution_value`.

### Style

- Move `.body-switch` and `.body-switch [aria-current]` from `pages/body.css` to `components.css` as `.chart-switch` (one switch style), add `flex-wrap: wrap` and `.chart-switch > .button { max-width: 100%; overflow-wrap: anywhere; }`; `body.html` takes the new class. `pages/progress.css` needs no new rule.
- The h3 keeps the base h3 style with the margin of `.chart-note`.
