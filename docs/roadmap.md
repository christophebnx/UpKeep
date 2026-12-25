# Roadmap

# Release 2.6.0 (in progress)

Scope chosen by the user on 2026-12-25: wherever the nutrition is charted against the target, also show it against the estimated maintenance level. Same rules as before: `/feature` per milestone, built in a sub-session coordinated from the main session, acceptance criteria checked locally. Order: **N13 → R8**. Decision ranges: N13 D-420–D-429, R8 D-430–D-439.

## N13 — Nutrition against the maintenance level

The « Macros » charts (N7 day and week, N11 « Bilan de la semaine », N12 « Avancement de la semaine ») compare what was eaten with the plan's targets. The user also wants to see it against the estimated maintenance level (user request, 2026-12-25, « dans les graphiques et les visuels pour l'estimation de la nutrition par rapport à l'objectif, je veux aussi que tu me montres par rapport à l'évaluation du niveau de maintenance »).

Maintenance is the day's estimated energy expenditure E1 already computes (D-087, D-175: basal × sedentary factor + the day's net exercise kcal, or a typed measured value); it exists for energy only, not for protein, carbohydrate or fat.

Defaults proposed by the coordinator, to be settled by the architect and confirmed by the user:
- Day energy chart (N7): a « Maintenance » marker beside the target marker on the energy bar, its text giving the eaten amount against it (« 2 100 / 2 450 kcal »).
- Week balance (N11): the same bars and running sum against maintenance, either as a second series or a toggle (« Objectif » / « Maintenance »), chosen by the architect for clarity at 360 px; the week figures give both balances.
- Week progress (N12): a maintenance marker on the kcal bar (the week's summed maintenance as a share of the week target), or a second kcal row against maintenance.
- Days without an expenditure (no weight or profile) are left out of the maintenance figures and named, as N7 does for days without a target; the N8 goal balance (already against expenditure) is reused, not duplicated.
- Read through the existing E1 reads (`services/energy`), no new storage, no migration; JSON through `web/charts`.

Done when:
- A day and a week with a target below maintenance show both references, the figures match the « Énergie » day view and the N8 balance; days without an expenditure are named.
- Unit, integration, e2e (360 px) and the macros performance tests, docs, decisions and the UI spec are updated.

## R8 — Release 2.6.0

`/audit`, upgrade test 2.5.0 → 2.6.0 and restore round trip, CLAUDE.md and deployment guides, version 2.6.0, CHANGELOG. Planned stop: the user merges and tags.

# Release 2.5.0 (done)

Scope chosen by the user on 2026-12-23: on the training progress page, chart how sets, reps and the exercise's variables evolve, one chart per exercise to start with. Same rules as before: `/feature` per milestone, built in a sub-session coordinated from the main session, acceptance criteria checked locally. Order: **P1 ∥ N11 → R7 ∥ N12**, then the coordinator folds N12 into the release (N11 and N12 added by the user on 2026-12-23; N12 arrived while R7 was running). Decision ranges: P1 D-380–D-389, N11 D-400–D-409, R7 D-390–D-399, N12 D-410–D-419. Alembic: P1 needs none (indicators are computed, invariant 9).

## P1 — Sets, reps and variables over time

Today the progress page of an exercise (`/progression/{id}`, D-068) draws one chart: the main indicator of its category (e1RM, best distance, pace…). The user wants to see how the volume and the settings of the exercise evolve: sets, reps, and the variables linked to the exercise when it has some (user request, 2026-12-23, « graphique d'évolution des reps/sets et variables si définies, graph par exo pour commencer »).

Defaults proposed by the coordinator, to be settled by the architect and confirmed by the user:
- A second chart section on the exercise's progress page, « Évolution des séances », one point per session day (same local-date grouping as D-068), work sets only (warm-ups excluded, as for records).
- Series offered when the exercise records them: number of work sets; reps (total of the day, and best set); load (heaviest set) when the exercise has a weight; duration and distance totals for cardio; each numeric variable linked to the exercise (set values: the day's maximum; settings: the day's value), enum and boolean variables left out of the chart in this first version.
- One series shown at a time through chips above the chart (scales differ: reps and kg on one axis mislead), the choice kept in the URL; the data table toggle and the empty and single-day states of D-068 reused.
- Everything computed from stored sets and values on read through the existing progress reads (`services/progress.history_in`), one query set per page whatever the history; a new chart JSON endpoint next to `GET /api/progression/{id}`, shaped by `web/charts.chart_json`.
- Later (not now): a chart across exercises or by movement pattern.

Done when:
- An exercise with reps and weight shows sets, total reps, best set reps and load over time; one with a linked numeric variable (e.g. kettlebell weight, machine setting) shows it; a cardio exercise shows its duration and distance.
- Values match the session detail and history for the same days; the page stays under 1 s over three years of sessions (performance test).
- Unit, integration and e2e (360 px) tests, docs, decisions and the UI spec are updated.

## N11 — Week energy balance chart

The « Macros » week page (N7, `/macros/semaine`) charts one macro at a time per day against its target. The user wants, for the week, a chart like the day's but over the whole week, to judge the surplus or deficit over a longer period and see whether a day in surplus is compensated by deficits on the other days (user request, 2026-12-23).

Defaults proposed by the coordinator, to be settled by the architect and confirmed by the user:
- On the week page, a « Bilan de la semaine » chart: one bar per day for the day's energy surplus or deficit against the day's target (positive above, negative below a zero line), and a line for the running cumulative balance from Monday; days not counted (no entries, no target, or incomplete per D-332) drawn as gaps, not as zero.
- Below it, the week's figures: total surplus or deficit over the counted days and the average per counted day, in kcal, with the same « Restant / Dépassé » wording family as N7 (D-330).
- Target: the plan's energy target of each day as in N7 (not the expenditure of E1); the N8 balance stays on the goal page.
- Read through `nutrition_days_in` (D-331) and the N7 week counting (D-332), no new storage; JSON through `charts.category_json` (bars and a line kind if needed in `progress-chart.js`, no business rule in the script).

Done when:
- A week with one day in surplus and others in deficit shows the bars and the cumulative line ending at the week's net balance; the figures match the day pages.
- Unit, integration, e2e (360 px) and the macros performance tests, docs, decisions and the UI spec are updated.

## N12 — Week progress against the planned targets

On the « Macros » week page, the user wants a bar chart showing, for the energy and each macro, the share of the week's planned target already eaten (user request, 2026-12-23, « un barchart avec la proportion de chaque macro et kcal prévue pour la semaine qui est déjà consommée »).

Defaults proposed by the coordinator, to be settled by the architect and confirmed by the user:
- A « Avancement de la semaine » section on the week page: one horizontal bar per nutrient (kcal, protein, carbohydrate, fat), length = eaten so far in the week ÷ the week's planned target, in %, with a 100 % mark; the eaten and planned amounts in the label (« 8 400 / 14 700 kcal · 57 % »); a bar past 100 % shows it plainly (not clipped).
- Week target: the sum of the seven days' targets as N7 computes them (D-330, D-331); how a day without a target, a future day and a day whose energy target depends on training are counted is settled by the architect and written down.
- A marker for the share of the week elapsed (e.g. on Wednesday evening 3/7) so the user can see whether they are ahead or behind, if the architect finds it clear at 360 px.
- Computed on read from the existing N7 reads, no new storage; JSON through `web/charts`, drawn by `progress-chart.js` (no business rule in the script); data table toggle as for the other charts.

Done when:
- A week partly eaten shows each bar with the eaten amount, the planned amount and the percentage matching the sums of the day pages; a nutrient past its target shows above 100 %.
- Unit, integration, e2e (360 px) and the macros performance tests, docs, decisions and the UI spec are updated.

## R7 — Release 2.5.0

`/audit`, upgrade test 2.4.0 → 2.5.0 and restore round trip, CLAUDE.md and deployment guides, version 2.5.0, CHANGELOG. Planned stop: the user merges and tags.

# Release 2.4.0 (done)

Scope chosen by the user on 2026-12-20: keep a named set of macros for one particular thing (« pizza au resto »), next to recipes. Same rules as before: `/feature` per milestone, built in a sub-session coordinated from the main session, acceptance criteria checked locally. Order: **N9 ∥ N10 → R6** (N10 added by the user on 2026-12-20). Decision ranges: N9 D-350–D-359, N10 D-370–D-379, R6 D-360–D-369. Alembic: N9 takes `0013`; N10 needs none.

## N9 — Saved macro sets

Today a quick entry (N5, D-230 to D-234) types the macros of one thing eaten without a food, and must be typed again each time. The user wants to keep a named set of macros for a particular thing, typically a restaurant dish with no recipe and no weight (« Pizza 4 fromages — Da Mario »: 1 100 kcal, 45 g protein…), and log it again in a few taps (user request, 2026-12-20).

Defaults proposed by the coordinator, to be settled by the architect and confirmed by the user:
- A saved set holds a name (unique among live sets after normalisation), the whole-item values of every `metrics.NUTRIENTS` key the quick form takes (energy required, others optional, same plausible ranges as D-232) and nothing per 100 g: it is not a food.
- Created from the quick entry form (« Enregistrer pour plus tard » / save as a set) and from a management page in the « Nutrition » menu (list, create, edit, archive, never physically deleted, invariant 8).
- Logged from the day's add panel (the sets appear in search and recent items, marked as such) with a count (N6 stepper: step 0,5, start 1), producing a quick entry whose values are the set's × count; the quick entry keeps its own values (editing a set later never changes past days, unlike recipes, D-141) and may record which set it came from.
- Included in the export (format_version unchanged if only tables and columns are added, D-234).

Done when:
- A set is created, edited, archived and restored; logging it on a day adds a quick entry with the right totals, also with a count of 0,5 and 2.
- The day totals, macros charts (N7), energy and goal balance (N8) count it like any quick entry.
- Unit, integration and e2e tests (360 px), docs, decisions and the UI spec are updated.

## N10 — Day log by day, week and month

Today the day log (« Journal », `/nutrition/{date}`) shows one day at a time. The user wants a day, week and month view of it (user request, 2026-12-20).

Defaults proposed by the coordinator, to be settled by the architect and confirmed by the user:
- A « Jour / Semaine / Mois » switch on the day log; the day view is today's page, unchanged.
- Week (Monday to Sunday): one row per day with its energy and macro totals, its state (complete, incomplete, no entries) and the day's target when a plan applies, a week total and daily average over the counted days (same counting as N7, D-332); each day opens its day view; previous / next week.
- Month: a calendar grid (weeks Monday first) with each day's energy and its state, month total and daily average over the counted days; a day opens its day view; previous / next month. Readable at 360 px.
- Read only: logging stays in the day view. One read through `nutrition_days_in` (D-331) per page, whatever the range; performance under 1 s for a month over a year of data.
- Not a chart page: the « Macros » page (N7) keeps the charts; the views may link to it.

Done when:
- The switch reaches the three views in one tap; week and month navigate and open a day.
- Totals and averages match the day view and the « Macros » week for the same days.
- Unit, integration, e2e (360 px) and performance tests, docs, decisions and the UI spec are updated.

## R6 — Release 2.4.0

`/audit`, upgrade test 2.3.0 → 2.4.0 and restore round trip, CLAUDE.md and deployment guides, version 2.4.0, CHANGELOG. Planned stop: the user merges and tags.

# Release 2.3.0 (done)

Scope chosen by the user on 2026-12-19: quantities by portion count, in recipes and in the day log, and charts of the macros eaten against the day's targets. Same rules as before: `/feature` per milestone, built in a sub-session coordinated from the main session, acceptance criteria checked locally. Order: **N6 ∥ N7 ∥ N8 → R5** (N7 and N8 added by the user on 2026-12-19). Decision ranges: N6 D-310–D-319, N7 D-330–D-339, N8 D-340–D-349, R5 D-320–D-329. Alembic: N6 takes `0012` if it needs one; N7 needs none.

## N6 — Quantities by portion count

Today a recipe ingredient is typed in grams only (D-140), and a day log entry of a food takes one portion (chip) or grams (D-142, a portion is a display reference). The user wants to count portions (user request, 2026-12-19):
- **Recipes**: add or edit an ingredient by choosing one of the food's portions and a number of portions (« 2 × 1 œuf », « 1,5 × 1 bol »), as well as by weight; the ingredient's grams are the portion's grams × the count.
- **Either a count or a weight** (user clarification, 2026-12-19): every quantity entry, recipe ingredient or day entry, is typed either as a number of portions of a chosen portion or as a weight in grams; both modes are offered and switchable in the add and edit forms.
- **Day log**: when logging or editing a food entry, choose a portion and a number of portions (stepper, step 0,5, start 1; « 3 × 1 tranche »), not only one portion or grams; a portion chip still logs 1 portion in two taps.
- The grams stay the stored fact used by every total (invariant 7, D-145); the portion and its count are stored for display and editing (« 2 × 1 tranche · 60 g »). Whether a later change of a portion's weight changes past entries and recipes is decided by the architect (default: it does not, the grams are kept) and marked « default, to confirm ».

Done when:
- A recipe ingredient « 2 × 1 œuf (50 g) » stores 100 g, shows « 2 × 1 œuf · 100 g », and the recipe nutrients match; it can be switched to grams and back on edit.
- A day entry « 3 × 1 tranche (30 g) » adds 90 g worth of nutrients to the meal and day totals, the plan panel, energy and goals; the count is editable; 0,5 steps work and a count of 0 or above a plausible maximum is refused with a readable message.
- A food without portions keeps the grams-only form; recipes still use servings in the day log (unchanged).
- Export, restore and the round-trip tests include a portion count in a recipe item and in a day entry; an upgrade test covers the migration if there is one.
- Two taps still log one portion from the day view on a phone.

## N7 — Macro charts: eaten against available

Charts of the macros eaten against what the day allows (user request, 2026-12-19): energy (kcal), protein, carbohydrate and fat, eaten (the day totals, D-145, quick entries included) against the targets of the plan active that day (N4) with the energy target raised by the day's net exercise kcal (E1, D-087).
- **Day**: for one day, each macro eaten against its target (bar with the target marked, eaten / target and the remaining or excess amount in text); a nutrient with no target shows eaten only; an incomplete total is marked « partiel ».
- **Week**: for the seven days of a week (Monday to Sunday, D-065 time zone), one chart per macro with a bar per day and the daily target marked, plus the week's total against the sum of the daily targets; navigation to the previous and next week; days without entries are shown empty, not zero, and a day not marked complete (N3) is told apart.
- A page « Macros » in the « Progression » menu (`web/navigation.py`), also linked from the « Nutrition » day view; Chart.js as on the progress and body pages (D-068, the shared `web/charts` JSON builder, CSP unchanged), with the same accessible data table under each chart.

Done when:
- With a plan of 2 200 kcal / 150 g protein and a day of 1 800 kcal / 120 g protein plus a 300 kcal session, the day chart shows 1 800 against 2 500 kcal and 120 against 150 g, with « 700 kcal restantes »-style texts (thousands separator, D-200).
- The week chart shows seven days, the week totals against the sum of targets, and moves between weeks; a day without a plan shows eaten only.
- Numbers match the « Nutrition » day view and the plan panel exactly (one computation, invariant 2); the page renders in under 1 s for a year of data.
- Browser checks at 360 px and 1280 px; tests for the chart JSON and the empty, partial and no-plan cases.

## N8 — Logged energy balance on the goal page

On the page of a body goal (weight, body fat, fat mass), a chart of what the log says (user request, 2026-12-19): the cumulative energy balance since the goal's start, intake (day totals, D-145) minus expenditure (E1 energy, D-087), converted to an estimated fat mass change at **7 700 kcal per kg** (user choice, 2026-12-19: the same constant as the forecast, `domain/forecast`, one value everywhere), drawn next to the measured weight (and fat mass when known) over the same days.
- Only complete days (N3) count by default; incomplete days are shown as gaps and counted in a « jours non comptés » note (default, to confirm).
- Text summary: « Déficit cumulé 14 000 kcal ≈ −1,8 kg de gras estimé » against the measured change, with the number of days counted.
- Reuses the goal progress computations (G1) and the shared chart builder; no stored indicator (invariant 9).

Done when:
- A goal started 4 weeks ago with 20 complete days at −700 kcal shows « −14 000 kcal ≈ −1,8 kg » and the chart of the cumulative estimate against the measured weight.
- Incomplete days and days without energy data are excluded and counted; no entries shows an empty state.
- Numbers match the energy panel of each day (one computation); performance test over a year < 1 s.

## R5 — Release 2.3.0

`/audit`, upgrade test 2.2.0 → 2.3.0 and restore round trip, CLAUDE.md and deployment guides, version 2.3.0, CHANGELOG. Planned stop: the user merges and tags.

# Release 2.2.0 (done)

Scope chosen by the user on 2026-12-19: grouped navigation menus, an aiport settings screen, speech-to-text from an audio file through aiport, and logging a session after the fact. Same rules as 2.0.0 and 2.1.0: `/feature` per milestone, built in sub-sessions coordinated from the main session, acceptance criteria checked locally. Order: **U2 ∥ A2 ∥ L7 → S1 → R4**. Decision ranges: U2 D-260–D-269, A2 D-270–D-279, L7 D-280–D-289, S1 D-290–D-299, R4 D-300–D-309. Alembic: A2 takes `0011`; L7 `0012` if it needs one; S1 the next free one.

## U2 — Grouped navigation menus

The flat header (tracking list plus « Catalogue ») becomes four dropdown menus (user decision, 2026-12-19):
- **Sport**: Historique, Séances types, Exercices, Variables;
- **Nutrition**: the day log (« Journal »), Aliments, Recettes, Plans, Exclusions;
- **Progression** (sport and nutrition): Progression, Objectifs, Corps;
- **Config**: Réglages, aiport (`/reglages/aiport`: U2 adds the link, A2 builds the page; they merge in the same release).

Native `<details>` / `<summary>` (no script, CSP unchanged, D-034); the menu holding the current page is marked (`aria-current` on the link, the summary styled as current). Plans and exclusions become reachable from the menu (supersedes the « no top-level link » default of N4). Works at 360 px on the iPhone (one header row of four menus, no horizontal scroll) and with the keyboard on desktop; at most one menu open at a time is not required.

Done when:
- Every page listed above is reachable in two taps from any protected page; the current section is marked.
- The phone header is no taller than today (193 px) with menus closed; no horizontal scroll at 360 px.
- The existing navigation tests and the e2e tap counts are updated; the UI spec section replaces the N3 header section.

## A2 — aiport settings screen

A page « aiport » (`/reglages/aiport`, linked from « Réglages » and the Config menu) to connect Upkeep to aiport without editing files: base URL, API key, LLM model alias, STT profile (used by S1), optional STT language, timeout. Settings are stored in the database (user decision, 2026-12-19; migration `0011`); the `aiport` section of the settings file and the key in `.env` stay as defaults, the database value wins when set. The key is write-only: never shown again (a hint « clé enregistrée » and a « Remplacer » / « Effacer » action), never logged, never exported in the JSON / CSV export (the snapshot backup contains it, which is said on the page). A « Tester la connexion » button calls aiport (the LLM alias through a minimal run or the model list, and `GET /api/stt/profiles` for the STT profile) and shows a readable result; tests use the fake adapter, a real call is `live`. Changing the settings takes effect without a restart (the `LlmPort` is rebuilt from the stored settings). Supersedes the part of D-086 that puts the key in `.env` only and the settings in the file only.

Done when:
- With no file settings, saving URL, key and alias on the page makes the meal text and session report entry points appear without a restart; clearing them hides them.
- The key never appears in a page, a log line, an export or an error message; the form shows only whether one is stored.
- « Tester la connexion » reports success, wrong key (401), unknown alias or profile, and unreachable host with distinct messages (fake adapter).
- Upgrade test 0010 → 0011 keeps every row; restore of a 2.1.0 snapshot still works.

## L7 — Log a session after the fact

A session can be logged a posteriori, by hand (user request, 2026-12-19): from home (or the history), « Saisir une séance passée » chooses a date and a start time in the past (not in the future, D-065 time zone), optionally an end time, and the template or free session as today; the session page then works as for a live session (prefill, steppers, records), and closing it keeps the chosen times instead of « now ». Sets logged in it get `completed_at` within the session (the chosen start, as D-216 does for a dictated past session). A live open session is not disturbed: a past session can be logged while another is open (as D-216 allows for dictation). Records, e1RM, volume, energy and goals take the past session into account at its date.

Done when:
- A session logged for yesterday 18:00–19:15 appears in the history at yesterday with that duration, its sets count in records and progress at that date, and the day energy of yesterday includes it.
- A future date or time is refused with a readable message; an end before the start is refused.
- Logging a past session while a live one is open leaves the live one untouched.
- Export, restore and the round-trip tests include a past session.

## S1 — Speech-to-text from an audio file through aiport

Voice input from a recording (user decision, 2026-12-19): on the session report and meal text capture pages, an « Importer un mémo vocal » file field takes an audio file (an iPhone Voice Memo shared to Files, `m4a` and the formats aiport accepts); Upkeep sends it to aiport `POST /api/stt/transcriptions` (multipart: `file`, `profile` from A2, optional `language`) and puts the transcription in the text field, to read and correct before submitting as today. Upkeep stays on HTTP and records nothing in the page (D-013 and D-210 unchanged for live recording); the audio is not stored by Upkeep (forwarded then dropped), only the resulting text is, as a typed text would be. This needs one documented exception to invariant 11 (every non-GET request is JSON) and to the 64 KiB body limit, for this one upload route, with its own size cap (aiport's `limits` from `GET /api/stt/profiles`, and a fixed upper bound): a superseding decision in S1's range. Hidden when no STT profile is set.

Done when:
- With a fake STT adapter, uploading a fixture file fills the text field with the transcription; the parse then works as in V1 / A1.
- Too large, unsupported type, aiport error, timeout and missing profile give readable messages; nothing is stored on failure.
- The upload route is the only non-JSON write; the security middleware tests prove every other route still refuses a non-JSON body and the 64 KiB limit still holds elsewhere.
- A `live` test against a real aiport STT profile exists and is excluded by default. *(user validation)* Import a real Voice Memo on the iPhone.

## R4 — Release 2.2.0

`/audit`, upgrade test 2.1.0 → 2.2.0 and restore round trip, CLAUDE.md and deployment guides for 2.2 (aiport settings now on a page), version 2.2.0, CHANGELOG. Planned stop: the user merges and tags.

# Release 2.1.0 (done)

Scope chosen by the user on 2026-12-17: the thousands separator and voice input, both taken from the 2.x list of `docs/release-2.0.0-brief.md` §3. Same rules as 2.0.0 (below): `/feature` per milestone, built in sub-sessions coordinated from the main session, acceptance criteria checked locally. Order: **U1 → N5 ∥ V1 → R3** (N5 added by the user on 2026-12-17; voice is iOS keyboard dictation, user choice 2026-12-17, so the former V2 is merged into V1) .

## U1 — Thousands separator

Every number shown to the user with four digits or more gets a thousands separator, a narrow no-break space (U+202F), as in French typography: « 2 200 kcal », « 12 345 kg », « 1 000 m ». One formatting function used everywhere (`units.format` and the display helpers it feeds); inputs keep accepting digits without a separator, and also accept one typed or pasted. Exports and the CLI are unchanged (machine-readable). Decision D-200 (user request, 2026-12-17).

Done when:
- « 2200 kcal », « 7700 », « 12345 kg » and every chart label, stepper value and summary render with the separator; numbers below 1 000 and decimals (« 1 234,5 ») are right.
- A form accepts « 2 200 », « 2 200 » and « 2200 » and stores the same integer.
- JSON and CSV exports and CLI output contain no separator.
- Browser checks at 360 px show no wrap inside a number.

## V1 — Voice input by dictation: session reports and meals

Voice input is the iOS keyboard dictation typed into a text field (user choice, 2026-12-17): no audio is recorded or sent, Upkeep stays on HTTP (D-013 unchanged) and no speech-to-text endpoint of aiport is used in 2.1. What V1 adds is the parsing of a dictated **session report** into sets, through aiport, reusing the A1 pipeline (raw input stored, one LLM call with a strict schema validated by Upkeep with one retry, entity resolution, draft, commit; D-086, D-160 to D-169): « développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10 » becomes a draft of sets resolved against the exercises and their aliases, with the settings each exercise uses, then is committed into the open session (or a new one). The meal text field of A1 and the new report field are made dictation-friendly (large field, hint that the keyboard microphone works, no autocorrect fight). Decisions D-210 onwards.

Done when:
- With the fake adapter, the example above becomes a draft of 6 sets on two resolved exercises with weights in grams and reps; an unknown exercise is highlighted and can be resolved by search (no exercise is created silently).
- Committing writes the sets to the open session exactly as if logged by hand (same storage, records and e1RM computed as usual); without an open session, a new session is started on the chosen day.
- An invalid JSON answer triggers one retry then a readable error; an aiport error or timeout leaves the raw input stored and reprocessable; without `aiport` settings the entry point is hidden.
- A correction (an alias for an exercise named differently) is reused by the next parse.
- A `live` test against a real aiport exists and is excluded by default. *(user validation)* Dictate a real session report and a meal on the iPhone.

## N5 — Quick macro entry

In the day log, add an entry by its nutrients instead of a food, for when the user knows the meal's totals but has no time to log each food (user request, 2026-12-17): a meal, energy in kcal and optionally protein, carbohydrate, fat (and the other nutrients a plan can judge: sugar, saturated fat, salt, fibre), and an optional short label (« Resto midi »). The numbers typed are the stored facts (canonical integer units, invariant 7); no food is created in the catalogue and nothing is searchable afterwards. The entry counts everywhere a food entry counts: day and meal totals, plan judgement (N4), energy balance (E1), goal adherence and forecast (G1), export and restore. It can be edited and soft-deleted like a food entry; its precision is `estimated`.

Done when:
- From « Nutrition », a quick entry of 850 kcal, 40 g protein, 90 g carbohydrate, 30 g fat at lunch appears in the lunch list with its label and adds exactly those numbers to the day and meal totals, the plan panel, the energy balance and the goals page.
- A quick entry with only kcal is accepted; unknown nutrients stay unknown (not zero) and the day shows that its nutrient totals are incomplete for the nutrients missing, the same way an incomplete food would.
- Plausible ranges refuse absurd values (e.g. 50 000 kcal) with a readable message; numbers accept the thousands separator (D-200).
- Editing and deleting work like a food entry; export `format_version` stays readable and the round-trip and restore tests include a quick entry.
- Two taps to reach the form from the day view on a phone.

## R3 — Release 2.1.0

`/audit` on the whole tree and fixes inside scope; the 2.0.0 open audit points (public domain functions without a named unit test, A1 estimate error paths and nested `items` commit body untested) closed or kept as open points with a reason; export and restore round-trip with the 2.1 tables (quick entries, session reports); deployment guides and CLAUDE.md true for 2.1 (the CLAUDE.md overview still says « Release 2.0.0 (in progress) »); version 2.1.0, `CHANGELOG.md` 2.1.0 entry, local annotated tag `v2.1.0` in the build container only (the user tags `main` after the merge).

Done when:
- `/audit` reports no blocking finding and no docs drift left open.
- Tests green (`not live`), ruff clean, duplicate-code 10/10, `upkeep --version` prints 2.1.0.
- An upgrade from a 2.0.0 database (head 0008) to 2.1.0 (head 0010) is tested.

# Release 2.0.0 (done)

Release 2.0.0 as approved in `docs/release-2.0.0-brief.md`, which holds the content of each module; this file holds the order and the acceptance criteria. Run each milestone through `/feature`, or all of them with `/build-roadmap`, on the session's designated branch (it plays the role of `dev`). A milestone is done when its acceptance criteria pass, the definition of done in CLAUDE.md is met (checked locally: CI is paused, D-079) and its commits follow the git workflow. The branch is pushed at the end of each milestone; the user reviews and merges into `main` through a pull request.

Milestone ids go in the `Milestone:` footer of every commit. Order: **F0 → C1 → B1 → N1 → N2 → N3 → N4 → E1 → G1 → A1 → R2.** N2 (CIQUAL import) may be skipped and come back later if BLOCKED (brief §10); nothing else depends on it. Criteria marked *(user validation)* can only be checked by the user; the run notes them in `docs/progress.md` and continues. Every milestone with UI passes the browser checks: 360 and 1280 px, light and dark, Chromium and WebKit (WebKit skipped where not installed), no external resource, no inline script or style.

Release 1.0.0 (milestones B0, L1a, L1b, L2 to L6) is done; its roadmap is kept at the end of this file for reference.

## F0 — Upkeep foundation

Rename to Upkeep (D-080): package `upkeep`, distribution `upkeep`, CLI `upkeep`, export format `upkeep-export`, snapshot / log names, every `CLAUDE.md`, agents, skills, hooks, the isolation guard, deployment guides (NAS, Jelastic; user and systemd unit `upkeep`). Settings file in YAML (D-081): `config.example.yaml`, PyYAML, same validation. Alembic 0001–0004 squashed into one 0001 (D-082). Seed data removed (D-083). The UI brand becomes « Upkeep ». `CHANGELOG.md` opens an « Unreleased (2.0.0) » section.

Done when:
- `grep -ri "rack.overflow\|rack_overflow"` finds nothing outside `CHANGELOG.md`, `docs/release-1.0.0-*.md`, the 1.0.0 part of this roadmap and superseded decision texts; `uv run upkeep --version` works and `rack` is no longer a command.
- `upkeep migrate --config config.example.yaml` creates the database from scratch at revision 0001 with no exercise and no template, and is idempotent; a database at an unknown revision is refused with a clear message.
- A settings file with an unknown key, a wrong type or invalid YAML is refused (exit 1); `config.yaml` is protected by the hook and the isolation guard like `config.toml` was.
- The full test suite passes with the fixtures it now builds itself (no seed); export / restore round trip still lossless.
- `docs/deployment/*.md` describe the Upkeep install from scratch with YAML settings.

## C1 — Shared core: provenance, metrics, profile, goals

Provenance value types (D-085, optional source / method / confidence by stable keys); the closed catalogue of metric definitions with canonical units (body metrics, nutrition per day, exercise performance: e1RM, best distance, best pace over a minimum distance); user profile (height, birth date, sex, sedentary factor) in settings pages; goals: create, edit, mark abandoned or reached, soft delete; a « Objectifs » page listing goals by type (progress values come in G1; C1 shows target and deadline).

Done when:
- Create the goals « 85 kg », « 20 % de masse grasse », « 10 km en 1 h » (best pace ≤ 6:00/km over ≥ 10 km) and « développé couché 100 kg » (1RM), edit one, delete one (it disappears but stays in the database).
- A performance goal can only target an exercise whose fields allow the metric (pace needs distance and duration; 1RM needs load and reps).
- Units are canonical integers in storage and shown in kg, %, km, m:ss/km (D-020, D-055).
- Domain tests cover each metric definition and goal validation with valid and invalid inputs.

## B1 — Body

Manual body measurements (weight, body fat %, waist and other girths), each with optional method and note; list by date, edit, soft delete; « Corps » page with the latest values, the smoothed trend (EMA, parameters in settings or a documented constant), lean mass (computed), a chart (Chart.js, as in L5) and the goal coherence check of brief §4.2.

Done when:
- A body-fat measurement with no method is accepted and shown as « origine inconnue ».
- With daily weights over 30 days, the trend is shown next to the raw reading; a missing day does not break it (unit-tested EMA with irregular dates).
- 100 kg at 31 % and the goal « 85 kg and 20 % » show lean ≈ 69 kg now vs 68 kg at goal, about 15 kg of fat to lose: coherent; a goal implying a lean-mass gain above the documented plausible rate is flagged with its reason.
- Logging a weight takes ≤ 3 taps from the body page with the last value prefilled (steppers as in L4).
- *(user validation)* Log a week of weights on the iPhone.

## N1 — Food reference and portions

Foods (name, aliases, state raw / cooked / as sold, nutrients per 100 g in canonical integers, provenance, confidence), create / edit / archive (manual foods), search by name and alias (reuse `domain/search`), personal portions per food.

Done when:
- Create « Lentilles vertes, sèches » and « Lentilles vertes, cuites » with their nutrients; « un bol » of cooked lentils = 200 g; both found by typing « lentille ».
- Nutrient values round-trip from display to storage without loss at the chosen scale (property test).
- An archived food stays readable from past log entries (checked again in N3).

## N2 — CIQUAL import

`upkeep food import-ciqual FILE` (D-088): parses the official ANSES CIQUAL file, maps its components to Upkeep nutrients, upserts by CIQUAL code, never overwrites a personal food; attribution in the UI and docs. Brief §10 rules for an unreachable file.

Done when:
- Importing the synthetic fixture twice yields the same foods (idempotent) with `source = ciqual`; missing or « traces » values are stored as unknown, not zero.
- Editing a CIQUAL food in the UI creates a personal copy and leaves the original unchanged.
- The import of the full file runs in < 60 s on the dev machine (measured on the real file if available, else on a generated file of the same size).
- *(user validation)* Run the import on the real file on the NAS.

## N3 — Recipes and daily food log

Recipes (foods with grams, servings or cooked total weight), usable like a food; daily log per local date (D-065) and meal slot, entries pointing to a food or recipe with grams or a portion and a precision (weighed, estimated); edit, soft delete; « Nutrition » day view with totals per meal and per day; mark the day complete.

Done when:
- Log « un bol de lentilles cuites » in ≤ 3 taps from the day view once the portion exists; totals update in place.
- A recipe « Bolognaise maison » (4 portions) logged as one portion counts a quarter of its nutrients; editing the recipe later changes past days only if the decision recorded by the architect says so (default: entries keep pointing to the recipe; the choice is a recorded decision).
- A soft-deleted entry leaves the totals but stays in the database; an archived food still shows in past days.
- The day view renders under 1 s (median) on one year of simulated food log.

## N4 — Nutrition goals, plans and exclusions

Nutrition plan over a period (base kcal, protein / carbohydrate / fat targets, caps on sugar, saturated fat, salt, a fibre minimum); nutrition goals of C1 bound to it; exclusions (refused, limited); day view shows target vs eaten per nutrient and warns on an excluded food.

Done when:
- A plan of 2 200 kcal with a sugar cap of 50 g shows « restant » and an over-cap state when exceeded.
- Two plans cannot overlap; a past day is judged against the plan active on that day.
- Logging a refused food shows a warning but is not blocked.

## E1 — Energy and daily balance

Energy method and MET value per exercise (catalog form), measured kcal override on a session with its source, basal (Katch-McArdle, else Mifflin-St Jeor), sedentary factor, net exercise kcal, daily balance; the daily target = plan base + net exercise kcal (D-087). The day view (becoming the home page or linked from it, ui-designer decides) shows target, eaten, burned, remaining and how each number was computed.

Done when:
- 100 kg, 31 % fat → basal by Katch-McArdle from lean mass ≈ 69 kg; without body fat, Mifflin-St Jeor from the profile, and the formula shown says which.
- A 1 h run of 8 km at 100 kg gives ≈ 800 kcal gross and ≈ 700 kcal net (unit tests with the worked figures of the brief); a typed 650 kcal from a watch replaces the estimate and shows its source.
- A training day's target exceeds a rest day's by the day's net exercise kcal.
- Nothing energy-related is stored except the per-exercise method, the MET value and manual overrides (invariant 9).

## G1 — Goal progress and forecast

Progress per goal (current value from stored facts: trend weight, latest body fat, best pace, measured or estimated 1RM, nutrition adherence), distance to target, ETA as a range (brief §4.6), reliability indicator (complete days in the last 14), « Objectifs » page and a summary on the home page answering the three daily questions.

Done when:
- « 85 kg » shows the trend weight, the remaining kg and an ETA range from the plan's deficit; with fewer than the documented minimum of complete days, the ETA says it is unreliable.
- « 10 km en 1 h » reads the best qualifying set (distance ≥ 10 km); a 5 km run does not count.
- « développé couché 100 kg » shows measured vs estimated with the formula (D-069).
- The goals page renders under 1 s (median) on one year of simulated history.

## A1 — AI ingestion: text meal parsing

`raw_input` storage, aiport port and HTTP adapter (D-086), meal extraction schema and prompt, validation with one retry, entity resolution against food aliases, portions and recipes, draft view with unresolved and low-confidence items highlighted, commit into the day log, corrections saved as aliases and portions, last-resort `llm_estimate` foods flagged.

Done when:
- With the fake adapter, « une assiette de pâtes bolognaise et un yaourt » becomes a draft of resolved items; nutrients come only from the reference; an unknown item is highlighted and can be resolved by search or saved as an `llm_estimate` food at low confidence.
- An invalid JSON answer triggers one retry then a readable error; an aiport error or timeout leaves the raw input stored and reprocessable.
- Without `aiport` settings, the entry point is hidden and nothing else changes.
- A correction (« un bol » → 250 g) is reused by the next parse.
- A `live` test against a real aiport exists and is excluded by default. *(user validation)* Parse a real meal through the user's aiport.

## R2 — Operations and release 2.0.0

`install.sh` completed for 2.0, for any macOS or Linux host, the NAS being one option among others (user request, 2026-12-16; it exists since 1.0.0 and installs uv, the clone, the dependencies, the settings file and the database): optional CIQUAL import from a given file or folder (`UPKEEP_CIQUAL_FILE`, N2's command); a `.7z` archive is extracted with the first tool found among `7zz`, `7z`, `7za` and `bsdtar`, else the script stops and asks for the extracted folder (no host-specific tool assumed), the `aiport` section written commented out in a new settings file, optional start at boot (`--service`: a systemd unit on Linux, a launchd agent on macOS; on a host with neither (Synology DSM, say) it prints the start command to register with the host's own boot mechanism), optional first pairing code (`--pair NAME`), `--help`, and `--data-dir` as an alternative to `UPKEEP_DATA_DIR`; still idempotent, never overwrites settings or data. Export (`upkeep-export`, `format_version` 2) holds every new table; restore unchanged in principle and tested on the new schema; NAS and Jelastic guides updated for 2.0; WebKit run; `CHANGELOG.md` 2.0.0 entry; local annotated tag `v2.0.0` (`/release`).

Done when:
- Restoring a backup on a blank instance yields identical data, food log and body measurements included (test).
- The export contains every stored fact and re-reads without loss (test).
- `install.sh` is tested: `shellcheck` clean when available (skipped otherwise), and an integration test runs it from the clone with a stub `uv` on the `PATH` in a temporary home: first run creates the settings file and calls `migrate`, a second run changes nothing, an existing settings file is kept, an invalid `--data-dir` is refused; `--service` writes the unit or agent file without starting it in the test.
- `docs/deployment/*.md` use `install.sh` as the first step and keep the manual steps as the explanation.
- `/audit` reports no duplicated responsibility, layering leak or docs drift left open.
- *(user validation)* Install 2.0.0 on the NAS from the guide; pair the iPhone; a week of real use (training, body, food).

**Planned stop** at the end of R2.

---

# Release 1.0.0 (done)

Kept for reference; names are those of 1.0.0 (Rack Overflow, `rack`).

## B0 — Bootstrap

- Initialise the template: package `rack_overflow`, distribution `rack-overflow`, CLI `rack`; fill the `TODO(project)` markers from the brief.
- `uv sync` (versioned `uv.lock`), `uv run pre-commit install`.
- Check the Claude Code hooks: a read of a secret file is blocked, an edited Python file is formatted, a commit or push on `main` is blocked.
- Write the project docs from the brief: decisions D-014 to D-043, roadmap, architecture overview, `docs/ui-spec.md` global rules.
- Run ruff, duplicate-code and the tests locally. Push, then stop for the user.

Done when: the B0 commits are pushed, local checks pass, the hooks are confirmed working, no `TODO(project)` marker is left.

## L1a — Technical foundation

App factory and `rack serve`; configuration (machine settings file + secrets file, loaded once, passed explicitly); SQLAlchemy Core + Alembic with the full schema of brief section 7 and `rack migrate`; daily backup and `rack backup` (D-037); base layout (Jinja2, vendored htmx + `json-enc`, CSS tokens light / dark, `locales/fr.json`); security middleware (D-034); isolation guard (D-043); Playwright set-up on Chromium and WebKit (D-042). The template `hello` command and `domain/greeting.py` are removed.

Done when:
- `rack migrate` creates the database from scratch and is idempotent; a migration test runs upgrade from empty on a temp database.
- `rack serve` serves the home page; it renders at 360 and 1280 px, light and dark, in Chromium and WebKit, with no external resource and no inline script or style.
- A non-GET request without `Content-Type: application/json` gets `415`; a foreign `Origin` gets `403`; a wrong `Host` is refused; the security headers are on every response.
- `rack backup` writes a dated, consistent copy; retention keeps 30; a corrupt database is never backed up nor deleted.
- The isolation guard fails a test that writes under the real home, reads a secret file or opens a non-loopback connection.

## L1b — Per-device authentication and NAS deployment

`rack device add | list | revoke`, pairing page, hashed token cookie (D-040); every route except pairing and static assets requires a paired device; `rack supervise` (D-038); `rack update`; NAS install docs (LAN only during development, D-013).

Done when:
- An unpaired browser is redirected to the pairing page; a valid code pairs it once; an expired, reused or wrong code is refused; attempts are limited.
- A revoked device loses access on its next request.
- The cookie is `HttpOnly`, `SameSite=Strict`, and `Secure` only when `[server] https = true`.
- `rack supervise` restarts a crashed server with an increasing delay and rotates logs (tested with a fake server process).
- *(user validation)* Installed on the NAS from the docs; after a NAS reboot the app answers on the LAN; the iPhone pairs.

**Planned stop** at the end of L1b for the user validation.

## L2 — Catalog: exercises and variables

Variables (shared, created in the UI), exercises, `exercise_field` (D-031), aliases, fuzzy search, exercise seed of brief section 6.1.

Done when:
- Create a « Siège » setting variable (enum 1–10) in the UI and link it to « Presse à cuisses » and « Développé couché machine », with no schema migration.
- Create « Kettlebell swing » with discrete loads 16 / 20 / 24 kg; create « Vélo » with duration and distance plus a « Résistance » measure variable created in the UI.
- An unused variable can be archived; a variable linked to exercises with history cannot be deleted; archiving an exercise with history deletes no data.
- « Développé couché » is found by typing « DC », « bench » or « developpe ».
- Catalog pages pass the browser checks (360 / 1280 px, light / dark, Chromium / WebKit).

## L3 — Session templates (menus)

Templates as ordered slots (exercise or menu), indicative targets, template seed of brief section 6.1 (Salle A, Salle B, Maison, Cardio).

Done when:
- Create « Salle 1 » with a « Tirage » menu slot offering three exercises; reorder slots; archive a template.
- The four seed templates exist after `rack migrate` on an empty database, and seeding twice creates no duplicate.
- Template pages pass the browser checks.

## L4 — Session logging

Start a session (empty or from a template), pick from menus, add an exercise by search, prefill sets and settings, steppers and discrete values, ✓ with server-side record detection, set types, optional variables collapsed, layout by category, resume an open session, close with a summary.

Done when:
- A full session from « Salle A » is logged in the browser test, at 360 px in WebKit.
- Speed targets (brief section 4): an unchanged set is confirmed in 1 tap, a modified set in ≤ 3 taps, a session starts from a template in ≤ 3 taps, no keyboard in the nominal path (counted in the browser test).
- Server handling of a set confirmation < 100 ms on a database with one year of simulated history.
- A failed request keeps the form values and shows « Non enregistré, réessayer »; the button is disabled while its request runs.
- Settings are prefilled from the last session with the same exercise; sets from its last performance, else the target.
- *(user validation)* A real session at the gym on the iPhone.

## L5 — Minimal tracking

History (list, detail, correction, soft delete), per-exercise last performance, records and chart, indicators by category, RM measured / estimated with selectable formula, sessions per week.

Done when:
- Changing the formula recomputes estimates without touching measured RMs.
- A measured RM wins over an estimate on display; an estimate above an older test is flagged.
- Warm-up sets and sets above 12 reps are excluded from estimation.
- A corrected set changes the indicators; a deleted session disappears from history and indicators but stays in the database.
- Charts render in < 1 s with one year of simulated history.

## L6 — Operations and release 1.0.0

JSON and CSV export (UI and `rack export`), `rack restore`, NAS and Jelastic install and update docs, NAS ↔ Jelastic migration docs, release 1.0.0.

Done when:
- Restoring a backup on a blank instance yields identical data (test).
- The export contains every stored fact and re-reads without loss (test).
- The Jelastic docs put the database on the node's local disk, never a network volume.
- `CHANGELOG.md` has the 1.0.0 entry and a local annotated tag `v1.0.0` exists (`/release`).
