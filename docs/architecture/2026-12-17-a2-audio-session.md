# A2 — aiport connection settings, grouped navigation (A2a) and session from an audio dictation (A2b) (design note)

Status: APPROVED FOR AUTONOMOUS MODE. Release 2.1.0 (2.0.0 stays frozen). Every scope item is a user decision of 2026-12-17 (listed below); the design keeps every CLAUDE.md invariant as written (no exception to invariant 11, no new runtime dependency). New decisions D-200 to D-212 (written in `docs/decisions.md`, section « Release 2.1.0 »); D-220 to D-225 settle in A2b what this note left open or changed (include model, paired-only large upload, STT status table, plain inputs in the draft, catalog read, prompt clarifications). Superseded in part, explicitly: D-086 (« in 2.0 only text meal parsing », settings list), the brief's 2.x classification of voice session input, D-161 (YAML-only aiport settings, visibility), D-070 / D-074 / D-154 / D-166 and the N3 header (navigation). No released data format changes meaning: the export gains one table and nullable columns (`format_version` stays 2, default to confirm). No data is at risk: writes go through existing services, one transaction per commit; the audio is never stored.

**User decisions (2026-12-17)**, recorded in D-200 (1), D-209 (2, 3), D-207 (4), D-201 / D-202 / D-204 (5), D-212 (6):
1. Session from audio = release 2.1.0, milestone A2 (here A2b); 2.0.0 frozen.
2. The result is a draft to review then commit (as A1).
3. The LLM picks exercises only from the user's catalog; unmatched items are flagged; the user picks an existing exercise or ignores the line; no exercise creation.
4. The audio is not stored; only the transcript, the prompt version and the model / STT versions, for reprocessing (= re-run the LLM on the stored transcript).
5. A UI for the aiport connection with full editing (URL, LLM alias, STT profile, timeouts, API key), stored in the database, over the YAML section. The key travels in clear on the LAN (HTTP, D-013): accepted risk.
6. The navigation is grouped into submenus: training (« Entraînement »), « Nutrition », « Réglages ».

**Milestone split** (both in 2.1.0, A2a first; A2b depends on it):
- **A2a — aiport connection page and grouped navigation**: `aiport_connection` table (revision `0009`), live `AiGateway` (adapters rebuilt on save), `/reglages/aiport` with « Tester la connexion », STT profile and language fields (stored and probed, not yet used), navigation submenus. Shippable alone: A1 uses the page at once.
- **A2b — session from an audio dictation**: STT port and adapter, base64 JSON upload, `raw_input` generalised (revision `0010`), prompt `session-v1`, draft, commit into a closed session.

**Defaults to confirm** (reversible; recorded « default, to confirm » in the decisions named):
1. A stored connection replaces the YAML section as a whole; only the key falls back to the `.env` key named by the YAML section when the stored key is empty and the stored URL has the same origin (scheme, host, port) as the file's URL; otherwise AI stays off and the test reports the key as required (D-201, D-219, `domain/ai_connection.usable_key`).
2. Changing the URL's host (scheme, host or port) requires typing the key again, so a stored key is never sent to a new host (D-202).
3. « Tester la connexion » makes three calls: `GET /api/models` (alias granted), one minimal `POST /api/runs` (« Reply with OK. », a few tokens, paid), `GET /api/stt/profiles` (profile granted, limits); no audio test (D-204).
4. Audio at most 20 MiB (about 40 min of Voice Memos), transcript at most 30 000 characters; STT timeout default 180 s (10–900); language default `fr` (D-205, D-206).
5. Time defaults of a dictated session: date said, else the recording day; start said, else recording time minus the said duration (today), else the recording time (today), else 12:00 (another day); end = start + said duration, else end = start (E1 then counts 180 s per set, D-172) (D-210).
6. Every set of a dictated session gets `completed_at` = the session's `ended_at` (order within the session by id) (D-210).
7. A committed dictated session is closed at once; it is corrected through the L5 closed-session paths (D-210).
8. Export keeps `format_version` 2 (additive change) and leaves out the API key; snapshots (backups) contain the key, like the `.env` beside them (D-202).
9. Navigation labels and order: top level « Historique », « Progression », « Objectifs », « Corps », then three `<details>` groups « Entraînement », « Nutrition », « Réglages », one open at a time (`name` attribute) (D-212).

## Context

Request (A2b): the user drives home from the gym, dictates in French what they did (iPhone Voice Memos, `.m4a`), uploads the file from Safari; Upkeep transcribes it through aiport STT, sends the transcript and the catalog to the aiport LLM, validates the JSON answer with its own model (one retry), shows a draft, and commits a real session. Request (A2a): edit the aiport connection in the app, test it, and see the features appear without a restart; regroup the navigation.

Current state (head `0008`, release 2.0.0):
- A1 pipeline: `raw_input` (kind `text`, subject `meal`, `text` NOT NULL, status machine, `parse_json`), `services/llm.LlmPort` / `LlmError` (eight codes), `services/aiport.AiportClient` (`POST /api/runs`, the only httpx importer), `domain/meal_text` (strict models, fence stripping, `retry_request`, prompt SHA pin), `services/meal_text` (`_ask`: one retry; `_parse`: transaction, call, transaction; `reprocess`, `discard`, `recent`), `web/routes/meal_text` (404 when `app.state.llm` is None; htmx timeout `(2 × timeout + 10) s`).
- `storage/raw_inputs.get` / `recent` do not filter by subject (they must once sessions share the table).
- Settings: `config.AiportSettings(base_url, model, api_key, timeout_seconds)` from the YAML `aiport:` section and the `.env`; `cli.serve` builds `AiportClient` once and passes `create_app(..., llm=)`; `meal_text_enabled` is a template global set at start.
- Sessions: `storage/sessions.insert_session` always inserts `open` (partial unique index `uq_session_one_open`), `close_session`, `insert_session_exercise`, `insert_set`, `insert_set_values`, `upsert_settings`; `domain/sessions.set_draft(category, fields, raw_type, raw_values)` and `setting_draft` validate display texts; `raw_texts` turns canonical values into input texts; `services/sessions.exercise_fields(connection, exercise_id)` gives the fields; `session.notes` and `session_exercise.notes` exist; `session.source` is the E1 energy provenance (only with `measured_kcal`), so no provenance column fits a session.
- Security: `web/security.SecurityMiddleware` refuses any non-JSON non-GET body (415) and bodies above 64 KiB (413), buffering the body before device authentication.
- Navigation: tracking list (Historique, Progression, Nutrition, Objectifs, Corps) and a « Catalogue » list (exercises, variables, templates, foods, recipes) shown as a `<details>` below 40rem; Réglages, plans and exclusions are not in it (D-070, D-154).

### The aiport STT contract v1 (read from the aiport repository, 2026-12-17)

Sources: `aiport/src/aiport/domain/stt.py`, `api/stt.py`, `api/schemas/stt.py`, `api/schemas/catalog.py`, `docs/decisions.md` D-150 to D-152, `api/CLAUDE.md`.
- `POST {base_url}/api/stt/transcriptions`, `multipart/form-data`, `Authorization: Bearer <key>` (checked before the body is read). Fields: exactly one `file` part (its `Content-Type` is the media type; none or `application/octet-stream` → aiport sniffs), `profile` (alias pattern `^[a-z0-9][a-z0-9._-]{0,63}$`), optional `language` (Whisper code, `fr`). An unknown field is 422.
- Media types accepted by default: `audio/flac`, `audio/mpeg`, `audio/mp4`, `audio/ogg`, `audio/wav`, `audio/webm`; aliases normalised: `audio/x-m4a`, `audio/m4a` → `audio/mp4`, `audio/mp3` → `audio/mpeg`, `audio/x-wav`, `audio/wave` → `audio/wav`, `audio/x-flac` → `audio/flac`.
- Limits (configuration, read by `GET /api/stt/profiles`): `max_file_bytes` default 25 MiB (ceiling 100 MiB), `max_audio_seconds` (local profiles), `timeout_seconds`, `media_types`.
- `200` `SttTranscription`: `contract_version: 1`, `id`, `profile`, `engine` (`faster-whisper@<v>/<model>` or `openai:<model>`), `language`, `text` (trimmed; empty for silence, not an error), `usage`, `created_at`. Header `X-AIport-STT-Contract: 1` on every answer, errors included.
- Errors (`ErrorResponse {code, message, details?}`): 401 `unauthorized`; 403 `stt_profile_not_allowed`; 404 `stt_profile_not_found`; 413 `stt_file_too_large`, `payload_too_large`; 415 `stt_unsupported_file` (reasons `media_type`, `content_mismatch`, `unreadable`); 422 `validation_error`; 429 `provider_rate_limited`, `provider_quota_exceeded`; 502 `provider_*`; 503 `stt_engine_unavailable`, `provider_unavailable`; 504 `stt_timeout`, `provider_timeout`.
- Cheap checks a key can make: `GET /api/models` (`CatalogResponse.models[].alias`: the aliases the caller is granted) and `GET /api/stt/profiles` (`contract_version`, `limits`, granted `profiles[].profile`). There is no free LLM check beyond the grant list.

## Chosen design

### Part A2a — aiport connection and navigation

#### A.1 Stored connection, precedence, secret (D-201, D-202)

Revision `0009_aiport_connection.py` (down `0008`), root table, Postgres-compatible:

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | Integer PK | | |
| `user_id` | Integer | no | unique (one connection per user) |
| `enabled` | Boolean | no | `false` turns AI off without losing the values |
| `base_url` | Text | no | D-161 rules |
| `model` | Text | no | aiport alias pattern |
| `timeout_seconds` | Integer | no | `CHECK BETWEEN 5 AND 300` |
| `stt_profile` | Text | yes | alias pattern; null = no audio feature |
| `stt_language` | Text | no | `CHECK` 2–3 lower-case letters, default `fr` |
| `stt_timeout_seconds` | Integer | no | `CHECK BETWEEN 10 AND 900`, default 180 |
| `api_key` | Text | yes | the secret; null = fall back to the `.env` key (below) |
| `api_key_set_at` | Text | yes | UTC; shown as « Clé enregistrée le … » |
| `updated_at` | Text | no | UTC |

- The YAML `aiport:` section gains the optional keys `stt_profile`, `stt_language` (default `fr`, 2–3 letters), `stt_timeout_seconds` (10–900, default 180); `AiConnection` carries them (`Settings.aiport` is `AiConnection | None`; `config.AiportSettings` is removed). The D-161 rule « section present without its key in the `.env` is a `ConfigError` » is kept: the file stays self-consistent.
- **Precedence** (pure, `domain/ai_connection.effective(file, stored) -> AiConnection | None`): a stored row replaces the YAML section as a whole (default to confirm); `enabled = false` → None; the stored `api_key` null → the YAML section's key only when the stored URL has the file URL's origin (`usable_key`, D-219), else None (no key, no AI). No row → the YAML section as in 2.0. Neither → None.
- `domain/ai_connection.AiConnection(base_url, model, timeout_seconds, api_key, stt_profile, stt_language, stt_timeout_seconds)` (frozen dataclass, `api_key` `repr=False`; `audio_enabled` = `stt_profile is not None`). `connection_draft(raw…, *, current, file)` validates the form with the D-161 rules moved here (`base_url_problem`, `alias_problem`, ranges) so `config.py` and the page share one implementation (`config.py` calls them: invariant 2).
- **Secret**: `api_key` is in `storage/export.SECRET_COLUMNS` (never exported, JSON or CSV); snapshots and restores carry it (same host as the `.env`; accepted, default to confirm); it is never logged, never in a `repr`, never rendered: the page shows « Clé enregistrée » / « Clé du fichier .env » / « Aucune clé » and the last four characters at most. An empty key field keeps the current key; « Supprimer la clé » (a checkbox `remove_key`) clears the stored one. A changed scheme, host or port refuses an empty key field (`key_required_for_new_host`, default to confirm), for saving and for testing. The app never writes `config.yaml` or `.env`.
- **Accepted risk** (user decision): the key typed in the page crosses the LAN in clear (no HTTPS, D-013), like every other request.

