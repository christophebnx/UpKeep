# V1 — Voice input by dictation: session reports and meals (design note)

Status: BUILT (milestone V1; review fixes applied: see « As built » below). Implements roadmap V1 (release 2.1.0) under the user choice of 2026-12-17, recorded as D-210. New decisions D-210 to D-218 (written in `docs/decisions.md`, section « Voice input by dictation (V1) »). Nothing is superseded. Refined: D-086 (AI use extended to session reports), D-160 (a second subject, a link column), D-162 (one retry helper), D-163 / D-164 (shared match and alias rules), D-166 (a second capture page), D-061 / D-062 / D-064 / D-065 (sets written by the L4 path, sessions started on a chosen day). D-013 (plain HTTP) is unchanged. The data change is additive: a new subject value and a nullable column on `raw_input` (revision `0010`, written as `0009` and renumbered at the merge of N5), which the export picks up without a format change (`schema_revision` announces it, D-072). No data is at risk: every write goes through existing services in one transaction per commit. Every user-visible behaviour is described in the roadmap.

**Defaults to confirm** (reversible; recorded « default, to confirm » in the decisions named; the main session lists them under user validations):
1. A new session for **today**, when no session is open, is left **open** (the user can go on by hand and close it as usual). A new session on a **past day**, or created while another one is open, is created **closed** (D-216).
2. A session on a past day starts at **12:00 local time** of that day, and ends at the same time; its sets are completed at that time (D-216).
3. Every set of one commit has the same `completed_at`; their order is the id order (D-216).
4. Measures the report does not give are left **empty**, never prefilled from last performance. Settings are prefilled from history exactly as by hand (D-062) (D-213).
5. « Retenir » (remember the alias) is checked by default; low-confidence rows can be committed: they are highlighted, not blocking (as D-164) (D-214).
6. Limits: report text 1–2 000 characters, 20 exercises, 20 identical sets per line, 99 sets per exercise, 100 sets per report (D-212).
7. The draft's default target is the open session when its local date equals the chosen day, else a new session (D-216).
8. A new session's location defaults to the last session's (`domain/sessions.default_location`, D-061) (D-216).
9. Dictation textareas: `autocorrect="off"`, `spellcheck="false"`, `autocapitalize="sentences"`, `enterkeyhint="enter"`, 6 rows (D-218).
10. The committed page shows the parsed report and a link to the session. It does not count the sets written: they can be edited afterwards (D-215).

