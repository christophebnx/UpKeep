# U1 — Thousands separator (design note)

Status: IMPLEMENTED (was: APPROVED FOR AUTONOMOUS MODE; implements `docs/roadmap.md` U1 with the rules the user approved on 2026-12-17, recorded as D-200). One reversible choice is marked « default, to confirm » (D-201 item 5: the discrete-values list field). Decisions D-200 and D-201. No migration, no data format change (the Alembic head is unchanged).

## Context

Request: every number shown to the user with four or more integer digits gets a narrow no-break space (U+202F) as its thousands separator (« 2 200 kcal », « 12 345 kg », « 1 234,5 »). Inputs accept a number with or without a separator. Exports and the CLI stay unchanged.

Rules approved by the user (2026-12-17):

- U+202F groups the integer digits of every number shown with 4 or more of them: pages, stepper values, summaries, chart axis and tooltip labels.
- There is one formatting function on the server. JavaScript has one helper, fed by the same rule.
- Decimals keep the French comma (« 1 234,5 »).
- Inputs accept digits with or without a separator (U+0020, U+00A0, U+202F) and store the same integer.
- The JSON and CSV exports and the CLI stay machine-readable, with no separator.

State of the code:

- `domain/units` is the one canonical ↔ text module (D-055). `format(kind, value, *, scale) -> Display(number_text, unit_key)` writes plain digits (`str(value)` for int, energy, grams; `decimal_text` for weight, km, decimal, percent, cm, nutrient, speed and density). `input_text` (the text of an input that `parse` reads back), `column_number` (data-table cells and chart tooltip texts) and `_one_decimal` build on them. Durations and paces are clock texts (`m:ss`, `h:mm:ss`).
- Every number typed by the user goes through `units.parse` (directly or through `catalog.unit_input`). There are two exceptions. The template reps text (« 8–10 ») has its own regex, `templates._REPS`. The discrete-values list (`catalog._parse_values`) splits on `[;\s]+`. In Python, `\s` matches U+00A0 and U+202F.
- `web/display.Display` (`show`) assembles the texts. Most numbers come from `units.format`. Some raw `int` values reach `Catalog.text` as placeholders: reps, counts, sets, days, weeks, `n`, `met`, `judged`, `minimum`, `window`, `months`, `percent`, `age`. A few `str(int)` calls remain (`target` reps, `cell` for `INT`), along with `said` (`f"{quantity:g}"`).
- Templates also pass raw ints to `t()` (about 30 `count=`/`n=` sites) and print a few directly (`progress.html` `best.value`, `history.html` `week.count`). Ints also appear in attributes and URLs (ids), which must never be grouped.
- Charts (D-068): the server sends the axis values (`units.chart_number`, floats), tooltip texts (`units.column_number`), labels and titles. `progress-chart.js` writes only the duration ticks. Decimal and count ticks are written by Chart.js's default formatter through `Intl.NumberFormat(document.documentElement.lang)`, and that output depends on the browser's ICU version (U+202F or U+00A0).
- All inputs are `type="text"` with `inputmode` (D-063 rules out `type="number"`), so an input can show a separator. One input carries `pattern="[0-9]*"` and `maxlength="4"`: the measured kcal field in `session_energy.html`.
- `fr.json` has one hard-coded number above 999: `unit.hint.energy` (« par ex. 2200 »).
- D-185 records « kcal carry no thousands separator » as built. D-200 supersedes that clause.

## Chosen design

### 1. The one rule: `domain/units` (domain layer)

New public names in `src/upkeep/domain/units.py`:

- `THOUSANDS_SEPARATOR = "\u202f"`, `DECIMAL_MARK = ","` and `GROUP_INPUT_SEPARATORS = (" ", "\u00a0", "\u202f")`.
- `grouped(number_text: str) -> str` is **the one implementation** of the separator. It takes a plain number text: an optional sign (`-`, `+`, `−`), digits, then an optional `,` and digits. It inserts U+202F every three digits from the right of the integer digits, only when there are 4 or more of them. The sign and the decimal part are kept as they are. Text that is not a plain number (empty, clock text, already grouped) comes back unchanged, so the function is idempotent. Examples: `"999"` → `"999"`, `"1000"` → `"1 000"`, `"1234,5"` → `"1 234,5"`, `"12345"` → `"12 345"`, `"-1234"` → `"-1 234"`, `"0,1234"` → `"0,1234"`.
- `ungrouped(text: str) -> str` is the one reading of a separator. Each run of digits joined by single separators from `GROUP_INPUT_SEPARATORS` that is a valid grouping (`\d{1,3}(?:[sep]\d{3})+`, not preceded by a digit, `,` or `.`, not followed by a digit) loses its separators. Anything else is left untouched, so the existing parser refuses it with its existing code (`not_a_number`, `bad_duration`…). No new error code.

Changes to existing functions:

- `decimal_text` returns `grouped(...)` of its current result.
- `format` passes every number text through `grouped`, except for `DURATION` and `PACE`, which stay clock texts (D-055: hours never reach 1 000). The `str(value)` branches (int, decimal, `DISTANCE` under 1 km, `ENERGY`, `GRAMS`, the default) and the `decimal_text` branches are therefore all grouped.
- `input_text`, `column_number`, `_one_decimal`, `metrics.check_value` (min / max texts), `catalog` `duplicate_value`, `energy.met_text`, the `food_log` / `meal_text` servings texts, `body.step_text` and `sessions.raw_texts` / `step_values` inherit the grouping with no code change.
- `parse` calls `ungrouped(raw.strip())` first, so every form inherits the separator with no change of its own: steppers, body, goals, food, plans, recipes, profile, MET, RM, measured kcal, template sets / duration / distance.
- `chart_number`, `chart_duration_step`, `compact_duration` and `_duration_text` are unchanged.

The domain stays pure (no I/O, no locale read). Update the `units.py` row of `src/upkeep/domain/CLAUDE.md`.

### 2. Other parsers (domain layer)

- `domain/catalog._VALUE_SEPARATORS` becomes `re.compile(r"[;\s]+", re.ASCII)`. A regular space, a tab or `;` separates the values of a discrete-values list, while U+00A0 and U+202F stay inside a value (D-201 item 5). `Display.input_texts` keeps joining the values with an ASCII space, and each value carries its U+202F, so the prefilled text reads back to the same values.
- `domain/templates.target`: the reps text goes through `units.ungrouped` before `_REPS`. No other change.
- Out of scope, because they read identifiers or machine input, not user quantities: `devices.normalise_code` (pairing code), `text.is_digits` (ids, headers, RM `n` 1 to 12), `profile._stored_int` (stored settings), `ciqual.amount` (ANSES file, D-131), `timestamps.parse_day`.

### 3. Display (web layer)

