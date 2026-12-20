# V2 — Session report from an audio file (design note)

Status: APPROVED FOR AUTONOMOUS MODE. The scope comes from user decisions taken on 2026-12-18: audio upload allowed, multipart on one route, only the transcript kept, release 2.2.0. They are recorded as D-250 to D-252, and D-250 supersedes D-210 in part. The architect decisions are D-253 to D-257. Several items are « default, to confirm » (listed below). One of them, D-256, raises the session report text limit of D-212 (itself a default, to confirm) from 2 000 to 6 000 characters. Revision `0011_audio_transcript` is additive. No released data format loses or changes a column: the export keeps `format_version` 2 under D-234. No data is at risk.

**Defaults to confirm** (reversible; the main session lists them under user validations):
1. Upload cap of 25 MiB, which matches aiport's default `stt.limits.max_file_bytes` (D-251, D-255).
2. `aiport.stt_timeout_seconds` defaults to 300 s (range 10 to 1 800), and `aiport.stt_language` defaults to `fr` (D-254).
3. The session report text limit is 6 000 characters, typed or transcribed (D-256). Meals keep 2 000.
4. An edited transcript becomes a new typed report and the stored transcript is never rewritten (D-257).
5. When transcription fails, nothing is stored and the user picks the file again (D-255).
6. The upload form sits on the existing capture page `/seance-texte`, under the text form. There is no new entry point on home (D-257).

**Final code (2026-12-20).** The user confirmed D-256 (6 000 characters) and the CLAUDE.md edits (invariant 11, out of scope) on 2026-12-20. Where the text below differs, the code and this list win:
- No `captured_transcript`. `ai_answer.captured_text(problems, raw, limit=TEXT_MAX, too_long="text_too_long", *, field="text", required="text_required")` is the one capture rule; `capture_draft` calls it with `REPORT_TEXT_MAX` and `report_too_long` (« Le texte ne dépasse pas 6 000 caractères »), and the transcript check calls it on field `audio` with `transcript_empty` and `transcript_too_long`. Meals keep `text_too_long` (2 000).
- `AIPORT_STT_DEFAULT_TIMEOUT` (300) lives in `config.py` next to `AIPORT_DEFAULT_TIMEOUT`; `AiportClient` takes `stt_timeout_seconds` without a default and `web/ai` reads it from the settings.
- aiport 422 on STT maps to `audio_unsupported` (an invalid file part), not `ai_config`; `_STT_STATUS_CODES` overlays 413, 415 and 422 on the chat map.
- The audio route sits under the router-level `require_llm` and the route-level `require_stt`.
- The waiting text is `p.loading.loading--present` (always visible text `role="status"`, in `components.css`), as the status of the upload form while the request runs.

## Context

The user's request (2026-12-18): sessions are often logged after the fact. The user wants to upload an existing audio recording, such as an iOS Voice Memo (`.m4a`), in which they describe the session. Upkeep then turns it into sets the same way it turns a dictated text report into sets (V1).

Roadmap item: release 2.2.0, milestone V2 (then R4).

Current state (head `0010`; release 2.1.0 done):
- V1 pipeline. `domain/session_report` holds `session-v1`, `SessionReport`, `capture_draft` and `captured_text` (shared with meals, `TEXT_MAX` = 2 000). `domain/report_resolution` holds the resolution. `services/ai_inputs` covers `store`, `parse_stored`, `ask` with one retry, `reprocess`, `discard`, `live`, `check_committable` and `recent_rows`. `services/session_text` covers `submit`, `draft` and `commit` into the open session or a new one on a past day (D-216). `web/routes/session_text` serves `/seance-texte…`. `web/ai` holds `require_llm`, `timeout_ms`, `CAPTURE_BODY_MAX` = 4 × `TEXT_MAX`, `redirect` and `base_context`.
- AI port. `services/llm` defines `LlmPort.run`, `LlmError(code, upstream_code)` and `LLM_ERROR_CODES` (eight codes). `services/aiport.AiportClient` is the one httpx importer and sends `POST /api/runs` with one status map. `cli.serve` builds it, and `create_app(..., llm=)` stores it on `app.state.llm`. The template global is `ai_enabled`.
- `raw_input`: `CHECK kind IN ('text')` (from `vocabulary.RAW_INPUT_KINDS`). `storage/raw_inputs.insert` always writes `kind="text"`. The columns `model` and `run_id` record the LLM call. There is no text length check in SQL.
- `web/security.SecurityMiddleware` checks each non-GET request: the `Origin` / `Sec-Fetch-Site` (an absent header is accepted), the media type must be `application/json` (else 415), and the body is buffered with a cap of `MAX_BODY_BYTES` = 64 KiB (`_bounded_body`, 413). `DeviceAuthMiddleware` runs inside it. htmx sends JSON through `hx-ext="json-enc"` on `<body>`.
- `python-multipart` is not a dependency: it is neither in `pyproject.toml` nor in `uv.lock`. FastAPI needs it to parse a form.
- The aiport STT contract v1 (aiport D-150 to D-152, D-159; `domain/stt.py`, `api/schemas/stt.py`):
  - Request: `POST /api/stt/transcriptions`, `multipart/form-data` with exactly one `file` part (its `Content-Type` is the media type; `application/octet-stream` makes aiport sniff the content), `profile` and an optional `language` (a Whisper code). Auth is `Authorization: Bearer`, with grant `stt:<profile>` or `stt:*`.
  - Answer: `SttTranscription {contract_version: 1, id, profile, engine, language, text, usage, created_at}`. `text` is trimmed and empty for silence, which is not an error. Every answer under `/api/stt`, errors included, carries `X-AIport-STT-Contract: 1`.
  - Errors (`ErrorResponse.code`): 401 `unauthorized`, 403 `stt_profile_not_allowed`, 404 `stt_profile_not_found`, 413 `stt_file_too_large` (reasons `file_size` and `duration`), 415 `stt_unsupported_file` (reasons `media_type`, `content_mismatch` and `unreadable`), 422 `validation_error`, 503 `stt_engine_unavailable`, 504 `stt_timeout`. A cloud provider failure keeps aiport's provider codes (502, 503, 429).
  - Limits are configuration: `max_file_bytes` defaults to 25 MiB (ceiling 100 MiB), plus `max_audio_seconds` and `timeout_seconds`. Media types: `audio/flac`, `mpeg`, `mp4`, `ogg`, `wav`, `webm`. The aliases `audio/x-m4a` and `audio/m4a` are normalised to `audio/mp4` by aiport.