**As built** (differences from the design below, from the review):
- `domain/ai_answer` also holds the draft states `OK` / `CHECK` / `UNRESOLVED` (shared by `meal_resolution` and `report_resolution`) and `exact_decimal(number)` (the `Fraction` of a float's written decimal, used for kg → g).
- `web/ai` also holds `redirect`, `base_context`, `reprocess_response`, `FIELD_MAX` (200) with `text(value)` (a form text clipped to it) and `first_message(request, error)`; the route modules use them instead of private copies.
- `services/session_text._remember` skips the alias when the exercise was archived since the parse (its live row still takes the sets).
- `.row__pick` and `.empty` moved to `components.css` (shared by both drafts); the meal draft's pick buttons are 48 px.
- The migration is `0010_session_report` (down `0009_quick_entry`); `meal_text_enabled` was replaced by `ai_enabled` at the N5 merge.
- Templates added beyond the list: `session_text_commit_form.html`, `_session_text_bar.html`; `commit_plan` takes `has_open_session=` instead of the session itself.

## Context

Request: the user dictates (iOS keyboard microphone) a session report such as « développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10 » into a text field. aiport turns it into sets, which are resolved against the user's exercises and aliases and shown as a draft. The user fixes what is uncertain and commits the draft into the open session or into a new session on a chosen day, as if the sets had been logged by hand. The A1 meal field and the new report field are made dictation-friendly.

Roadmap V1 « Done when »: the example above becomes 6 sets on two resolved exercises with weights in grams; an unknown exercise is highlighted and resolvable by search (no silent creation); the commit writes as by hand (records, e1RM computed as usual), or starts a new session on the chosen day; invalid JSON gets one retry, then a readable error; an aiport error or timeout leaves the raw input stored and reprocessable; without `aiport` settings the entry point is hidden; an alias correction is reused by the next parse; a `live` test is excluded by default.

Current state (head `0008`; A1 merged):
- A1 pipeline: `domain/meal_text` (Pydantic schemas, prompts, `_json_of` / `_read` / `AnswerError` / `retry_request`, `capture_draft`), `domain/meal_resolution` (`match_food` over `search.ranked` tiers, quantities, states, `corrections`, `commit_plan`, `KEY_PATTERN`), `services/llm` (`LlmPort`, `LlmError`), `services/aiport` (`AiportClient`), `services/meal_text` (`submit`, `_ask` with one retry, `_parse` writing the outcome, `reprocess`, `discard`, `recent`, `draft`, `commit`, `_skippable`, `MealTextError`), `storage/raw_inputs` (`insert_meal`, `get`, `recent`, `mark_pending`, `write_outcome`, `mark_committed`, `soft_delete`), `web/routes/meal_text` (`_require_llm`, `_timeout_ms`), `meal_text*.html`, `app.state.llm`, the template global `meal_text_enabled`.
- `raw_input`: `CHECK kind IN ('text')`, `CHECK subject IN ('meal')`. `storage/raw_inputs.get` and `recent` do not filter by subject.
- L2: `storage/exercises.search_candidates` (names and aliases, archived excluded), `services/exercises.add_alias` (one transaction; no `_in` variant), `search_exercises`.
- L4: `services/sessions.confirm_set` (validates with `domain/sessions.set_draft`, inserts the set and its values, writes the missing settings from the prefill, then builds the view), `pick` / `_offered` / `_pending_menu` (rows), `start` (now only; returns the open session instead of a second one), `exercise_fields(connection, exercise_id)` → measure and setting `FieldInfo`s. `storage/sessions.insert_session` always inserts an `open` row (partial unique index `uq_session_one_open`).
- E1: a session whose wall time is 0 gets 180 s per set (`domain/energy.durations`), so a reported session has an energy estimate with no further work.

## Chosen design

### 1. Voice is dictation into a text field (D-210)

No audio is recorded, uploaded or stored. No speech-to-text endpoint is used. No microphone permission or `getUserMedia` (it would need HTTPS, D-013). The keyboard's microphone types French text into a `<textarea>`; Upkeep sees text only. `raw_input.kind` stays `text`: Upkeep cannot tell dictated from typed text, so a `voice` kind would be a guess. The A1 pipeline is reused for a second subject, `session`.

### 2. Shared AI ingestion core (D-211): generalise, do not copy

What A1 and V1 share is moved out of the meal modules. Meal-specific parts stay where they are. The meal-v1 system prompt must stay byte-identical: the pinned SHA-256 test of A1 guards it.

**`domain/ai_answer.py`** (new, pure; Pydantic):
- `Strict` (the `extra="forbid"`, frozen base, formerly `meal_text._Strict`), `SYSTEM`, `USER`, `ASSISTANT`, `Message`, `schema_text(model)` (formerly `_schema_text`, same output).
- `AnswerError(problem)`, `read_model(model, output)` (formerly `_json_of` + `_read`: one code fence stripped, strict `json.loads`, `model_validate`, at most three errors in 500 characters), `retry_request(messages, bad_output, problem)` (moved as is).
- `HIGH`, `MEDIUM`, `LOW`, `NameMatch(id, confidence, alternatives)`, `match_name(name, candidates, recent)` (formerly `meal_resolution.match_food`: `search.ranked` tiers → confidence, two exact matches → `medium`, three alternatives). `KEY_PATTERN` (row keys `i` / `i.j`) moves here.
- `alias_to_offer(said_name, *, auto_id, final_id, owner_name, owner_aliases) -> str | None` (formerly the alias half of `meal_resolution.corrections`): the said name when the final pick differs from the automatic one, or the row was unresolved, and the name is neither the owner's name nor one of its aliases after `text.normalise`.

`domain/meal_text` and `domain/meal_resolution` import these. Their public names (`AnswerError`, `retry_request`, `read_extraction`, `FoodMatch` as an alias of `NameMatch`, `match_food` as a thin call of `match_name`, `corrections`) keep their behaviour, so A1's tests pass unchanged.

**`services/ai_inputs.py`** (new; the raw-input life cycle, any subject):
- `INVALID_ANSWER`, `AiInputError(code, upstream_code=None)` (formerly `MealTextError`; A1 callers renamed; `meal_text.EntryRefusedError` unchanged).
- `Parsed[T](value, model, run_id)`, `ask(llm, messages, read) -> Parsed[T]`: one call; on `AnswerError` or `truncated`, one retry built by `retry_request`; a second failure → `AiInputError(INVALID_ANSWER)`; `LlmError` propagates (formerly `meal_text._ask`). `meal_text.estimate` uses it too: one retry helper. The only behaviour change is that a truncated estimate is now retried, as an extraction already is (D-163).
- `store(engine, user_id, subject, text, local_date, meal, prompt_version, now) -> int` (transaction 1, `pending`).
- `parse_stored(engine, llm, raw_id, messages, read, now)` (formerly `_parse`: `ask` outside any transaction, then transaction 2 writes `parsed` with `model_dump_json()` or `failed` with the codes, guarded as before).
- `reprocess(engine, llm, user_id, raw_id, subject, prompt_version, messages_of, read, now)`, `discard(engine, user_id, raw_id, subject, now)`, `live(connection, user_id, raw_id, subject)` (`NotFoundError` for another subject: `/repas-texte/{id}` of a session report is 404 and vice versa), `recent_rows(engine, user_id, subject, limit)`.
- `skippable(connection, write)` (formerly `meal_text._skippable`: a savepoint; a `CatalogError` or `NotFoundError` rolls it back and is ignored).

`services/meal_text` keeps the meal-specific operations (`submit` = `capture_draft` + `store` + `parse_stored`; `draft`, `search`, `estimate`, `create_estimated_food`, `commit`) on top of these.

**`storage/raw_inputs.py`** (extended, no copy): `insert(connection, user_id, *, subject, text, local_date, meal, prompt_version, created_at)` replaces `insert_meal`. `get(connection, user_id, raw_id, subject)` and `recent(connection, user_id, limit, subject)` filter by subject: A1's recent list no longer shows session reports. `mark_committed(connection, raw_id, local_date, meal, committed_at, session_id=None)`.

**`web/ai.py`** (new; HTTP helpers of every AI page): `require_llm(request)` (the router dependency answering 404 without `app.state.llm`) and `timeout_ms(request)` (`(2 × timeout_seconds + 10) × 1000`, D-162), moved from `routes/meal_text`. `app.py` adds the template global `ai_enabled = llm is not None`. `meal_text_enabled` stays for now, with the same value, because N5 is changing the day view templates that read it (`food_log_day.html`, `food_log_add.html`). After N5 merges, the main session replaces it with `ai_enabled` there (follow-up, one line each).

**Templates**: the failed / pending block of `meal_text_failed.html` becomes `_ai_failed.html` (parameters: the base path, the « write another » link). Both features include it. The `.loading` rule and the dictation hint move to `components.css` / `_fields.html` (§7).

### 3. Report schema and prompt (D-212), `domain/session_report.py` (new, pure)

```python
class ReportedSets(Strict):  # one line of identical sets
    count: Annotated[int, Field(ge=1, le=20)] = 1  # « 3 séries de 8 » → 3
    type: Literal["work", "warmup"] | None = None  # null reads as work
    reps: Annotated[int, Field(ge=1, le=1000)] | None = None
    weight_kg: Annotated[float, Field(gt=0, le=1000)] | None = None  # external or added load
    duration_s: Annotated[int, Field(ge=1, le=86_400)] | None = None
    distance_m: Annotated[int, Field(ge=1, le=1_000_000)] | None = None


class ReportedExercise(Strict):
    name: _Name  # 1–120, as said
    sets: Annotated[list[ReportedSets], Field(min_length=1, max_length=20)]


class SessionReport(Strict):
    exercises: Annotated[list[ReportedExercise], Field(max_length=20)]
    # model_validator: Σ count per exercise ≤ 99, Σ count ≤ 100 (else a validation error → the retry)
```

- `PROMPT_VERSION = "session-v1"`. `report_messages(text)`: a system message (English, invariant 12) and the user message `"Session report:\n<<<\n{text}\n>>>"`.
- The system prompt says: split a training report into exercises and their sets; answer with one JSON object only (the schema from `schema_text(SessionReport)`); keep each exercise name in the language and words of the text; one `sets` line per group of identical sets with `count`; « 3 sets of 8 at 80 kg » → count 3, reps 8, weight_kg 80; « 3 times 10 » → count 3, reps 10; a pyramid (« 8, 6, 4 at 80, 85, 90 ») → one line per set; `weight_kg` is the load lifted in kilograms (convert « 500 g »), for a bodyweight exercise only an added load, never the person's body weight; durations in seconds (« 1 min 30 » → 90); distances in metres (« 5 km » → 5000); `type` « warmup » only when the text says so; never invent a value the text does not give; ignore anything that is not training. Examples are English only.
- `read_report(output)` = `ai_answer.read_model(SessionReport, output)`.
- `capture_draft(raw_text, raw_date, today) -> ReportCapture(text, local_date)`: text through `text_input` (codes `text_required`, `text_too_long`, shared with A1), and a date that is not in the future (`date_input`).
- A test pins the SHA-256 of the `session-v1` system prompt.

### 4. Mapping and resolution (D-213, D-214), `domain/report_resolution.py` (new, pure)

Inputs: the `SessionReport`; the exercise candidates (`storage/exercises.search_candidates`, archived excluded); `recent` = the open session's exercise ids in plan order, then `storage/sessions.recent_exercise_ids`; and, for the matched and picked ids, `ExerciseFacts(name, category, aliases, measures: tuple[SessionField, ...])` (the live measure fields read by `services/sessions.exercise_fields`).

**Keys**: exercise `"i"`, set `"i.j"` (the lines expanded by `count`, `j` from 0). `ai_answer.KEY_PATTERN`.

**Exercise**: `ai_answer.match_name(name, candidates, recent)` → `high` / `medium` / `low` with alternatives, or unresolved. No exercise is ever created: an unknown name stays unresolved until the user picks one by search.

**Set values** (`set_texts(line, measures) -> SetTexts(type, texts, dropped)`): each reported quantity goes to the exercise's core field of the same quantity, as the text the set form would hold (`units.input_text` with the field's kind and scale), so the commit validates it through `domain/sessions.set_draft` exactly as a typed set:

| Reported | Field (core quantity) | Canonical | Note |
|---|---|---|---|
| `reps` | `reps` | count | |
| `weight_kg` | `weight` | grams, `indicators.half_up(Fraction(repr(kg)) × 1000)` | strength, kettlebell, and a bodyweight exercise that records `weight` (the added load, D-064 volume rule) |
| `duration_s` | `duration` | seconds | cardio, intervals, holds |
| `distance_m` | `distance` | metres | |

- A quantity the exercise does not record is **dropped** and named in the row's reasons (`not_recorded`: « 80 kg dit, mais Tractions n'enregistre pas de charge »). The set is `check`. This is not a refusal.
- Measure **variables** (custom measure-scope fields) are never filled from a report (the schema has no slot for them). They stay empty, and `set_draft` applies its own rules (a required one refuses at commit, shown on the set).
- **Settings** are not in the schema. They are written at commit from the server prefill, exactly as with the first ✓ (D-062, `_write_missing_settings`).
- Measures the report does not give are left empty, never prefilled from last performance (default to confirm, D-213): a dictated report is a statement of facts, and a guessed load would become a stored fact.
- `type`: `warmup` when said, else `work`; `rm_test` is never produced (it is a deliberate L5 act).

**States**: a set is `unresolved` when its exercise is unresolved or no measure field holds a value (it would be `empty_set`); `check` when a quantity was dropped or the exercise match is `medium` / `low`; else `ok`. An exercise row takes the worst state of its sets (`unresolved` without an exercise). `check` and `unresolved` are highlighted, as in A1.

**Alias correction**: `ai_answer.alias_to_offer(reported name, auto_id=…, final_id=…, owner_name=…, owner_aliases=…)`. Only aliases: a report has no « portion » analogue.

**Commit plan** (`commit_plan(report, body, today, open_session) -> ReportPlan`): known keys only, each once; a set only with its exercise; at least one set (`nothing_to_commit`); the target `open` (needs an open session, else `no_open_session`) or `new` (date through `date_input`, not in the future; location through `choice_input` over `SESSION_LOCATIONS`); the types through `set_types(category)` (checked again by `set_draft`).

### 5. Data model: revision `0010_session_report.py` (`down_revision = "0009"`, `0009_quick_entry`; D-215; renumbered from `0009` at the merge of N5)

`raw_input` through `op.batch_alter_table` (literal lists, Postgres-compatible):
- `ck_raw_input_subject` rewritten: `subject IN ('meal', 'session')`; `vocabulary.RAW_INPUT_SUBJECTS` gains `session`. `kind` is unchanged (`text`).
- New column `session_id INTEGER NULL`, FK `fk_raw_input_session_id_session` → `session.id`. It is set at commit and records where the sets went: a fact, not an indicator. The link sits on `raw_input`, the table this feature owns, so no other table changes (unlike the `food_entry.raw_input_id` A1 rejected).
- `ck_raw_input_session_fields`: `subject <> 'session' OR (local_date IS NOT NULL AND meal IS NULL)`. `local_date` holds the chosen day: captured, then the committed session's.
- `ck_raw_input_session_link`: `session_id IS NULL OR (subject = 'session' AND status = 'committed')`.
- Downgrade: refused while a `session` row exists (`MigrationError`-style `RuntimeError` naming the count: downgrading would lose them). Otherwise the column and checks are restored.
- `storage/schema.raw_input` follows. Head pins move to `0010` (N5 took `0009_quick_entry`).
- Export: `exported_columns` picks the column up. `format_version` stays 2, because the change is additive and announced by `schema_revision`. `tests/support/populated.py` gains a committed session report (with `session_id`) and a failed one.

Status machine and stored facts as in D-160: `pending` → `parsed` | `failed` → reprocess; `parsed` → `committed` (final). Resolution and picks are never stored. The picks live in the page until commit (A1 pattern).

### 6. Services