#### A.2 Live gateway (D-203)

`services/ai_connection.py` (new):
- `AiClients(llm: LlmPort, stt: SpeechPort | None, connection: AiConnection)`.
- `AiGateway(engine, file_connection: AiConnection | None, factory=default_factory)`: `clients(user_id) -> AiClients | None` (cached per user; built by `factory(connection)` from `effective(file, stored)`), `reload(user_id)` (drops the cache; called after a save or a reset). One server process (single uvicorn worker, D-051), so an in-process cache is enough; no CLI command edits the row.
- `default_factory` builds `services/aiport.AiportClient` and, when `stt_profile` is set, `AiportSttClient` (A2b; in A2a `stt` is None).
- `load(engine, user_id)`, `save(engine, user_id, form, now)` (one transaction; `CatalogError` on refusal), `reset(engine, user_id)` (deletes the row: back to the file; a setting, not history), `view(engine, user_id) -> ConnectionView` (values, source `database` / `file` / `none`, key state, never the key).
- `cli.serve` passes `AiGateway(engine, file_connection=<from Settings.aiport>)` to `create_app(..., ai=)`; `create_app(..., llm=)` is replaced by `ai: AiGateway | StaticGateway`; tests pass `tests/support/fake_llm.StaticGateway(llm=FakeLlm(), stt=FakeSpeech())`. `web/` still never builds an adapter.
- Visibility is computed per request: a router dependency `web/ai.require_llm` / `require_audio` returns the clients or raises 404 (A1 routes keep « absent, not hidden »); the template global `meal_text_enabled` becomes `ai_features(request)` → `AiFeatures(text_meal, audio_session)`, read by the day view, home and navigation. The htmx timeouts read the effective connection.

#### A.3 Page and probe (D-204)

`web/routes/settings.py` (extended), French paths:

| Method, path | Function | Body / answer |
|---|---|---|
| `GET /reglages/aiport` | `aiport_page` | the form prefilled from the effective values (source shown: « Réglé dans l'application » / « Depuis le fichier de réglages » / « Non configuré »), key state, « Tester la connexion », « Revenir au fichier de réglages » when a row exists |
| `PATCH /reglages/aiport` | `save_aiport` | `{"enabled": true, "base_url": "…", "model": "fast", "timeout_seconds": "60", "stt_profile": "dictation", "stt_language": "fr", "stt_timeout_seconds": "180", "api_key": "", "remove_key": false}` → saved form `200` (status slot « Enregistré »), gateway reloaded, navigation out of band; refusal `200` with messages (D-050) |
| `POST /reglages/aiport/test` | `test_aiport` | the same body (unsaved values; empty key = the current key under the host rule) → the result fragment; writes nothing |
| `DELETE /reglages/aiport` | `reset_aiport` | after the L2 in-place confirmation → `HX-Redirect: /reglages/aiport` |

- Probe `services/aiport.AiportProbe(connection, transport=)` → `ProbeReport(checks)` with three `ProbeCheck(name, ok, code, detail)`: `models` (`GET /api/models`: the alias is in `models[].alias`, else `alias_not_granted`), `run` (`POST /api/runs` with « Reply with OK. »: any `200` is ok; it costs a few tokens, default to confirm), `stt` (only with a profile: `GET /api/stt/profiles`, header `X-AIport-STT-Contract` = 1 else `ai_contract`, the profile in `profiles[].profile` else `profile_not_granted`; the detail shows `limits.max_file_bytes` and the media types). Failures map through the shared error table (§B.2). The test button carries the long htmx timeout.
- « Réglages » (`/reglages`) gains a section linking to the page.

#### A.4 Navigation (D-212)

- Top level stays: « Historique », « Progression », « Objectifs », « Corps » (daily destinations, one tap).
- Three native `<details class="site-nav__group" name="site-nav">` groups (exclusive without script; Safari 17.2+, older browsers simply allow several open):
  - « Entraînement »: Exercices `/exercices`, Variables `/variables`, Séances types `/seances-types`, Dicter une séance `/seance-audio` (only when `audio_session`, A2b).
  - « Nutrition »: Journée `/nutrition`, Aliments `/aliments`, Recettes `/recettes`, Plans `/plans`, Exclusions `/exclusions`, Décrire un repas `/repas-texte` (only when `text_meal`).
  - « Réglages »: Profil et calcul `/reglages`, Données `/reglages#donnees` (the page section, never the export URL: D-074 kept), Connexion aiport `/reglages/aiport`.
- `aria-current="page"` on the current link; the group holding it gets a visible marker class on its `summary` (not colour alone). No script, no inline style; phone header height and the open/closed behaviour on each width are the ui-designer's (`docs/ui-spec.md`, replacing « N3 — Header »).
- `section` values: new `plans`, `exclusions`, `settings`, `aiport`, `audio_session`, `meal_text`.

### Part A2b — session from an audio dictation

#### B.1 Settings and visibility (D-205)

The audio feature exists when the effective connection has an `stt_profile` (`AiClients.stt` not None); text meal parsing needs only the LLM. Without STT: every `/seance-audio…` route 404, no entry point.

#### B.2 STT port and adapter, one error table (D-205, D-211)

**`services/speech.py`** (new, the port; no I/O): `Transcript(text, profile, engine, language, transcription_id)`; `class SpeechPort(Protocol)`: `profile: str`, `transcribe(audio: bytes, media_type: str, language: str | None) -> Transcript` (raises `LlmError`).

**`services/llm.LlmError`** becomes the error of every aiport call (name kept: no churn in A1). `LLM_ERROR_CODES` gains `ai_audio_too_large` (413), `ai_audio_unsupported` (415), `ai_contract` (STT contract header missing or not 1).

**`services/aiport.py`** (extended): one private `_Gateway` helper holds what the three callers share (URL join, Bearer headers, `httpx.Timeout`, transport, the status table, `_upstream_code`, the one log line); `AiportClient` (unchanged behaviour), `AiportSttClient(base_url, profile, language, timeout_seconds, api_key, *, transport=)` and `AiportProbe` use it. Status table of the LLM client and the probe (the STT call has its own: 413 `ai_audio_too_large`, 415 `ai_audio_unsupported`, 422 `ai_audio_unreadable`, D-222):

| aiport answer | code |
|---|---|
| transport error / timeout, 504 | `ai_unreachable` / `ai_timeout` |
| 401 | `ai_auth` |
| 403, 404, 422 | `ai_config` |
| 413 | `ai_audio_too_large` |
| 415 | `ai_audio_unsupported` |
| 429 | `ai_busy` |
| 502, 503 | `ai_unavailable` |
| 400 | `ai_refused` |
| anything else, non-JSON error body | `ai_failed` |

`AiportSttClient.transcribe` sends exactly `POST {base_url}/api/stt/transcriptions` with `files={"file": ("audio", data, media_type)}` and `data={"profile": …, "language": …}`, headers `Authorization`, `Accept: application/json`; checks `X-AIport-STT-Contract: 1` (else `ai_contract`); reads a private tolerant model (`contract_version`, `id`, `profile`, `engine`, `language`, `text`; `extra="ignore"`). httpx builds the multipart body: no new dependency. Never retries.

#### B.3 Upload: base64 inside JSON (D-206)

The upload stays JSON (invariant 11 unchanged; D-034's « a file upload later gets its own documented exception » is not used): a multipart POST is a CORS « simple » request a cross-site page can send without preflight, while a JSON POST needs one, which this server never answers; and multipart would need `python-multipart`.
- First-party script `static/js/audio-upload.js` (no French, no rule): on `change` of `input[type=file][data-audio-upload]` it reads the file (`FileReader.readAsDataURL`), keeps the base64 part and the file's type in memory, and on `htmx:configRequest` of its form adds `audio_base64` and `media_type` to the JSON parameters (json-enc). The `<input type=file accept="audio/*,.m4a">` has no `name` (never sent itself). Size above the cap is refused in the browser too (message from a `data-` attribute), the server stays the authority.
- `SecurityMiddleware` gains `BODY_LIMITS = {("POST", "/seance-audio"): AUDIO_BODY_MAX_BYTES}` (exact method and path; base64 of 20 MiB plus 64 KiB of fields, about 27 MiB); everything else keeps 64 KiB; `Content-Type` must still be JSON, origin checks unchanged; for that path a missing `Content-Length` is refused (413) so the cap is known before buffering. The large cap applies only to a paired device (`services/devices.is_paired`, read only, checked after the Host, Origin and media type checks) and one large upload runs at a time (`429 busy`); otherwise the 64 KiB cap holds (D-221).
- `domain/audio.py` (new, pure): `AUDIO_MAX_BYTES = 20 MiB`, `AUDIO_MEDIA_TYPES` (aiport's six types and their aliases, `application/octet-stream`, empty), `audio_upload(raw_base64, raw_media_type) -> AudioUpload(data, media_type)` (`base64.b64decode(validate=True)`; refusals `audio_required`, `audio_unreadable`, `audio_too_large`, `audio_unsupported` as `CatalogError`). The bytes live in memory only and are dropped after the STT call: never written to disk, never logged.

#### B.4 Data: `raw_input` generalised (revision `0010_raw_input_audio.py`, down `0009`; D-207)

Batch alter (SQLite table rebuild; literal lists):
- `kind` `CHECK IN ('text', 'voice')`; `subject` `CHECK IN ('meal', 'session')` (`vocabulary.RAW_INPUT_KINDS`, `RAW_INPUT_SUBJECTS`).
- New nullable columns: `stt_profile`, `stt_engine` (aiport `engine`), `stt_id` (aiport transcription id), `language` (as answered), `committed_session_id` (FK `session.id`).
- New checks: `ck_raw_input_voice` (`kind <> 'voice' OR (stt_profile IS NOT NULL AND stt_engine IS NOT NULL)`); `ck_raw_input_session_link` (`committed_session_id IS NULL OR subject = 'session'`); `ck_raw_input_session_committed` (`subject <> 'session' OR status <> 'committed' OR committed_session_id IS NOT NULL`).
- For `subject = 'session'`: `text` = the transcript (1–30 000 characters, domain rule), `local_date` = the recording's local date (D-065; the reference for « hier »), `meal` null, `prompt_version` `session-v1`, `model`, `run_id`, `parse_json` = the validated `SessionDictation`.
- An STT failure, an empty transcript or a refused upload stores **nothing** (no audio kept, so nothing to reprocess; the user uploads again). A stored row always has its transcript; LLM failures are stored `failed` and reprocessable as in A1.
- `storage/raw_inputs`: `insert_voice_session(...)`, `get(connection, user_id, raw_id, subject)` and `recent(connection, user_id, subject, limit)` (subject now required: the A1 lists show meals only), `mark_committed_session(raw_id, session_id, committed_at)`, `by_session(session_id)` (the provenance reader).
- **Provenance** (D-085): no column on `session` (its `source` is E1's energy source); the link `raw_input.committed_session_id` tells that a session came from a dictation; the closed session page shows a « Dictée » tag linking to `/seance-audio/{id}` (read through `by_session`).

#### B.5 Shared AI pipeline (invariant 2; D-211)

Generalised, not copied:
- `domain/llm_answers.py` (new; moved out of `domain/meal_text`, behaviour unchanged): `Strict` (base model `extra="forbid"`, frozen, strings stripped), `AnswerError(problem)`, `schema_text(model)` (sorted keys), `read_answer(model, output)` (one fence stripped, strict whole-text JSON, at most three errors in 500 characters), `retry_request(messages, bad_output, problem)`. `domain/meal_text` imports them; `meal-v1`'s pinned SHA must not change (test).
- `services/raw_inputs.py` (new; moved out of `services/meal_text`): `ask(llm, messages, read) -> Asked(value, model, run_id)` (one retry on an invalid or truncated answer, then `RawInputError("invalid_answer")`), `parse(engine, llm, raw_id, messages, read, now)` (the guarded outcome write), `live(connection, user_id, raw_id, subject)`, `reprocess(engine, llm, user_id, raw_id, subject, messages_of, read, prompt_version, now)`, `discard(...)`. `services/meal_text` keeps its public API as thin calls.
- Readable AI errors move to `ai.error.<code>` keys (`meal_text.error.*` renamed in `fr.json`, A1 templates updated); `Display.ai_error` is the one mapper.

#### B.6 Answer schema (`domain/session_dictation.py`, new, pure; D-208)

```python
class DictatedValue(Strict):
    key: str  # a variable key of the chosen exercise (1–60)
    value: StrictInt | StrictBool | StrictStr  # int canonical / scaled; enum key or text (<= 200); bool


class DictatedSet(Strict):
    type: Literal["warmup", "work", "rm_test"] | None  # null reads "work"
    reps: int | None  # 0..1 000
    weight_g: int | None  # 0..1 000 000
    duration_s: int | None  # 0..86 400
    distance_m: int | None  # 0..1 000 000
    measures: list[DictatedValue]  # 0..20, scope "set" variables


class DictatedExercise(Strict):
    order: int  # 0..79, position in the report across both lists
    exercise: str  # ^e[0-9]{1,12}$, a catalog key
    said: str  # 1..200, the words used
    settings: list[DictatedValue]  # 0..20, scope "setting" variables
    sets: list[DictatedSet]  # 0..50, in order
    notes: str | None  # <= 1 000


class UnmatchedItem(Strict):
    order: int
    said: str  # 1..200
    sets: list[DictatedSet]  # 0..50, core fields only (measures empty)


class SessionDictation(Strict):
    date: str | None  # YYYY-MM-DD
    start_time: str | None  # HH:MM, 24 h
    duration_s: int | None  # 60..43 200
    location: Literal["gym", "home"] | None
    exercises: list[DictatedExercise]  # with unmatched: at most 40 items
    unmatched: list[UnmatchedItem]
    notes: str | None  # <= 2 000
```

Model validators: `date` a real calendar date, `start_time` a real time, unmatched sets without measures, total items ≤ 40. Not checked here (needs the catalog): keys, scopes, kinds, enum keys (§B.8).

`PROMPT_VERSION = "session-v1"`. `extraction_messages(prompt_text, catalog, transcript, recorded_at_local)` → `[system, user]`; `read_dictation(output)` = `read_answer(SessionDictation, …)`; `retry_messages` through `retry_request`. A test pins the SHA-256 of the rendered system prompt (prompt file + generated schema).

**Prompt resource and invariant 12.** The prompt is English, but it must quote French dictation phrases. It lives in a package data file `src/upkeep/prompts/session-v1.txt` (not code, not user-facing), read once by `services/session_dictation` through `importlib.resources` and passed to the domain builder, which substitutes `{schema}`. The French-in-code audit keeps covering `.py` files and templates; the prompt directory is listed as its one data exception (D-208).

**Catalog given to the LLM** (built by `domain/session_dictation.catalog_json(exercises)` from the existing exercise readers, one query per exercise, measured 23 ms for 150 exercises: D-224, not a dedicated `prompt_catalog` read): exercise key `e<id>` (a string, so it is never confused with a number), name, aliases, category, `core` (the core quantities the exercise records, as answer field names `reps`, `weight_g`, `duration_s`, `distance_m`), `variables` (key = `variable.code`, label, kind = variable type, `scale` for decimals, scope, live enum values `{key, label}`, unit text when set). Sorted by name; archived exercises and retired enum keys never appear.

#### B.7 The prompt `session-v1` (full text of `src/upkeep/prompts/session-v1.txt`)

System message (`{schema}` replaced by `schema_text(SessionDictation)`):

```text
You turn a spoken workout report, transcribed from French audio, into one JSON object that a training log imports without any human rewriting.

The user recorded the report right after training, often while driving. The transcript comes from speech recognition: punctuation may be missing or wrong, there are filler words ("alors", "euh", "ensuite"), repetitions, self-corrections ("80, non 75"), numbers written in words or in digits, and misheard exercise names. Extract only what the user actually said, map it to the user's catalog, and convert every quantity to the integer units below.

ANSWER FORMAT
- Reply with exactly one JSON object and nothing else: no prose, no explanation, no Markdown code fence.
- The object must validate against this JSON Schema. Additional properties are forbidden at every level:
{schema}
- Every field of the schema is present. Use null for a value that was not said, and [] for an empty list.
- Never invent, estimate, average, round or "complete" a value. A missing value is better than a guessed one.

THE CATALOG
The user message gives the catalog as JSON. Each exercise has:
- "key" (for example "e12"), "name", "aliases" and "category" (strength, kettlebell, bodyweight, cardio or intervals);
- "core": the core quantities this exercise records, among "reps", "weight_g", "duration_s", "distance_m";
- "variables": the other fields, each with "key", "label", "kind", "scope" and, depending on the kind, "scale", "unit" or "values".
  - scope "set": a measure that can change on every set; it goes in that set's "measures".
  - scope "setting": an equipment setting fixed for the exercise during the session (seat height, incline, band, resistance level); it goes in the exercise's "settings", once.
  - kind "int": a whole number. "decimal": an integer equal to the spoken number multiplied by 10 to the power "scale" (7,5 with scale 1 is 75; 2,25 with scale 2 is 225). "weight": grams. "duration": seconds. "distance": metres. "enum": exactly one of the listed "values" keys, never the label and never a new key. "bool": true or false. "text": a short string with the user's words.

CHOOSING EXERCISES
- Choose an exercise only from the catalog, by its "key". Match the words said against "name" and "aliases", ignoring accents, case, singular or plural, word order, articles and obvious recognition errors ("développer couché" means "Développé couché").
- If no catalog exercise fits, or if two fit equally well, do not choose: put the item in "unmatched" with the words said. Never drop an exercise the user says they did.
- Never write an exercise key, variable key or enum key that is not in the catalog.
- Give a core quantity or a variable only if the chosen exercise lists it. A value said for a field the exercise does not have goes, as said, into that exercise's "notes".
- Anything that is not an exercise (how the user felt, sleep, pain, the weather) goes into the session "notes".

UNITS (integers only)
- weight_g, in grams: "80 kilos", "80 kg", "à 80" on a loaded exercise → 80000. "62,5", "62 kilos 5", "62 et demi" → 62500. "kettlebell de 24", "une 24" → 24000. "au poids du corps", "sans charge", "à vide" → null, never 0. Added load on a bodyweight exercise ("tractions lestées avec 10 kilos") → 10000 when the exercise records weight_g. Pounds are not used: a weight without a unit is in kilograms.
- duration_s, in seconds: "45 secondes" → 45; "5 minutes" → 300; "1 minute 30", "une minute trente" → 90; "2 minutes et demie" → 150; "1 h 05", "une heure cinq" → 3900; "une heure et demie" → 5400.
- distance_m, in metres: "400 mètres" → 400; "2 km", "deux kilomètres" → 2000; "2,5 km", "deux kilomètres et demi" → 2500; "un kilomètre et demi" → 1500.
- French decimals use a comma: "7,5" is seven and a half. "et demi" adds half of the unit just said.

SETS
- "sets" lists every set in the order done, one object per set; repeat identical sets.
  "3 séries de 10 à 80 kilos" → three sets, each reps 10 and weight_g 80000.
  "4x8 à 60", "4 fois 8 à 60", "quatre séries de huit à soixante" → four sets, each reps 8 and weight_g 60000.
  "3 séries de 10, 8 et 6 à 80" → three sets with reps 10, 8, 6, each weight_g 80000.
  "trois séries de 12 à 20, 22 et 24 kilos" → reps 12 each, weight_g 20000, 22000, 24000.
- A later detail changes only the set it names: "4 séries de 8 à 60, la dernière à 7" → sets 1 to 3 reps 8, set 4 reps 7, all weight_g 60000. "dernière série à 65" changes the weight of the last set. "la deuxième à 6" changes set 2.
- A self-correction replaces the value it corrects: "à 80, non à 75" → 75000.
- A cardio effort done once is one set: "5 minutes de rameur" → duration_s 300. "2 km en 10 minutes" → distance_m 2000 and duration_s 600. "20 minutes de vélo résistance 8" → duration_s 1200, and the resistance as a setting or a measure according to its scope.
- Intervals: each round is one set; "8 fois 30 secondes" → eight sets of duration_s 30.
- "type": "warmup" only when the user says it was a warm-up ("échauffement", "série d'échauffement", "pour m'échauffer"); "rm_test" only when they say they tested a maximum ("test de 1RM", "j'ai testé mon max") and only for category "strength"; otherwise "work". "type" may be null when you cannot tell; it is then read as "work".
- "said": the exact words of the transcript that name the exercise, copied as spoken (for example "développer couché", "presse à cuisses"), not the catalog name. The user reads it beside your answer to check the match.
- In "unmatched", "measures" is always [] in every set: put the core quantities (reps, weight_g, duration_s, distance_m) that were said, and leave anything else out.
- An exercise named without any set detail ("j'ai fait du gainage") has "sets": [].
- Two separate mentions of the same exercise stay two items, in order.

SESSION FIELDS
- "date": the training day as YYYY-MM-DD, only if the user says when it took place. Resolve relative words against the recording date in the user message: "aujourd'hui", "ce matin", "ce midi", "ce soir" → the recording date; "hier" → the day before; "avant-hier" → two days before; a weekday ("lundi") → the most recent such day not after the recording date. Never a date after the recording date. Not said → null.
- "start_time": the local start time as HH:MM on 24 hours, only if a time is said: "à 18 h", "18 heures" → "18:00"; "vers 7 h 30", "sept heures et demie" → "07:30"; "à midi" → "12:00". "Ce matin" alone gives no time → null.
- "duration_s": the whole session's length, only if said: "j'ai fait une heure" → 3600; "de 18 h à 19 h 15" → start_time "18:00" and duration_s 4500. Between 60 and 43200, else null.
- "location": "gym" when the user says they were at the gym ("à la salle", "au club"), "home" when at home ("à la maison", "chez moi"), otherwise null.
- "notes": a short French summary of what the user said that fits no field, in their words; null when there is nothing.

ORDER
- "order" numbers every item of "exercises" and "unmatched" together, from 0, in the order the user said them, so the log can show them in that order.

EXAMPLE (catalog, then transcript, then the expected answer)
Catalog: {"exercises": [
 {"key": "e1", "name": "Développé couché", "aliases": ["DC", "bench"], "category": "strength", "core": ["reps", "weight_g"], "variables": [{"key": "rpe", "label": "RPE", "kind": "decimal", "scale": 1, "scope": "set"}]},
 {"key": "e2", "name": "Rameur", "aliases": [], "category": "cardio", "core": ["duration_s", "distance_m"], "variables": [{"key": "resistance", "label": "Résistance", "kind": "int", "scope": "setting"}]},
 {"key": "e3", "name": "Swing kettlebell", "aliases": ["swing"], "category": "kettlebell", "core": ["reps", "weight_g"], "variables": []},
 {"key": "e4", "name": "Tractions", "aliases": [], "category": "bodyweight", "core": ["reps", "weight_g"], "variables": []}]}
Recording date: 2026-12-17 (Thursday), local time 19:40
Transcript: alors aujourd'hui à la salle vers 18h pendant une heure dix euh échauffement 5 minutes de rameur résistance 6 ensuite développer couché une série d'échauffement de 10 à 40 kilos puis 4x8 à 70 la dernière à 7 RPE 8 et demi ensuite tractions 3 séries de 6 au poids du corps après presse à cuisses 3 séries de 12 à 120 kilos et pour finir swing kettlebell de 24 3 fois 15 bonne séance un peu fatigué
Answer:
{"date": "2026-12-17", "start_time": "18:00", "duration_s": 4200, "location": "gym",
 "exercises": [
  {"order": 0, "exercise": "e2", "said": "rameur", "settings": [{"key": "resistance", "value": 6}], "sets": [{"type": "warmup", "reps": null, "weight_g": null, "duration_s": 300, "distance_m": null, "measures": []}], "notes": null},
  {"order": 1, "exercise": "e1", "said": "développer couché", "settings": [], "sets": [
   {"type": "warmup", "reps": 10, "weight_g": 40000, "duration_s": null, "distance_m": null, "measures": []},
   {"type": "work", "reps": 8, "weight_g": 70000, "duration_s": null, "distance_m": null, "measures": []},
   {"type": "work", "reps": 8, "weight_g": 70000, "duration_s": null, "distance_m": null, "measures": []},
   {"type": "work", "reps": 8, "weight_g": 70000, "duration_s": null, "distance_m": null, "measures": []},
   {"type": "work", "reps": 7, "weight_g": 70000, "duration_s": null, "distance_m": null, "measures": [{"key": "rpe", "value": 85}]}], "notes": null},
  {"order": 2, "exercise": "e4", "said": "tractions", "settings": [], "sets": [
   {"type": "work", "reps": 6, "weight_g": null, "duration_s": null, "distance_m": null, "measures": []},
   {"type": "work", "reps": 6, "weight_g": null, "duration_s": null, "distance_m": null, "measures": []},
   {"type": "work", "reps": 6, "weight_g": null, "duration_s": null, "distance_m": null, "measures": []}], "notes": null},
  {"order": 4, "exercise": "e3", "said": "swing kettlebell", "settings": [], "sets": [
   {"type": "work", "reps": 15, "weight_g": 24000, "duration_s": null, "distance_m": null, "measures": []},
   {"type": "work", "reps": 15, "weight_g": 24000, "duration_s": null, "distance_m": null, "measures": []},
   {"type": "work", "reps": 15, "weight_g": 24000, "duration_s": null, "distance_m": null, "measures": []}], "notes": null}],
 "unmatched": [
  {"order": 3, "said": "presse à cuisses", "sets": [
   {"type": "work", "reps": 12, "weight_g": 120000, "duration_s": null, "distance_m": null, "measures": []},
   {"type": "work", "reps": 12, "weight_g": 120000, "duration_s": null, "distance_m": null, "measures": []},
   {"type": "work", "reps": 12, "weight_g": 120000, "duration_s": null, "distance_m": null, "measures": []}]}],
 "notes": "Bonne séance, un peu fatigué."}
The example catalog is not the user's: use only the catalog in the user message.
```

User message:

```text
Recording date: {YYYY-MM-DD} ({English weekday}), local time {HH:MM}
Catalog:
<<<
{catalog JSON}
>>>
Transcript:
<<<
{transcript}
>>>
```

Retry (shared `retry_request`): the two messages, the bad output as `assistant` (left out when blank), then « Your previous answer could not be used: {problem}. Reply again with only one JSON object that follows the schema. »

#### B.8 Resolution and draft (`domain/session_resolution.py`, new, pure; D-209)

Inputs: the `SessionDictation`, the catalog as `CatalogExercise(id, name, category, fields: tuple[SessionField, …], variable keys → (variable id, kind, scope, scale, live enum keys))` built from the same `prompt_catalog` read (live exercises only), the recording local datetime. Nothing stored; computed on every read (invariant 9).

Rows in report order (`order`, then list position), key `"i"` per item, `"i.j"` per set:
1. **Exercise**: `e<id>` of a live catalog exercise → matched; an unknown or archived key → the row becomes unmatched (reason `unknown_exercise`) keeping `said` and the core values of its sets. Unmatched rows have no exercise until the user picks one (search over `services/exercises.search_exercises`); the picked exercise's fields then receive the core values the row holds.
2. **Values**: a core value for a quantity the exercise does not record, a variable key not linked to it, a wrong scope (a measure given as setting is moved to its scope when the key is linked; otherwise dropped), a wrong JSON type for the kind, an enum key not live → dropped with reason `dropped_value` (shown: « valeur ignorée : {key} = {value} »). Never a silent drop.
3. **Set type**: null → `work`; not in `domain/sessions.set_types(category)` → `work` with reason `type_changed`.
4. **Plausibility** (`PLAUSIBLE` constants, flags only, the value kept): reps 1–200; weight 0,5–500 kg; a weight below 1 kg on an exercise of category strength or kettlebell → `unit_suspect` (kilograms given as grams); duration 5 s–6 h; distance 10 m–200 km; decimals within `units.MAX_VALUE`; text ≤ 200; more than 30 sets → `many_sets`.
5. **States**: `ok`; `check` (any flag, dropped value, an exercise with no set, or an item whose exercise matched only through a correction of the user); `unresolved` (unmatched without a pick: excluded and not committable until picked or left out).
6. **Session**: date said and not after the recording day, else the recording day (a future date → reason `date_ignored`); start / end by the defaults listed at the top (`session_times(dictation, recorded_local, tz)`); location said, else `domain/sessions.default_location(last session)`.
7. **Draft texts**: canonical values → `domain/sessions.raw_texts(fields, values)` so the inputs hold display texts that `set_draft` reads back unchanged (no second conversion).

#### B.9 Services (`services/session_dictation.py`, new; D-210, D-211)

A call to aiport never runs inside a transaction.
- `submit(engine, clients, user_id, upload: AudioUpload, now, tz) -> int`: `clients.stt.transcribe(...)` (an `LlmError` raises `SessionDictationError(code)`: nothing stored); empty transcript → `empty_transcript`; over 30 000 characters → `transcript_too_long`; transaction 1: read the catalog, insert the row `pending` (kind `voice`, subject `session`, transcript, recording local date, STT profile / engine / id / language, `session-v1`); `services/raw_inputs.parse(...)` with the catalog read in transaction 1 and the recording local time; returns the id.
- `reprocess(engine, clients, user_id, raw_id, now, tz)`: the shared reprocess with the **current** catalog and the stored recording date: the LLM only, never the STT.
- `recent(engine, user_id, limit=20)` (subject `session`), `discard`.
- `draft(engine, user_id, raw_id, tz, choices: Mapping[str, RowChoice] = {}) -> SessionDraftView`: one `db.read_transaction`: the row, the catalog, the last session's location; then `session_resolution`. `RowChoice` = the page's current picks (exercise id for a row, include flags, set texts) so a row re-render keeps them.
- `search(engine, user_id, raw_id, key, query)`: `services/exercises.search_exercises`.
- `commit(engine, user_id, raw_id, body: SessionCommitForm, now, tz) -> int` (the session id), **one transaction**:
  1. the row is live, subject `session`, `parsed` (`raw_input_committed`, `raw_input_not_parsed`);
  2. session fields: `catalog.date_input` (not after today), start time `HH:MM` (`bad_time`), duration minutes through `catalog.unit_input` (0–720), location through `choice_input` over `SESSION_LOCATIONS`, notes ≤ 2 000;
  3. per included row: a live exercise (`exercise_unavailable`), its fields through `services/sessions.exercise_fields`, every included set through `domain/sessions.set_draft(category, fields, type, texts)`, settings through `setting_draft`; at least one set in all (`nothing_to_commit`); refusals collected per key → `SessionDraftRefusedError(key, problems)` (a `CatalogError`), nothing written;
  4. `services/sessions.record_closed_session_in(connection, user_id, RecordedSession, tz)` (new, the one writer of a whole past session): `storage/sessions.insert_session(..., ended_at=, notes=)` (extended: with `ended_at` the row is inserted `closed`, so the one-open index never refuses it even while another session is open), `insert_session_exercise(..., notes=)` (extended), `insert_set` (`completed_at` = `ended_at`), `insert_set_values`, `upsert_settings`; no template; one write per fact;
  5. `storage/raw_inputs.mark_committed_session(raw_id, session_id, now)`.
  Answer: `HX-Redirect: /seances/{id}` (the closed session page, D-067 corrections available).

#### B.10 Web (`web/routes/session_dictation.py`, new; French paths; D-211)

Every route depends on `require_audio` (404 without STT). Writes are JSON (json-enc), refusals `200` (D-050).

| Method, path | Function | Body / answer |
|---|---|---|
| `GET /seance-audio` | `upload_page` | file input (`accept="audio/*,.m4a"`), hint on Voice Memos sharing, the recent dictations with statuses |
| `POST /seance-audio` | `submit` | `{"audio_base64": "…", "media_type": "audio/x-m4a"}` → `HX-Redirect: /seance-audio/{id}` (parsed or failed); refusal or STT failure → the form `200` with `catalog.error.<code>` / `ai.error.<code>` (nothing stored) |
| `GET /seance-audio/{id}` | `draft_page` | parsed: draft (transcript shown in full, session fields, rows); failed / pending: transcript, readable error, « Réessayer »; committed: summary and link to `/seances/{session_id}` |
| `POST /seance-audio/{id}/analyse` | `reprocess` | `{}` → `HX-Redirect` same page |
| `GET /seance-audio/{id}/lignes/{key}?exercice=` | `draft_row` | one row re-rendered from the form values (exercise pick changes its fields), no write |
| `GET /seance-audio/{id}/lignes/{key}/recherche?q=` | `search_row` | exercise results for that row |
| `POST /seance-audio/{id}/validation` | `commit` | flat json-enc fields (the A1 convention: `include_<key>`, `exercise_<key>`, `type_<key.j>`, `<field>_<key.j>`, `setting_<field>_<key>`, `notes_<key>`, plus `local_date`, `start_time`, `duration_min`, `location`, `notes`) → `HX-Redirect: /seances/{session_id}`; refusal → the draft `200` with the message on its row |
| `GET /seance-audio/{id}/suppression`, `DELETE /seance-audio/{id}` | `confirm_discard`, `discard` | L2 in-place confirmation → `HX-Redirect: /seance-audio` |

- `key` matches `^\d{1,2}(\.\d{1,2})?$`, else 404; ids through `forms.row_id`.
- Long htmx timeout: upload `(stt_timeout + 2 × timeout + 10) × 1 000` ms; reprocess `(2 × timeout + 10) × 1 000`; `hx-disabled-elt` on the button. If the browser gives up (phone locked in the car), the server finishes; the recent list shows the outcome on reload.
- Entry points (only with `audio_session`): « Dicter une séance » on the home page below the start / resume block, in the « Entraînement » group, and on `/historique`. The closed session page shows the « Dictée » tag (§B.4).
- Strings: `session_dictation.*`, `catalog.error.<code>` for `audio_required`, `audio_unreadable`, `audio_too_large`, `audio_unsupported`, `empty_transcript`, `transcript_too_long`, `exercise_unavailable`, `bad_time`, `nothing_to_commit`, `raw_input_committed`, `raw_input_not_parsed`; reasons `session_dictation.reason.<code>`; `ai.error.<code>` for every `LLM_ERROR_CODES` key and `invalid_answer`.

**Screens for the ui-designer**: the aiport page (A2a: form, key state, three-line test result, reset confirmation); the grouped header (A2a, phone and desktop, open states, current marker); upload (file pick, long-wait state, recent list); draft (transcript, session fields, rows by state with `check` and `unresolved` highlighted, « Vous avez dit : … » beside each row, per-set include and values, unmatched rows with « Choisir un exercice » search or « Ignorer », commit bar); failed / pending; committed; the « Dictée » tag; 360 and 1280 px, light and dark.

### Failure modes

| What fails | What the user sees | What is stored |
|---|---|---|
| Upload refused (no file, not base64, > 20 MiB, unsupported type) | the upload form with the message | nothing |
| STT fails (unreachable, timeout, 401, 403/404 profile, 413, 415, 5xx, bad contract header) | the upload form with `ai.error.<code>`, « Réessayez » | nothing (the audio is gone; upload again) |
| Silence / empty transcript | « Aucune parole reconnue dans cet enregistrement. » | nothing |
| LLM fails or two invalid answers | the dictation page, failed state, transcript visible, « Réessayer » | row `failed`, transcript kept |
| Server stopped mid-call | row « En cours », « Réessayer » | `pending` (after STT) or nothing (during STT) |
| Commit refused (archived exercise, invalid value, nothing included, future date) | the draft with messages on rows | nothing (one transaction) |
| Connection saved with a new host and no key | the form with `key_required_for_new_host` | nothing |
| Test fails | the three checks with their readable codes | nothing |
| No effective connection, or no STT profile | no entry points; routes 404 | — |

### Reused and new responsibilities

Reused: `domain/sessions.set_draft`, `setting_draft`, `raw_texts`, `set_types`, `default_location`, `local_start`; `services/sessions.exercise_fields`; `services/exercises.search_exercises`; `storage/sessions` writers (extended, not copied); `domain/catalog` input validators; `storage/db.read_transaction`; the A1 raw-input status machine and guarded outcome write (generalised into `services/raw_inputs`); `domain/meal_text` reading and retry (generalised into `domain/llm_answers`); `services/aiport` (extended); `storage/export.SECRET_COLUMNS`; `web/forms.row_id`, `_form_status.html`, the L2 confirmation, the A1 long-timeout and draft-row patterns.

New map rows (`docs/architecture.md`):

| Responsibility | Implementation |
|---|---|
| Effective aiport connection (file vs stored), connection form rules (URL, alias, ranges, key host rule) | `domain/ai_connection` (`effective`, `connection_draft`; `config.py` calls its rules) |
| Stored aiport connection queries | `storage/ai_connection` |
| Live AI clients per user, rebuilt on save; connection page operations | `services/ai_connection` (`AiGateway`, `save`, `reset`, `view`) |
| Connection check (models, minimal run, STT profiles) | `services/aiport.AiportProbe` |
| The speech-to-text port | `services/speech` (`SpeechPort`, `Transcript`) |
| The one STT HTTP call (`POST /api/stt/transcriptions`) | `services/aiport.AiportSttClient` |
| Strict answer models, fence stripping, JSON reading, retry request (every LLM answer) | `domain/llm_answers` |
| Ask with one retry, guarded outcome write, reprocess, discard of raw inputs (every subject) | `services/raw_inputs` |
| Audio upload rules (base64, size, media types) | `domain/audio` |
| Session dictation schema, catalog JSON, prompt assembly and version | `domain/session_dictation` (+ `prompts/session-v1.txt`) |
| Session dictation resolution (exercise, values, plausibility, states, times) | `domain/session_resolution` |
| Live catalog for a prompt (exercises, aliases, fields) | `storage/exercises.prompt_catalog` |
| Write a whole past (closed) session | `services/sessions.record_closed_session_in` |
| Session dictation operations | `services/session_dictation` |
| Session dictation routes; aiport page routes | `web/routes/session_dictation`; `web/routes/settings` |
| Per-request AI visibility | `web/ai` (`require_llm`, `require_audio`, `ai_features`) |
| Read an audio file into the JSON body | `static/js/audio-upload.js` |
| Readable AI error text | `web/display.Display.ai_error` (`ai.error.*`) |
| Fake STT and static gateway for tests | `tests/support/fake_llm.py` (`FakeSpeech`, `StaticGateway`) |

## Rejected options

- **Multipart upload with a security-middleware exception**: a multipart POST is a CORS « simple » request a cross-site page can send without preflight (only `SameSite=Strict` and the `Origin` check would stand), it needs `python-multipart` (a new runtime dependency) and Starlette spools large parts to the system temp folder (audio on disk). Base64 JSON costs a third more bytes on a LAN and one small first-party script, and keeps invariant 11 and the preflight defence.
- **A raw `application/octet-stream` body**: also an exception to invariant 11, and a script anyway.
- **Storing the audio** (or a temp copy for an STT retry): user decision 4.
- **A row before the STT call** (`text` nullable, status `transcribing`): a stored row with nothing to reprocess; the user must upload again anyway.
- **Asynchronous jobs and polling**: D-086 holds; one long htmx request and a server that finishes on its own are enough for one user.
- **Exercise creation from the draft**: user decision 3.
- **Integer exercise ids in the prompt**: easily confused with reps and loads; `e<id>` strings are unambiguous and validated against the catalog.
- **Exercise names as keys**: not stable across renames, and two names can normalise alike.
- **Letting the LLM convert to display units, or giving it display units**: invariant 7; the prompt asks for canonical integers and the domain flags `unit_suspect`.
- **Per-field merge of YAML and stored settings**: an effective value would come from two places with no single answer to « where is this set »; the key fallback is the one exception, because the `.env` is the 2.0 way to hold it.
- **The key in `app_setting`**: a key/value row would be exported (the export excludes columns, not rows).
- **Encrypting the key at rest**: the encryption key would sit beside the database; no real protection, more code. Export exclusion is the real boundary.
- **Writing `config.yaml` or `.env` from the app**: invariant 4 spirit and D-044 (the file is the operator's); the database is the app's.
- **No paid call in the test**: the grant list alone does not prove the provider answers; one tiny run is the cheapest proof (default to confirm).
- **A JavaScript dropdown menu**: native `<details>` needs no script and works on Safari; the `name` attribute gives exclusivity.
- **Copying A1's `_ask` / `_parse` / `read_extraction` for sessions**: invariant 2; generalised instead.
- **`session.source = 'dictation'`**: that column is E1's energy source, tied to `measured_kcal` by a `CHECK`.
- **Committing as an open session**: would collide with an open session (one-open index) and with the logging page.

## Impacts

- **Decisions** D-200 to D-212 and D-220 to D-225 (`docs/decisions.md`, « Release 2.1.0 »). Superseded in part: D-086, D-161, D-070, D-074 (nav part), D-154 (« no new header link »), D-166 (« no navigation item »), the N3 header layout. Refined: D-034 (the upload stays JSON), D-047 (one route's body cap), D-085 (provenance by link), D-160 (raw input kinds, subjects, columns), D-162 (shared error table, STT adapter), D-163 (shared reading), D-190 (export unchanged in version, one secret column more).
- **Brief**: a short `docs/release-2.1.0-brief.md` (scope = this note, the six user decisions, out of scope unchanged otherwise: photo, OCR, meal generation, adaptive TDEE stay 2.x); `CLAUDE.md` « What this is » and « Out of scope » lines updated for 2.1.0 (voice input for sessions is in; voice for meals stays out).
- **Roadmap**: a « Release 2.1.0 » section with A2a and A2b and their « Done when » (from the test plan below), then R2.1 (CHANGELOG, WebKit run, version 2.1.0).
- **Migrations**: `0009_aiport_connection.py` (A2a), `0010_raw_input_audio.py` (A2b, batch rebuild of `raw_input`; downgrade refuses while a `voice` or `session` row exists, else drops the columns and restores the checks). Head pins move.
- **Export / restore**: `aiport_connection` exported without `api_key`; new `raw_input` columns exported; `tests/support/populated.py` gains a connection row (key set) and a committed voice session row (D-191: every exported column non-null once).
- **Config**: `config.example.yaml` documents the three new optional keys; `.env.example` unchanged.
- **Dependencies**: none.
- **Docs**: `docs/architecture.md` (flows « AI connection », « Session dictation », map rows, configuration paragraph with the precedence), package `CLAUDE.md`s, `docs/ui-spec.md` (ui-designer: header, aiport page, dictation pages), `docs/progress.md` (2.1.0 table, user validations), `CHANGELOG.md` « Unreleased (2.1.0) ».
- **Layering**: no new package; `domain/` imports Pydantic; httpx stays in `services/aiport` only (test); `src/upkeep/prompts/` is package data (hatch includes it).
- **Compatibility**: with neither YAML section nor stored row, every page renders as in 2.0 apart from the navigation; with only the YAML section, A1 behaves as in 2.0.

## Test plan

**A2a « Done when »**:
- Saving URL, alias, timeout and key in `/reglages/aiport` makes « Décrire en texte » appear without a restart; disabling hides it and `/repas-texte` answers 404 (`tests/integration/test_ai_connection_routes.py`, `StaticGateway` factory recording rebuilds).
- Only YAML: the page shows its values as « Depuis le fichier de réglages »; a stored row wins over YAML; a stored row without a key uses the YAML `.env` key; reset returns to YAML (`tests/unit/test_ai_connection.py` for `effective` over every combination).
- The key is never in a response body, a log record, a `repr`, the JSON or CSV export; an empty key field keeps it; « Supprimer la clé » clears it; a new host with an empty key is refused (save and test).
- « Tester la connexion » shows three results; each aiport status maps to its code (`tests/unit/test_aiport_probe.py`, `httpx.MockTransport`).
- Every D-161 rule is refused in the form as in the YAML (one rule set, parametrised over both); unknown fields 422; non-JSON 415.
- Navigation: three groups with the listed links, `aria-current` and the group marker on every page section, A1 / A2b links only when enabled; no inline script or style; e2e at 360 and 1280 px, light and dark, header height on the phone within the ui-spec budget; keyboard and screen-reader names of the `summary`s.
- Migration `0009`: upgrade from 2.0 head equals `create_all`; down and up; each `CHECK` refuses its case.

**A2b « Done when »**:
- With `FakeSpeech` (fixed transcript, the example of §B.7) and `FakeLlm` (the example answer), uploading a base64 m4a gives a draft with four matched rows and one unmatched « presse à cuisses »; picking « Presse à cuisses » for it and committing writes one closed session with five exercises, 17 sets in canonical units (40 000 g, 70 000 g, RPE 85 stored as scaled integer, resistance 6 as a setting, 300 s), date 2026-12-17 18:00, ended 19:10, location gym, notes; the session page shows the « Dictée » tag; ⭐ and volume compute on the new sets (`tests/integration/test_a2_done_when.py`).
- Ignoring the unmatched row commits without it; leaving it unresolved and included is refused.
- An invalid JSON answer triggers one retry then `invalid_answer`; reprocess re-runs the LLM only (`FakeSpeech` called once in total) with the current catalog.
- STT failure codes (each status of the table, wrong contract header, empty text) store nothing and show the readable error.
- Values outside the catalog (unknown key, unlinked variable, retired enum key, weight on a reps-only exercise, `rm_test` on cardio) are dropped or changed with a visible reason, never silently (`tests/unit/test_session_resolution.py`); `unit_suspect` on 80 g for a strength exercise.
- The audio is never written: the upload test runs under the isolation guard with a check that no file is created under the data folder or the temp folder during submit.
- Without an STT profile: every `/seance-audio…` route 404, no entry point (home, history, navigation byte-identical to A2a).
- A `live` test (`tests/live/test_aiport_live.py`, extended, `@pytest.mark.live`, `external_network`): reads `UPKEEP_LIVE_AIPORT_STT_PROFILE` and an audio path `UPKEEP_LIVE_AUDIO_FILE` (the user's own recording, never committed) from the user's shell only, transcribes it, runs `session-v1` against a test catalog, and asserts `read_dictation` accepts the answer (one retry allowed). Skipped when the variables are absent. The e2e and integration tests use a tiny generated WAV under `tests/fixtures/audio/` (silence; the fake STT supplies the transcript). *(user validation)* Dictate a real session on the iPhone, upload, commit.

**Other tests**:
- `tests/unit/test_session_dictation.py`: schema accepts the example, refuses extra keys, bad dates and times, measures on unmatched sets, more than 40 items, bool given for an int (`StrictInt`); `catalog_json` (sorted, archived and retired left out, `e<id>` keys, decimal scale); the rendered prompt contains the schema; pinned SHA-256 of `session-v1`; user message (recording date, weekday in English, delimiters).
- `tests/unit/test_session_resolution.py`: each value rule, each plausibility bound, states, ordering by `order` with ties, `session_times` (every default case, future date ignored, time zone change days), `raw_texts` round trip through `set_draft` for every kind.
- `tests/unit/test_llm_answers.py` (moved A1 cases) and `test_meal_text.py` unchanged results; `meal-v1` SHA unchanged.
- `tests/unit/test_audio.py`: base64 valid / invalid / padded, size bounds, media type aliases.
- `tests/unit/test_aiport_client.py` (extended): the exact STT request (multipart parts `file`, `profile`, `language`; no other field), the status table, the contract header, key absent from logs and reprs.
- `tests/unit/test_security.py`: the upload path accepts 27 MiB JSON with `Content-Length`, refuses without it or above the cap, refuses multipart (415) and other methods on that path; every other path keeps 64 KiB.
- `tests/integration/test_sessions_service.py`: `record_closed_session_in` with another session open; `insert_session(ended_at=)` closed; `insert_session_exercise(notes=)`.
- `tests/integration/test_raw_inputs.py`: A1 lists show meals only; voice rows and their checks.
- `tests/integration/test_migrations.py`: `0010` up and down (refused with voice rows), each new `CHECK`.
- `tests/integration/test_session_dictation_performance.py` (`timing`): a catalog of 150 exercises with 3 variables each and a parse of 20 exercises × 5 sets: median of 30 `GET /seance-audio/{id}` under 1 s, and a row re-render under 200 ms.
- `tests/e2e/test_session_dictation.py` (Chromium, WebKit when installed; the live server with `StaticGateway`): pick a file (Playwright `set_input_files` with a small fixture), wait for the draft, pick an exercise for the unmatched row, commit, land on the session; 360 and 1280 px, light and dark; no horizontal scroll; targets ≥ 48 px; no external resource; the long-timeout attribute on upload and reprocess.
- The web audits (status slot per `hx-*`, strings from `fr.json`, no inline script or style; the French-in-code audit with the `prompts/` exception) cover the new files.

## Commit plan

A2a (footer `Milestone: A2a`): 1. `docs(docs): add the A2 design note and decisions D-200 to D-212`; 2. `refactor(domain): share aiport connection rules between config and the app`; 3. `feat(storage): add the aiport_connection table (revision 0009)`; 4. `feat(services): add the live AI gateway and the connection probe`; 5. `feat(web): edit and test the aiport connection in « Réglages »`; 6. `feat(web): group the navigation into submenus`; 7. `docs(docs): close milestone A2a`.

A2b (footer `Milestone: A2b`): 1. `refactor(domain): share LLM answer reading and the raw input pipeline`; 2. `feat(services): add the speech-to-text port and aiport adapter`; 3. `feat(storage): generalise raw_input for voice sessions (revision 0010)`; 4. `feat(domain): add session dictation schema, prompt and resolution`; 5. `feat(training): record a session from an audio dictation`; 6. `docs(docs): close milestone A2b`.

## UI design

Designer: ui-designer, 2026-12-17. Nothing here contradicts the approved note: no new dependency, token, colour or breakpoint (`40rem`, `64rem` kept); A2a adds no script and no inline style. Binding text of the A2a screens and every key: `docs/ui-spec.md`, « A2a ». A2b is binding in §UI.B and `docs/ui-spec.md`, « A2b ». French texts only in `fr.json`.

### UI.A — A2a

#### UI.A.1 Task and decision

- **Aiport page.** Task: make AI work (or stop it) and know that it works. Decisions: save or not; test or not; go back to the file. Information needed: where the values come from, whether a key exists (never its value), what each of the three checks says. Order of the page follows the task: origin, the values, the key, save; then test; then the rare « retour au fichier ».
- **Navigation.** Task: reach any page in two taps from any page without a crowded phone header. Decision: which group, which page. Daily destinations stay one tap (Historique, Progression, Objectifs, Corps); the rest is behind three group names.

#### UI.A.2 Navigation layout (D-212; supersedes L5 / N3 header)

```
360 px, groups closed (145 px)         360 px, « Nutrition » open (overlay, no layout shift)
+------------------------------+       +------------------------------+
| Upkeep                       | 48    | Upkeep                       |
| Historique Progression       | 48    | Historique Progression       |
|  Objectifs Corps  (one line) |       |  Objectifs Corps             |
| Entraînement⌄ Nutrition⌄     | 48    | Entraînement⌄ Nutrition⌃ ... |
|   Réglages⌄  (one line)      |       | +--------------------------+ |
+------------------------------+       | | Journée                  | | 48 each
| main                         |       | | Aliments                 | |
                                       | | Recettes                 | |
1280 px (one row, 56 px)               | | Plans                    | |
+--------------------------------------| | Exclusions               | |
| Upkeep   Historique Progression      | | Décrire un repas         | |
|  Objectifs Corps   Entraînement⌄     | +--------------------------+ |
|  Nutrition⌄  Réglages⌄               +------------------------------+
+---------------------------------------
```

- `_nav.html`: one `<nav>`; `ul.site-nav__list.site-nav__list--tracking` with four links; then `ul.site-nav__list.site-nav__groups` of three `<li>`, each `<details class="site-nav__group" name="site-nav">` with `<summary class="site-nav__link">` and `<ul class="site-nav__panel">` of `<a class="site-nav__link">`. The two copies of the catalog list and `.site-nav__more` disappear: one markup at every width (less CSS, no duplicate tab stops).
- **Panel is an overlay** (`position: absolute`, `z-index: 10`, surface background, 1 px `--color-border`, `--radius-md`, padding `--space-2`), so opening never moves the page or changes the 145 px header budget. Phone: anchored to `.site-nav` (`position: relative`), `left: 0; right: 0` (full width, 48 px rows). From 40rem: anchored to its `<details>` (`position: relative`), `left: 0; min-width: 16rem`; the last group opens `right: 0` so it never leaves the screen.
- **Closed by default on every page**, even in the group holding the current page (an overlay open on load would hide the page). The current group is marked on the `summary`: `aria-current="true"`, accent text and the 3 px accent bottom bar of a current link (never colour alone); the current link inside has `aria-current="page"` and the same marker. Exclusive opening by `name` (Safari 17.2+; older engines may show several, harmless). No script: a group closes by its `summary` again; leaving to a link reloads the page, which closes it.
- Chevron: `summary::after`, a 0.5rem border chevron rotated 45° (180° when open): no text node, nothing for a screen reader to read; `summary::marker` and `::-webkit-details-marker` hidden (`list-style: none`).
- Fit at 360 px: top line 80 + 95 + 80 + 48 + 3 × 8 = 327 of 328 px; groups line 125 + 92 + 88 + 2 × 8 = 321 of 328 px. Both are nominal one-liners at the system font; `flex-wrap: wrap` with `gap: 0 var(--space-2)` lets a wider font take a second line, never a horizontal scroll (accepted worst case 193 px, to measure in the browser check; if either line wraps with the iPhone system font at default size, the developer reports it rather than shrinking text).
- Contents and order (links absent when the feature is off, not hidden): « Entraînement » Exercices, Variables, Séances types, Dicter une séance (A2b); « Nutrition » Journée, Aliments, Recettes, Plans, Exclusions, Décrire un repas; « Réglages » Profil et calcul, Données, Connexion aiport. `section` → current: history, progress, goals, body at top level; exercises, variables, templates, audio_session → Entraînement; nutrition, foods, recipes, plans, exclusions, meal_text → Nutrition; settings, aiport → Réglages. « Données » (`/reglages#donnees`) is never marked current (the same page as « Profil et calcul », which is).
- Tab order: skip link, brand, Historique, Progression, Objectifs, Corps, the three `summary` (Enter or Space opens; the links of an open group follow their `summary` in the tab order), main. Each `summary` is a native disclosure: its accessible name is its text, its state « expanded / collapsed » comes from `<details>`.
- Removed keys: `nav.catalog`, `nav.nutrition` (the top-level « Nutrition » link becomes « Journée » inside the group; the group name is the new `nav.group_nutrition`).

#### UI.A.3 Aiport page layout (`GET /reglages/aiport`)

```
360 px                                   1280 px (column max 40rem, left aligned)
+------------------------------+         +------------------------------------------+
| Connexion à aiport           | h1      | Connexion à aiport                       |
| intro (muted)                |         | intro                                    |
| Origine : [Réglé dans l’app] |         | Origine : [Réglé dans l’application]     |
| [status slot]                |         | [status slot]                            |
| [x] Utiliser aiport          | 48      | [x] Utiliser aiport                      |
|   hint                       |         |   hint                                   |
| Adresse d’aiport             |         | Adresse d’aiport                         |
| [http://192.168.1.20:8080 ]  |         | [ ...................................... ]|
| Alias du modèle de langage   |         | Alias du modèle de langage               |
| [fast                      ] |         | [fast]                                   |
| Délai d’attente (secondes)   |         | Délai d’attente du modèle (secondes)     |
| [60]                         |         | [60]                                     |
| Reconnaissance vocale        | legend  | Reconnaissance vocale                    |
| Profil  [dictation]  facult. |         | Profil  [dictation]  facultatif          |
| Langue  [fr]                 |         | Langue [fr]    Délai [180]                |
| Délai   [180]                |         | Clé d’accès                              |
| Clé d’accès                  | legend  | Clé enregistrée le 17/12/2026, se        |
| Clé enregistrée le 17/12/…,  |         | terminant par 1a2b.                      |
| se terminant par 1a2b.       |         | La clé voyage en clair … (muted)         |
| La clé voyage en clair …     |         | Clé d’API [•••••••••••••••••••]          |
| Clé d’API [•••••••••••••••]  |         |   hint                                   |
|   hint                       |         | [ ] Supprimer la clé enregistrée         |
| [ ] Supprimer la clé enreg.  | 48      | [ Enregistrer ]                          |
| [      Enregistrer       ]   | primary | ---------------------------------------- |
+------------------------------+         | Tester la connexion                      |
| Tester la connexion          | h2      | hint (paid call)                         |
| hint                         |         | [ Tester la connexion ]                  |
| [  Tester la connexion   ]   | second. | Résultat du test                         |
| Résultat du test             |         |  ✔ Modèle autorisé       Réussi          |
|  ✔ Modèle autorisé  Réussi   |         |     L’alias « fast » est autorisé …      |
|  ✖ Réponse du modèle  Échec  |         |  ✖ Réponse du modèle     Échec           |
|     message                  |         |     message                              |
+------------------------------+         |  – Reconnaissance vocale  Non configurée |
| Revenir au fichier de        |         | ---------------------------------------- |
| réglages (only if a stored   |         | [ Revenir au fichier de réglages ]       |
| row exists)                  |         +------------------------------------------+
+------------------------------+
```

- Template `settings_aiport.html` (page: h1, intro, the form fragment, the test block, the reset block), `settings_aiport_form.html` (swappable fragment: slot, origin, fields, key, save), `settings_aiport_test.html` (result fragment), `settings_aiport_reset.html` (in-place confirmation, `?annuler=1` answers the button block). One column, `max-width: var(--text-max)` at every width (no two-column layout: a form and its test belong together). `pages/aiport.css` (new, tokens only): `.aiport-origin`, `.checks`, `.check`.
- Reuses: `.form`, `.field`, `.input`, `.field__hint`, `.field__error`, `.field__optional`, `.choice`, `fieldset.choices`, `.tag`, `.section`, `.form-status`, `.actions`, `.button--primary`, `.button--danger`, `.confirm`, `.inline-link`, `_form_status.html`, `_fields.html` macros, `oob_announce`, the A1 `.loading` text under `.htmx-request`.
- **Origin line**: « Origine des valeurs : » then a `.tag` « Réglé dans l’application » / « Depuis le fichier de réglages » / « Non configuré », then one muted sentence (see strings).
- **Fields** (order = importance; every field has a visible `<label>`, hint tied by `aria-describedby`, error by `aria-describedby` and `aria-invalid`):
  - `enabled`: one `.choice` checkbox « Utiliser aiport ».
  - `base_url`: `type="url"`, `inputmode="url"`, `autocomplete="off"`, `autocapitalize="off"`, `spellcheck="false"`, `required`.
  - `model`: `type="text"`, same attributes, `required`.
  - `timeout_seconds`: `type="number"`, `inputmode="numeric"`, `min=5 max=300`, tabular, width `8rem`.
  - `<fieldset>` « Reconnaissance vocale » (legend `.field__label`, muted intro): `stt_profile` (text, facultatif), `stt_language` (text, `maxlength=3`, `pattern="[a-z]{2,3}"`, width `6rem`), `stt_timeout_seconds` (number 10–900). Stored and probed now, used from A2b.
  - `<fieldset>` « Clé d’accès »: key state sentence (`<p>`, not a field), the clear-text warning (`.field__hint`), then `api_key`: `type="password"`, `autocomplete="new-password"`, `autocapitalize="off"`, `spellcheck="false"`, never a `value`, never `required`; hint « Laissez vide pour garder la clé actuelle… »; then, only when a stored key exists, the `.choice` checkbox `remove_key`. Native validation is a convenience only; the server is the authority and answers `200` with messages (D-050).
- **Key states** (a sentence, always one of three, from the effective connection): stored → « Clé enregistrée le {date}, se terminant par {tail}. » ; file → « Clé du fichier .env, se terminant par {tail}. » ; none → « Aucune clé : les fonctions d’IA sont absentes. » `{tail}` is the last four characters at most; fewer characters than eight are not shown at all (« Clé enregistrée le {date}. »), so a short key is never half revealed. After a save the field is empty again.
- **Save**: button « Enregistrer » (`hx-patch`, `hx-target` the form, `hx-swap="outerHTML"`, `hx-disabled-elt` on the form's buttons), no save-on-change (a secret and a host change must be deliberate). Success: the fragment returns with slot « Connexion enregistrée. » (`kind="ok"`, announced in `#annonce`), focus stays on « Enregistrer » (`id="aiport-enregistrer"`, `autofocus` in the fragment). With `enabled` unchecked the slot says « Connexion enregistrée. Les fonctions d’IA sont désactivées. ». The navigation is swapped out of band so the new links appear at once. Refusal: `200`, messages under the fields, slot empty, focus on the first invalid field (`autofocus`), plus a summary line in `#annonce`: « Des champs sont à corriger. » Request failure: D-053 (« Non enregistré, réessayer », values kept, focus on the first field).
- **Test block** (`section.section#aiport-test-zone`, `data-request-scope`, own slot first): h2 « Tester la connexion », hint, button « Tester la connexion » (`type="button"`, `hx-post="/reglages/aiport/test"`, `hx-include="#aiport-formulaire"`, `hx-target="#aiport-test-result"`, `hx-swap="innerHTML"`, `hx-disabled-elt="this"`, long `hx-request` timeout from the last saved timeouts: (3 × timeout + 10) s). `#aiport-test-result` is `role="status"` `aria-live="polite"` and empty until a result; while a test runs the `.loading` text shows under `.htmx-request`; a new request empties the old result (`htmx:beforeRequest`, as the slot).
- **Result fragment** (`<h3>` « Résultat du test », a `.checks` list of three `<li class="check">`): each = glyph (`aria-hidden`: ✔ ✖ –) + name (weight 600) + status tag **in words** (« Réussi », « Échec », « Non configurée ») + one message line (muted; danger text for a failure). A failing check never hides the next ones: the three always show, in order Modèle autorisé, Réponse du modèle, Reconnaissance vocale. The first line above the list states what was tested: « Résultat avec les valeurs saisies, non enregistrées. » Focus does not move (the live region reads it; the user is on the button). `#annonce` receives « Test terminé : {ok} réussi(s) sur {total}. ». Refused form values → the result area holds one line « {champ} : {message} » (no field-level swap; keeps the fragment simple), no call is made.
- **Reset** (rare; shown only when a stored row exists; `section.section` with its own slot): button « Revenir au fichier de réglages » (secondary, `hx-get` the confirmation, `hx-target` its own block, `hx-swap="outerHTML"`); the L2 in-place confirmation « Revenir au fichier de réglages ? » / « Les valeurs saisies dans l’application, clé comprise, sont supprimées. Upkeep utilise de nouveau le fichier de réglages et son fichier .env. » / « Annuler » (`autofocus`) / « Revenir au fichier » (danger). Done: `HX-Redirect: /reglages/aiport?retabli=1`, page notice « Valeurs du fichier de réglages rétablies. » (the L5 success notice, `role="status"`).
- **Routes the design adds to the table of §A.3** (small, same conventions): `GET /reglages/aiport/reinitialisation` (`?annuler=1` answers the button block) for the reset confirmation; `?retabli=1` on the page. Nothing else changes in §A.3. json-enc sends an unchecked checkbox as absent: `enabled` and `remove_key` read through `forms.checked`.
- **`/reglages`** gains a fourth section, after « Données »: h2 « Connexion à aiport », one muted sentence, the origin tag, secondary link-button « Régler la connexion » → `/reglages/aiport`. The order of the page stays Profil, Formule, Données, then this one (a rare setting last).

#### UI.A.4 States

| Screen | Empty / first | Loading | Success | Refused | Error |
|---|---|---|---|---|---|
| Page | origin « Non configuré », defaults: enabled on, timeout 60, language `fr`, STT timeout 180, everything else empty, key state « Aucune clé… », no reset block | — | saved slot (`kind=ok`), nav out of band | messages under fields, `catalog.error.*` | D-053 slot |
| Test | no result region content | « Test en cours. Cela peut prendre jusqu’à une minute. » under `.htmx-request`, button disabled | three lines | one « {champ} : {message} » line | D-053 slot with its own `data-message` `aiport.test_failed` « Test impossible, réessayer » (nothing is saved by a test; same device as the search form) |
| Reset | block absent without a stored row | button disabled | redirect + notice | — | D-053 slot |

Check failure sentences come from `ai.error.<code>` (the existing eight codes) plus `aiport.test.alias_not_granted`, `aiport.test.profile_not_granted` and `ai.error.ai_contract` (« Cette version d’aiport n’offre pas la reconnaissance vocale attendue. »). The `ai.error.*` rename of §B.5 is done in **A2a** (the test needs it first); A1 templates are updated then, A2b adds its three codes.

#### UI.A.5 Keyboard, focus, accessibility

- Whole page reachable by keyboard; tab order: header (see UI.A.2), `enabled`, `base_url`, `model`, `timeout_seconds`, `stt_profile`, `stt_language`, `stt_timeout_seconds`, `api_key`, `remove_key`, « Enregistrer », « Tester la connexion », « Revenir au fichier de réglages ».
- Password field: the browser may offer to save it; `autocomplete="new-password"` limits that, and the field is never prefilled. `inputmode`, `autocapitalize`, `spellcheck` set so a URL or alias is not « corrected » by the phone.
- Contrast and targets follow the global rules (≥ 48 px targets, 8 px gaps, 3 px focus ring); status is never colour alone (words and glyph); dark mode by tokens only.
- Checked at 360 and 1280 px, light and dark: no horizontal scroll (long URLs wrap inside the input; the key tail and messages wrap with `overflow-wrap: anywhere`), the header budget of UI.A.2, groups open and closed.

#### UI.A.6 Exact strings

In `docs/ui-spec.md`, « A2a — Strings » (key and text, French). Style changes: `components.css` (`.site-nav__group`, `.site-nav__panel`, chevron, `[aria-current]` on `summary`; the `.site-nav__more` and `.site-nav__list--catalog` rules and the two-copies markup removed), `pages/aiport.css` (new). No token added.

### UI.A.7 — Follow-up (D-219): saved with AI left off

After a save, if the effective connection is still unusable because no key is available (stored key empty and the file's key not usable for this origin, `domain/ai_connection.usable_key`), the slot stays `kind="ok"` (the save worked) with the text `aiport.saved_no_key`: « Connexion enregistrée. Les fonctions d’IA restent désactivées tant qu’aucune clé n’est saisie. ». It replaces `aiport.saved` (and wins over `aiport.saved_off` only when `enabled` is on; with `enabled` off, `aiport.saved_off` stays). The key state sentence under it already reads « Aucune clé : … ». Focus and navigation unchanged (no AI links appear). One string, one condition computed by the service (`ConnectionView.key_state == "none"`), no new component.

### UI.B — A2b (binding; routes of §B.10)

Task: turn a dictation recorded in the car into a session with the fewest taps and nothing written before a check. Decisions the user makes: which file; for each unmatched line, which exercise or drop it; for each set, keep or drop it and fix a value; commit. Information needed to decide: what they said (beside each row), what the app understood (exercise, sets in display units), what is doubtful (reasons in words).

#### UI.B.1 Upload (`GET /seance-audio`; `session_dictation.html`, `session_dictation_recent.html`)

```
360 px                                  1280 px (column --text-max, left)
+------------------------------+        +----------------------------------------+
| Dicter une séance            |        | Dicter une séance                      |
| intro (muted)                |        | intro                                  |
| [slot: errors, nothing saved]|        | [slot]                                 |
| Fichier audio                |        | Fichier audio                          |
| [ Choisir un fichier ]       | 48     | [ Choisir un fichier ]  nom.m4a 3,2 Mo |
| hint Dictaphone, 20 Mo       |        | hint                                   |
| [ Analyser l’enregistrement ]| primary| [ Analyser l’enregistrement ]          |
|   (disabled until read)      |        | -------------------------------------- |
| ▓▓▓▓▓░░░░ progress           |        | Dictées récentes                       |
| status text (role=status)    |        |  17 déc. 19:40  À valider  3 exerc.    |
| ---------------------------- |        |  16 déc. 18:05  Échec                  |
| Dictées récentes             |        +----------------------------------------+
|  17 déc. · À valider · ...   |
+------------------------------+
```

- Form `#dictee-formulaire` (slot first, `hx-post="/seance-audio"`, `hx-ext="json-enc"`, long timeout `(stt_timeout + 2 × timeout + 10) × 1 000` ms, `hx-disabled-elt` on the button and the file input). The `<input type="file" accept="audio/*,.m4a" data-audio-upload>` has a visible `<label>`, no `name`, `aria-describedby` the hint and the field error; it uses the native control styled as the existing `.input` (48 px, no custom picker). After a pick the chosen name and size (from `data-` formatted by the script with `Intl.NumberFormat`, no words) sit in `<output class="audio-file" for="…">`.
- **Phases** (one `data-phase` attribute on the form, set by `audio-upload.js`; CSS never hides the button label, only the progress and the status line):
  1. `idle`: button disabled until a file is read (a disabled submit is a stated rule in the hint, not a trap: hint says what to do first).
  2. `read` (file reading, `FileReader` `progress`): `<progress id="dictee-progres" max="100" aria-label="…">` determinate; status text `data-text-read`.
  3. `ready`: progress hidden, button enabled.
  4. `send` (`htmx:xhr:progress` `loaded / total`): the same `<progress>` determinate; status `data-text-send`.
  5. `wait` (upload complete, `loaded == total`): `<progress>` without a `value` (indeterminate); status `data-text-wait` (the long text, with the screen-lock reassurance).
  6. back to `idle` on `htmx:responseError`, `htmx:sendError`, `htmx:timeout` or a `200` refusal (the form fragment is swapped; its `data-phase="idle"` and its slot hold the message). Success is an `HX-Redirect`.
  The three status texts and the over-size and unreadable messages are `data-*` attributes rendered from `fr.json`; the script only copies them into `<p id="dictee-etat" role="status" aria-live="polite">` (no French, no rule in the script, CSP-safe: no inline script or style, the progress value is set as a property). The `<progress>` carries the text in `aria-label` from `data-progress-label`.
- Size over 20 Mo is refused in the browser before reading: the same `catalog.error.audio_too_large` text (from `data-too-large`) goes into the field error, `aria-invalid`, focus stays on the input; the server stays the authority.
- Refusals (server, `200`): under the input (`catalog.error.audio_required`, `audio_unreadable`, `audio_too_large`, `audio_unsupported`). STT failure or silence: slot `kind="error"` with `ai.error.<code>` / `catalog.error.empty_transcript` then `session_dictation.nothing_saved` (« Rien n’a été enregistré : envoyez le fichier à nouveau. »); the file input is empty again (a file cannot be re-populated), focus on it. Request failure (D-053): « Non enregistré, réessayer », same.
- **Recent list** « Dictées récentes » (`ul.rows`, A1 pattern): each row a link to `/seance-audio/{id}`: « 17 déc. · 19:40 » (local recording time), status tag in words (En cours, À valider, Échec, Enregistrée), the first 80 characters of the transcript, « 5 exercices » when parsed. Empty: « Aucune dictée pour l’instant. ». Last 20.
- Tab order: header, file input, « Analyser l’enregistrement », the recent links.

#### UI.B.2 Draft (`GET /seance-audio/{id}`, parsed; `session_dictation_draft.html`, `session_dictation_row.html`, `session_dictation_set.html`)

```
360 px                                   1280 px (column --text-max; commit bar inline)
+--------------------------------+       +-----------------------------------------------+
| Vérifier la séance             |       | Vérifier la séance                            |
| intro (muted)                  |       | intro                                         |
| ▸ Votre dictée   (details)     |       | ▸ Votre dictée                                |
| -- Séance (fieldset) --------- |       | Séance                                        |
| Date    [17/12/2026]           |       |  Date [17/12/2026] Début [18:00] Durée [70]   |
| Début   [18:00]  Durée [70] min|       |  Lieu (Salle) (Maison)   Notes [...........]  |
| muted: Heure estimée…          |       | ┃ Vous avez dit : « rameur »                  |
| Lieu  (Salle) (Maison)         |       | ┃ Rameur  [Reconnu]   [x] Ajouter cette ligne |
| Notes [.....................]  |       | ┃  Résistance [- 6 +]                         |
| ┃ Vous avez dit : « rameur »   |       | ┃  [x] Série 1 · Échauffement · 5:00   ▸      |
| ┃ Rameur    [Reconnu]          |       | ┃ ...                                         |
| ┃ [x] Ajouter cette ligne      |       | ┃ Vous avez dit : « presse à cuisses »        |
| ┃ ▸ Changer d’exercice         |       | ┃ [À compléter]  ▾ Choisir un exercice (open) |
| ┃ Résistance  [- 6 +]          |       | ┃  Séries dictées (lecture seule): 3 × 12 …   |
| ┃ [x] Série 1 Échauff. 5:00  ▸ |       |        [x] Ajouter cette ligne                |
| ┃ Valeur ignorée : … (muted)   |       | 5 exercices · 17 séries  [Enregistrer la séance]|
| ┃ Vous avez dit : « presse… »  |       +-----------------------------------------------+
| ┃ [À compléter]  [ ] Ajouter…  |
| ┃ ▾ Choisir un exercice (open) |
| 5 exercices · 17 séries        |
| [   Enregistrer la séance   ]  | sticky < 64rem
+--------------------------------+
```

- **Order** follows the decision: transcript (closed, to settle doubts), session fields (rarely changed, compact), rows in the order said, commit bar. Page-level `<form id="dictee-validation">` wraps the session fieldset, the rows and the commit bar; every row change is a `GET` re-render of the row (`hx-get` on `change`, `hx-include` the row's fields, `hx-target` the row, `hx-swap="outerHTML"`), plus the count in the bar out of band; nothing is written before the commit (A1 pattern). A re-render keeps the row's open `<details>`: the re-render marks `open` on the ones that were open (the request carries `open_<key>` flags through a hidden input toggled by the `toggle` event of A1's helper; if A1 has none, rows re-render with all set details closed except flagged ones: acceptable, listed for the developer).
- **Transcript**: `<details class="draft-transcript">` « Votre dictée », closed; inside, the full text in a `<p>` with `white-space: pre-wrap`, `overflow-wrap: anywhere`, `max-height: none`. Shown on every state (draft, failed, pending, committed). Not editable.
- **Session fieldset** (`<fieldset>`, legend « Séance »): `<input type="date" name="local_date" max="{today}" required>`, `<input type="time" name="start_time" required>`, duration `inputmode="numeric"` `name="duration_min"` « Durée (minutes) » (stepper not used: one rare field), location as two radio chips (`exercise.location.gym` / `.home`, legend `home.location_legend`), notes `<textarea maxlength="2000" rows="2">`. From 40rem date, start and duration sit on one line (grid), place and notes below. One muted line per default used (`session_dictation.default.date`, `.start`, `.duration`, `.location`), tied to its field by `aria-describedby`; when the date said was in the future, `session_dictation.default.date_ignored`. Errors under the field (`catalog.error.date_in_future`, `bad_date`, `bad_time`, `out_of_range_*`).
- **Row** (`fieldset.draft-row` of A1, `--check` / `--unresolved` 4 px left border; the state is also a tag in words): legend « Vous avez dit : « {said} » » (kept outside the name, so it reads first); line one: the exercise name (h3 level) + state tag + reason tags in words; then:
  - `Ajouter cette ligne` checkbox (`include_<key>`, 48 px, label `session_dictation.include_row_label` « Ajouter « {name} » à la séance »), checked unless `unresolved` (then it reads « Ajouter cette ligne » and is checked but the row is refused until a pick: see below).
  - `<details class="draft-row__change">` « Changer d’exercice » (search field + results, the A1 pattern: results are buttons that `GET` the row with `exercice=`); on an unmatched row it is `open` and its summary is « Choisir un exercice ».
  - Settings (`setting_<field>_<key>`): L4 stepper (or select / chips / checkbox by kind, the L4 variable inputs through the existing `_fields.html` macros), one per setting variable.
  - Sets: one `div.draft-set` per set (below).
  - Dropped values: muted `<p>` « Valeur ignorée : {key} = {value} » per drop, with the reason (`session_dictation.reason.dropped_value`).
  - Row notes: muted line « Note : {text} » when the exercise has notes (read-only here, written to `session_exercise.notes`; hidden input `notes_<key>`).
- **Set line** (`div.draft-set`, flex, gap `--space-2`): include checkbox (48 × 48, `include_<key.j>`, `aria-label` « Garder la série {n} de {name} », checked) then `<details>`: the `<summary>` (min-height 48 px) holds, on one line, « Série {n} · {type} · {values} » with values in display units (« 10 × 40 kg », « 5:00 », « 2 km · 10:00 »), `tabular-nums`, and a small « Modifier » word is not shown: the summary has the native disclosure chevron (CSS, as the nav) and its accessible name is the same text. Inside the `<details>` (open by default when the set is flagged): the set type `<select>` (legend `session.set_type_legend`, `session.set_type.*`, only the types of the category), then one input per recorded quantity (reps, charge, durée, distance and the set-scope variables; as built, plain inputs with `inputmode` and chips, not L4 steppers: D-223; read by the one `domain/sessions.set_draft`; inputs hold `raw_texts`), flag lines in words under it. Rationale: 17 sets with two 56 px steppers each would be 2 500 px; as a one-line summary a correct set costs 48 px and one tap to drop, and only the doubtful sets show steppers. All inputs of a closed `<details>` stay in the DOM and are submitted.
- **Unmatched row** (`unresolved`): the dictated sets are shown read-only in one muted line (« Séries dictées : 3 × 12 à 120 kg »); the exercise picker is open; checkbox « Ajouter cette ligne » stays and is the way to drop it (label is the same text, hint under the picker: « Décochez pour ignorer cette ligne. »). A pick turns the row into a normal row (state « À vérifier », reason `session_dictation.reason.picked`, « Choisi par vous »), its sets editable with the dictated core values it could take (a value the picked exercise does not record is shown as « Valeur ignorée »). Included and unresolved at commit: refused on the row, « Choisissez un exercice ou décochez la ligne. », focus on the row's search field.
- **Include model (settled, D-220)**: two levels. Per set: a checkbox (`include_<key.j>`, on by default) is the only way to drop one wrongly parsed set without retyping it; per row: « Ajouter cette ligne » drops an exercise or an unmatched line in one tap. A set is committed iff its row and itself are checked. Per-set boxes are cheap because a set is a one-line summary (see above); the alternative (per-exercise only) cannot remove one bad set, and per-set only needs up to 17 taps to drop a bad line. A row with every set unchecked is not committed and shows « Aucune série retenue. »; a matched row that has no set (« j’ai fait du gainage ») is shown with « Aucune série : la ligne sera ignorée. » and is not committed (a session exercise with no set is not a fact). The commit needs at least one set (`nothing_to_commit`).
- **Commit bar** (`.commit-bar`, sticky below 64rem; inline from 64rem): « {n} exercices · {m} séries » (`aria-live="polite"`, tabular), primary « Enregistrer la séance » (`hx-post="/seance-audio/{id}/validation"`, `hx-ext="json-enc"`, `hx-disabled-elt`). Counts follow the checked boxes (re-render out of band). Refusal: the draft re-rendered `200` with the message on its row or field, picks and edits kept, `#annonce` « Des lignes sont à corriger. », focus on the first invalid field. Success: `HX-Redirect: /seances/{id}`; the closed session page shows a one-time notice « Séance enregistrée depuis votre dictée. » (L5 success notice).
- Keyboard and focus: Tab goes session fields, then each row (search, include, settings, each set's checkbox then its `summary` and, when open, its fields), then the bar; Enter / Space toggles `details` and the checkbox; after a row re-render, focus returns to the control that triggered it (`hx-preserve` of the focused id, as A1). Every control ≥ 48 px, 8 px gap, 3 px focus ring.

#### UI.B.3 Other states

| State | Page | Content |
|---|---|---|
| uploading / transcribing / parsing | upload form | phases of UI.B.1; nothing is stored until the transcript exists |
| pending (row `pending`, after a server stop or a browser that gave up) | `/seance-audio/{id}` | h1 « Analyse non terminée », « Le résultat n’est pas encore arrivé. Rechargez la page dans un instant ou réessayez. », transcript, « Réessayer », « Supprimer cette dictée » |
| failed | same | h1 « L’analyse a échoué », alert with `ai.error.<code>` (or `invalid_answer`), transcript, primary « Réessayer » (`POST /analyse`, long timeout `(2 × timeout + 10) s`, loading text « Analyse en cours. Cela peut prendre jusqu’à une minute. »), « Dicter à nouveau », « Supprimer cette dictée ». « Réessayer » runs the LLM only; the sentence says so: « Le texte est conservé : seule l’analyse est relancée. » |
| parsed, nothing found | same | « Aucun exercice repéré dans cette dictée. » + transcript + « Réessayer », « Dicter à nouveau » |
| committed | same, read-only | h1 « Séance enregistrée », « {count} exercices, {sets} séries, le {date}. », primary « Voir la séance » (`/seances/{session_id}`), transcript, no delete of the session |
| discarded | confirmation | L2 in place: « Supprimer cette dictée ? La séance déjà enregistrée reste. » / « Annuler » (`autofocus`) / « Supprimer la dictée »; done `HX-Redirect: /seance-audio` |
| row picker, searching | row | A1 loading; no result: `food_log.no_match`-style key `session_dictation.no_match` « Aucun exercice trouvé. » |
| row picker, request failure | row | D-053 slot on the row |

#### UI.B.4 « Dictée » tag and entry points

- Closed session page (`/seances/{id}`), next to the session title: `a.tag` « Dictée » (`session_dictation.tag`, `aria-label` « Séance enregistrée depuis une dictée : voir la dictée » `session_dictation.tag_aria`) to `/seance-audio/{raw_id}`; read through `by_session`; absent for sessions that did not come from a dictation. Words, not colour.
- « Dicter une séance » (`nav.audio_session`): in the « Entraînement » group (A2a), on the home page as a secondary link-button below the start / resume block (`home.audio_entry`), and on `/historique` as a secondary link-button above the list (`history.audio_entry`). Never rendered without `audio_session`.
- Script: `static/js/audio-upload.js`, third first-party script; add it to the list in the web `CLAUDE.md` and in « Platform » of this file. It is loaded only on `/seance-audio` (`<script src defer>` in that template).

#### UI.B.5 Style

`pages/session_dictation.css` (new, tokens only): `.audio-file`, `progress` (native element, `accent-color: var(--color-accent)`, full width, height `--space-3`), `.draft-transcript`, `.draft-set` (flex, align-items center, the `summary` fills), `.draft-set summary` chevron (the nav chevron class reused if it can be shared, else a copy of 4 lines). `.draft-row`, `.commit-bar`, `.loading`, `.rows`, `.tag`, `.stepper` are A1 / L4 classes, unchanged. No new token, colour, breakpoint (`40rem`, `64rem`) or dependency. Checked at 360 and 1280 px, light and dark, no horizontal scroll (long transcripts and `said` text wrap with `overflow-wrap: anywhere`), targets ≥ 48 px, no state by colour alone, `prefers-reduced-motion`: no animation on the indeterminate progress beyond the native one.

#### UI.B.6 Settled open point

Include checkboxes: per set and per row (UI.B.2, « Include model »). Recorded as D-220. The commit body of §B.10 already carries `include_<key>` and `include_<key.j>`.
