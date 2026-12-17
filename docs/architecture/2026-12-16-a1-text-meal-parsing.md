# A1 — AI ingestion: text meal parsing (design note)

Status: IMPLEMENTED (branch `claude/upkeep-a1`; deviations in the last section). Was: APPROVED FOR AUTONOMOUS MODE (brief §10). Implements roadmap A1 and brief §6 / §7 under D-086. New decisions D-160 to D-167 (written in `docs/decisions.md`); none is superseded. D-086, D-122, D-142 and D-145 are refined. The new runtime dependency (httpx) is pre-approved by brief §10. No released data format changes meaning: the export gains one table, announced by `schema_revision` (D-072). No data is at risk: the feature writes only through existing services, in one transaction per commit. Every user-visible behaviour is in the roadmap or the brief.

**Defaults to confirm** (reversible; recorded « default, to confirm » in the decisions named; the main session lists them under user validations):
1. Volumes (`ml`, `cl`, `l`) are read as grams 1:1 at low confidence (D-163).
2. A count without a unit (« un yaourt ») uses the food's only live portion when it has exactly one, at medium confidence; otherwise the quantity is left for the user (D-163).
3. Corrections are remembered by default (a checked « Retenir » box per corrected item), and a remembered portion whose label already exists on the food rewrites that portion's grams (D-164).
4. Low-confidence items can be committed as they are: they are highlighted, not blocking (D-164).
5. Committed entries have precision `estimated` (D-164).
6. The LLM nutrient estimate is a second, on-demand aiport call for one item, never part of the first answer (D-165).
7. The capture form preselects the meal from the local time: before 10:30 breakfast, before 15:00 lunch, before 18:00 snack, else dinner (D-166).
8. `aiport.timeout_seconds` defaults to 60 (5–300); a meal text is 1–2 000 characters (D-161, D-160).
9. No link is stored from a food entry to the raw input it came from (D-160).

## Context

Request: let the user type a meal in French (« une assiette de pâtes bolognaise et un yaourt »), have the user's aiport gateway split it into foods and quantities, resolve them against the local reference (aliases, portions, recipes), show a draft with what is uncertain highlighted, and commit it into the day log, remembering the user's corrections for the next parse. Optional: without aiport settings nothing of it is visible.

Current state (head `0005`, after N1, N2, N3):
- `services/food_log.add_entries(engine, user_id, local_date, inputs, now, today)`: all or nothing, one transaction, `EntryInput` raw texts (D-142, D-145).
- `services/foods`: `search(..., recent=, include_recipes=True)` over `storage/foods.search_candidates` and `domain/search.rank`; `add_alias`, `add_portion`, `update_portion` (each its own transaction); `create(..., source="llm_estimate")` forces `low` confidence (D-121); `sources(connection, ...)` (what a food id contains).
- `services/food_log.search_foods(engine, user_id, query, meal)` → `LoggableFood` with portion chips; `recent_food_ids` in `storage/food_log`.
- `domain/foods.portion_key` (normalised, stop-words dropped: « un bol » → « bol »), `amounts`; `domain/food_log.entry_parts`, `total`, `step_texts`; `domain/catalog.alias_draft`, `text_input`, `choice_input`, `date_input`.
- `config.py` is a hand-written validator (`_SECTIONS`); secrets come from the `.env` beside the settings file as `Settings.secrets`, never from `os.environ` (D-044, D-081).
- httpx is only a dev dependency (TestClient). Pydantic is a runtime dependency; `domain/CLAUDE.md` allows a declared pure library such as Pydantic in `domain/`.
- htmx is configured with a 10 s request timeout (`base.html` meta); an LLM call can take longer.

### The aiport contract (read from the aiport repository, 2026-12-16)

Source: `aiport/src/aiport/api/runs.py`, `domain/runs.py`, `api/deps.py`, `api/errors.py`, `api/schemas/errors.py`, `models/base.py`, `models/types.py`, `docs/architecture.md` (HTTP API table).