**`services/sessions.py`** (extended; the L4 path is reused, not copied):
- `record_set_in(connection, user_id, session_row, row_id, raw_type, raw_values, completed_at) -> int`: the body of `confirm_set` up to the settings (`exercise_fields`, `set_draft`, `_split`, `insert_set`, `insert_set_values`, `_write_missing_settings`). `confirm_set` becomes `record_set_in` + the view. A refusal raises `CatalogError` as today.
- `row_for_exercise_in(connection, user_id, session_row, exercise_id) -> int`: the live row of that exercise (first in plan order); else the pending menu offering it (inserted with its slot, as `pick`); else an added row (`_offered` with no slot: `exercise_unavailable` when archived).
- `record_session_in(connection, user_id, *, local_date, location, started_at, time_zone, closed: bool) -> int`: `storage/sessions.insert_session(..., ended_at=started_at if closed else None)` (storage gains `ended_at`: given → `status = 'closed'`, so a closed past session never meets the open-session index). The domain helper `domain/sessions.noon_on(day, tz) -> datetime` (aware UTC of 12:00 local) gives a past day's start.
- `open_session_in(connection, user_id) -> SessionInfo | None` (the draft's target choice).

**`services/exercises.py`**: `add_alias_in(connection, user_id, exercise_id, raw)`; `add_alias` wraps it (the A1 `foods.add_alias_in` pattern).

**`services/session_text.py`** (new; the report operations):
- `submit(engine, llm, user_id, form: ReportForm(text, local_date), now, today) -> int` (`capture_draft`, `ai_inputs.store(subject="session", meal=None)`, `parse_stored`).
- `reprocess`, `discard`, `recent` (through `ai_inputs`; the summary counts exercises and sets).
- `draft(engine, user_id, raw_id, today, choices: Mapping[str, ReportChoice] = {}) -> ReportDraft`: one `db.read_transaction`. It reads the row, the candidates, `recent`, the facts of the matched and picked ids, the open session and the last location, then runs `report_resolution`. `ReportChoice` = picked exercise id, set texts by field, set type, included flag, stepper tap. Stepper texts go through `domain/sessions.step_values` with the field's params (D-063: same increments as the session form). `ReportDraft`: the row's facts and status, error code, `rows` (`ReportRow`: key, said name, exercise or None, alternatives, confidence, state, reasons, `alias` offered, sets as `ReportSet(key, said line, type, texts per field, fields, state, reasons)`), the `target` (open session info or None, the default target, date, location), `can_commit`, and once committed `session_id` and whether the session is still live.
- `search(engine, user_id, raw_id, key, query)`: `services/exercises.search_exercises` (names and aliases, archived excluded).
- `commit(engine, user_id, raw_id, body: ReportCommitBody, now, today, tz) -> ReportCommitResult(session_id)`, **one transaction**:
  1. `ai_inputs.live(..., "session")`, status `parsed` (else `raw_input_committed` / `raw_input_not_parsed`).
  2. `report_resolution.commit_plan(...)`.
  3. Target: `open` → the open session (checked again: closed meanwhile → `no_open_session`, the draft re-rendered). `new` → `record_session_in`: today and no open session → open, started now; otherwise closed. A past day starts at `noon_on(day, tz)`; today with another open session starts now. `location` from the body, `time_zone` from the settings (D-065).
  4. `completed_at` = now for the open session or a session started now, else the past session's start. Every set of the commit shares it (D-216).
  5. For each exercise in report order: `row_for_exercise_in`, then for each included set `record_set_in(..., raw_type, texts, completed_at)`. A refusal raises `SetRefusedError(key, problems)` (a `CatalogError`), mapped back to the set's key; nothing is written.
  6. For each exercise with `remember` and an offered alias: `ai_inputs.skippable(connection, lambda: exercises.add_alias_in(...))`. The alias text comes from `parse_json`, never from the body.
  7. `mark_committed(..., local_date = the session's local date, meal None, session_id)`.

  Records, e1RM, volume and energy are computed on read from these facts as for any set (invariant 9); nothing else is written.

### 7. Web (French paths, English functions)

**`web/routes/session_text.py`** (new, router dependency `web/ai.require_llm`: every route is 404 without aiport; every write JSON through `json-enc`; refusals `200`, D-050):

| Method, path | Function | Body / answer |
|---|---|---|
| `GET /seance-texte?date=` | `capture_page` | capture form (text, date: `date`, else the open session's, else today) and the recent reports |
| `POST /seance-texte` | `submit` | `{"text", "local_date"}` → `HX-Redirect: /seance-texte/{id}` whatever the outcome; refusal → form `200` |
| `GET /seance-texte/{id}` | `draft_page` | parsed: the draft; failed / pending: `_ai_failed.html`; committed: the parsed report read-only, « Voir la séance » to `/seances/{session_id}` when it is live |
| `POST /seance-texte/{id}/analyse` | `reprocess` | `{}` → `HX-Redirect` to the same page |
| `GET /seance-texte/{id}/exercices/{key}?exercice=&pas=` | `draft_row` | one exercise row re-rendered from the form (`hx-include="closest form"`) with a pick or a stepper tap on one of its sets; no write |
| `GET /seance-texte/{id}/exercices/{key}/recherche?q=` | `search_row` | exercise results for that row |
| `POST /seance-texte/{id}/validation` | `commit` | flat fields as A1 (json-enc does not nest): `target` (`open` / `new`), `local_date`, `location`, `include` (set keys), `exercise_<i>`, `remember_<i>`, `type_<i.j>`, `<field>_<i.j>` (`reps`, `weight`, `duration`, `distance`, `var_<id>`), or the nested `exercises` form → `HX-Redirect: /seances/{session_id}`; refusal → the draft `200` with the message on the set or row, or in the slot |
| `GET /seance-texte/{id}/suppression`, `DELETE /seance-texte/{id}` | `discard_confirm`, `discard` | L2 in-place confirmation; `HX-Redirect: /seance-texte` |

Keys are checked against `KEY_PATTERN` (else 404), ids through `forms.row_id`. The submit and reprocess controls carry `hx-request='{"timeout": N}'` from `web/ai.timeout_ms`.

**Entry points** (only when `ai_enabled`): on the open session page (`session.html`), a secondary link « Dicter des séries » after « Ajouter un exercice » (`session_search.html` area) to `/seance-texte`; on home, when no session is open, a secondary link « Dicter une séance » under « Séance libre » (`home_start_form.html`). No navigation item. Without aiport both pages render exactly as before (tested). The food log day view is not touched (N5).

**Dictation-friendly text fields (D-218)**, both `meal_text_form.html` and the new capture form, through one `_fields.html` macro `dictation_textarea(id, name, value, label, hint, errors)`: `rows="6"`, `maxlength="2000"`, `autocapitalize="sentences"`, `autocorrect="off"`, `spellcheck="false"`, `autocomplete="off"`, `enterkeyhint="enter"` (a new line between exercises is welcome), `inputmode="text"`, full width, minimum height about 9 lines on a 360 px phone (CSS `.input--dictation`). A hint `ai_input.dictation_hint` (« Touchez le micro du clavier pour dicter. Relisez avant d'analyser. ») is shown under the field, linked by `aria-describedby`. A second, example hint per subject is given (`session_text.text_hint`: « Par ex. « développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10 ». »). No script, no microphone button of our own: the keyboard's is the one.

**Strings**: shared keys move to `ai_input.*`: the error texts per `LLM_ERROR_CODES` and `invalid_answer` (formerly `meal_text.error.*`), loading, dictation hint, failed / pending texts. Meal keys stay `meal_text.*`, new report keys are `session_text.*`, and new refusal codes go into `catalog.error.*` (`no_open_session`, `report_set_refused`). French text goes only in `fr.json` and `docs/ui-spec.md`.

**Screens for the ui-designer**: the capture page (dictation textarea and hints, date, submit with its long-wait state, recent reports); the draft page (target block: « Séance en cours du … » / « Nouvelle séance le [date] à [lieu] »; one fieldset per exercise with what was said beside the resolved exercise, state and reasons, alternatives, search; one line per set with include checkbox, type chips, the exercise's measure inputs as steppers (`_session_fields.html` macros), dropped-quantity reason; « Retenir » with « « DC » désignera Développé couché. »; sticky commit bar « Ajouter N séries »); failed / pending (`_ai_failed.html`); committed. Phone first, 360 and 1280 px, light and dark.

### 8. Failure modes

| What fails | What the user sees | What is stored |
|---|---|---|
| Text empty, > 2 000 characters, future date | the form with the message under the field | nothing |
| aiport unreachable, timeout, 4xx, 5xx | the failed page with `ai_input.error.<code>` and « Réessayer » | `failed`, codes, text kept |
| Two invalid (or truncated) answers | « La réponse de l'IA était illisible. Réessayez. » | `failed` / `invalid_answer` |
| Server stopped during the call | « en cours » in the recent list, « Réessayer » | `pending` |
| Unknown exercise | the row highlighted « À compléter », search to pick one; its sets excluded until then | nothing |
| A said quantity the exercise does not record | the set « À vérifier » with the reason; it commits without that value | nothing until commit |
| Set refused at commit (`set_draft`: required variable, unit, empty) | the draft with the message on that set | nothing (one transaction) |
| Open session closed meanwhile | the draft with `no_open_session` in the slot, target switched to « Nouvelle séance » | nothing |
| Alias refused by its rule (taken, equals the name) | nothing; the commit succeeds | the sets, without that alias |
| No aiport configured | no entry point; `/seance-texte…` 404 | — |

### Files to create

- `src/upkeep/domain/ai_answer.py`, `src/upkeep/domain/session_report.py`, `src/upkeep/domain/report_resolution.py`
- `src/upkeep/services/ai_inputs.py`, `src/upkeep/services/session_text.py`
- `src/upkeep/storage/migrations/versions/0010_session_report.py`
- `src/upkeep/web/ai.py`, `src/upkeep/web/routes/session_text.py`
- Templates `session_text.html` (capture), `session_text_form.html`, `session_text_recent.html`, `session_text_draft.html`, `_session_text_row.html`, `session_text_results.html`, `session_text_committed.html`, `_ai_failed.html`; `static/css/pages/session_text.css`
- Tests: `tests/unit/test_ai_answer.py`, `test_session_report.py`, `test_report_resolution.py`; `tests/integration/test_v1_done_when.py`, `test_session_text_service.py`, `test_session_text_routes.py`, `test_ai_inputs.py`; `tests/e2e/test_session_text.py`

### Files to modify

- `domain/meal_text.py`, `domain/meal_resolution.py` (import from `ai_answer`; names kept), `domain/vocabulary.py` (`RAW_INPUT_SUBJECTS`), `domain/sessions.py` (`noon_on`)
- `services/meal_text.py` (on `ai_inputs`; `MealTextError` → `AiInputError`), `services/sessions.py` (`record_set_in`, `row_for_exercise_in`, `record_session_in`, `open_session_in`), `services/exercises.py` (`add_alias_in`)
- `storage/raw_inputs.py` (`insert`, subject filters, `session_id`), `storage/sessions.py` (`insert_session(ended_at=)`), `storage/schema.py`
- `web/app.py` (`ai_enabled`), `web/routes/meal_text.py` (helpers from `web/ai`, `AiInputError`), `web/display.py` (report state, said set line « 3 × 8 à 80 kg », reasons), `web/templates/_fields.html` (`dictation_textarea`), `meal_text_form.html`, `meal_text_failed.html` (→ `_ai_failed.html`), `session.html` / `session_search.html`, `home_start_form.html`, `static/css/components.css` (`.loading`, `.input--dictation`), `locales/fr.json`
- `tests/live/test_aiport_live.py` (a session report case), `tests/support/fake_llm.py` (unchanged API; used as is), `tests/support/populated.py`, head pins and `tests/integration/test_migrations.py`, A1 tests for the renamed error class and key moves
- Docs: `docs/architecture.md` (map rows below, the AI ingestion flow line), package `CLAUDE.md`s (domain, services, storage, web), `docs/ui-spec.md` (ui-designer), `CHANGELOG.md`

### Reused and new map rows

Reused: `services/llm`, `services/aiport` (unchanged); `domain/search.ranked`; `storage/exercises.search_candidates`, `services/exercises.search_exercises`; `services/sessions.exercise_fields`, `_offered`, `_write_missing_settings`, `domain/sessions.set_draft`, `step_values`, `set_types`, `default_location`; `units.input_text`; `indicators.half_up`; `catalog.alias_draft`, `text_input`, `date_input`, `choice_input`; `storage/db.read_transaction`; `_session_fields.html` stepper and chip macros; `_form_status.html`; `tests/support/fake_llm.py`.

New rows:

| Responsibility | Implementation |
|---|---|
| Strict AI answer reading, retry request, name match confidence, alias to offer | `domain/ai_answer` (A1 moved here) |
| Session report schema, prompt `session-v1`, capture rules | `domain/session_report` |
| Report resolution: exercise match, quantities → measure fields, states, commit plan | `domain/report_resolution` |
| Raw input life cycle for any subject (store, ask with one retry, outcome, reprocess, discard, skippable correction) | `services/ai_inputs` |
| Session report operations | `services/session_text` |
| One set written on a caller's connection; a row for an exercise; a session recorded on a day | `services/sessions.record_set_in`, `row_for_exercise_in`, `record_session_in` |
| Exercise alias on a caller's connection | `services/exercises.add_alias_in` |
| AI route dependency and long timeout | `web/ai` |
| Session report routes | `web/routes/session_text` |
| Dictation-friendly textarea | `_fields.html` `dictation_textarea` |

## Rejected options

- **Recording audio and sending it to aiport's speech-to-text**: needs `getUserMedia`, so HTTPS (D-013), plus storage of audio and a second AI call. The keyboard already dictates well in French (user choice, D-210).
- **`kind = 'voice'`**: Upkeep cannot tell dictated from typed text; a guessed kind is a false fact.
- **A second copy of the A1 pipeline** (`services/session_text._ask`, its own outcome writer): two retry loops and two outcome writers for one responsibility (invariant 2).
- **Moving everything A1 has into generic modules** (quantity, portion, recipe rules): those are meal-specific; only the answer, retry, match, alias and life-cycle parts are shared.
- **Writing sets through `confirm_set` per set**: one transaction per set, so a refusal halfway would leave half a report. Also each call builds a whole view (slow for 30 sets).
- **A new `session_report` table or a draft table**: the draft lives in the page (A1, D-160); `raw_input` already carries the life cycle.
- **Inferring missing loads from last performance**: a guessed value would be stored as a fact; the user sees an empty field and fills it (two taps with the stepper).
- **Variables and settings in the LLM schema**: their labels are the user's own, enum keys would leak into a prompt, and settings already follow D-062 at commit.
- **Creating an unknown exercise from the report**: the roadmap forbids silent creation; creating one needs its category and fields, which the catalog form owns. The draft links to `/exercices/nouveau` (the draft is stored, nothing is lost).
- **Always creating a new session closed** or **always open**: a session at the gym should stay open to go on by hand; a past day's session cannot be open (one open at a time, and it would block the home page).
- **Sets spaced one second apart**: invented times. One shared `completed_at` with id order keeps records (`(completed_at, id)`, D-064) correct.
- **A JavaScript microphone button or a Web Speech API call**: needs a secure context and a script; the keyboard's microphone is enough.
- **Renaming `meal_text_enabled` everywhere now**: it touches the day view templates N5 is changing in parallel.

## Impacts

- **Decisions** D-210 to D-218 added. None is superseded. Refined: D-086, D-160, D-162, D-163, D-164, D-166, D-061, D-062, D-064, D-065.
- **Migration** `0010_session_report.py` (down `0009`).
- **Export**: one more column on `raw_input` and a new subject value; `format_version` unchanged (additive).
- **Compatibility**: without the `aiport` section nothing changes (no link on home or the session page, routes 404). A1 behaviour is unchanged except that a truncated estimate answer is retried once and the recent meal list no longer shows session reports. The meal-v1 prompt is byte-identical.
- **Layering**: no new package; `domain/` imports Pydantic only (declared). httpx is still imported only by `services/aiport`.
- **Follow-up after N5 merges** (done at the merge): `meal_text_enabled` replaced by `ai_enabled` in `food_log_day.html` and `food_log_add.html`, old global dropped.

## Test plan

| « Done when » criterion | Tests |
|---|---|
| The example becomes 6 sets on two resolved exercises, weights in grams; unknown exercise highlighted and resolvable by search, nothing created | `tests/integration/test_v1_done_when.py` (TestClient, paired device, `FakeLlm` scripted with `{"exercises": [{"name": "développé couché", "sets": [{"count": 3, "reps": 8, "weight_kg": 80}]}, {"name": "tractions", "sets": [{"count": 3, "reps": 10}]}]}`; catalog built by `tests/support/catalog`: « Développé couché » strength, « Tractions » bodyweight): draft has 6 `ok` sets, weight text « 80 » kg = 80 000 g at commit, tractions without weight. With « tractions » renamed « Traction pronation » (no alias): row `unresolved`, its sets excluded, `…/recherche?q=trac` finds it, the pick makes it `ok`; the exercise count is unchanged after the whole flow |
| Commit writes as by hand; without an open session a new one on the chosen day | Same file: with an open session, commit → sets in that session, rows reused (a template slot of the same exercise gets the sets, a pending menu offering it is picked); `set_entry` rows equal those written by `confirm_set` with the same texts (compare columns but ids and `completed_at`); settings written from the prefill; ⭐ and e1RM on the progress page as for typed sets. Without an open session: today → a new open session started now; a past date → a closed session with `local_date` that day, `started_at` = `ended_at` = 12:00 local in UTC, sets completed then; a future date refused; another open session + new target → a closed session, the open one untouched. `raw_input.session_id` set, status `committed` |
| Invalid JSON → one retry then readable error; aiport error / timeout → stored, reprocessable; hidden without aiport | `tests/integration/test_ai_inputs.py` (shared): invalid then valid → `parsed`, two calls, the second carrying the assistant output and the problem; invalid twice → `failed` / `invalid_answer`; truncated → retry; each `LlmError` code → `failed` with codes, text kept; reprocess → `parsed`; committed refused; subject isolation (`live` of the other subject → `NotFoundError`). `tests/integration/test_session_text_routes.py`: with `llm=None`, every `/seance-texte…` route 404, home and the open session page have no « Dicter » link and render byte-identical to before; with a fake, links present; the failed page shows `ai_input.error.<code>` and « Réessayer » |
| A correction (alias) is reused by the next parse | `test_v1_done_when.py`: report « DC 5 fois 5 à 100 », « DC » unknown → pick « Développé couché » by search, « Retenir » → commit adds the alias « DC »; a second report « DC 3 fois 3 à 110 » resolves `high` to it without search |
| A `live` test, excluded by default | `tests/live/test_aiport_live.py` gains a session report case (`UPKEEP_LIVE_AIPORT_*` from the user's shell, `@pytest.mark.live`, `external_network`): `read_report` accepts the answer (one retry allowed through `ai_inputs.ask`) and it holds two exercises with 3 sets each |

Other tests:
- `tests/unit/test_ai_answer.py`: `read_model` with and without fence, prose refused, problem capped; `retry_request`; `match_name` tiers and the two-exact rule; `alias_to_offer` cases. The existing `tests/unit/test_meal_text.py` SHA pin of `meal-v1` must pass unchanged.
- `tests/unit/test_session_report.py`: schema accepts the examples, refuses extra keys, count 0 or 21, negative values, > 20 exercises, Σ sets > 100; defaults (`count` 1, `type` null); SHA pin of `session-v1`; the prompt contains the schema; `capture_draft` refusals.
- `tests/unit/test_report_resolution.py`: expansion by `count` and keys; each quantity → field and canonical value (80 kg → « 80 », 62,5 kg, 0,5 kg; 90 s; 5 000 m); dropped quantity on an exercise without the field; bodyweight with and without a `weight` field; empty set → `unresolved`; warmup type; states and worst-of-sets; recent ordering prefers the open session's exercises on a tie; `commit_plan` refusals (`nothing_to_commit`, unknown key, set without its exercise, `no_open_session`, future date, bad location).
- `tests/integration/test_session_text_service.py`: `draft` choices (pick, stepper through `step_values`, include off); commit refusal maps to the set key and writes nothing; an alias refused by its rule is skipped; a commit after the open session was closed → `no_open_session`; discard of a committed report keeps the sets.
- `tests/integration/test_sessions_service.py` (extended): `confirm_set` unchanged through `record_set_in`; `row_for_exercise_in` (existing row, pending menu, added row, archived refused); `record_session_in` open and closed (no `SessionOpenError` for a closed insert while one is open).
- `tests/integration/test_migrations.py`: head `0010`; upgrade from empty equals `create_all`; down to `0009` and back with meal rows kept; downgrade refused with a session row; each new `CHECK` refuses its case.
- `tests/integration/test_meal_text_*`: A1 tests updated only for the renamed error class and string keys; recent list excludes session reports.
- `tests/unit/test_layering.py` unchanged (httpx only in `services/aiport`).
- `tests/e2e/test_session_text.py` (Chromium, WebKit when installed, live server with `FakeLlm`): at 360 and 1280 px, light and dark: home « Dicter une séance » → capture (the textarea has the dictation attributes and the hint) → draft with one highlighted row → resolve by search → commit → the session page shows 6 sets; the open-session path from the session page; no horizontal scroll, targets ≥ 48 px, long-timeout attribute on submit and reprocess; the meal capture textarea carries the same attributes.
- No speed criterion: a catalog of about a hundred exercises resolves in well under a millisecond per name (D-056); the draft page is covered by the e2e flow.

## Commit plan

Branch of the run, footer `Milestone: V1`, each commit green.

1. `docs(docs): add the V1 design note and decisions D-210 to D-218`.
2. `refactor(services): share the AI answer, retry and raw input life cycle`: `domain/ai_answer`, `services/ai_inputs`, `web/ai`, `storage/raw_inputs` (subject filters, `insert`), A1 modules on top, `_ai_failed.html`, string key moves, A1 tests adjusted.
3. `feat(storage): add session reports to raw_input (revision 0010)`: schema, migration, vocabulary, `insert_session(ended_at=)`, migration tests, `populated.py`.
4. `feat(domain): add the session report schema and resolution`: `domain/session_report`, `domain/report_resolution`, `domain/sessions.noon_on`, unit tests.
5. `feat(training): parse a dictated session report into sets`: `services/sessions` and `services/exercises` `_in` functions, `services/session_text`, routes, templates, CSS, display, strings, entry points, integration, live and e2e tests, package `CLAUDE.md`s.
6. `feat(web): make the text fields dictation-friendly`: `dictation_textarea` macro on both forms, CSS, hint strings, e2e assertions.
7. `docs(docs): close milestone V1`: `docs/architecture.md`, `CHANGELOG.md`.

## UI design

Reasons: the user dictates a report in the gym, then fixes only what is flagged and commits. Task: turn a spoken report into sets. Decision: which exercise each said name is, which sets to keep, where they go (open session, or a new one on a day). No approval needed: no new dependency, script, colour, token or breakpoint; everything is reused from A1 (`meal_text.css` classes `.draft-row*`, `.commit-bar`, `.loading`, `.raw-text`, `.when`) and L4 (`_session_fields.html` stepper, chips). New file `pages/session_text.css` only for what A1 lacks (`.draft-set` rows, `.target`). All non-GET requests are JSON through `json-enc`; no inline script or style (D-034). Defaults to confirm are marked.

### Entry points (only when `ai_enabled`)

- Home, no open session (`home_start_form.html`): after « Séance libre » and its hint, a secondary `a.button` « Dicter une séance » to `/seance-texte`. Nothing on home when a session is open (the resume block links to the session, whose page has the other entry).
- Open session page (`session.html`): a secondary `a.button` « Dicter des séries » right after « Ajouter un exercice » (`session_search.html` area), to `/seance-texte`. Closed sessions: none.
- No navigation item. Without aiport both pages render as before.

### Capture (`GET /seance-texte`, `session_text.html`, `session_text_form.html`, `session_text_recent.html`)

```
360 px                          1280 px (same column, max-width as A1 forms)
Dicter une séance               Dicter une séance
Intro (2 lines)                 Intro
Ce que vous avez fait           [ textarea, 6 rows, full width of the form column ]
[ textarea 9 lines tall ]       hint micro / hint example
 hint micro                     Date [ jj/mm/aaaa ]
 hint example                   [ Analyser le texte ]
Date [ input date ]             Rapports récents (rows)
[ Analyser le texte ]  48 px
Rapports récents
```

- Form `#texte-formulaire` modelled on `meal_text_form.html`: status slot first, then the shared `dictation_textarea` macro (label « Ce que vous avez fait »; attributes of D-218: `rows="6"`, `maxlength="2000"`, `autocapitalize="sentences"`, `autocorrect="off"`, `spellcheck="false"`, `autocomplete="off"`, `enterkeyhint="enter"`, `required`, autofocus when no error). The keyboard opens at once, so the microphone is one tap away: the focus is the first aid to dictation. `aria-describedby` lists the hints and the error.
- Hints under the field, in this order: `ai_input.dictation_hint` (« Touchez le micro du clavier pour dicter. Relisez avant d'analyser. ») then `session_text.text_hint` (example, 2 000 characters). Both `.field__hint`.
- « Date » `<input type="date">`, default `date` query, else the open session's local date, else today; not in the future (`max` = today). No place field here: the location of a new session is chosen on the draft (default, to confirm: last session's).
- Submit « Analyser le texte », primary, 48 px. Long timeout from `timeout_ms`, `hx-disabled-elt` on button and textarea (the text stays). Loading text `ai_input.loading` (« Analyse en cours. Cela peut prendre jusqu'à une minute. ») is `p.loading[role=status]`, shown by CSS under `.htmx-request`. Success: `HX-Redirect` to the draft whatever the outcome (failed and pending live on the draft URL). Refusals `text_required`, `text_too_long` under the textarea, date errors under the date; request failure: the L2 « Non enregistré, réessayer » slot, text kept.
- Recent reports: `ul.rows` like A1, each a link to the draft: « 17 déc. », status tag (« En cours », « À valider », « Échec », « Ajouté »), first 80 characters, « 2 exercices · 6 séries ». Empty: « Aucun rapport pour l'instant. ». Heading « Rapports récents ».
- Focus order: textarea, date, submit, recent links.

### Draft (`GET /seance-texte/{id}` parsed; `session_text_draft.html`, `_session_text_row.html`, `session_text_results.html`)

```
360 px                                   1280 px
Vérifier la séance                       Vérifier la séance
Séance en cours du 17 déc.  (target)     [target block]        [Votre texte (quote)]
 ( ) Séance en cours  (•) Nouvelle       rows in one column, max 48rem, text
Votre texte (quote)                      quote above the rows; commit bar not
┌ Vous avez dit : « DC » ───────────┐    sticky (static below the last row)
│ [À compléter] Aucun exercice…     │
│ Choisir un exercice  v            │
│ Sets (excluded until resolved)    │
└───────────────────────────────────┘
┌ Vous avez dit : « développé couché »┐
│ [Reconnu]  Développé couché         │
│ 3 × 8 à 80 kg  (what was said)      │
│ [x] Ajouter  Série 1  Travail ▾     │
│    Reps [−][ 8 ][+]  Charge [−][80][+]│
│ ...                                 │
│ Changer d'exercice v                │
│ Retenir pour la prochaine fois [x]  │
└─────────────────────────────────────┘
══ sticky bar: [ Ajouter 6 séries ] ══
```

- Target block (top, above the rows, `fieldset.target`, legend « Où ajouter ces séries ? »), chips (`.chip`, radio `target`, 48 px):
  - Open session whose local date equals the chosen day: chips « Séance en cours » (checked) and « Nouvelle séance »; line « Séance en cours depuis 18:42. ».
  - No open session, or the chosen day differs: only « Nouvelle séance » (checked, no choice shown but the line below), line « Nouvelle séance le 15 déc. » and, for a past day, the muted note « Séance passée : créée terminée, à 12:00. » (default, to confirm). For today with no open session: « Nouvelle séance aujourd'hui, laissée ouverte. ». With another session open and a new target: note « Une séance est déjà en cours : la nouvelle est créée terminée. ».
  - `<details class="when">` « Changer le jour ou le lieu »: date input and location chips (Salle, Maison; default last session's). Changing the date re-renders the target block only through `GET` (no write) because the default target depends on it.
- Page order: h1, target, « Votre texte » quote (`blockquote.raw-text`, in `<details>` open at 1280 px only? Default, to confirm: always shown, short), intro « Vérifiez chaque ligne. Les lignes marquées demandent votre attention. », exercise rows, commit bar, « Supprimer ce rapport ».
- Exercise row = `fieldset.draft-row` (`--check`, `--unresolved`, 4 px left border; state is also text, never colour alone), legend `Vous avez dit : « {name} »`. Contents:
  - State tag « Reconnu / À vérifier / À compléter » + reasons in words (muted).
  - Resolved: `h3.draft-row__food` the exercise name (+ tag « Confiance moyenne / faible »), hidden `exercise_<i>`.
  - Unresolved: the reason « Aucun exercice trouvé dans votre catalogue. » and the `<details open>` change block already open so no extra tap: « Choisir un exercice ».
  - Change block (`details.draft-row__change`, summary a 48 px button « Changer d'exercice » / « Choisir un exercice »): « Autres propositions » (up to three one-tap buttons, A1 `.rows--pick`), a search field « Chercher un exercice » (`type=search`, `hx-trigger="input changed delay:200ms, search"`, results in `#resultats-<i>`; each result a one-tap pick button; no match: « Aucun exercice trouvé. » and a link « Créer un exercice » to `/exercices/nouveau` (the draft is stored, nothing is lost; the link carries `target` no new window)). Aliases are searched too.
  - Unknown exercise is never created silently: only the link above.
  - One line per set (`div.draft-set`, in a `fieldset` per set with legend « Série {n} »): include checkbox « Ajouter cette série » (checked unless the row is unresolved: disabled with `aria-describedby` the reason), what was said as muted text (« 3 × 8 à 80 kg » on the first set of a line; « idem » after), set type chips (« Travail », « Échauffement », from `type_chips`), then the exercise's measure inputs as L4 steppers (`_session_fields.html` `input`, same steps as the session form, D-063). Empty measures (not said) show an empty stepper field with the muted tag « À renseigner » only when the set would be empty. Step taps are `GET` re-renders of the row (`hx-sync="closest form:replace"`), nothing written.
  - Dropped quantities: under the set, muted `p.draft-set__dropped` « 80 kg dit, mais Tractions n'enregistre pas de charge. » and the set tagged « À vérifier ». Committed without that value. No field is shown for it.
  - Refused set at commit: `p.field__error[role=alert]` under that set with the L4 message, plus the form slot « Certaines séries ne sont pas valides. Corrigez-les. ».
  - « Retenir pour la prochaine fois » (`label.choice`, checked by default, only when an alias is offered) with `p.muted` « « DC » désignera Développé couché. ». An alias already taken or equal to the name is not offered.
- Commit bar (`.commit-bar`, sticky below 64 rem, as A1): count text `aria-live="polite"` « 6 séries sur 2 exercices » and the primary « Ajouter 6 séries » (« Ajouter 1 série »; disabled with `aria-describedby` when 0 included, text « Rien à ajouter : choisissez au moins une série. »). The count and label update from the same `GET` row re-render, out of band (as A1's total). Double-tap protection: `hx-disabled-elt` on the form buttons. Target 48 px; the button sits at the bottom edge where the thumb is.
- Success: `HX-Redirect` to `/seances/{id}` (the user lands on the sets just added; the open session shows them in its plan). Refusal: the form re-rendered `200` with the message on the set or row, all picks kept (D-050). `no_open_session` (closed meanwhile): form with the slot message « La séance en cours est terminée. Les séries iront dans une nouvelle séance. » and the target switched.
- Keyboard and focus: after a pick, focus goes to the row's resolved name heading (`tabindex="-1"`, as A1); after a stepper tap, the tapped button; after a refusal, the first invalid set's checkbox; polite announcement through `#annonce`. Order: target, rows top to bottom (include, type, steppers, change), remember, commit.
- Discard: « Supprimer ce rapport » with the L2 in-place confirmation « Supprimer ce rapport ? Les séries déjà ajoutées restent dans la séance. ».

### Failed, pending, empty, committed

- Shared `_ai_failed.html` (one block for A1 and V1): h1 « L'analyse a échoué » (`ai_input.failed_title`), alert `ai_input.error.<code>` (unreachable, timeout, auth, config, busy, unavailable, refused, failed, and `invalid_answer` « La réponse de l'IA était illisible. Réessayez. » after the retry), the kept text, primary « Réessayer » (reprocess, long timeout, loading text, button disabled while running), « Écrire un autre rapport », « Supprimer ce rapport ». Pending: h1 « Analyse non terminée » with its text. No polling. The raw input stays stored in both cases: say so: « Votre texte est conservé. ».
- Parsed with no exercise: « Aucun exercice repéré dans ce texte. », « Réessayer », « Écrire un autre rapport ».
- Committed: h1 « Séance mise à jour » (`session_text.committed_title`), « Rapport ajouté à la séance du {date}. » (no set count, default 10), the report read-only, link « Voir la séance » (to `/seances/{id}`, only when that session is live; else « La séance a été supprimée. »). The draft URL is never editable again.

### Style (`pages/session_text.css`, `components.css`)

- `components.css`: `.loading` moved from `meal_text.css` (rule unchanged); `.input--dictation` (`min-height` 9 lines, 16 px font so iOS Safari does not zoom, full width, `resize: vertical`).
- `session_text.css`: `.target`, `.draft-set` (grid: include and type on the first line, steppers below; one column at 360 px, steppers side by side from 40 rem), `.draft-set__dropped`. Tokens only; light and dark checked; no horizontal scroll at 360 px; every target at least 48 px; the focus ring is the global one.

### Strings (`locales/fr.json`, additive; new `ai_input.*` replace `meal_text.error.*`, `meal_text.loading`, failed and pending texts, which A1 templates read through the new keys)

| Key | Text |
|---|---|
| `ai_input.dictation_hint` | Touchez le micro du clavier pour dicter. Relisez avant d'analyser. |
| `ai_input.loading` | Analyse en cours. Cela peut prendre jusqu'à une minute. |
| `ai_input.failed_title` | L'analyse a échoué |
| `ai_input.pending_title` | Analyse non terminée |
| `ai_input.pending_text` | Le résultat n'est pas encore arrivé. Rechargez la page dans un instant ou réessayez. |
| `ai_input.kept` | Votre texte est conservé. |
| `ai_input.error.<code>` | the nine sentences of `meal_text.error.*`, unchanged (`ai_unreachable` … `invalid_answer`) |
| `session_text.entry_home` | Dicter une séance |
| `session_text.entry_session` | Dicter des séries |
| `session_text.title` | Dicter une séance |
| `session_text.intro` | Dites ce que vous avez fait, comme vous le diriez. Vous vérifiez avant que rien ne soit ajouté. |
| `session_text.text_label` | Ce que vous avez fait |
| `session_text.text_hint` | Par ex. « développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10 ». Jusqu'à 2 000 caractères. |
| `session_text.submit` | Analyser le texte |
| `session_text.recent_heading` | Rapports récents |
| `session_text.recent_empty` | Aucun rapport pour l'instant. |
| `session_text.summary` | {exercises} · {sets} (from `session_text.exercises_count.one/.other` « {count} exercice / exercices » and `session_text.sets_count.one/.other` « {count} série / séries ») |
| `session_text.status.pending` / `.parsed` / `.failed` / `.committed` | En cours / À valider / Échec / Ajouté |
| `session_text.draft_title` | Vérifier la séance |
| `session_text.target_legend` | Où ajouter ces séries ? |
| `session_text.target_open` | Séance en cours |
| `session_text.target_open_since` | Séance en cours depuis {time}. |
| `session_text.target_new` | Nouvelle séance |
| `session_text.target_new_on` | Nouvelle séance le {date}. |
| `session_text.target_new_today` | Nouvelle séance aujourd'hui, laissée ouverte. |
| `session_text.target_new_past` | Séance passée : créée terminée, à 12:00. |
| `session_text.target_new_closed` | Une séance est déjà en cours : la nouvelle est créée terminée. |
| `session_text.change_when` | Changer le jour ou le lieu |
| `session_text.your_text` | Votre texte |
| `session_text.draft_intro` | Vérifiez chaque ligne. Les lignes marquées demandent votre attention. |
| `session_text.said` | Vous avez dit : « {text} » |
| `session_text.said_sets` | {line} (e.g. « 3 × 8 à 80 kg », built by `Display`) ; `session_text.said_same` : idem |
| `session_text.state.ok` / `.check` / `.unresolved` | Reconnu / À vérifier / À compléter |
| `session_text.reason.exercise_medium` | Plusieurs exercices possibles. |
| `session_text.reason.exercise_low` | Exercice proposé avec peu de certitude. |
| `session_text.reason.no_exercise` | Aucun exercice trouvé dans votre catalogue. |
| `session_text.reason.not_recorded` | {quantity} dit, mais {exercise} n'enregistre pas {field}. (quantity: « 80 kg »; field: « de charge », « de durée », « de distance », « de répétitions » via `show.quantity`) |
| `session_text.reason.no_value` | Aucune valeur : à renseigner. |
| `session_text.set_legend` | Série {n} |
| `session_text.include` | Ajouter cette série |
| `session_text.include_label` | Ajouter la série {n} de « {name} » |
| `session_text.change_exercise` | Changer d'exercice |
| `session_text.change_exercise_aria` | Changer l'exercice de « {name} » |
| `session_text.choose_exercise` | Choisir un exercice |
| `session_text.alternatives` | Autres propositions |
| `session_text.pick_aria` | Choisir {exercise} pour « {name} » |
| `session_text.search_label` | Chercher un exercice |
| `session_text.no_match` | Aucun exercice trouvé. |
| `session_text.create_exercise` | Créer un exercice |
| `session_text.remember` | Retenir pour la prochaine fois |
| `session_text.remember_alias` | « {alias} » désignera {exercise}. |
| `session_text.count` | {sets} sur {exercises} |
| `session_text.commit.one` / `.other` | Ajouter {count} série / Ajouter {count} séries |
| `session_text.nothing_selected` | Rien à ajouter : choisissez au moins une série. |
| `session_text.sets_refused` | Certaines séries ne sont pas valides. Corrigez-les. |
| `session_text.target_closed` | La séance en cours est terminée. Les séries iront dans une nouvelle séance. |
| `session_text.discard` | Supprimer ce rapport |
| `session_text.discard_confirm` | Supprimer ce rapport ? Les séries déjà ajoutées restent dans la séance. |
| `session_text.discard_yes` | Supprimer le rapport |
| `session_text.another` | Écrire un autre rapport |
| `session_text.empty_result` | Aucun exercice repéré dans ce texte. |
| `session_text.committed_title` | Séance mise à jour |
| `session_text.committed_text` | Rapport ajouté à la séance du {date}. |
| `session_text.view_session` | Voir la séance |
| `session_text.session_gone` | La séance a été supprimée. |
| `catalog.error.no_open_session` | Aucune séance n'est en cours. |
| `catalog.error.report_set_refused` | Cette série n'est pas valide. |

Reused: `action.retry`, `action.cancel`, `error.not_saved`, `home.location_legend`, `location.*`, the set type labels, `session.step_up` / `step_down`, `catalog.error.text_required`, `text_too_long`, `date_in_future`, `bad_date`, `raw_input_committed`, `raw_input_not_parsed`, `nothing_to_commit` (existing keys keep their A1 wording; « ce texte » there is acceptable for both).

### Dictation-friendly meal field (A1)

`meal_text_form.html` swaps its textarea for the same macro (label, hint `meal_text.text_hint`, plus `ai_input.dictation_hint`). Nothing else on that page changes.

### States checked

Empty (no recent, no exercise parsed), loading (long wait, text kept, button disabled), error (refusals under fields, request failure slot, aiport codes, invalid answer after retry, set refusal on its set), success (redirect to the session; saved state on discard), pending and failed reprocessable. Not tested by me yet: nothing runs here, the e2e test of the plan covers 360 and 1280 px, light and dark.