- `web/locale.Catalog.text` writes every placeholder value that is an `int` and not a `bool` through `units.grouped(str(value))`. This one choke point covers the ~15 raw-int placeholders of `display.py`, the ~30 `t(..., count=…)` sites in templates, and problem messages (`forms.problem_text`), so a future count is grouped without anyone remembering to. `str`, `float` and `bool` values are left alone. The module rule « imports no other project module » becomes « imports only `domain/units` » (update `web/CLAUDE.md`; the layering allows web → domain).
- Identifiers stay text. `Display.local_date` and `Display.day_title` pass `year=str(day.year)`. `history.month_heading` already gets a `str`, and `_long_date` already uses an f-string. CIQUAL codes are `TEXT` (`food.ciqual_code`). No catalog string takes an id, a port or a version.
- New `Display.number(value: int) -> str` (`units.format(units.INT, value).number_text`) for an int printed directly in a template. It replaces `str(low)` in `Display.target` and `str(value)` in `Display.cell` for `INT`. Templates use `show.number(...)` for `progress.html` `best.value` and `history.html` `week.count`. The developer also checks every `{{ … }}` that prints a quantity outside an attribute (grep `\{\{ *[a-z_.]+ *\}\}`); ids in `id=`, `href`, `hx-*` and `name` stay raw.
- `Display.said`: `units.grouped(f"{quantity:g}".replace(".", ","))`. This is the only display of a float written outside `units`. It stays a float formatter (the quantity comes from the model's answer), and now ends in the one grouping rule.
- `Display.servings` and `sedentary_line` use `decimal_text`, so they inherit the grouping.
- `fr.json` `unit.hint.energy`: « par ex. 2\u202f200. » (written as the escape `\u202f`, so the character is visible in review). A test asserts that no catalog value contains an ungrouped run of 4 or more digits.

### 4. Inputs and steppers: inputs show the separator

- Inputs are text inputs. A server-prefilled value (stepper result, edit form, prefill, last value) is `units.input_text`, so it is grouped: « 1 250 » g in the food log stepper, « 2 200 » kcal in a plan target, « 5 000 » kcal measured. This follows the approved rule « stepper values » and keeps one text for a value whether it is read or edited.
- What the user typed is re-rendered as typed (D-050), so it may or may not carry a separator. The next stepper tap parses it (with `ungrouped`) and writes it grouped.
- Keyboards: `inputmode="numeric"` / `"decimal"` on iOS has no space key, so the user types digits only, which `parse` accepts. A pasted « 1 234 » or « 1 234 » (U+00A0) is accepted too.
- `maxlength` must hold the largest accepted value with its separators:
  - `session_energy.html` `energie-kcal`: `maxlength` 4 → 5 (`MEASURED_KCAL_RANGE` up to 5 000, « 5 000 »), and `pattern="[0-9]*"` is removed (it would refuse a grouped prefill or paste; `inputmode="numeric"` keeps the keypad).
  - The developer checks the others against their range constants. As read: food-log grams 20 (`ENTRY_MAX_G` 5 000), plan targets 9 (`ENERGY_RANGE_KCAL` up to 10 000 → « 10 000 », 6), recipe cooked weight 9 (`COOKED_MAX_G` 50 000 → 6), ingredient and portion grams 9, the body form 8, the steppers 20. All fit.
- Discrete-value chips (`Display.choices`): the value and the text both come from `input_text`, both grouped, and are compared with the grouped current text, so they stay consistent.
- An `<input type="number">` would display no separator and is already ruled out by D-063. Nothing changes here.

### 5. Charts (web layer and static JS)

- Tooltip texts and the data table come from `units.column_number`, so they are grouped with no change.
- `web/charts.chart_json` adds two keys, `"group": units.THOUSANDS_SEPARATOR` and `"decimal": units.DECIMAL_MARK`, to both the empty and the full shape. This way the script takes its characters from the same rule.
- `static/js/progress-chart.js` gets one formatting function, `number(value, data)`, used as the `ticks.callback` of `decimal` and `count` axes. `count` keeps `precision: 0`. Duration ticks keep `clock`. The function:
  - rounds to 3 decimals (`CHART_DECIMALS`) and trims trailing zeros;
  - groups the integer digits by three with `data.group` when there are 4 or more;
  - joins the decimals with `data.decimal`, and keeps a leading `-`.
- This is the script's second formatting-only exception after duration ticks (D-068 refinement). It has no French text, no unit and no conversion. Steppers need no script (D-063), so the chart script is the only JS that writes a number. `request-errors.js` writes server messages only.
- Chart labels are dates and stay unchanged. `chart_number` stays a float, because Chart.js needs numbers.

### 6. Exports and the CLI: unchanged

`domain/export`, `storage/export` and `services/export` write canonical integers through `json` and `csv` (D-072, D-073) and never call `units.format`. `cli.py` imports neither `units` nor `web`, and prints counts with `str` / f-strings. No code change. Tests prove both (test plan).

### 7. Width at 360 px

U+202F has Unicode line-break class GL (non-breaking), so « 12 345 » never splits across lines. It is narrower than a regular space: about one sixth of an em in SF Pro and the system UI fonts. A five-digit number grows by one narrow glyph, so tight cells (data table `td.num`, steppers, week chart) gain well under 4 px. The space between a number and its unit (`unit.with_value` « {number} {unit} ») remains a regular, breakable space. D-200 does not change it, and it can be a later typography item. The existing 360 / 1280 px no-overflow e2e checks cover the pages; U1 adds values of 4 or more digits to their fixtures (test plan).

### Error handling

A badly grouped number (« 12 34 », « 1 2345 ») is left as typed by `ungrouped`. The kind's parser then refuses it with its current code, and the field shows its current message (D-055: a field error, never 422). Nothing is stored.

### Responsibility map (`docs/architecture.md`)

- Extend the `domain/units` row: « thousands grouping of a number text (`grouped`, U+202F) and its reading back (`ungrouped`), D-200 ».
- Extend the `web/display` row: `number`. Extend the `web/locale` note: int placeholders are grouped.
- Extend the `progress-chart.js` row: « value-axis ticks through `number` with the separators of the chart JSON ».

## Rejected options

- **Grouping in Jinja `finalize`**: it would group ids printed in `id=`, `href` and `hx-*` (`/rm/mesures/1 024`), which breaks URLs and htmx targets.
- **A grouping call at each display site, without the `Catalog` hook**: about 45 call sites, and a future `count=` would be missed silently. The hook is one place, and years are its only opt-out, which is visible and tested.
- **Plain digits in inputs, separator on read-only text only**: contradicts the approved rule « stepper values ». A value would also have two texts, and the user would see « 2 200 kcal » next to an input holding « 2200 ».
- **Relying on Chart.js / `Intl.NumberFormat('fr')` for ticks**: the separator depends on the engine's ICU version (U+00A0 in older Safari / WebKit). It is not fed by the server's rule and cannot be asserted against it.
- **Pre-formatted tick labels from the server**: Chart.js computes the ticks in the browser after layout, so the server cannot know them.
- **Accepting a regular space as a thousands separator in the discrete-values list**: in that field the space separates the values, and « 100 200 » would become ambiguous.
- **A strip-all-spaces parse** (removing any space between digits): « 10 5 » (a typo) would be stored as 105. Only valid groupings are read.
- **Grouping durations and paces**: they are clock texts (D-055), and hours never reach 1 000.

## Impacts

- Decisions: D-200 (the user rule) and D-201 (how it is built) appended to `docs/decisions.md`. D-200 refines D-020, D-029, D-055, D-059 (target text), D-063 (stepper texts), D-068 (chart formatting exception) and D-036 (one catalog string). It supersedes the « kcal carry no thousands separator » clause of D-185. D-072 / D-073 (exports), D-004 (CLI) and D-131 (CIQUAL amounts) are unchanged and named as such.
- Docs: `docs/architecture.md` responsibility map; `src/upkeep/domain/CLAUDE.md` (`units`, `catalog`, `templates` rows); `src/upkeep/web/CLAUDE.md` (`locale.py` import rule, `display.number`, `charts.py` keys, `progress-chart.js`); `docs/ui-spec.md` (examples « 2200 kcal », « 1640 / 2200 kcal », « 1860 kcal »…, written with U+202F, plus a short « Numbers » rule; the ui-designer adds the UI design section here); `CHANGELOG.md` 2.1.0 entry; `docs/progress.md`.
- Tests whose expected texts contain a number of 4 or more digits change (for example in `test_recipe_routes.py`, `test_food_log_service.py`, `test_g1_done_when.py`, `test_catalog_edges.py`). This is a contract change, not a weakening. The chart JSON key-set tests gain `group` and `decimal`.
- Compatibility: no stored text contains a separator (all facts are integers), so there is no migration and no change to export `format_version`. A browser form open across the update posts plain digits, which are still accepted.

## Test plan

Unit (`tests/unit/test_units.py`, `test_locale.py`, `test_display.py`, `test_catalog.py`, `test_templates.py`, `test_charts.py`):

- `grouped`:
  - `"0"`, `"999"` → unchanged; `"1000"` → `"1 000"`; `"12345"` → `"12 345"`; `"1234567"` → `"1 234 567"`;
  - `"1234,5"` → `"1 234,5"`; `"0,1234"` → unchanged (decimals are never grouped);
  - `"-1234"` → `"-1 234"`; `"−12345"` → `"−12 345"`; `"+1000"` → `"+1 000"`; `"-999"` → unchanged;
  - `""`, `"1:30:00"`, `"abc"` → unchanged; idempotent (`grouped(grouped(x)) == grouped(x)`).
- `format` for each kind:
  - `ENERGY` 2200 → `"2 200"`; `GRAMS` 1000 → `"1 000"`; `WEIGHT` 1 234 500 → `"1 234,5"`;
  - `DISTANCE` 999 → `"999"` m and 12 345 000 → `"12 345"` km; `DECIMAL` scale 1, 12345 → `"1 234,5"`; `NUTRIENT`, `PERCENT`, `SPEED`, `DENSITY` above 999;
  - `DURATION` 3 600 000 and `PACE` unchanged (no separator).
- `input_text` round trip for every numeric kind over 0, 999, 1000, 12 345 and the kind's maximum: `parse(kind, input_text(kind, v)) == v`.
- `parse` (and `ungrouped`):
  - for every numeric kind, with each separator (U+0020, U+00A0, U+202F): « 1 000 », « 12 345 », « 1 234,5 » (weight and decimal), « 1 234 567 », « 1 000 m » (distance), « 3 600 » (bare seconds);
  - without separator: the same integers;
  - refused with the existing codes: « 12 34 », « 1 2345 », « 1  000 » (two spaces), « 1 000 », « 0,123 4 »;
  - « -1 000 » → `negative`; `too_large` still checked after ungrouping.
- `catalog` discrete values:
  - « 1 000 2 000 » with U+202F inside values → (1000, 2000); « 16 20 24 » → (16, 20, 24);
  - `input_texts` → `_parse_values` round trip with values ≥ 1000;
  - « 1 000 » with a regular space → two tokens (documented default).
- `templates.target`: reps « 1 000 » and « 1 000–1 200 » are accepted and stored as 1000 / 1200.
- `Catalog.text`:
  - an int placeholder 2200 → « 2 200 »; a `bool` → unchanged; a `str` « 2200 » → unchanged;
  - `Display.local_date` of 2026-11-03 → « 03/11/2026 » (year not grouped); `day_title` likewise.
- `fr.json`: no value has an ungrouped run of 4 or more digits (regex `(?<![\d\u202f])\d{4,}`).
- `Display`: `number`, `target`, `cell`, `kcal`, `plan_progress`, `balance_rate`, `eta_how` (« 7 700 kcal/kg ») and `said` with values over 999.
- `chart_json`: `group == "\u202f"` and `decimal == ","` in both shapes; tooltip `texts` grouped.

Integration (`tests/integration/test_thousands_separator.py`, new):

- Render pages from a database holding values of 4 or more digits:
  - the food-log day (a 1 250 g entry, a day over 2 000 kcal);
  - a plan (2 200 kcal);
  - a session summary (volume 12 345 kg);
  - history (load volume over 1 000 kg);
  - the progress data table;
  - the goals list and goal page (7 700 kcal/kg, balance);
  - body;
  - an energy panel and an RM page.
- Assert on each rendered page:
  - each expected grouped text appears;
  - no visible text node (attributes excluded) holds a run of 4 or more digits outside a date (regex above, with `dd/mm/yyyy` and « <month> yyyy » allowed);
  - ids in `href` / `hx-*` attributes stay plain.
- Steppers: `GET …/saisie?pas=grams:up` from « 995 » with a step of 5 → input value « 1 000 ». `POST` of « 1 250 », « 1250 » and « 1 250 » (U+00A0) each store `grams = 1250`.
- Measured kcal: « 5 000 » is accepted; the re-rendered input carries no `pattern`.
- Exports: from `tests/support/populated.py` plus rows of 4 or more digits:
  - the JSON export holds the integers as JSON numbers;
  - the CSV zip cells are plain digits;
  - neither file contains U+202F or U+00A0 (byte search).
- CLI:
  - `upkeep export` and `upkeep food import-ciqual` on a fixture of 1 000 or more foods (or the smallest command printing a count of 4 or more digits) print plain digits and no U+202F / U+00A0;
  - a static guard asserts `upkeep.cli` imports neither `upkeep.web` nor `units.grouped`.

E2E (`tests/e2e/test_thousands_separator.py`, Chromium and WebKit):

- The progress chart of an exercise with loads over 1 000 kg (or the body chart over a large range): through `Chart.getChart(canvas).scales.y.ticks`, every label of a tick ≥ 1000 contains U+202F and a decimal tick uses `,`; the tooltip text carries U+202F.
- The food-log stepper at 360 px: tap « + » past 999 g, and the input shows « 1 000 »; ✓ stores it.
- Type « 1250 » with the keyboard; the entry is saved and shown as « 1 250 g ».
- Pages with 5-digit values have no overflow at 360 px, light and dark (existing helpers).
- Each grouped number lies on one line (its bounding box is one line high).

## UI design

Task: read a quantity at a glance (« 2 200 kcal » not « 2200 kcal ») and type or adjust one without thinking about the format. Decision served: is this number what I meant (stepper, target, plan) and is it more or less than before (summary, chart). No new component, no new screen, no new colour. Gain is legibility only, so nothing may cost a tap or a keystroke.

### Correction to the architect's section 7

`unit.with_value` in `fr.json` is « {number}U+00A0{unit} », a no-break space (checked by bytes), as `docs/ui-spec.md` L2 says. So « 12 345 kg » and « 2 200 kcal » never split between digits, nor between number and unit. No new typography item. Keep the existing U+00A0; add a test that it stays one.

### Where the separator shows (U+202F, 4+ integer digits)

- Read-only text: rows, tags, summaries (« Volume », plan and balance lines, `kcal`, `g`, `kg`), history counts, records, RM table, goals, body latest values, food log totals, energy panel, problem and field-error messages (through `Catalog.text`).
- Input values that the server writes: stepper result, edit forms, prefill, last value, discrete chips (label and value both grouped). The user's own typed text is re-rendered as typed (D-050).
- Chart: value-axis ticks (`decimal`, `count`), tooltips, and the accessible data table (`td.num`). Date labels, duration ticks, durations and paces: no separator.
- Never: ids in `id`, `href`, `hx-*`, `name`; years and dates; the CLI; exports; the pairing code.

### Typing and pasting « 2 200 »

- Digits only is the nominal case (numeric keypad on iOS has no space key). Nothing to learn.
- Pasted « 2 200 » with U+0020, U+00A0 or U+202F is accepted and stored 2200. The field is not rewritten on blur (no script, D-063): the text stays as pasted until the next server render, which shows it grouped. No message on success.
- A stepper tap (`−` / `+`) parses what is in the field, applies the step, and returns the value grouped: « 995 » + 5 gives « 1 000 ». The caret and focus stay on the tapped button (existing htmx swap).
- A wrong grouping (« 12 34 », « 1  000 ») gives the field's existing error under the field, aria-linked as today. The typed text stays so the user can fix it. No new string.
- Discrete-value list (editor, desktop only): a regular space separates values; U+202F and U+00A0 group. The architect's default is right for the user (D-054 muscle memory, a typo cannot merge two values). It is a real behaviour difference between fields, so add to the hint of that field one example that shows it (see strings). Not a stop; confirm at review.
- Paste truncation: `maxlength` cuts silently. Sizes below leave room for the largest value with separators, so a legal paste is never cut.

### Width and `maxlength` at 360 px

U+202F is one UTF-16 unit and about 0.17 em, narrower than a space. Longest grouped numbers: « 12 345,5 » in a stepper (56 px high, `--text-2xl`, centred, `min-width: 0`, flex 1): the 360 px row is about 360 − 32 (page) − 2 × 56 (buttons) − 2 × 8 (gaps) = 200 px; « 12 345,5 » at `--text-2xl` tabular is about 9 glyph cells, 150 px or less. Fits with margin.

| Field | Now | Needs | Change |
|---|---|---|---|
| `energie-kcal` | 4 | « 5 000 » = 5 | 5, remove `pattern` |
| food-log stepper | 20 | « 5 000 » | none |
| plan targets | 9 | « 10 000,5 » = 8 | none |
| recipe cooked, portion / ingredient grams | 9 | « 50 000 » = 6 | none |
| food nutrient | 9 | « 10 000,5 » = 8 | none; developer checks against the largest `NUTRIENT` bound and raises if a grouped bound exceeds 9 |
| body value (`maxlength` 8), body stepper | 8 | « 1 234,5 » = 7 | none |
| template reps | 12 | « 1 000–1 200 » = 11 | none |
| template sets | 2 | 2 digits | none |
| duration, distance | 20 | « 12 345 km » | none |

Tabular figures stay on every number (`font-variant-numeric: tabular-nums`). U+202F has a fixed width in the system fonts, so columns stay aligned; in the right-aligned `td.num` the grouped number gains under 3 px per separator. Nothing needs `white-space: nowrap`: U+202F and U+00A0 already forbid a break. Never use `overflow-wrap: anywhere` on number cells.

### States

Empty, loading, error and success states are unchanged; only numbers inside them are grouped. The error messages that carry a count or bound (`problem_text`) show grouped numbers (« au plus 10 000 »).

### Keyboard and focus

No change. Tab order, `inputmode`, `enterkeyhint`, `autocomplete="off"`, visible focus and 48 px targets stay. Removing `pattern` from `energie-kcal` removes a possible native validation bubble on a grouped value.

### Accessibility

- Screen readers: Check once with VoiceOver on the iPhone that « 2 200 » is read as one number (not verified here). Chart canvas has the data table as its text alternative, which is grouped too; tooltips are visual only.
- Contrast and colours: none changed.

### Exact strings (`fr.json`, written with escapes)

- `unit.hint.energy`: « En kcal par jour, par ex. 2\u202f200. ».
- `unit.hint.grams`: unchanged (« par ex. 200 », under 1 000).
- Discrete-values field hint (find the key in `fr.json`, exercise field editor): add « Séparez les valeurs par un espace : 16 20 24. » only if the current hint does not already say it; no number over 999 in it.
- No new key otherwise. The catalog test already forbids an ungrouped run of 4+ digits.

### Style changes

None. No CSS token, no new class. `progress-chart.js` number function only.

### Browser checks (e2e, Chromium and WebKit; run, do not assume)

At 360 and 1280 px, light and dark (existing helpers, fixtures with values of 4 and 5 digits):
1. Food-log day, entry stepper at 995 → 1 000 g, ✓ stores 1000; typed « 1250 » saved and shown « 1 250 g »; pasted « 1 250 » with each of the three spaces saved as 1250.
2. Plan form (2 200 kcal), measured kcal (5 000: accepted, not cut, no native bubble), body form, recipe cooked weight.
3. Session summary (volume 12 345 kg), history, RM page, goals page (7 700 kcal/kg): no horizontal scroll, no wrap inside a number or between number and unit (bounding box one line high).
4. Progress chart: y-ticks ≥ 1000 contain U+202F, decimal ticks use `,`, tooltip grouped; data table `td.num` right-aligned and aligned; WebKit output equals Chromium output (no ICU difference).
5. Focus ring visible on the stepper buttons and fields after a grouped re-render; focus is not lost after the `+` tap.
6. A bad grouping « 12 34 » shows the field error, linked by `aria-describedby`.
7. Zoom 200 % at 360 px on the food-log day: still no overflow.

### Approval

Nothing needs user approval: every choice is inside D-200 / D-201. One default stays « to confirm » (discrete list, D-201 item 5); it is reversible, not a stop.

### `docs/ui-spec.md`

Add a « Numbers » rule under L2 (4+ digits grouped with U+202F, decimals comma, durations excepted, inputs accept the three separators, ids never) and rewrite examples (« 2200 kcal ») with U+202F at documentation time.