- **Endpoint**: `POST {base_url}/api/runs`, synchronous JSON when `stream` is false (the native reference; stateless, the body carries every message).
- **Authentication**: `Authorization: Bearer <api key>` (aiport keys look like `aip_…`). A missing or malformed header is `401` `unauthorized` with `WWW-Authenticate: Bearer`.
- **Request body** (`RunRequest`; every aiport model is `extra="forbid"`, so an unknown field is a `422`):
  ```json
  {
    "model": "fast",
    "messages": [
      {"role": "system", "content": "…"},
      {"role": "user", "content": "…"}
    ],
    "stream": false
  }
  ```
  - `model`: an aiport alias, pattern `^[a-z0-9][a-z0-9._-]{0,63}$`; optional in aiport (absent → the caller's `default_model`, else `422` `model_required`). Upkeep always sends it.
  - `messages`: 1–2 048 `ChatMessage {role: "system" | "user" | "assistant", content: str}`; content not blank; system messages first; the last message has role `user`.
  - `stream`: strict boolean, default `false`.
  - `settings` (`temperature` 0–2, `max_tokens` ≥ 1, `top_p`, `stop_sequences`) and `provider_payload` exist; Upkeep sends neither (the alias owns its generation settings; a provider payload would be provider knowledge, D-086).
  - No structured-output field: the schema goes in the prompt and Upkeep validates (D-086).
- **Success** `200` (`RunResult`): `id` (run id), `model` (the alias used), `provider`, `provider_model`, `output` (the model's text, whitespace kept), `finish_reason` (`stop`, `length`, `content_filter`, `tool_call`, `error` or null), `usage` (`requests`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `reasoning_tokens`, `cost_usd`, `unpriced_requests`), `requests` (per model request usage), `created_at`. Upkeep reads `output`, `model`, `id` and `finish_reason` only, and ignores the rest (a tolerant reader: aiport may add fields).
- **Errors**: every failure is `ErrorResponse {code: str, message: str, details?: [{location?, message, type?, reason?}]}` (`details` omitted when empty). Status by code (`api/errors.ERROR_STATUS`): `401` `unauthorized`; `403` `model_not_allowed`; `404` `model_not_found`; `422` `model_required`, `validation_error`, `provider_mismatch`; `400` `context_length_exceeded`, `provider_bad_request`, `content_filtered`; `429` `provider_rate_limited`, `provider_quota_exceeded` (with `Retry-After`); `502` `provider_auth_failed`, `provider_model_not_found`, `provider_error`; `503` `provider_unavailable`; `504` `provider_timeout`; `500` `internal_error`.

## Chosen design

### 1. Settings and secret (D-161)

New optional section in the settings file, validated by `config.py` like the others (unknown key or wrong type refused):

```yaml
aiport:                       # optional: without it, text meal parsing is hidden
  base_url: http://nas.local:8080   # required in the section
  model: fast                       # required: an aiport model alias
  timeout_seconds: 60               # optional, 5–300, default 60
  api_key_secret: AIPORT_API_KEY    # optional: the NAME of the key in the .env beside this file
```

- `config.AiportSettings(base_url, model, timeout_seconds, api_key)` (frozen); `Settings.aiport: AiportSettings | None` (None when the section is absent or empty).
- `base_url`: `http` or `https`, a host, optional port and path prefix; no user info, query or fragment; a trailing `/` is dropped. `http` is allowed (LAN gateway, D-013).
- `model`: the aiport alias pattern above, else `ConfigError` (« aiport.model must be an aiport model alias »).
- `api_key_secret` names a key of the `.env` (`Settings.secrets`; default `AIPORT_API_KEY`). The section present but that key absent or empty is a `ConfigError` naming the key, never the value. The key is never in the YAML; `config.py` stays the only reader of the `.env` and never touches `os.environ` (D-044). `AiportSettings.__repr__` hides the key.
- `config.example.yaml` documents the section commented out; `.env.example` gains `# AIPORT_API_KEY=`. Development and tests never hold a real key (invariant 4).

### 2. Port and HTTP adapter (D-162)

**`services/llm.py`** (new, the port; no I/O):
- `LlmMessage(role, content)` (frozen; role `system` / `user` / `assistant`), `LlmAnswer(output, model, run_id, truncated)`.
- `LlmError(code, upstream_code=None)` (an `Exception`; never carries the key or the meal text). Codes, `LLM_ERROR_CODES`: `ai_unreachable`, `ai_timeout`, `ai_auth`, `ai_config`, `ai_busy`, `ai_unavailable`, `ai_refused`, `ai_failed`.
- `class LlmPort(Protocol)`: `model: str` (the configured alias) and `run(messages: Sequence[LlmMessage]) -> LlmAnswer`.

**`services/aiport.py`** (new, the adapter; httpx moves from the dev group to `[project] dependencies`):
- `AiportClient(base_url, model, timeout_seconds, api_key, *, transport: httpx.BaseTransport | None = None)`: one `httpx.Client` per call (`with`), `timeout=httpx.Timeout(timeout_seconds, connect=min(10, timeout_seconds))`, the transport injectable so unit tests drive it with `httpx.MockTransport` and never open a socket.
- `run(messages)` sends exactly: `POST {base_url}/api/runs`, headers `Authorization: Bearer <key>`, `Content-Type: application/json`, `Accept: application/json`, body `{"model": <alias>, "messages": [{"role", "content"}...], "stream": false}`.
- `200`: the body is read by a private tolerant Pydantic model (`output: str`, `model: str`, `id: str | None`, `finish_reason: str | None`, `extra="ignore"`); unreadable → `ai_failed`. `truncated = finish_reason == "length"`.
- Error mapping (the body read as `ErrorResponse` when it is one; its `code` kept as `upstream_code`):

  | aiport answer | `LlmError.code` |
  |---|---|
  | `httpx.ConnectError`, DNS failure, other `httpx.TransportError` | `ai_unreachable` |
  | `httpx.TimeoutException`, `504` | `ai_timeout` |
  | `401` | `ai_auth` |
  | `403`, `404`, `422` | `ai_config` (alias not granted or unknown, request refused) |
  | `429` | `ai_busy` |
  | `502`, `503` | `ai_unavailable` |
  | `400` | `ai_refused` (context too long, content filtered) |
  | anything else, a non-JSON error body | `ai_failed` |

- No retry on any of these (D-086 retries only an invalid answer). The adapter logs one line per failure (`logging`, the code and status only).
- `cli.serve` builds `AiportClient` from `Settings.aiport` and passes it to `create_app(..., llm=…)`; `create_app` gains `llm: LlmPort | None = None` and stores it on `app.state.llm`. Tests and the e2e server pass a fake. `web/` never constructs an adapter.

### 3. Extraction schema, prompt and validation (D-163)

**`domain/meal_text.py`** (new, pure; Pydantic models, `extra="forbid"`, frozen, strings stripped):

```python
class ExtractedPart(BaseModel):  # a component of a composite dish
    name: str  # 1–120 characters, as written, singular
    quantity: float | None  # > 0, <= 10 000; None when the text gives none
    unit: (
        str | None
    )  # 1–40 characters: "g", "kg", "ml", "cl", "l", or a word ("bol", "tranche"); None for a bare count


class ExtractedItem(ExtractedPart):
    parts: list[ExtractedPart] | None  # 1–12 components, only for a composite dish; None otherwise


class MealExtraction(BaseModel):
    items: list[ExtractedItem]  # 0–30 items in text order
```

- `PROMPT_VERSION = "meal-v1"`. `extraction_messages(text) -> list[tuple[role, content]]`: one system message, one user message. The prompt is English (invariant 12); the meal text is the user's French, passed verbatim between delimiters.
- Prompt outline (system): you split a meal description into the foods eaten; answer with one JSON object only, no prose, no code fence; the JSON Schema below (`MealExtraction.model_json_schema()` serialised with sorted keys, so the prompt and the validator never drift); rules: keep each name in the language and words of the text, singular, without brand unless written; never give calories, nutrients or any nutritional value; `quantity` and `unit` as stated; a mass or volume unit as its symbol `g`, `kg`, `ml`, `cl`, `l`; a count without unit (« two eggs ») gives `quantity` 2 and `unit` null; no quantity in the text gives `quantity` null (do not invent one for a top-level item); a composite dish (« pasta bolognese plate ») is one item with its name and stated quantity, plus `parts` listing its main ingredients with an estimated quantity in grams for the stated serving; drinks count as items; ignore anything that is not food. English examples only.
- User message: `"Meal description:\n<<<\n{text}\n>>>"`.
- `read_extraction(output: str) -> MealExtraction`: strip surrounding whitespace and one surrounding Markdown code fence (```` ``` ```` or ```` ```json ````), then `json.loads` of the whole remaining text (no « first brace » search), then `model_validate`. Failure raises `AnswerError(problem)`, `problem` an English summary of at most three Pydantic errors (location and message), at most 500 characters.
- `retry_messages(text, bad_output, problem)`: the first two messages, then `assistant` with the bad output (left out when blank: aiport refuses a blank message), then `user`: « Your previous answer could not be used: {problem}. Reply again with only one JSON object that follows the schema. »
- A truncated answer (`finish_reason == "length"`) counts as invalid.
- A test pins the SHA-256 of the system prompt for `meal-v1`: any change to the prompt or the schema fails until `PROMPT_VERSION` is bumped.

**Estimate (on demand, D-165)**: `ESTIMATE_PROMPT_VERSION = "estimate-v1"`, `NutrientEstimate` (`state`: `raw` / `cooked` / `as_sold` / null; `energy_kcal` integer 0–900; `protein_g`, `carbohydrate_g`, `sugars_g`, `fat_g`, `saturated_fat_g`, `fibre_g`, `salt_g`: number 0–100 or null; `extra="forbid"`), `estimate_messages(name)`, `read_estimate(output)`, `estimate_form_texts(estimate) -> dict[str, str | None]` (canonical integers through `units`, then `units.input_text`, so the N1 food form shows them in display units). Same fence rule, same one retry.

### 4. Data model: `raw_input` (revision `0007_raw_input.py`, `down_revision = "0006"`; D-160)

Root table, `user_id`, literal lists in the migration (no import of `schema` or `domain`), Postgres-compatible. Written as `0006`; renumbered `0007` (down `0006`, N4's plans) when N4 merged first.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | Integer PK | | |
| `user_id` | Integer | no | |
| `kind` | Text | no | `CHECK kind IN ('text')` (`vocabulary.RAW_INPUT_KINDS`; 2.x adds `voice`, `photo`) |
| `subject` | Text | no | `CHECK subject IN ('meal')` (`vocabulary.RAW_INPUT_SUBJECTS`; 2.x adds `session`) |
| `text` | Text | no | as typed, 1–2 000 characters (domain rule) |
| `local_date` | Text | yes | `YYYY-MM-DD`, the day to log on (D-065) |
| `meal` | Text | yes | `CHECK meal IN ('breakfast', 'lunch', 'snack', 'dinner')` |
| `status` | Text | no | `CHECK status IN ('pending', 'parsed', 'failed', 'committed')` (`vocabulary.RAW_INPUT_STATUSES`) |
| `prompt_version` | Text | yes | of the last attempt (`meal-v1`) |
| `model` | Text | yes | the alias aiport answered with (`RunResult.model`), else the configured one on failure |
| `run_id` | Text | yes | aiport `RunResult.id` of the accepted answer, for tracing in aiport's usage |
| `parse_json` | Text | yes | the validated `MealExtraction` as canonical JSON (`model_dump_json`) |
| `error_code` | Text | yes | `LlmError.code` or `invalid_answer`; no `CHECK` (codes may grow, as metric keys, D-101) |
| `upstream_code` | Text | yes | aiport's `ErrorResponse.code` when there was one |
| `created_at` | Text | no | UTC (`domain/timestamps`) |
| `processed_at` | Text | yes | time of the last attempt |
| `committed_at` | Text | yes | |
| `deleted_at` | Text | yes | soft delete (discarded from the list; invariant 8 spirit: raw inputs are kept for reprocessing) |

Checks: `ck_raw_input_meal_fields` (`subject <> 'meal' OR (local_date IS NOT NULL AND meal IS NOT NULL)`), `ck_raw_input_parsed` (`status NOT IN ('parsed', 'committed') OR parse_json IS NOT NULL`), `ck_raw_input_failed` (`status <> 'failed' OR error_code IS NOT NULL`), `ck_raw_input_committed` (`(status = 'committed') = (committed_at IS NOT NULL)`, written as two `OR` clauses for Postgres and SQLite alike). Index `ix_raw_input_user_id_id (user_id, id)` for the recent list.

Status machine: `pending` (stored, call in flight or interrupted) → `parsed` | `failed`; `parsed` / `failed` / `pending` → reprocess → `parsed` | `failed`; `parsed` → `committed` (final: no reprocess, no second commit).

**What is stored and what is computed (invariant 9).** Stored facts: the text, the intent (date, meal), and the model's validated answer (`parse_json`: an observation of an external call, not derivable from Upkeep data). Computed on every read: the resolution of each item (food, quantity, confidence), the amounts and the corrections offered. The user's per-item choices before commit live in the page (form values and GET re-renders, the N3 stepper pattern), never on the row; once committed they become facts elsewhere: entries, aliases, portions. Invariant 3 concerns files; every write here is a database transaction, all or nothing.

No column links an entry to its raw input in 2.0 (default to confirm): nothing reads it yet; 2.x reprocessing comparisons can add a link table without touching `food_entry`.

### 5. Resolution (D-163, D-164), `domain/meal_resolution.py` (new, pure)

Inputs: the `MealExtraction`; the candidates (`search.Candidate`: live foods and recipes with aliases, the same set as `services/foods.search`); for the matched ids their `is_recipe`, live portions (`id`, `label`, `label_key`, `grams`) and `Source`; the meal's recent food ids.

`domain/search` gains `ranked(query, candidates, *, limit, recent) -> list[tuple[int, int]]` (id and tier score); `rank` becomes `[id for id, _ in ranked(...)]`, so there is one ranking (D-123's equivalence holds by construction).

For each item, key `"i"`; for each part of an item, key `"i.j"`:

1. **Food.** `ranked(name, candidates, limit=4, recent=recent)`. Top score `EXACT` (name or alias equal after normalisation) → `high`, unless a second candidate also scores `EXACT` → `medium` (ambiguous alias); `PREFIX` or `TOKENS` → `medium`; `INITIALS`, `SUBSTRING`, `FUZZY` → `low`; nothing → unresolved. The next three are offered as alternatives.
2. **Dish or parts.** An item with `parts` whose own match is `high` or `medium` is logged as one entry (the user's recipe or food), parts ignored. Otherwise its parts are the rows (`"i.j"`), each resolved as above, and the dish row `"i"` stays resolvable by search (choosing a food for `"i"` replaces its parts).
3. **Quantity** of the resolved food:
   - unit `g` / `kg` → grams (× 1 / × 1 000), rounded half up: `high` (a part's quantity is the LLM's estimate: `low`);
   - unit `ml` / `cl` / `l` → grams 1:1 (× 1 / × 10 / × 1 000): `low` (default to confirm);
   - another unit: `portion_key(unit)` equal to a live portion's `label_key` of that food → grams = quantity × portion grams (quantity null reads 1), `portion_id` kept when the quantity is 1: `high`;
   - a recipe with no mass unit: servings = quantity (null reads 1), hundredths rounded half up: `medium` (the unit word, « assiette » or « part », is not interpreted: no French in code);
   - no unit (a count): the food's only live portion when it has exactly one → grams = count × its grams: `medium` (default to confirm); otherwise unresolved;
   - anything else, or grams outside 1–`food_log.ENTRY_MAX_G`: unresolved quantity; the draft then shows 100 g (1 serving for a recipe) at `low` as the row's default, never remembered as a portion (D-168).
4. **State** of a row: `unresolved` (no food or no quantity), `check` (food or quantity `low`, or food `medium`), `ok` (both `high`, or quantity `medium` with food `high`). `check` and `unresolved` are highlighted.
5. **Amounts** of each resolved row through `food_log.entry_parts` and `foods.amounts`, and the draft total through `food_log.total` (one rounding, D-145). Display only, never stored.

`corrections(item, auto, final, portions, aliases) -> Corrections(alias, portion)` (pure):
- **alias**: when the final food differs from the automatic one (or the row was unresolved) and the item's normalised name is neither the food's normalised name nor one of its aliases → alias text = the item name from `parse_json` (never from the request body).
- **portion**: when the item's unit is a word (not a mass or volume symbol), the final quantity is in grams, the food is not a recipe (N3: recipes take no portions), and the stated quantity is known → label = the unit as parsed, grams = final grams / quantity rounded half up (« 2 tranches » logged as 60 g → « tranche » = 30 g), within 1–5 000; offered when no live portion has that `label_key`, or the existing one has other grams (then it is rewritten, default to confirm).

### 6. Services

**`services/meal_text.py`** (new). A call to aiport never runs inside a database transaction (SQLite's single writer would be held for seconds): each operation that calls aiport is transaction, call, transaction.
- `CaptureForm(text, local_date, meal)` raw texts; `capture_draft` in `domain/meal_text` (`text_input` 1–2 000 → `text_required` / `text_too_long`; `date_input` → `bad_date`, `date_in_future`; `choice_input` over `MEALS`).
- `submit(engine, llm, user_id, form, now, today) -> int`: validate; transaction 1 inserts the row `pending` with `prompt_version`; `_parse` (below); returns the id whatever the outcome (an aiport failure is a stored state, not an exception).
- `_parse(engine, llm, user_id, raw_id, text, now)`: `llm.run(extraction_messages)`; on `AnswerError` or truncation, one `llm.run(retry_messages)`; a second invalid answer → `failed` / `invalid_answer`; `LlmError` → `failed` with its codes; success → `parsed` with `parse_json`, `model`, `run_id`, error columns cleared. `processed_at = now`. Transaction 2 writes the outcome, only while the row is not `committed` or deleted (a guarded `UPDATE … WHERE status <> 'committed' AND deleted_at IS NULL`).
- `reprocess(engine, llm, user_id, raw_id, now)`: not committed, not deleted (`raw_input_committed`, else `NotFoundError`); sets `pending` with the current `PROMPT_VERSION`, then `_parse`. The previous `parse_json` is replaced.
- `recent(engine, user_id, limit=20) -> list[RawInputSummary]` (live, newest first: id, created_at, date, meal, first 80 characters, status, item count).
- `draft(engine, user_id, raw_id, today, choices: Mapping[str, ItemChoice] = {}) -> DraftView`: one read transaction (`db.read_transaction`): the row, the candidates (`storage/foods.search_candidates`), recent ids for the meal, portions (`storage/foods.portions_for`) and sources (`services/foods.sources`) of the matched and chosen ids; then `meal_resolution`. `choices` are the page's current picks (food id, grams, servings, portion id per key) so a row re-render keeps them. `DraftView`: the row's facts, status, error code, `rows: tuple[DraftRow]` (key, item name, stated quantity and unit, food summary or None, alternatives, food and quantity confidence, state, grams / servings / portion, `Amounts`, offered corrections, parts), the draft total, `can_commit`.
- `row(engine, user_id, raw_id, key, choice, today) -> DraftRow`: the same computation for one row (search pick, stepper, portion chip; no write).
- `search(engine, user_id, raw_id, key, query) -> list[LoggableFood]`: reuses `services/food_log.search_foods` with the raw input's meal (recent foods first, portion chips).
- `estimate(engine, llm, user_id, raw_id, key) -> FoodForm`: the item name from `parse_json`; `llm.run(estimate_messages)`, one retry on an invalid answer; returns the N1 `FoodForm` prefilled (name = the item name, state and nutrients in display units, confidence `low`). Nothing is written. `LlmError` / `invalid_answer` raise `MealTextError(code)`.
- `create_estimated_food(engine, user_id, raw_id, key, form, now) -> int`: `services/foods.create(..., source="llm_estimate")` (D-121 forces `low`), every N1 form rule applies; the row then resolves to it by name (exact, `high` food match, the `llm_estimate` provenance shown on the row).
- `commit(engine, user_id, raw_id, body: CommitForm, now, today) -> CommitResult(local_date, meal, entry_ids)`: **one transaction**:
  1. the row is `parsed` (`raw_input_committed`; `pending` / `failed` → `raw_input_not_parsed`);
  2. `domain/meal_resolution.commit_plan(extraction, body)`: known keys only, each at most once, never a dish and one of its parts (`dish_and_parts`), at least one item (`nothing_to_commit`); date and meal through `capture_draft`'s rules;
  3. for each item with `remember`: the corrections recomputed from `parse_json`, the automatic resolution and the final choice; an alias through `services/foods.add_alias_in`, a portion through `add_portion_in` / `update_portion_in`; a correction refused by its rule (alias taken or equal to the name, archived food) is skipped, never blocking the commit;
  4. the entries through `services/food_log.add_entries_in(connection, …)` (precision `estimated`; a remembered portion's id when the grams equal it); a refusal raises `EntriesRefusedError(index, problems)` (a `CatalogError` subclass), mapped back to the item key;
  5. the row `committed`, `committed_at = now`.
- `discard(engine, user_id, raw_id, now)`: soft delete (a committed row too: its entries stay).

**`services/food_log`** (extended, no copy): `add_entries_in(connection, user_id, local_date, inputs, now, today)` holds the current body of `add_entries`, which becomes `with engine.begin() as c: return add_entries_in(c, …)`; a refused input raises `EntriesRefusedError(index, problems)`, a `CatalogError` subclass with the same problems, so the day view is unchanged.

**`services/foods`** (extended, no copy): `add_alias_in`, `add_portion_in`, `update_portion_in` on a caller's connection; the existing functions wrap them (the `goals.active_goals_in` pattern).

### 7. Web (French paths, English functions; `web/routes/meal_text.py`)

Every route answers 404 when `request.app.state.llm` is None, so the feature is absent, not just hidden. Every write is JSON through `json-enc` (D-034); refusals re-render with `200` (D-050).

| Method, path | Function | Body / answer |
|---|---|---|
| `GET /repas-texte?date=&repas=` | `capture_page` | capture form (text, date default today or `date`, meal default from `repas` or the local time) and the recent raw inputs |
| `POST /repas-texte` | `submit` | `{"text": "…", "local_date": "2026-12-16", "meal": "lunch"}` → `HX-Redirect: /repas-texte/{id}` whatever the parse outcome; refusal → form `200` |
| `GET /repas-texte/{id}` | `draft_page` | parsed: the draft; failed / pending: the stored text, the readable error and « Réessayer »; committed: read-only summary and a link to `/nutrition/{date}#repas-{meal}` |
| `POST /repas-texte/{id}/analyse` | `reprocess` | `{}` → `HX-Redirect: /repas-texte/{id}` |
| `GET /repas-texte/{id}/elements/{key}?aliment=&grammes=&portions=&portion=&pas=` | `draft_row` | one row re-rendered with the pick or stepper (no write; steppers through `food_log.step_texts`) |
| `GET /repas-texte/{id}/elements/{key}/recherche?q=` | `search_row` | results for that row (`LoggableFood`, portion chips) |
| `POST /repas-texte/{id}/elements/{key}/estimation` | `estimate` | `{}` → the N1 food form fragment prefilled from the estimate (a POST: it costs a paid call and is not safe to prefetch) |
| `POST /repas-texte/{id}/elements/{key}/aliment` | `create_estimated_food` | the N1 food form JSON (`name`, `state`, nutrients by key, `confidence`) → the row resolved to the new food; refusal → the form `200` |
| `POST /repas-texte/{id}/validation` | `commit` | `{"local_date": "2026-12-16", "meal": "lunch", "items": [{"key": "0", "food_id": 12, "grams": "250", "servings": null, "portion_id": null, "remember": true}]}` → `HX-Redirect: /nutrition/{date}#repas-{meal}`; refusal → the draft `200` with the message on the row of `key` |
| `DELETE /repas-texte/{id}` | `discard` | `HX-Redirect: /repas-texte` |

- `key` matches `^\d{1,2}(\.\d{1,2})?$`, else 404; ids go through `forms.row_id`.
- The submit, reprocess and estimate controls carry `hx-request='{"timeout": N}'` with `N = (2 × timeout_seconds + 10) × 1 000` from the settings (two calls at most), overriding the 10 s htmx default for these requests only; `hx-disabled-elt` prevents a second tap. If the browser gives up anyway, the server still stores the outcome: reloading the draft page shows it.
- **Entry points**, only when `app.state.llm` is set: a « Décrire en texte » link in each meal's add panel of the day view (`/repas-texte?date={date}&repas={meal}`) and one on the day view. No navigation item. Without aiport the day view renders exactly as in N3 (tested).
- Strings: `meal_text.*` and `catalog.error.<code>` for `text_required`, `text_too_long`, `raw_input_committed`, `raw_input_not_parsed`, `dish_and_parts`, `nothing_to_commit`; readable errors `meal_text.error.<code>` for each `LLM_ERROR_CODES` key and `invalid_answer` (French texts in `fr.json` and `docs/ui-spec.md`, never in code). `Display` gains `raw_input_status`, `match_confidence` (reusing `provenance.confidence.<key>` labels) and `ai_error`.

**Screens for the ui-designer** (the UI design section is theirs): the capture page (text area, date, meal chips, submit with its long-wait state, the recent list with statuses); the draft page (rows by state with `check` and `unresolved` highlighted, stated text beside the resolution, alternatives, per-row search with portion chips, quantity stepper and portion choice, « Retenir » per corrected row with what will be remembered, « Estimer avec l'IA » on an unresolved row and the prefilled estimate form with its low-confidence warning, the draft total, include / exclude per row, date and meal, « Ajouter au journal »); the failed and pending states with « Réessayer »; the committed summary; the entry links in the day view; phone first, 360 and 1280 px, light and dark.

### 8. Failure modes

| What fails | What the user sees | What is stored |
|---|---|---|
| Input refused (empty, > 2 000 characters, future date, unknown meal) | the form with the message under the field | nothing |
| aiport unreachable, timeout, 4xx, 5xx | the draft page in its failed state: « {readable error} » and « Réessayer » | the row `failed`, `error_code`, `upstream_code`, text kept |
| Two invalid answers (or truncated) | « La réponse de l'IA était illisible. Réessayez. » | `failed` / `invalid_answer` |
| Server stopped during the call | the row in the list as « en cours » with « Réessayer » | `pending` |
| Browser gave up before the answer | the request-error slot; reloading shows the stored outcome | the outcome, written by the server |
| Commit refused (archived food, quantity out of range, emptied recipe) | the draft with the message on that row | nothing (one transaction) |
| A remembered correction refused by its own rule | nothing; the commit succeeds | the entries, without that correction |
| Estimate call fails | the message in the row's slot; the row stays unresolved | nothing |
| No aiport configured | no entry point; `/repas-texte…` is 404 | — |

### Reused and new map rows

Reused: `services/food_log.add_entries` (as `add_entries_in`), `search_foods`, `step_texts`; `services/foods.create(source="llm_estimate")`, `search_candidates`, `sources`, alias and portion rules (`catalog.alias_draft`, `foods.portion_draft`, `portion_key`); `domain/search` (extended, not copied); `domain/foods.amounts`, `domain/food_log.entry_parts` / `total`; `domain/catalog` validators; `storage/db.read_transaction`; `web/forms.row_id`, `_form_status.html`, the N3 chip and stepper markup; `web/routes/history.local_today`.

New map rows:

| Responsibility | Implementation |
|---|---|
| aiport settings and the API key reference | `config.AiportSettings` (`Settings.aiport`) |
| The AI port (messages, answer, error codes) | `services/llm` (`LlmPort`, `LlmMessage`, `LlmAnswer`, `LlmError`) |
| The one HTTP call to aiport (`POST /api/runs`) and its error mapping | `services/aiport.AiportClient` |
| Meal extraction and estimate schemas, prompts and their versions, answer reading | `domain/meal_text` |
| Resolution of parsed items (food, quantity, confidence), corrections, commit plan | `domain/meal_resolution` |
| Ranking with tier scores | `domain/search.ranked` (`rank` built on it) |
| Raw input queries | `storage/raw_inputs` |
| Text meal operations (submit, reprocess, draft, estimate, commit, discard) | `services/meal_text` |
| Text meal routes | `web/routes/meal_text` |
| Entry commit and alias / portion writes on a caller's connection | `services/food_log.add_entries_in`, `services/foods.add_alias_in`, `add_portion_in`, `update_portion_in` |
| A fake LLM for tests | `tests/support/fake_llm.py` |

## Rejected options

- **Draft state stored on the row** (a `draft_json` updated on every pick): a write per tap, a second source of truth beside the parse, and a resolution that goes stale when an alias or portion changes. Recomputing from the stored parse costs one read; the picks live in the page until commit, as N3's steppers do.
- **Storing the resolution** (matched food ids at parse time): a derived value (invariant 9); a correction saved since would not apply to older drafts.
- **Nutrient estimates in the first answer**: the LLM would supply nutrients for foods present in the reference, which brief §6 forbids, and every parse would pay for numbers almost never used. The on-demand call is the last resort the brief describes.
- **Retrying transport errors or timeouts**: D-086 allows one retry on invalid JSON only; a timeout retried doubles the wait.
- **Asynchronous parsing with polling**: rejected by D-086 for 2.0; a long htmx timeout on three controls is enough for one user.
- **aiport's OpenAI-compatible `/v1/chat/completions`**: the native `/api/runs` is aiport's reference (brief §7); one adapter only.
- **The API key in the YAML, or read from `os.environ`**: D-081 and D-044 put secrets in the `.env` read by `config.py` only.
- **A provider SDK, Pydantic AI, `response_format` or `provider_payload`**: provider knowledge in Upkeep (D-086).
- **A link column `food_entry.raw_input_id`**: an `ALTER` of a table other branches touch, for a reader that does not exist yet (default to confirm).
- **French unit words in code** (« gramme », « cuillère »): invariant 12; the prompt asks for symbols, and every other unit is matched through `portion_key`.
- **Committing through `add_entries` and separate alias / portion calls**: three transactions, so a failure could leave aliases without entries; the `*_in` variants keep one transaction and one implementation.
- **A second search module or a « best match » function beside `rank`**: `ranked` is the same tiers with the score kept.

## Impacts

- **Decisions** D-160 to D-167 (written in `docs/decisions.md`, section « AI ingestion (A1) »). None superseded; refined: D-086 (settings, call, retry), D-122 (A1 matches `label_key`, a remembered portion may rewrite grams), D-142 (`add_entries_in`, `EntriesRefusedError`), D-145 (`add_entries` API), D-123 (`ranked`).
- **Dependency**: httpx moves to `[project] dependencies` (brief §10); `uv.lock` updated.
- **Migration** `0006_raw_input.py` (down `0005`); downgrade drops the table. Tests pinning the head move to `0006`; `with_extra_revision` derives from the head already. The main session renumbers if the other branch's `0006` merges first.
- **Export**: no code (`exported_columns` picks the table up); `tests/support/populated.py` gains a committed, a failed and a soft-deleted raw input. R2 bumps `format_version`.
- **Docs**: `docs/architecture.md` (an « AI ingestion » flow line, the map rows, the `aiport:` configuration paragraph), package `CLAUDE.md`s (`domain`: `meal_text`, `meal_resolution`, `search.ranked`, `vocabulary`; `storage`: `raw_inputs`, `schema`, `0006`; `services`: `llm`, `aiport`, `meal_text`, `food_log`, `foods`; `web`: `routes/meal_text`, templates, `app.create_app(llm=)`), `config.example.yaml`, `.env.example`, `docs/ui-spec.md` (ui-designer), `CHANGELOG.md`.
- **Layering**: no new package. `domain/` imports Pydantic (declared allowed). `services/aiport` is the only importer of httpx in `src/`; a test asserts it.
- **Compatibility**: without the `aiport` section every page and request is unchanged.

## Test plan

| « Done when » criterion | Tests |
|---|---|
| With the fake adapter, « une assiette de pâtes bolognaise et un yaourt » becomes a draft of resolved items; nutrients only from the reference; an unknown item is highlighted and resolvable by search or saved as `llm_estimate` at low confidence | `tests/integration/test_a1_done_when.py` (TestClient, paired device, `FakeLlm` scripted with the extraction `{"items": [{"name": "pâtes bolognaise", "quantity": 1, "unit": "assiette", "parts": [{"name": "pâtes cuites", "quantity": 200, "unit": "g"}, {"name": "sauce bolognaise", "quantity": 120, "unit": "g"}]}, {"name": "yaourt", "quantity": 1, "unit": null}]}`): with the recipe « Bolognaise maison » aliased « pâtes bolognaise » and the food « Yaourt nature » with one portion « pot » 125 g, the draft has two `ok` / `check` rows (recipe 1 serving; yaourt 125 g, medium); the draft amounts equal `amounts` over the reference values computed in the test; no number from the answer reaches any amount. Without the alias, the parts are the rows; « sauce bolognaise » unknown is `unresolved`; resolving it through `…/recherche` then a pick makes it `check`/`ok`; « Estimer avec l'IA » (fake estimate answer) returns the prefilled form, saving it creates a food with `source = 'llm_estimate'`, `confidence = 'low'` and the row resolves to it. Commit writes the entries on the chosen day and meal, all `estimated`, and the row becomes `committed` |
| An invalid JSON answer triggers one retry then a readable error; an aiport error or timeout leaves the raw input stored and reprocessable | `tests/integration/test_meal_text_service.py`: invalid then valid → `parsed`, two calls, the second carrying the assistant output and the problem; invalid twice → `failed` / `invalid_answer`, exactly two calls; a code fence around valid JSON → `parsed`; `truncated` → retry; each `LlmError` code → `failed` with the codes, text kept; `reprocess` after a failure → `parsed`; `reprocess` and `commit` refused on a committed row; a row left `pending` is reprocessable. Route: the failed page shows the `fr.json` message for each code and « Réessayer » |
| Without `aiport` settings the entry point is hidden and nothing else changes | `tests/integration/test_meal_text_routes.py`: app with `llm=None`: every `/repas-texte…` route 404; the day view and the add panel have no « Décrire en texte » and render byte-identical to an app without the A1 router; with a fake: the links are present. `tests/unit/test_config.py`: section absent → `aiport` None; empty section → None; missing `base_url` or `model`, bad alias, bad URL (scheme, query, user info), timeout out of range, unknown key, key name absent from `.env` → `ConfigError` naming the key name and never a value; the key read from a test `.env` in `tmp_path` |
| A correction (« un bol » → 250 g) is reused by the next parse | `test_a1_done_when.py`: parse « un bol de lentilles » (unit « bol »), no portion: quantity unresolved; pick 250 g with « Retenir »; commit creates the portion « bol » = 250 g on the lentils (and an alias when the food was picked by search); a second parse of the same text resolves to 250 g with `portion_id`, state `ok`. With an existing « bol » 200 g, correcting to 250 g rewrites it; past entries keep 200 g (D-122) |
| A `live` test against a real aiport exists and is excluded by default | `tests/live/test_aiport_live.py` (`@pytest.mark.live`, `@pytest.mark.external_network("the user's aiport")`): reads `UPKEEP_LIVE_AIPORT_URL`, `UPKEEP_LIVE_AIPORT_MODEL`, `UPKEEP_LIVE_AIPORT_KEY` from the environment of the user's shell (skipped when absent; never from `.env` or `config.yaml`), runs `AiportClient` with `extraction_messages` for a fixed French meal and asserts `read_extraction` accepts the answer (one retry allowed through `services/meal_text._parse`) |

Other tests:
- `tests/unit/test_aiport_client.py` (`httpx.MockTransport`, no socket): the exact request (method, URL with and without a path prefix, the three headers, body keys `model`, `messages`, `stream` only); `200` read with extra fields ignored; `finish_reason: "length"` → `truncated`; each status of the mapping table with an `ErrorResponse` body → its code and `upstream_code`; a non-JSON error body → `ai_failed`; `httpx.ConnectError` → `ai_unreachable`; `httpx.ReadTimeout` → `ai_timeout`; the key never appears in `repr`, the exception text or the log records.
- `tests/unit/test_meal_text.py`: schema accepts the examples and refuses extra keys, blank names, quantity ≤ 0, > 30 items, nested parts; `read_extraction` with and without a fence, prose around JSON refused, the problem summary capped; `retry_messages` (blank output left out; ends with `user`); the system prompt contains the schema and no nutrient field; the pinned SHA-256 of `meal-v1`; `capture_draft` refusals; `default_meal` boundaries (10:29, 10:30, 14:59, 15:00, 17:59, 18:00); estimate schema and `estimate_form_texts` (display units, unknown → empty).
- `tests/unit/test_meal_resolution.py`: each food tier → its confidence, two `EXACT` → `medium`; dish matched vs parts; every quantity rule (g, kg, ml, cl, l, portion key with stop-words, quantity null reads 1, recipe servings, count with one portion, count with two portions unresolved, out of range); states; `corrections` (alias offered only when the food changed and the name is new; portion grams per unit; none for a recipe or a mass unit; rewrite when grams differ); `commit_plan` refusals.
- `tests/unit/test_search.py` (extended): `rank` equals `ranked` ids on the existing randomised corpus.
- `tests/integration/test_food_log_service.py` (extended): `add_entries` unchanged; `add_entries_in` refusal carries the index.
- `tests/integration/test_migrations.py`: head `0006`; upgrade from empty equals `create_all`; down to `0005` and back keeps the food log; each `CHECK` refuses its case.
- `tests/integration/test_meal_text_performance.py`: CIQUAL-size foods (`tests/support` generator of the food search performance test) and a 10-item parse: median of 30 `GET /repas-texte/{id}` under 1 s.
- `tests/unit/test_layering.py`: httpx imported only by `services/aiport`.
- `tests/e2e/test_meal_text.py` (Chromium, WebKit when installed; the live server built with `FakeLlm`): at 360 and 1280 px, light and dark: capture → draft with one highlighted row → resolve it by search → commit → the day view shows the entries; no horizontal scroll; targets ≥ 48 px; no external resource; the long-timeout attribute present on the three controls; without the fake, no entry link on the day view.
- The existing web audits (status slot per `hx-*`, strings from `fr.json`, no inline script or style) cover the new templates.

## Commit plan

Branch of the run, footer `Milestone: A1`, each commit green.

1. `docs(docs): add the A1 design note and decisions D-160 to D-167`.
2. `feat(config): add the optional aiport settings section`: `config.py`, `config.example.yaml`, `.env.example`, tests.
3. `feat(domain): add meal extraction, resolution and ranked search`: `domain/meal_text`, `domain/meal_resolution`, `search.ranked`, `vocabulary`, unit tests, `domain/CLAUDE.md`.
4. `feat(storage): add the raw_input table (revision 0006)`: schema, migration, `storage/raw_inputs`, head pins, migration tests, `storage/CLAUDE.md`.
5. `feat(services): add the aiport port and HTTP adapter`: `services/llm`, `services/aiport`, httpx runtime dependency, `tests/support/fake_llm.py`, unit and live tests.
6. `feat(nutrition): parse a meal typed as text`: `services/meal_text`, `add_entries_in`, `foods.*_in`, `web/routes/meal_text`, templates, CSS, strings, display, `create_app(llm=)`, `cli.serve`, integration, performance and e2e tests, `populated.py`, package `CLAUDE.md`s.
7. `docs(docs): close milestone A1`: `docs/architecture.md`, `CHANGELOG.md`.

## UI design

Behaviour and every French string with its key: `docs/ui-spec.md` « A1 — » (once). Everything here is in brief §6 / §7 and the design above: no approval needed. No new dependency, script, colour, token or breakpoint (40rem, 64rem). New file `static/css/pages/meal_text.css`. Templates: `meal_text.html` (capture), `meal_text_recent.html`, `meal_text_draft.html`, `meal_text_row.html`, `meal_text_results.html`, `meal_text_estimate.html` (wraps N1 `food_form.html`), `meal_text_failed.html`, `meal_text_committed.html`.

### Task and decision

**Log a meal by writing it** (phone, seated, a minute at most, keyboard allowed here: it is the one place typing is the task). Decision on the capture page: nothing but the text, the day and the meal. Decision on the draft: « which lines do I trust, which do I fix, which do I leave out? ». The user needs, per line, what they wrote beside what Upkeep understood, how sure it is, the grams and kcal, and the total. The frequent path is: write, tap « Analyser », glance, tap « Ajouter au journal » (3 taps after typing when every line is « Reconnu »). Only the first stage may take the keyboard; every fix on the draft is a tap (alternative food, portion chip, stepper) except searching a food, which is typing by nature.

### Entry points (day view, only when `app.state.llm` is set)

- Meal add panel (`food_log_add.html`): a secondary `a.button` « Décrire en texte » beside « Fermer » (`aria-label` « Décrire en texte : Déjeuner », since four share the text), to `/repas-texte?date={date}&repas={meal}`.
- Day view: one secondary `a.button` « Décrire un repas en texte » in a `p.day-tools` between the day nav and `#jour-panneaux`, to `/repas-texte?date={date}`. Absent on a future day (no logging there). No navigation item. Without the llm, neither renders (byte-identical day view).

### Capture page `GET /repas-texte` (`meal_text.html`)

```
360 px                                    1280 px (one column, max --text-max, left)
+--------------------------------+        +------------------------------------------+
| Décrire un repas           (h1)|        | Décrire un repas                         |
| Écrivez ce que vous avez       |        | Écrivez ce que vous avez mangé…          |
| mangé, comme vous le diriez…   |        | [slot]                                   |
| [slot]                         |        | Ce que vous avez mangé                   |
| Ce que vous avez mangé         |        | [ textarea, 5 rows                      ]|
| [ textarea 5 rows             ]|        | Par ex. « une assiette de pâtes… »       |
| Par ex. « une assiette de      |        | Date [2026-12-16]                        |
|  pâtes bolognaise et… ».       |        | Repas (Petit-déj)(•Déjeuner)(Coll)(Dîn.) |
| Date [2026-12-16]              |        | [Analyser le texte]                      |
| Repas                          |        | Textes récents                           |
| (Petit-déj.)(•Déjeuner)        |        |  16 déc · Déjeuner  [À valider]          |
| (Collation) (Dîner)            |        |  « une assiette de pâtes bolognaise… »   |
| [   Analyser le texte        ] |        |   2 éléments                             |
| Textes récents                 |        +------------------------------------------+
|  16 déc · Déjeuner [À valider] |
|  « une assiette de pâtes… »    |
|  2 éléments                    |
+--------------------------------+
```

- DOM order: h1, intro, `<form id="texte-formulaire" class="form" hx-post="/repas-texte" hx-target="this" hx-swap="outerHTML" hx-request='{"timeout": N}' hx-disabled-elt="#texte-formulaire button, #texte-formulaire textarea">`, slot first (`[data-request-status]`, D-053), then « Textes récents ». N from §7.
- Fields: `<textarea id="texte-saisie" name="text" rows="5" maxlength="2000" required class="input" autofocus>` with label, hint and `aria-describedby`; `autocapitalize="sentences"`, `enterkeyhint` none (multi-line). `<input type="date" name="local_date">` (label « Date »); meal as the L4 `fieldset.chips` radios (legend « Repas », 48 px chips, two per row at 360 px) preselected from `repas` or the local time (D-166). Primary `button` « Analyser le texte », full width on the phone, in the thumb zone (last control above the list). No « Annuler » (the browser back button; the page has no side effect until the button).
- **Loading state** (the aiport call lasts seconds to a minute): while the request runs, htmx adds `htmx-request` to the form; CSS shows `p.loading` (`role="status"`, spinner-free: text only, with a 1 s opacity pulse that stops under `prefers-reduced-motion`) « Analyse en cours. Cela peut prendre jusqu’à une minute. » under the button; the button and textarea are disabled (`hx-disabled-elt`: a second tap cannot send a second call). The text stays visible (disabled, not cleared). The loading text is in the DOM, hidden by `display: none` until `.htmx-request`; this is CSS only (no inline style or script). Known limit: a screen reader may not announce an element that appears by CSS; the disabled button state and the slot on completion are the fallback (SUGGESTION for review: a `aria-busy` toggle would need script, not added).
- Success: `HX-Redirect` to the draft page whatever the outcome (parsed or failed), so the user lands on a page showing the result, and reloading never repeats the call.
- Refusals `200`, the form re-rendered, text kept: `text_required` and `text_too_long` under the textarea (`aria-invalid`, `aria-describedby` the hint and the error), `bad_date` / `date_in_future` under the date; first invalid field `autofocus`.
- Request failure (browser gave up, network): slot « Non enregistré, réessayer » (`error.not_saved`), text kept, focus back on the textarea; the server may still have stored the outcome: the recent list, reloaded, shows it (hint line in the slot is not added: one message, D-053).
- **Recent list** (`meal_text_recent.html`, `h2` « Textes récents », `ul.rows` of `a.row.row--raw`, whole row a 48 px+ target): line 1 « 16 déc. · Déjeuner » (`meal_text.recent_line`, short date) with the status `span.tag` right; line 2 muted, the first 80 characters in « » (wraps, no ellipsis cut mid-word needed: the 80 limit is the service's); line 3 muted « 2 éléments » for `parsed` / `committed`. Status tags with text: « En cours » (pending), « À valider » (parsed), « Échec » (failed), « Ajouté » (committed); not colour alone. Each row links to `/repas-texte/{id}` whatever its status: a `failed` or `pending` row opens its page where « Réessayer » is. Empty: muted `meal_text.recent_empty`.

### Draft page `GET /repas-texte/{id}`, status `parsed` (`meal_text_draft.html`, `meal_text_row.html`)

```
360 px                                     1280 px (one column --text-max; the total bar not sticky)
+--------------------------------+         +-------------------------------------------+
| Vérifier le repas          (h1)|         | Vérifier le repas                         |
| Mardi 16 déc. · Déjeuner       |         | 16 déc. · Déjeuner  [Changer le jour…]    |
| [Changer le jour ou le repas v]|         | Votre texte : « une assiette de pâtes… »  |
| Votre texte                    |         | [slot]                                    |
|  « une assiette de pâtes… »    |         | ┌ Reconnu ─────────────────────────────┐ |
| [slot]                         |         | │ ☑ Ajouter  Vous avez écrit : « 1 yaourt »|
| Vérifiez chaque ligne…         |         | │ Yaourt nature          [Changer d’aliment]|
| ┌ À vérifier ─────────────────┐|         | │ Portion (•un pot · 125 g)(Au poids)    │ |
| │ Vous avez écrit :           │|         | │ Quantité (g) [−][ 125 ][+]      88 kcal │ |
| │ « pâtes bolognaise, 1 assiette »       | ├ À vérifier ... ┤                       │ |
| │ Bolognaise maison  Recette  │|         | └─────────────────────────────────────────┘ |
| │ Confiance moyenne           │|         | Total des lignes ajoutées   640 kcal       |
| │ ☑ Ajouter cette ligne       │|         | [Ajouter au journal]                      |
| │ Portions [−][ 1 ][+]  412 kcal|         | Supprimer ce texte                         |
| │ [Changer d’aliment v]       │|         +-------------------------------------------+
| └─────────────────────────────┘|
| ┌ À compléter ────────────────┐|
| │ « sauce bolognaise, 120 g » │|
| │ Aucun aliment trouvé…       │|
| │ ☐ Ajouter cette ligne (grisé)|
| │ [Choisir un aliment v]      │|
| │ [Estimer avec l’IA]         │|
| └─────────────────────────────┘|
| (sticky) Total 640 kcal        |
| [   Ajouter au journal       ] |
| Supprimer ce texte             |
+--------------------------------+
```

- **Order** (DOM = reading = tab order): h1; `p` day and meal with `<details class="when">` « Changer le jour ou le repas » (date input and meal `<select>`, 48 px, `name="local_date"` / `name="meal"`, inside the commit form); « Votre texte » (`blockquote`, `white-space: pre-wrap`, the stored raw text); slot; intro; the rows; the commit bar; « Supprimer ce texte ». One `<form id="brouillon-formulaire" hx-post="/repas-texte/{id}/validation" hx-target="this" hx-swap="outerHTML" hx-disabled-elt="#brouillon-formulaire button">` wraps `when`, rows and the bar, so row requests can `hx-include="closest form"`.
- **Row** (`fieldset.draft-row.draft-row--{ok|check|unresolved}#ligne-{key}`, one per item; the `legend` is « Vous avez écrit : « pâtes bolognaise, 1 assiette » » built by `Display` from the parsed name, quantity, unit; the text the user wrote is always shown beside what was understood). Contents in order:
  1. State line: `span.tag` with the state text (« Reconnu » / « À vérifier » / « À compléter ») and, when not ok, one reason sentence in plain text (`meal_text.reason.*`; several reasons may stack, one per line). The state is the first words read, never colour alone. Highlight (`check`, `unresolved`): 4 px left border in `--color-accent` (check) or `--color-text` weight 600 tag (unresolved) plus the surface background of `.panel`; `ok` has the plain 1 px border. All from existing tokens; checked at 4.5:1 / 3:1 in light and dark.
  2. Food: its name (`h3`, « Recette » / « Estimé par l’IA » tags as N3, « Confiance moyenne » / « Confiance faible » from `provenance.confidence.*` when the food match is not high), or for an unresolved row the muted `meal_text.reason.no_food`.
  3. Include: a native checkbox, 48 px target with label « Ajouter cette ligne » (`aria-label` adds the name: `meal_text.include_label`). Checked by default for `ok` and `check`; unchecked and `disabled` for `unresolved`, with the reason line next to it as its description (`aria-describedby`). A resolved row re-rendered after a pick comes back checked.
  4. Quantity (resolved rows): a food with portions shows the N3 portion `fieldset.chips` radios (« un pot · 125 g », « Au poids »), then the N3 grams stepper (label « Quantité (g) », `−` / `+` 56 px, `inputmode="numeric"`, step 10 through `food_log.step_texts`); a recipe shows the servings stepper (« Portions », step 0,5). Every change is `hx-get …/elements/{key}?…` with `hx-include="closest form"` and `hx-target="#ligne-{key}"`, `hx-swap="outerHTML"`: no write, the row and the total refresh. A `check` row because of an estimated quantity (« Quantité estimée à partir du texte ») keeps its steppers as the way to fix it. Amounts on the right of the quantity line: « 412 kcal » tabular, « inconnu » muted when null.
  5. Change food: `<details class="draft-row__change">` with `summary.button` « Changer d’aliment » (« Choisir un aliment » on an unresolved row; `aria-label` « Changer l’aliment de « pâtes bolognaise » »). Open: « Autres propositions » (up to three alternatives as `button.row__pick` rows, name and tag, one tap picks: `hx-get …/elements/{key}?aliment={id}`), then the search `input type="search"` (label `food_log.search_label`, hint `food_log.search_hint`, `autocomplete="off"`, `hx-get …/recherche?q=` on `input changed delay:200ms`, target the row's `div.draft-row__results`) with the N3 result rows (name button picks with its default portion, portion chips pick that portion; here chips are `button` with `hx-get` ...&portion=, not submit, since nothing is written). Picking closes the details and refocuses the row's « Changer d’aliment » summary. Search states as N3: results counted in `#annonce`, no match: `food_log.no_match` with `food_log.new_food` link (opens `/aliments/nouveau` in the same tab: the draft is stored, nothing is lost) and the estimate button below.
  6. Estimate (only `unresolved` rows, and `check` rows are not offered it): `button` « Estimer avec l’IA » with a muted hint « Dernier recours : l’IA estime les valeurs d’un aliment absent de votre référence. » (`hx-post …/estimation`, `hx-target="#estimation-{key}"`, `hx-request` long timeout, `hx-disabled-elt="this"`, a POST: it costs a call). While it runs, `p.loading` « Estimation en cours. » (same CSS mechanism). Success: `div#estimation-{key}` holds the N1 `food_form.html` prefilled (name, state, nutrients in display units, confidence preselected « Faible ») under a notice `p.notice` « Valeurs estimées par l’IA, approximatives : confiance faible. Vérifiez-les avant d’enregistrer. » (the N1 form itself unchanged), with primary « Enregistrer l’aliment » (`hx-post …/aliment`) and « Annuler » (`hx-get` the row, closing the form). Saved: the row re-rendered resolved to the new food (tag « Estimé par l’IA », « Confiance faible »), `check`, announce « Aliment créé : {food}. », focus on the row’s quantity input. Failure: slot of the row shows `meal_text.error.<code>`, the row unchanged, button re-enabled.
  7. Remember (only when `corrections` offers something and the row is included): one native checkbox « Retenir pour la prochaine fois », checked by default, 48 px target, under it each correction as a muted line saying exactly what will be stored: `remember_alias` « « bolo » désignera Bolognaise maison. », `remember_portion` « « tranche » vaudra 30 g pour Pain complet. », or `remember_portion_rewrite` « « bol » passera de 200 g à 250 g pour Lentilles vertes, cuites. » (the past entries keep their grams, D-122: line `meal_text.remember_past`« Les entrées passées ne changent pas. » shown only on a rewrite). Unchecking keeps the commit, drops the memory.
  8. Parts: an item resolved by its `parts` (dish unknown) renders a `div.draft-row__dish` header, not a fieldset of its own: the dish text as legend of an enclosing `fieldset`, muted `meal_text.dish_unknown` « Ce plat n’est pas dans votre référence : ses ingrédients sont proposés ligne par ligne. » and `meal_text.parts_hint` « Quantités estimées par l’IA, à vérifier. », then each part as a nested row (same row component, key `i.j`, grams always `check` or worse; no estimate button needed beyond unresolved). The dish itself has « Choisir un aliment » to replace its parts by one food/recipe (`hx-get` re-renders the whole item). The commit form refuses a dish with its parts (`dish_and_parts`) so the UI never offers both: choosing a food for the dish unchecks and hides the parts.
- **Commit bar** (`div.commit-bar`): « Total des lignes ajoutées » (`partiel` under it as N3 when an included row lacks a value), the primary `button--confirm` « Ajouter au journal » full width. Phone: `position: sticky; bottom: 0` with a `--color-surface` background and top border so total and button stay in the thumb zone over a long draft (CSS only; the `fieldset` rows scroll under it; focus is never hidden: `scroll-padding-bottom` set on `html` for the bar height). Desktop: in the flow after the rows. The total sits in `#brouillon-total`, replaced out of band by every row response.
- **Commit**: success `HX-Redirect: /nutrition/{date}#repas-{meal}`; the day view then shows the entries (no further announcement needed beyond the page load). Refusal `200`: the form re-rendered with the message on the offending row (`catalog.error.*`) or, for `nothing_to_commit` / `dish_and_parts`, in the slot; focus on the first row with a message, else the slot; every pick kept (the choices are form values).
- **Discard**: `Supprimer ce texte` as a `button` (`hx-delete`), with the L2 in-place confirmation (it replaces its action block, « Annuler » has focus): « Supprimer ce texte ? Les aliments déjà ajoutés restent dans le journal. » + `button--danger` « Supprimer le texte ». Confirmed: `HX-Redirect: /repas-texte`.
- **States**: all rows ok; mixed; every row unresolved (commit refuses with `nothing_to_commit` until one is resolved and included); zero items (below); a row whose food was archived since the parse (re-render shows `unresolved`, reason `no_food`); request failure on a row or on commit: slot « Non enregistré, réessayer » (D-053), values kept; unknown id 404.
- **Zero item** (`parsed`, no items): `p` « Aucun aliment repéré dans ce texte. », the text, and two actions: primary « Réessayer » (reprocess) and link « Écrire un autre texte ».

### Failed and pending (`meal_text_failed.html`, same URL)

- `failed`: h1 « L’analyse a échoué », `div.notice[role="alert"]` with `meal_text.error.<error_code>` (French sentence per code, never the upstream message), « Votre texte » block (the raw text is kept and visible), primary `button` « Réessayer » (`hx-post …/analyse`, long timeout, `hx-disabled-elt`, same loading text as capture, then `HX-Redirect` to the same URL), link « Écrire un autre texte » (to `/repas-texte?date=&repas=`), « Supprimer ce texte ». An `ai_config` / `ai_auth` message ends with « Vérifiez le réglage. » so the user knows retrying will not help; the button stays (no hidden logic).
- `pending`: h1 « Analyse non terminée », `p` « Le résultat n’est pas encore arrivé. Rechargez la page dans un instant ou réessayez. », the same block and buttons. The page does not poll (no script, D-086).
- Request failure on « Réessayer »: slot « Non enregistré, réessayer », button re-enabled; reloading shows the stored outcome.

### Committed (`meal_text_committed.html`)

h1 « Repas ajouté », `p` « 2 éléments ajoutés le 16 décembre 2026, Déjeuner. » (`meal_text.committed_text`: the entries written, on the day and meal of the commit, D-169), the raw text, primary link « Voir la journée » (`/nutrition/{date}#repas-{meal}`), « Supprimer ce texte » as above. Read-only: no reprocess (the service refuses).

### Style (`pages/meal_text.css`; tokens only)

`.draft-row` (fieldset reset, `--space-4` padding, 1 px `--color-border`, `--radius-md`; `--check` 4 px left border accent; `--unresolved` 4 px left border in `--color-text`; `min-width: 0`; legend as block, wraps), `.draft-row__change`, `.draft-row__results`, `.draft-row__dish` (nested rows indented `--space-4` with a 2 px `--color-divider` left border, as `.nutrient--sub`), `.commit-bar` (sticky below 64rem, flex column: total then button; from 64rem static), `.loading` (hidden; `.htmx-request .loading, .loading.htmx-request { display: block }`; pulse disabled under `prefers-reduced-motion`), `.row--raw` (grid line 1 text | tag), `.when`, `.notice` (reuse if it exists in L2 components). Everything else reuses `.input`, `.chips`, `.rows`, `.row__pick`, `.tag`, `.stepper`, `.button`, `.button--confirm`, `.button--danger`, `.form-status`, `.empty`, `.food-form`. Light and dark by tokens. Checked at 360 and 1280 px, light and dark, with a 10-row draft and a 200-character item name: no horizontal scroll, targets ≥ 48 px (checkbox rows, summaries, chips, steppers 56 px), focus ring visible, the sticky bar never covers the focused field.

### Keyboard and focus order

Capture: skip link, header, textarea, date, meal chips, « Analyser le texte », the recent rows. Draft: skip link, header, « Changer le jour ou le repas », then per row: include checkbox, portion chips, grams stepper `−` / input / `+`, « Changer d’aliment » (opens: alternatives, search, results), « Estimer avec l’IA », remember checkbox; then « Ajouter au journal », « Supprimer ce texte ». After a row re-render focus returns to the control used (the stepper button, the chip, or the row’s change summary after a pick); after an estimate form opens focus goes to its name field; after save to the row’s quantity; after a commit refusal to the first row with a message. Escape closes nothing (native elements only).

## Deviations from this design (as implemented)

- **Commit body**: `json-enc` does not nest, so the commit form posts flat fields (per-key names) alongside the nested `items` the service reads; unknown or duplicate keys are refused as `invalid_choice`.
- **No `service.row()`**: the row route recomputes the draft (`draft(choices=…)`) and renders one row from it.
- **Manual rows**: a row counts as manual (for `remember` corrections) only when its values differ from the automatic ones.
- **Capture form**: `hx-disabled-elt` is limited to the buttons, not the textarea (a disabled field is not sent).
- **Speed**: `domain/search` gains `prepare` / `Prepared` (candidates normalised once); the draft median is about 220 ms at CIQUAL size.
- **Shared helpers**: `domain/meal_text.retry_request` (extraction and estimate retries) and `domain/food_log.readable_quantity`.
- **Names**: exceptions end in `Error` (`AnswerError`, `MealTextError`, `EntriesRefusedError`, `LlmError`).
- **Revision**: `0007_raw_input` (down `0006`), renumbered after N4 merged; head pins and migration tests follow.

### Notes for the architect and developer

- Row responses must also return `#brouillon-total` out of band, so the route builds it from the whole form (`hx-include="closest form"` sends every row’s choices) through `draft(choices=…)`; `row()` alone is enough for the fragment.
- The commit body is nested (`items: [...]`); check that the vendored `json-enc` produces it from the field names, else name the inputs with the convention the existing nested forms use (the exercise/template forms already post lists).
- Strings and states are in `docs/ui-spec.md` « A1 — Strings »; `web` audits require each `hx-*` request to have a status slot in scope.