## Chosen design

### 1. Scope (D-250, user decision)

- The user picks an existing file with `<input type="file" accept="audio/*">`. Upkeep never records: no `getUserMedia`, no `MediaRecorder`, no Web Speech API, and no script of its own. Upkeep stays on plain HTTP (D-013 unchanged).
- The transcript is the input of the existing session report pipeline, unchanged: prompt `session-v1` (same SHA-256 pin), draft, corrections, then a commit into the open session or a new session on a chosen day, past days included (D-216).
- Meals by audio are not in V2. The port and the domain rules are subject-neutral, so a later milestone can add them without new plumbing.

### 2. Transport: one multipart route (D-251, user decision; written exception to invariant 11 and D-034)

The only route is `POST /seance-texte/audio`, and the only accepted media type there is `multipart/form-data`. Every other non-GET request stays JSON-only, unchanged.

`web/security.py` (extended, one implementation):
- `UPLOAD_ROUTES: Mapping[tuple[str, str], int] = {("POST", "/seance-texte/audio"): AUDIO_BODY_MAX}`. The method and exact path give the body cap. `AUDIO_BODY_MAX` = `ai_answer.AUDIO_MAX_BYTES` + `MULTIPART_ENVELOPE_BYTES` (64 KiB), where `AUDIO_MAX_BYTES` is 25 MiB. `web/` may import `domain`.
- `_check_headers` on an upload route:
  1. `Host` is checked as everywhere.
  2. `Origin` is **required** and must equal `http(s)://<host>`; a missing one is 403 `forbidden_origin`. `Sec-Fetch-Site`, when present, must be `same-origin`; here `none` is refused too. Why stricter than the JSON routes: a cross-site page can post `multipart/form-data` without a CORS preflight, so the D-034 argument (« JSON needs a preflight ») does not hold for this route. The `Origin` check carries the whole CSRF defence, together with the `SameSite=Strict` device cookie, which a cross-site post never sends. Safari (iOS 16.4+) and every engine of the browser tests send both headers on an XHR or fetch POST.
  3. Media type `multipart/form-data`, else 415 `unsupported_media_type`.
  4. `Content-Length` is **required**: missing or not digits gives 411 `length_required`, a new code mapped in `errors.py`. A declared length above the route's cap gives 413 `payload_too_large` before anything is read. Safari's `XMLHttpRequest` with a `FormData` body always sends a length.
- `_bounded_body(receive, limit)` gains the `limit` parameter (default `MAX_BODY_BYTES`). It still counts while reading, so a body longer than declared is refused too. This is the one buffering implementation, not a second reader.
- Accepted risk: the body is buffered (at most about 25 MiB) before device authentication runs. This is the same order as for the 64 KiB JSON bodies today. It is bounded by the declared length and the `Origin` requirement on a single-user server. The rejected alternative is listed below.
- Device authentication (`DeviceAuthMiddleware`, deny by default) is unchanged: the route is protected without code. CSP, `no-store` and the other headers are unchanged.

New runtime dependency: `python-multipart` (`>=0.0.20`, the parser FastAPI and Starlette use for `request.form()`). It is imported only by Starlette, never by Upkeep code. It is recorded in D-251 and in the CHANGELOG. The outgoing multipart to aiport is built by httpx (`files=`), with no further dependency.

The web layer:
- The route is `async def submit_audio(request)`. It reads `async with request.form(max_files=1, max_fields=2, max_part_size=FIELD_MAX) as form:` (Starlette limits). It takes `form["audio"]` (an `UploadFile`, else `audio_required`) and `form["local_date"]` (text, clipped by `web/ai.text`). It then reads the part with `await upload.read(AUDIO_MAX_BYTES + 1)`, so an oversized part is detected without reading more.
- The work is synchronous: the STT call, then the LLM call, then the database. It runs in `starlette.concurrency.run_in_threadpool`, like a `def` route.
- The form template has `hx-post="/seance-texte/audio" hx-encoding="multipart/form-data" hx-ext="ignore:json-enc"` and a status slot first (the web rules). The template audit that every `hx-post` sends JSON gains this one allowed exception, named by path.

### 3. Audio is never stored (D-252, user decision)

- Upkeep holds the bytes in memory for the request only: one `bytes` object, released when the request ends. Starlette's parser may spool a part larger than 1 MiB into an anonymous temporary file in the process's temp folder. That file is closed and deleted when the `async with request.form()` block exits, before the answer is sent. Upkeep never writes the audio itself, never logs it and never sends its file name. The part sent to aiport is named `audio`.
- What is stored is the transcript, as `raw_input.text` with `kind = 'audio_transcript'` and `subject = 'session'`, plus who transcribed it. That is an observation of an external call, like `model` and `run_id` (D-160).

Revision `0011_audio_transcript.py` (`down_revision = "0010"`), through `op.batch_alter_table("raw_input")`, with literal lists (Postgres-compatible):
- `ck_raw_input_kind` is rewritten as `kind IN ('text', 'audio_transcript')`, and `vocabulary.RAW_INPUT_KINDS` gains `audio_transcript`.
- New nullable columns `stt_profile TEXT` (the aiport STT profile used) and `stt_id TEXT` (aiport's transcription id, which is also its usage record id).
- New check `ck_raw_input_audio_fields`: `(kind = 'audio_transcript' AND subject = 'session' AND stt_profile IS NOT NULL) OR (kind <> 'audio_transcript' AND stt_profile IS NULL AND stt_id IS NULL)`.
- The downgrade is refused while an `audio_transcript` row exists: a `RuntimeError` naming the count, as `0010` does. Otherwise it drops the check and the columns and restores the kind list.
- `storage/schema.raw_input` follows, and the head pins move to `0011`.
- Export: `exported_columns` picks up the two columns, and `format_version` stays 2 (D-234: an added nullable column is not a bump; `schema_revision` announces it). `tests/support/populated.py` gains a committed audio report with both columns set (D-191).

### 4. STT port and adapter (D-253): extend, do not add a second client

**`services/llm.py`** (the AI port, extended; still no I/O):
- `AudioClip(data: bytes, media_type: str)` is frozen and its `repr` never shows the bytes (`field(repr=False)`).
- `Transcript(text: str, profile: str, engine: str, language: str | None, stt_id: str | None)`.
- `STT_ERROR_CODES = LLM_ERROR_CODES + ("audio_too_large", "audio_unsupported")`.
- `SttPort(Protocol)`: `stt_profile: str`, and `transcribe(clip: AudioClip) -> Transcript`, which raises `LlmError` (the port's one error class: same `code` / `upstream_code` shape, codes from `STT_ERROR_CODES`).

**`services/aiport.AiportClient`** (the same class, which now also satisfies `SttPort`; still the only httpx importer):
- Constructor: `AiportClient(base_url, model, timeout_seconds, api_key, *, stt_profile=None, stt_language=None, stt_timeout_seconds, transport=None)`. `transcribe` on a client without `stt_profile` raises `LlmError("ai_config")`, but the app never calls it then.
- `run` and `transcribe` share one private `_post(url, timeout, **request_kwargs) -> httpx.Response`. It holds the one transport-error mapping (`ai_timeout`, `ai_unreachable`, `ai_failed`) and `_failure`. `run` keeps its body and behaviour byte for byte.
- `transcribe(clip)` sends `POST {base_url}/api/stt/transcriptions`:
  - headers `Authorization: Bearer <key>`, `Accept: application/json` and `X-AIport-STT-Contract: 1` (informative; aiport reads the version from its own answer);
  - `files={"file": ("audio", clip.data, clip.media_type)}`;
  - `data={"profile": stt_profile, "language": stt_language}` (the language is omitted when `None`);
  - `httpx.Timeout(stt_timeout_seconds, connect=min(10, stt_timeout_seconds))`.
- Reading the answer:
  - On 200, the answer header `X-AIport-STT-Contract` must be `1`, else `LlmError("ai_config", "stt_contract_mismatch")`. The body is read by a tolerant `_SttAnswer` (`extra="ignore"`: `contract_version: Literal[1]`, `id`, `profile`, `engine`, `language`, `text`); a validation failure gives `ai_failed`.
  - Otherwise the status map is `_STATUS_CODES` (the chat map, shared) overlaid by `_STT_STATUS_CODES = {413: "audio_too_large", 415: "audio_unsupported"}`. So 401 is `ai_auth`; 403 (`stt_profile_not_allowed`) and 404 (`stt_profile_not_found`) are `ai_config`; 422 is `audio_unsupported` (final code); 429 is `ai_busy`; 502 and 503 (`stt_engine_unavailable`) are `ai_unavailable`; 504 (`stt_timeout`) is `ai_timeout`; 400 is `ai_refused`; anything else is `ai_failed`. aiport's `ErrorResponse.code` is kept as `upstream_code`, as in D-162.
- It never retries (D-162). A transcription is billed per minute on a cloud profile, so a retry could bill twice (aiport D-159). It logs the code, status and upstream code only, never the key, the bytes or the text.

**Wiring**: `cli.serve` passes the STT fields from the settings. `create_app(..., llm=None, stt=None)` stores `app.state.stt`; the serve path passes the same client for both. `web/app.py` adds the template global `audio_enabled = stt is not None and llm is not None`. Tests pass a `FakeStt` (new, `tests/support/fake_stt.py`, scripted `Transcript`s or `LlmError`s, recording each clip's size and media type, never the bytes).

### 5. Settings (D-254)

Three optional keys are added to the existing `aiport:` section (`config._SECTIONS["aiport"]`, `AiportSettings`):

| Key | Type | Default | Rule |
|---|---|---|---|
| `stt_profile` | str | absent | an aiport STT profile name, same pattern as `model` (`_AIPORT_ALIAS`); absent means no audio upload |
| `stt_language` | str | `fr` | `^[a-z]{2,3}$` (a Whisper code; aiport checks the list); the empty string `""` sends no language (aiport detects it) |
| `stt_timeout_seconds` | int | 300 | 10 to 1 800 |

`stt_language` or `stt_timeout_seconds` without `stt_profile` is a `ConfigError` naming the key (an inert setting is a mistake to surface). `AiportSettings` gains `stt_profile: str | None = None`, `stt_language: str | None = "fr"` and `stt_timeout_seconds: int = 300`. `config.example.yaml` gets three commented lines. The deployment guides get one paragraph: create an STT profile in aiport, and grant `stt:<profile>` to Upkeep's key.

Without `stt_profile`, the upload form is not rendered and `POST /seance-texte/audio` answers 404 (a router-level dependency `web/ai.require_stt`, next to `require_llm`). The text capture page is unchanged.

### 6. Flow, limits and failures (D-255)

`services/session_text.submit_audio(engine, stt, llm, user_id, form: AudioReportForm, now, today) -> int`, where `AudioReportForm(media_type: str | None, data: bytes | None, local_date: str | None)`:
1. **Validate before any call**: `session_report.capture_audio(media_type, size, raw_date, today) -> AudioCapture(media_type, local_date)` (pure). Problems, each a `CatalogError` with codes in `catalog.error.*`:
   - `audio_required`: no part, or 0 bytes;
   - `audio_too_large`: more than `ai_answer.AUDIO_MAX_BYTES`;
   - `audio_unsupported`: a media type that is neither `audio/*` nor `application/octet-stream`; an empty media type is read as `application/octet-stream`, which aiport sniffs;
   - the date through `date_input` (not in the future, D-216).

   The media type is forwarded as given, lowercased; aiport normalises the aliases (`audio/x-m4a`).
2. **Transcribe, outside any transaction**: `stt.transcribe(AudioClip(...))`. An `LlmError` becomes `AiInputError(code, upstream_code)`, and **nothing is stored**: there is no text to keep, and the audio is never kept (D-252). The route re-renders the upload form with `ai_input.error.<code>`; the user picks the file again.
3. **Transcript rule**: `ai_answer.captured_text(problems, text, REPORT_TEXT_MAX, "transcript_too_long", field="audio", required="transcript_empty")`. The text is stripped. Empty gives `transcript_empty` (« Aucune parole reconnue »). More than `REPORT_TEXT_MAX` (6 000, D-256) gives `transcript_too_long`. Both refuse and store nothing. The message for the second asks for a shorter recording (about eight minutes of speech).
4. **Store (transaction 1)**: `ai_inputs.store(..., subject="session", kind="audio_transcript", stt_profile=t.profile, stt_id=t.stt_id)`. `store` and `storage/raw_inputs.insert` gain `kind` (default `"text"`) and the two optional STT fields. The row is `pending`.
5. **Parse**: `ai_inputs.parse_stored(engine, llm, raw_id, session_report.report_messages(text), read_report, now)`, unchanged. An LLM failure leaves the transcript stored, `failed`, and reprocessable with « Réessayer », as in V1.
6. The route answers `HX-Redirect: /seance-texte/{id}` whatever the parse outcome, like `submit`.

Timeouts:
- The upload control carries `hx-request='{"timeout": N}'` with N = `web/ai.timeout_ms(request, audio=True)` = `(stt_timeout_seconds + 2 × timeout_seconds + 10) × 1000`, which is 430 s with the defaults. The text controls keep `timeout_ms(request)`.
- If the browser gives up first (timeout, screen lock, tab closed), the server still finishes: the work runs in the thread pool to the end. The report then appears in « Rapports récents » (« En cours » or « À valider »), and the failed-request slot says « Non enregistré, réessayer » only when the transcription itself failed. The upload form's hint and loading text say this: « Gardez la page ouverte. Si elle se ferme, retrouvez le rapport dans la liste. »
- Upkeep's own server has no request timeout to raise: uvicorn does not time out a request in progress.

Failure table:

| What fails | What the user sees | What is stored |
|---|---|---|
| No file, empty file, > 25 MiB, non-audio type, future date | the upload form with the message under the field | nothing |
| Body over the cap, no `Content-Length`, cross-origin | 413 / 411 / 403 in the slot (`request-errors.js`) | nothing |
| aiport unreachable, timeout, auth, profile unknown or not granted, engine missing, busy | the upload form with `ai_input.error.<code>` | nothing |
| aiport refuses the file (413 duration or size, 415 unreadable or mismatch) | « Enregistrement trop long… » / « Format audio non pris en charge… » | nothing |
| Silence (empty transcript) | `catalog.error.transcript_empty` | nothing |
| Transcript > 6 000 characters | `catalog.error.transcript_too_long` | nothing |
| LLM error or invalid answer after the transcript | the failed page, « Réessayer », the transcript shown | `failed`, transcript kept |
| Server stopped between transcript and parse | « En cours » in the recent list, « Réessayer » | `pending`, transcript kept |
| No `stt_profile` | no upload form; the route is 404 | — |

### 7. Text limit of session reports (D-256)

`domain/ai_answer.captured_text(problems, raw, limit=TEXT_MAX)` gains `limit`; it is still the one capture text rule. `domain/session_report.REPORT_TEXT_MAX = 6000`: `capture_draft` (typed, message `report_too_long`) and the transcript check (audio, `transcript_too_long`) both use it through `captured_text`. Meals keep `TEXT_MAX` = 2 000. `web/ai.CAPTURE_BODY_MAX` becomes `4 × REPORT_TEXT_MAX` (24 000 characters, still under the 64 KiB JSON cap in UTF-8 for French text). The session report textarea gets `maxlength="6000"` through the `dictation_textarea` macro's `maxlength` parameter, whose default stays 2 000. The `session_text.text_hint` text becomes « … Jusqu'à 6 000 caractères. ». A transcript is often longer than what one dictates into a field, and an edited transcript (§8) must fit the text form. The prompt is unchanged: the text length is not part of `session-v1`.

### 8. Seeing and correcting the transcript (D-257)

- The transcript is shown on the draft, failed and committed pages, in the block that shows the text in V1 (`blockquote.raw-text`). For `kind = 'audio_transcript'` the heading reads « Transcription de votre enregistrement » instead of « Votre texte ».
- **Correcting**: on a non-committed report (parsed, failed or pending), a secondary link « Corriger le texte » goes to `GET /seance-texte?depuis={id}`. The capture page then prefills the textarea with that report's text and the date with its `local_date`. Submitting is the existing `POST /seance-texte`: it creates a **new** raw input of kind `text` and parses it. The original transcript row stays as stored, and the user may delete it (« Supprimer ce rapport »). The link is offered for typed reports too, which costs nothing.
  - Why not edit in place: `raw_input.text` is the stored observation (D-160), and a transcript edited by hand is no longer a transcript, so `kind` would lie.
  - `services/session_text.capture_from(engine, user_id, raw_id) -> ReportForm` is one read through `ai_inputs.live(…, "session")`. An unknown or foreign id, or one of another subject, gives 404.
- The recent list tags audio reports « Audio » (`session_text.kind.audio_transcript`) next to their status.

### 9. Web summary

| Method, path | Function | Body / answer |
|---|---|---|
| `GET /seance-texte?date=&depuis=` | `capture_page` (extended) | text form (prefilled from `depuis`), then the upload form when `audio_enabled`, then the recent reports |
| `POST /seance-texte/audio` | `submit_audio` (new; `require_llm` and `require_stt`) | `multipart/form-data`: `audio` (one file), `local_date` → `HX-Redirect: /seance-texte/{id}`; refusal → `session_text_audio_form.html` `200` (D-050) |

Everything else under `/seance-texte/{id}` is unchanged and serves both kinds.

Upload form (`session_text_audio_form.html`, for the ui-designer):
- heading « Ou envoyer un enregistrement »;
- `<input type="file" name="audio" accept="audio/*" required>` labelled « Enregistrement audio », with the hint « Un mémo vocal où vous décrivez la séance (m4a, mp3, wav…), jusqu'à 25 Mo. »;
- the same date field as the text form (its own id), and a submit button « Transcrire et analyser »;
- loading text `p.loading` « Transcription puis analyse en cours. Cela peut prendre plusieurs minutes. Gardez la page ouverte. »;
- `hx-disabled-elt` on the button and the file input.

It shows no file name and no preview: nothing is played or recorded. The upload form is reachable from the existing « Dicter une séance » home link and the « Dicter des séries » session link. Nothing is added to the navigation.

Strings (`locales/fr.json`, French only there and in `docs/ui-spec.md`):
- `session_text.audio_*`: heading, label, hint, submit, loading, the transcript heading, `correct_text`, `kind.audio_transcript`;
- `catalog.error.audio_required`, `audio_too_large`, `audio_unsupported`, `transcript_empty`, `transcript_too_long`, and `report_too_long` (typed report over 6 000, beside `text_too_long` of meals);
- `ai_input.error.audio_too_large` and `ai_input.error.audio_unsupported` (aiport's refusals);
- `error.length_required` for the 411.

### Files to create

- `src/upkeep/storage/migrations/versions/0011_audio_transcript.py`
- `src/upkeep/web/templates/session_text_audio_form.html`
- `tests/support/fake_stt.py`
- Tests: `tests/unit/test_aiport_stt.py` (adapter with `httpx.MockTransport`), `tests/integration/test_v2_done_when.py`, `tests/integration/test_session_audio_routes.py`, `tests/e2e/test_session_audio.py`

### Files to modify

- `pyproject.toml` and `uv.lock` (`python-multipart`)
- `config.py` (three keys), `config.example.yaml`, `cli.py` (`serve` passes the STT fields and `stt=`)
- `domain/vocabulary.py` (`RAW_INPUT_KINDS`), `domain/ai_answer.py` (`AUDIO_MAX_BYTES`, `captured_text(limit=)`), `domain/session_report.py` (`REPORT_TEXT_MAX`, `capture_audio`, `AudioCapture`)
- `services/llm.py` (`AudioClip`, `Transcript`, `SttPort`, `STT_ERROR_CODES`), `services/aiport.py` (`transcribe`, `_post`), `services/ai_inputs.py` (`store(kind=, stt_profile=, stt_id=)`), `services/session_text.py` (`AudioReportForm`, `submit_audio`, `capture_from`, `recent` with the kind)
- `storage/schema.py`, `storage/raw_inputs.py` (`insert(kind=, stt_profile=, stt_id=)`)
- `web/security.py` (`UPLOAD_ROUTES`, `_bounded_body(limit)`, the `Origin` and `Content-Length` requirements), `web/errors.py` (411 `length_required`), `web/ai.py` (`require_stt`, `timeout_ms(audio=)`, `CAPTURE_BODY_MAX`), `web/app.py` (`stt=`, `audio_enabled`), `web/routes/session_text.py` (`submit_audio`, `depuis`), `web/display.py` (kind tag, transcript heading), templates `session_text.html`, `session_text_form.html` (prefill, `maxlength`), `session_text_recent.html`, `session_text_draft.html`, `session_text_committed.html`, `_ai_failed.html` (heading by kind, « Corriger le texte »), `_fields.html` (`maxlength` parameter), `locales/fr.json`
- Tests: `tests/unit/test_security.py`, `test_config.py`, `test_session_report.py`, `test_ai_answer.py`, `test_layering.py` (unchanged rules; httpx still only in `services/aiport`), `tests/integration/test_migrations.py` and head pins, `tests/support/populated.py`, the template audit (one named multipart exception), `tests/live/test_aiport_live.py` (an STT case)
- Docs: `CLAUDE.md` (invariant 11 and out of scope, the wording proposed under « Impacts », with the user's agreement), `docs/architecture.md` (flow line, map rows), package `CLAUDE.md`s (domain, services, storage, web), `docs/ui-spec.md` (ui-designer), `docs/deployment/*.md` (the STT profile paragraph), `CHANGELOG.md`

### Responsibility map

Reused: `services/aiport.AiportClient` (extended, not copied), `services/llm.LlmError`, `services/ai_inputs` (`store`, `parse_stored`, `reprocess`, `live`), `domain/session_report.report_messages` / `read_report`, `domain/ai_answer.captured_text`, `domain/catalog.date_input`, `web/security._bounded_body`, `web/ai.redirect` / `base_context` / `timeout_ms`, `_ai_failed.html`, the `request-errors.js` slot.

New or changed rows:

| Responsibility | Implementation |
|---|---|
| The STT port (clip, transcript, error codes) | `services/llm` (`AudioClip`, `Transcript`, `SttPort`, `STT_ERROR_CODES`) |
| The HTTP calls to aiport (`POST /api/runs`, `POST /api/stt/transcriptions`) and their one error mapping; the only importer of httpx | `services/aiport.AiportClient` (`run`, `transcribe`, `_post`) |
| Audio capture and transcript rules (size, type, date, empty, length) | `domain/session_report` (`capture_audio`, `REPORT_TEXT_MAX`); `domain/ai_answer` (`captured_text`, `AUDIO_MAX_BYTES`) |
| The one multipart upload exception (route, cap, `Origin` and length required) | `web/security.UPLOAD_ROUTES` |
| Audio report operations (validate, transcribe, store, parse; prefill from a report) | `services/session_text.submit_audio`, `capture_from` |
| AI route dependency for audio (404 without `stt_profile`) | `web/ai.require_stt` |
| A fake STT for tests | `tests/support/fake_stt.py` |

## Rejected options

- **Recording in the browser** (`getUserMedia`, `MediaRecorder`): it needs HTTPS (D-013) and a script, and the user chose upload only (D-250).
- **Base64 audio in a JSON body** (no exception to invariant 11): about a third larger, a body cap of 34 MiB on every JSON route or a second JSON cap, and a script to read the file (`FileReader`) against the no-script rule. The user chose multipart.
- **Several upload routes, or a generic upload prefix**: one exact path keeps the exception auditable.
- **Keeping the audio** (a file under the data folder, or a blob): the user chose the transcript only. Keeping it would add storage, backup size and a retention policy for no use, since reprocessing works from the transcript.
- **Storing a raw input before transcribing** (an empty `pending` row): it needs a text-less row (a check relaxed) and a state the user cannot act on, because the audio is gone. A failed transcription has nothing to keep.
- **Editing the transcript in place**: it rewrites a stored observation, and `kind` would lie (D-257).
- **Streaming the upload to aiport without buffering**: it would need an async httpx client and a streamed multipart re-encoding. The body is at most 25 MiB on a LAN, and memory use for one single-user request is fine.
- **Authenticating the device before buffering** (moving the cookie check into `SecurityMiddleware`): two places would decide authentication. With the declared length checked first and `Origin` required, the accepted risk is small.
- **A second adapter class or module for STT**: two transport-error mappings and two clients for one gateway (invariant 2). One class serves both ports.
- **Retrying a timed-out transcription**: a cloud profile could bill the same audio twice (aiport D-159), the same rule as D-162.
- **The OpenAI façade `/v1/audio/transcriptions`**: no contract header and no frozen error codes. Upkeep uses the native contract, as it does for runs (D-162).
- **A new prompt `session-audio-v1`**: the transcript is a spoken report like a dictated one, so `session-v1` fits as is. A new version only when a test with real transcripts shows a need.
- **An upload entry point on home**: the capture page is already one tap from home and from the open session. The ui-designer may still propose one.
- **Raising the meal text limit too**: meals by audio are not in V2.

## Impacts

- **Decisions**: D-250 to D-257 added. Superseded in part:
  - D-210, by D-250: the clauses « no audio is sent » and « no aiport speech-to-text endpoint ». The rest of D-210 holds: no recording, `text` kind for typed or dictated text, D-013.
  - D-212's 2 000-character limit for session reports, by D-256.
  - D-034's « form-encoded bodies ruled out » clause, for one route, by D-251, as D-034 anticipated.

  Refined: D-086 (STT through aiport is now used), D-160 (kind and STT columns), D-161 (three keys), D-162 (a second call on the same adapter, two codes), D-211 (`store(kind=)`), D-234 (additive columns).
- **CLAUDE.md**: not edited by the architect, because a CLAUDE.md change needs the user's own go-ahead. Two edits are proposed, to be made by the main session with the user's agreement before V2 is built:
  - Invariant 11 becomes « **Every non-GET request is JSON** and passes the security middleware; no form-encoded body, no inline script or style, no external resource in pages (D-034). One written exception: `POST /seance-texte/audio` takes `multipart/form-data`, with a required same-origin `Origin`, a required `Content-Length` and its own body cap (D-251). »
  - In « Out of scope », the AI bullet becomes « Audio recording in the browser, photo input, OCR, meal generation, adaptive TDEE, AI coaching (2.x or later). AI features: text parsing through aiport (meals, session reports typed or dictated with the keyboard microphone) and the transcription by aiport of an uploaded audio file for session reports (D-086, D-210, D-250). »

  R4 updates the overview line (release 2.2.0).
- **Migration**: `0011_audio_transcript` (down `0010`).
- **Export**: two more nullable columns and a kind value; `format_version` stays 2.
- **Compatibility**: without `stt_profile`, nothing changes visibly except the text limit of session reports (6 000). A1 is untouched. `run` is byte-identical on the wire.
- **Dependency**: `python-multipart` (runtime).
- **Layering**: no new package; `domain/` imports nothing new, and httpx stays in `services/aiport` only.

## Test plan

Roadmap V2 « Done when » → tests:

| Criterion | Tests |
|---|---|
| An uploaded m4a becomes a draft of sets | `tests/integration/test_v2_done_when.py` (TestClient, paired device, `Origin` header, `FakeStt` → « développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10 », `FakeLlm` scripted as in V1): multipart `POST /seance-texte/audio` with 200 KiB of bytes typed `audio/x-m4a` and yesterday's date → `HX-Redirect` to the draft; the draft has 6 `ok` sets; the row is `kind = 'audio_transcript'`, `stt_profile` set, text = transcript; the fake received the media type and size; commit → a closed session on yesterday at 12:00 local (D-216) |
| Audio never stored | Same file: after the flow, no file appeared under `data_dir` or the temp folder (listing before and after), and no column holds bytes (the longest text equals the transcript). `FakeStt` records no bytes. The upload form never shows the file name |
| Transcript visible and correctable | Draft page shows « Transcription de votre enregistrement » and the text; « Corriger le texte » → capture page prefilled; editing and submitting creates a new `text` row; the original row is unchanged |
| Failures | Each `STT_ERROR_CODES` code from `FakeStt` → the upload form `200` with its message, and the `raw_input` count unchanged; empty transcript → `transcript_empty`, nothing stored; 6 001 characters → `transcript_too_long`; LLM failure after transcription → `failed` with the transcript kept, then « Réessayer » → `parsed` |
| Hidden without `stt_profile` | `audio_enabled` false: the capture page has no file input, `POST /seance-texte/audio` → 404; without `aiport` at all, every `/seance-texte…` route 404 as before |
| Live test | `tests/live/test_aiport_live.py`: an STT case (`UPKEEP_LIVE_AIPORT_STT_PROFILE`, plus a short French WAV generated in the test as a tone, or a fixture under `tests/fixtures/audio/` recorded for the purpose; the answer has `contract_version` 1 and a string `text`), `@pytest.mark.live`, `external_network` |

Other tests:
- `tests/unit/test_security.py`:
  - the upload route accepts `multipart/form-data` with `Origin` and a length under the cap;
  - it refuses a missing `Origin` (403), `Sec-Fetch-Site: cross-site` or `none` (403), `application/json` (415), a missing or non-digit `Content-Length` (411), a declared length over the cap (413), and a streamed body longer than declared (413);
  - `multipart/form-data` on any other path stays 415, `/seance-texte/audio/x` and `PUT /seance-texte/audio` are not exceptions, and the 64 KiB cap is unchanged elsewhere.
- `tests/unit/test_aiport_stt.py` (`httpx.MockTransport`):
  - the request has its URL, method, the three headers and a multipart body with `file` (named `audio`, the media type given), `profile` and `language` (absent when `None`);
  - a 200 with the header gives a `Transcript`, and a missing or wrong header gives `ai_config` / `stt_contract_mismatch`;
  - each status gives its code with `upstream_code` read, a timeout and a connection error give their codes, and an invalid body gives `ai_failed`;
  - nothing is retried (one request counted), the key is not in `repr`, and `run` is unchanged (the existing tests pass).
- `tests/unit/test_config.py`: the three keys, their defaults and ranges, the language pattern, the empty language, and the keys without a profile (`ConfigError`).
- `tests/unit/test_session_report.py`: `capture_audio` (each problem, octet-stream accepted, `video/mp4` refused, a future date), the transcript check through `captured_text` (strip, empty, the 6 000 boundary), and `capture_draft` at 6 000 and 6 001. The `session-v1` SHA pin is unchanged.
- `tests/unit/test_ai_answer.py`: `captured_text(limit=)`; meals still refuse 2 001.
- `tests/integration/test_migrations.py`: head `0011`; upgrade from empty equals `create_all`; down to `0010` and back with text rows kept; the downgrade is refused with an audio row; each new `CHECK` refuses its case (an audio kind without a profile, an STT profile on a text row, an audio kind with subject `meal`).
- Export round trip and restore include the audio row (D-191, `populated.py`).
- `tests/integration/test_session_audio_routes.py`: the timeout attribute equals `(300 + 2 × 60 + 10) × 1000` with the defaults; the form has `hx-encoding`, `hx-ext="ignore:json-enc"` and its status slot; `depuis` of a meal raw input → 404; the recent list has the « Audio » tag.
- `tests/e2e/test_session_audio.py` (Chromium, WebKit when installed, live server with fakes; `set_input_files` with a small generated file):
  - upload → loading state → draft → commit, at 360 and 1280 px, light and dark;
  - no horizontal scroll, targets ≥ 48 px;
  - the request carries `Origin` and `Content-Length` (the real-browser proof of D-251).
- *(user validation)*: on the iPhone, record a Voice Memo after a session, save it to Files, upload it from Safari, check the draft and commit it on that day.

## UI design (ui-designer, 2026-12-20)

Where this refines §9 and §6 (wording of the upload form, the waiting state, the failure slot), this section wins. No new dependency, script, colour, token or breakpoint. The only CSS is a few rules in `pages/session_text.css`, tokens only.

### Task and decision

Task: the user finished a session earlier, recorded a Voice Memo about it, and now, on the iPhone, one thumb, wants it turned into sets for the right day. Decisions they make: which file, which day, and, once the text is back, whether the transcript is right (continue to the draft, or « Corriger le texte »). Information needed: that the file was accepted, that waiting is normal and long, and, on failure, that nothing was kept and what to do. Frequent path: open `/seance-texte`, choose file, set day, tap once, wait, land on the draft (the existing V1 draft). No confirmation anywhere: nothing is written to the sessions until the existing commit bar.

### Entry point

- It stays on `/seance-texte`, under the text form (§9, default 6). Reason: one capture page, one place for « Dicter une séance » links, nothing to add to home or navigation.
- Problem: the V1 textarea (about 9 lines at 360 px) pushes the upload below the fold, and the user who comes for audio must scroll past it. Fix with a native fragment link, no script: under the intro, a secondary inline link « Envoyer un enregistrement » to `#audio-formulaire`. Rendered only when `audio_enabled` and not in correction mode.
- In correction mode (`?depuis=`, §8) the upload form and that link are not rendered: the user is editing text.

### Layout

360 px (single column, as the V1 capture page):

```
+--------------------------------+
| Dicter une séance              |
| Dites ce que vous avez fait... |
| Envoyer un enregistrement      |  <- inline link, #audio-formulaire
| [status slot, hidden]          |
| Ce que vous avez fait          |
| +----------------------------+ |
| |  textarea (rows 6)         | |
| +----------------------------+ |
| hint (6 000 caractères)        |
| Date  [ 20/12/2026 ]           |
| [      Analyser le texte     ] |
|--------------------------------|
| Ou envoyer un enregistrement   |  h2 (#audio-formulaire)
| [status slot, hidden]          |
| Enregistrement audio           |
| [ Choisir un fichier ] aucun.. |  48 px
| hint: mémo vocal, m4a mp3 wav, |
|  25 Mo. Mémo vocal : Partager, |
|  Enregistrer dans Fichiers.    |
| Jour de la séance              |
| [ 20/12/2026 ]                 |
| hint: passé = séance terminée  |
| [  Transcrire et analyser    ] |  full width, 48 px
| Rapports récents               |
+--------------------------------+
```

1280 px: same single column, text column max 40rem as the other forms (no second column: two forms side by side would hide the audio one from the keyboard-less thumb reading order and buys nothing). The button is auto width from 40rem, as in V1 (`.actions` rules).

### Components (reuse)

- Section: `<section class="section" id="audio-formulaire">` with `h2` « Ou envoyer un enregistrement », then `form.form#audio-formulaire-form` (`session_text_audio_form.html`, the swappable fragment: it replaces itself on refusal, so `hx-target="this" hx-swap="outerHTML"` like the text form; the h2 and section stay outside).
- Status slot first: `form_status(data_message=t("session_text.audio_not_sent"))`.
- File field: `.field` with `label.field__label` (`for="audio-fichier"`), `<input class="input input--file" id="audio-fichier" type="file" name="audio" accept="audio/*" required aria-describedby="audio-fichier-aide[ audio-fichier-erreur]">`, hint `.field__hint`, error `field_error`. New rule `input--file::file-selector-button`: `min-height` 3rem (48 px), same border and font as `.button`, inline end spacing from the spacing tokens. The browser shows the chosen file name itself (native, accessible); Upkeep prints no name of its own (D-252 spirit: nothing is shown or stored beyond the control).
- iPhone note: Safari offers Photo Library, Take Photo or Video, and Browse (Files). Voice Memos is not a source of its own: the memo must first be saved to Files (Share, then « Enregistrer dans Fichiers »). The hint says so in one sentence, because this is the step that fails otherwise. `accept="audio/*"` filters the Files picker to audio.
- Date field: same markup as the text form with its own ids (`audio-date`), `type="date"`, `max="{{ today }}"`, `required`, default today (or the date typed before a refusal). Label « Jour de la séance » (more precise than « Date » for a recording that happens later). Hint « Un jour passé crée une séance terminée, à 12:00. » (same rule as the draft's `target_new_past`, D-216).
- Button: `button button--primary` « Transcrire et analyser ». `hx-disabled-elt="#audio-formulaire-form button, #audio-fichier"`. The developer verifies in the e2e that disabling the file input does not drop it from the request (htmx collects values before it disables; if a browser differs, disable only the button).
- `hx-post="/seance-texte/audio" hx-encoding="multipart/form-data" hx-ext="ignore:json-enc"` and `hx-request='{"timeout": {{ timeout_ms_audio }}}'` (§6), as designed.

### States

| State | What the user sees | Focus, announcement |
|---|---|---|
| Idle | form as above, button enabled | none |
| Nothing chosen, tapped | native `required` bubble before any request | browser |
| Waiting (request in flight, up to 430 s) | button and file input disabled; `p.loading` (`role="status"`, shown by `.htmx-request .loading`, existing pulse, reduced-motion safe) « Envoi, transcription puis analyse en cours. Cela peut prendre plusieurs minutes. Gardez la page ouverte et l'écran allumé. » The text is already in the DOM, so the role=status change to visible is announced. No percentage: there is no script to read progress and the server cannot report it | focus stays on the page; the disabled button loses focus, so none moves |
| Success | `HX-Redirect` to `/seance-texte/{id}` (the existing draft), a new page | normal page load |
| Field refusal (`audio_required`, `audio_too_large`, `audio_unsupported`, future date; `transcript_empty`, `transcript_too_long`) | form re-rendered `200`; file and date errors under their field with `aria-invalid` and `aria-describedby`; the file input is empty again (a browser cannot refill it), so the user picks the file again; the typed date is kept | `autofocus` on the first invalid field; first message in `#annonce` (D-050) |
| aiport refusal (`ai_unreachable`, `ai_timeout`, `ai_auth`, `ai_config`, `ai_busy`, `ai_unavailable`, `ai_failed`, and aiport's `audio_too_large`, `audio_unsupported`) | form re-rendered `200` with a `div.notice role="alert"` above the file field: the `ai_input.error.<code>` sentence, then « Votre fichier n'a pas été conservé. Choisissez-le à nouveau. » (D-252: true and actionable). Nothing is stored | `autofocus` on the file input; the notice text in `#annonce` |
| Transport failure (413 / 411 / 403 from the middleware, network drop, htmx timeout, iPhone screen lock) | the status slot (`request-errors.js`, `data-message`): « Envoi non confirmé. Le rapport a peut-être été créé : rechargez la page et regardez les rapports récents avant de renvoyer le fichier. » One message for every transport cause, because the browser cannot tell them apart and a blind resend of a cloud transcription would bill twice (D-255). The recent list sits directly below, so the check is one scroll | the slot is scrolled into view and focus goes to the file input (script rule: first visible field) |
| Recent list after a completed report | the row gets the tag « Audio » beside its status tag | as V1 |
| No `stt_profile` | no section, no link; the route is 404 | none |

### The transcript and « Corriger le texte » (D-257)

- On the draft, failed and pending pages the text block heading is « Transcription de votre enregistrement » for `audio_transcript`, « Votre texte » otherwise (existing `show` helper picks by kind). On the committed page the block stays for reference, without the link.
- Placement: right under the `blockquote.raw-text`, before the draft fieldsets, because a wrong transcript makes the whole draft wrong and the user must see the way out before scrolling through it. Muted line « La transcription est fausse ? Corrigez le texte, l'analyse sera refaite. » then a secondary link-button « Corriger le texte » (48 px) to `/seance-texte?depuis={id}`.
- On failed and pending pages it joins the existing `.actions` of `_ai_failed.html`: « Réessayer » (primary), « Corriger le texte », then « Écrire un autre ». The macro gains an optional `correct` href; the meal page passes none (meals are not in V2).
- The capture page in correction mode: same h1, the intro replaced by the muted line « Texte repris du rapport précédent. Il reste dans la liste : supprimez-le s'il ne sert plus. », the textarea prefilled and autofocused, the date prefilled with the report's day, no upload form, no anchor link. Submit is the V1 button « Analyser le texte ». Mobile: the prefilled text (up to 6 000 characters) scrolls inside the textarea; `rows` stays 6, and the textarea is resizable by the browser default.
- The recent list is the only place that tells the two reports apart (the original keeps its « Audio » tag, the corrected one has none).

### Keyboard and focus order

Skip link, brand, nav, then: inline link « Envoyer un enregistrement » (moves focus to the section, native fragment behaviour), textarea, text date, « Analyser le texte », file input, audio date, « Transcrire et analyser », recent rows. Enter in the audio date submits the audio form. Visible focus is the existing ring; the file input's native button shows it.

### Exact strings (`locales/fr.json`, French only here and in `docs/ui-spec.md`)

| Key | Text |
|---|---|
| `session_text.text_hint` (changed) | Par ex. « développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10 ». Jusqu'à 6 000 caractères. |
| `session_text.audio_link` | Envoyer un enregistrement |
| `session_text.audio_heading` | Ou envoyer un enregistrement |
| `session_text.audio_label` | Enregistrement audio |
| `session_text.audio_hint` | Un mémo vocal où vous décrivez la séance (m4a, mp3, wav…), jusqu'à 25 Mo. Sur iPhone, enregistrez d'abord le mémo dans Fichiers (Partager, puis Enregistrer dans Fichiers). |
| `session_text.audio_date_label` | Jour de la séance |
| `session_text.audio_date_hint` | Un jour passé crée une séance terminée, à 12:00. |
| `session_text.audio_submit` | Transcrire et analyser |
| `session_text.audio_loading` | Envoi, transcription puis analyse en cours. Cela peut prendre plusieurs minutes. Gardez la page ouverte et l'écran allumé. |
| `session_text.audio_not_sent` | Envoi non confirmé. Le rapport a peut-être été créé : rechargez la page et regardez les rapports récents avant de renvoyer le fichier. |
| `session_text.audio_pick_again` | Votre fichier n'a pas été conservé. Choisissez-le à nouveau. |
| `session_text.audio_transcript_title` | Transcription de votre enregistrement |
| `session_text.correct_hint` | La transcription est fausse ? Corrigez le texte, l'analyse sera refaite. |
| `session_text.correct_text` | Corriger le texte |
| `session_text.from_hint` | Texte repris du rapport précédent. Il reste dans la liste : supprimez-le s'il ne sert plus. |
| `session_text.kind.audio_transcript` | Audio |
| `catalog.error.audio_required` | Choisissez un fichier audio. |
| `catalog.error.audio_too_large` | Fichier trop gros : 25 Mo au plus. |
| `catalog.error.audio_unsupported` | Ce fichier n'est pas un enregistrement audio. |
| `catalog.error.transcript_empty` | Aucune parole reconnue dans cet enregistrement. |
| `catalog.error.transcript_too_long` | Transcription trop longue : plus de 6 000 caractères (environ huit minutes de parole). Envoyez un enregistrement plus court. |
| `ai_input.error.audio_too_large` | Le serveur d'IA refuse ce fichier : enregistrement trop long ou trop gros. |
| `ai_input.error.audio_unsupported` | Le serveur d'IA ne peut pas lire ce format. Essayez m4a, mp3 ou wav. |
| `error.length_required` | Envoi refusé : la taille du fichier n'est pas connue. Réessayez. |

The V1 `session_text.audio_*` family in §9 is replaced by these exact keys. `ai_input.loading` and the meal strings are unchanged. Typographic apostrophes (’) as in the rest of the catalog.

### Style changes

- `pages/session_text.css`: `.input--file` (full width, 48 px, `::file-selector-button` as above), `.section` spacing for the new h2 (existing class).
- Nothing in `tokens.css`, `components.css` or the nav. Contrast and dark mode come from the tokens in use; the e2e (§Test plan) checks 360 and 1280 px, light and dark, targets ≥ 48 px, no horizontal scroll.
- Template audit: the one named multipart `hx-post` exception; its slot is the first child of the form.
