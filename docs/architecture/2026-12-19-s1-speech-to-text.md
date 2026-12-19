# S1 — Speech-to-text from an audio file through aiport (design note)

Status: APPROVED FOR AUTONOMOUS MODE (scope, the exception to invariant 11 and its own size cap are the user's roadmap text of 2026-12-19; items marked « default, to confirm » are reversible)

## Context

Request: on the meal text page (`/repas-texte`) and the session report page (`/seance-texte`), a file field « Importer un mémo vocal » takes an audio file (an iPhone Voice Memo, `m4a`, or any type aiport accepts), Upkeep forwards it to aiport `POST /api/stt/transcriptions` with the STT profile and language of A2, and puts the transcription in the existing text field (`#texte-saisie`, name `text`) to read and correct before the existing « Analyser » submit.

Settled by the user (not reopened here): Upkeep stays on HTTP (D-013); nothing is recorded in the page (D-210 holds for live recording); the audio is forwarded then dropped, never stored by Upkeep; nothing is stored on failure; the field is hidden when no STT profile is set (`AiportRuntime.stt(user)` is None).

Current state (A2, merged):
- `services/stt.py`: `SttProfiles`, `SttPort.stt_profiles()`, `AiportPort`; no `transcribe`.
- `services/aiport.py`: `AiportClient`, the only httpx importer; `_call` sends JSON or nothing; one status map `_STATUS_CODES` to the eight `LLM_ERROR_CODES`; `_ErrorBody.code` reads aiport's `{"code": …}`.
- `services/aiport_settings.AiportRuntime.stt(user_id)` → `SttSettings(client, profile, language, llm_timeout_seconds)`; clients cached per user and effective config; `save` drops the user's entries.
- `web/security.SecurityMiddleware`: every non-GET request must be `application/json` (415) and at most `MAX_BODY_BYTES` = 64 KiB (413), the body is buffered in memory by `_bounded_body` and replayed.
- `python-multipart` is not installed, so Starlette cannot parse a multipart body.
- `base.html` puts `hx-ext="json-enc"` on `<body>`; every htmx form sends JSON.
- `static/js/request-errors.js` shows a slot's `data-message` on any failed htmx request (D-053).

aiport contract (read from the aiport clone, `api/stt.py`, `domain/stt.py`): `POST /api/stt/transcriptions`, multipart, exactly one `file` part whose `Content-Type` is the media type (aliases `audio/x-m4a`, `audio/m4a` → `audio/mp4`, `audio/mp3` → `audio/mpeg`, `audio/x-wav`, `audio/wave` → `audio/wav`, `audio/x-flac` → `audio/flac`; no type → `application/octet-stream`, sniffed), `profile`, optional `language`; the file name is dropped. `200` → `SttTranscription {contract_version: 1, id, profile, engine, language|null, text, usage, created_at}`, `text` empty for silence (not an error). Errors `{"code": …}`: 401 `unauthorized`; 403 `stt_profile_not_allowed`; 404 `stt_profile_not_found`; 413 `stt_file_too_large` / `payload_too_large`; 415 `stt_unsupported_file`; 422 `validation_error`; 429 `provider_rate_limited` / `provider_quota_exceeded`; 502 `provider_*`; 503 `stt_engine_unavailable` / `provider_unavailable`; 504 `stt_timeout` / `provider_timeout`. Limits (`GET /api/stt/profiles`): `max_file_bytes` default 25 MiB (ceiling 100 MiB), `timeout_seconds` up to 7 200, `media_types` default `audio/flac`, `audio/mpeg`, `audio/mp4`, `audio/ogg`, `audio/wav`, `audio/webm`.

Checked against the invariants and decisions:
- Invariant 11 / D-034 / D-047 (JSON only, 64 KiB): the upload needs an exception; the roadmap approves it and asks for a superseding decision → D-290.
- Invariant 1: the media-type, size and merge rules are pure and go to a new `domain/stt.py`; no I/O there.
- Invariant 2: the HTTP call extends `AiportClient` (the one adapter), the limits cache extends `AiportRuntime` (the one cache of aiport state), the textarea comes from the existing `dictation_textarea` macro, messages reuse `ai_input.error.ai_*`.
- Invariant 3: nothing is written to disk (D-291).
- Invariant 4 / 5: tests use a fake adapter and `httpx.MockTransport`; the real call is `live`, env-gated.
- Invariant 12: every string in `fr.json`; no script is added.
- D-086 / D-210 / CLAUDE.md « Out of scope » (« speech-to-text endpoints … 2.x or later »): S1 is that 2.x item, approved in the roadmap; D-292 refines D-086 (aiport now also serves transcription; still no provider, SDK, key or model in Upkeep).
- D-053: the middleware's own 413 / 415 answers are JSON; the memo form's slot carries a readable `data-message` for them.
- D-162: the transcription call never runs inside a database transaction (it touches no database at all).
- U2 rewrites `_nav.html`: S1 adds no navigation item and does not touch `_nav.html`.

No migration, no data format change, no export change.

## Chosen design

### 1. Domain — `domain/stt.py` (new, pure)

| Name | Owns |
|---|---|
| `FILE_MAX_BYTES = 25 * 1024 * 1024` | Upkeep's own upper bound of an audio file (aiport's default limit). |
| `DEFAULT_MEDIA_TYPES` | aiport's default accepted list (the six types above), used for the page's `accept` when the limits cannot be read. |
| `MEDIA_TYPE_ALIASES` | The aiport alias map above (copied as data, since aiport is another project; a unit test pins it against the contract list in this note). |
| `EXTENSION_TYPES` | `.m4a` → `audio/mp4`, `.mp4` → `audio/mp4`, `.mp3` → `audio/mpeg`, `.wav` → `audio/wav`, `.ogg` / `.oga` / `.opus` → `audio/ogg`, `.webm` → `audio/webm`, `.flac` → `audio/flac`. |
| `media_type(content_type, file_name) -> str` | The part's type without parameters, lower-cased, alias-normalised; when it is empty or `application/octet-stream`, the type of the file name's extension; else `application/octet-stream`. The file name is used for this only, never kept or sent. |
| `upload_problem(size, media_type, max_bytes, media_types, profile, profiles) -> str \| None` | First problem, in this order: `stt_no_file` (size 0), `stt_too_large` (size > `max_bytes`), `stt_unsupported` (a known type not in `media_types` after normalising them; `application/octet-stream` passes, aiport sniffs it), `stt_profile` (`profile` not in `profiles`). |
| `effective_max_bytes(aiport_max) -> int` | `min(aiport_max, FILE_MAX_BYTES)`. |
| `accept_attribute(media_types) -> str` | The `accept` value of the file input: the media types, their aliases, and the extensions mapping to them, comma-separated, sorted (a hint for the picker; the server checks). |
| `appended(existing, transcript) -> str` | `transcript.strip()` when `existing` is blank, else `existing.rstrip() + "\n" + transcript.strip()` (default, to confirm: append, so several memos or a typed start are kept). |

### 2. Services

**`services/stt.py` (extended)**
- `Transcript(text: str, language: str | None, transcription_id: str | None)` (frozen).
- `STT_ERROR_CODES = ("stt_too_large", "stt_unsupported", "stt_profile", "stt_rejected")`: the adapter's transcription-only codes, beside `LLM_ERROR_CODES` (which do not change, so the meal and report pages keep their eight messages).
- `SttPort.transcribe(data: bytes, media_type: str, profile: str, language: str | None, timeout_seconds: int) -> Transcript`, raising `LlmError` with a code of `LLM_ERROR_CODES` or `STT_ERROR_CODES`. The module docstring's « S1 must add » paragraph is replaced by the description.

**`services/aiport.py` (extended)**
- `AiportClient.transcribe(...)`: `POST {root}/api/stt/transcriptions`, multipart with `files={"file": ("audio", data, media_type)}` (a neutral file name, never the user's) and `data={"profile": profile}` plus `"language"` only when set; `Authorization: Bearer`, `Accept: application/json`; timeout `httpx.Timeout(timeout_seconds + TRANSCRIBE_MARGIN_S, connect=CONNECT_TIMEOUT_S)` (`TRANSCRIBE_MARGIN_S = 30`, aiport's own timeout fires first and answers 504); reads `_Transcription` (tolerant reader: `text: str`, `language: str | None = None`, `id: str | None = None`); an invalid 200 body → `ai_failed`.
- `_call(method, url, body, *, files=None, data=None, timeout=None, statuses=_STATUS_CODES)`: one request path for JSON, no body and multipart (invariant 2: no second transport function). `_TRANSCRIBE_STATUSES` = `{401: ai_auth, 403: stt_profile, 404: stt_profile, 413: stt_too_large, 415: stt_unsupported, 422: stt_rejected, 429: ai_busy, 502: ai_unavailable, 503: ai_unavailable, 504: ai_timeout}`, anything else `ai_failed`; transport errors as today (`ai_timeout`, `ai_unreachable`, `ai_failed`).
- The log line stays code, status, upstream code; never the key, the audio, its size, its name or the text.

**`services/aiport_settings.py` (extended)**
- `AiportRuntime.stt_limits(user_id) -> SttProfiles`: the profile list and limits of the user's effective STT config, fetched once through `client.stt_profiles()` and cached per user with the config it came from (same rule as `_clients`: rebuilt when the effective config changes, dropped by `save`); an `LlmError` propagates and is not cached.
- `AiportRuntime.forget_stt_limits(user_id)`: drops that entry (called after a transcription failure that may mean the limits changed).
- `SttSettings` is unchanged (`llm_timeout_seconds` stays unused by S1, as its docstring says).

**`services/voice_memo.py` (new)** — the use case, no database, no transaction, nothing written.
- `VoiceMemo(data: bytes, content_type: str | None, file_name: str | None)`; `__repr__` shows the size only.
- `TranscriptionError(code, max_bytes: int | None = None)`.
- `limits(runtime, user_id) -> SttProfiles | None`: `runtime.stt_limits`, `None` on `LlmError` (page rendering must not fail on it).
- `transcribe(runtime, user_id, memo) -> Transcript`:
  1. `settings = runtime.stt(user_id)`; None → `TranscriptionError("stt_not_configured")`;
  2. `found = runtime.stt_limits(user_id)` (`LlmError` → `TranscriptionError(error.code)`);
  3. `kind = rules.media_type(memo.content_type, memo.file_name)`; `max_bytes = rules.effective_max_bytes(found.max_file_bytes)`; `rules.upload_problem(...)` → `TranscriptionError(code, max_bytes)`, nothing sent;
  4. `settings.client.transcribe(memo.data, kind, settings.profile, settings.language, found.timeout_seconds)`; an `LlmError` with `stt_too_large`, `stt_unsupported`, `stt_profile` or `stt_rejected` calls `forget_stt_limits` first; every `LlmError` → `TranscriptionError(error.code, max_bytes)`;
  5. a blank `text` → `TranscriptionError("stt_empty")` (silence: readable, the text field untouched).

### 3. Web

**`web/security.py`** (D-290)
- `UPLOAD_PATH = "/memo-vocal"`, `MULTIPART_MEDIA_TYPE = "multipart/form-data"`, `UPLOAD_OVERHEAD_BYTES = 65536`, `MAX_UPLOAD_BYTES = domain.stt.FILE_MAX_BYTES + UPLOAD_OVERHEAD_BYTES` (a constant: the middleware never calls aiport; the precise aiport limit is checked in the service).
- `_upload(scope, headers) -> bool`: true only when method is `POST`, `scope["path"] == UPLOAD_PATH` exactly (no prefix, no trailing slash, case-sensitive), the media type is `multipart/form-data` and `HX-Request` is `true`.
- `_check_headers` returns the body limit: `MAX_UPLOAD_BYTES` for an upload, else `MAX_BODY_BYTES`; a non-upload non-GET request must still be JSON. The `Host` and `Origin` / `Sec-Fetch-Site` checks run before, for every request, unchanged.
- `_bounded_body(receive, limit)`: the limit becomes a parameter; `Content-Length` above it → 413 before reading.
- The module docstring lists the exception; nothing else changes (CSP, headers, codes).

**`web/uploads.py` (new)** — multipart parsing in memory (D-291).
- `MemoryMultiPartParser(starlette.formparsers.MultiPartParser)` with `spool_max_size = security.MAX_UPLOAD_BYTES`, so the `SpooledTemporaryFile` never rolls over to disk.
- `async read_voice_memo(request) -> tuple[VoiceMemo | None, dict[str, str]]`: parses `request.stream()` (the middleware's in-memory replay) with `max_files=1`, `max_fields=2`, `max_part_size=CAPTURE_BODY_MAX * 4` for text fields; reads the `file` part into `bytes`, closes the form in `finally`; a `MultiPartException` or a non-multipart request → `HTTPException(422)`.

**`web/requests.py`**: `stt(request) -> SttSettings | None` (None without a paired device), the one place routes ask for it.

**`web/ai.py`**
- `require_stt` (dependency: 404 when `requests.stt` is None).
- `STT_MARGIN_S = 60`; `STT_TIMEOUT_FALLBACK_S = 7200` (aiport's ceiling, used when the limits cannot be read for the page).
- `voice_memo(request, subject) -> dict | None`: None when `requests.stt` is None (the field is absent); else `subject` (`meal` / `session`), `max_bytes` (`effective_max_bytes` of the cached limits, else `FILE_MAX_BYTES`), `accept` (`accept_attribute` of the limits, else of the aiport defaults list in `domain/stt.DEFAULT_MEDIA_TYPES`), `timeout_ms` (`(timeout_seconds + STT_MARGIN_S) × 1000`, fallback when unknown). It calls `voice_memo.limits` (one `GET /api/stt/profiles` per user and config, then cached).

**`web/routes/voice_memo.py` (new)**, router with `Depends(require_stt)`:
- `POST /memo-vocal` (`transcribe_memo`): `read_voice_memo`; field `cible` must be `meal` or `session` (else 422); field `text` clipped to `ai.CAPTURE_BODY_MAX`; no file part → refusal `stt_no_file`; `voice_memo.transcribe` runs in the thread pool (`run_in_threadpool`, the call may last minutes).
  - Success `200`: `voice_memo_form.html` (fresh form, file input empty, slot `kind="ok"` « Transcription ajoutée… relisez-la avant d’analyser », plus the « trop long » variant when `appended` exceeds `ai_answer.TEXT_MAX`) and, out of band, `voice_memo_text.html`: the `#texte-champ` wrapper re-rendered by `dictation_textarea` with the merged text and the label and hint of the subject (`meal_text.*` or `session_text.*`), `autofocus` so the user lands on the text to review; `#annonce` out of band.
  - Refusal `200` (D-050): `voice_memo_form.html` with the message in its slot (`kind="error"`) and `#annonce`; the text field is not swapped, nothing is stored.
- `app.py` includes the router.

**`web/routes/meal_text.py`, `web/routes/session_text.py`**: the capture page context gains `voice_memo=ai.voice_memo(request, "meal" | "session")`; nothing else changes (the capture form refusal re-render keeps the `#texte-champ` id, the memo form sits outside it).

**`web/display.py`**: `file_size(bytes)` → « 25 Mo » (whole MiB, floor, through `number`).

**Templates**
- `meal_text_form.html`, `session_text_form.html`: the text `<div class="field">` gets `id="texte-champ"` (the out-of-band target); no other change.
- `voice_memo_answer.html` (new): the answer of `POST /memo-vocal`, which includes `voice_memo_form.html`, on success `voice_memo_text.html` out of band, and `#annonce`.
- `voice_memo_text.html` (new): the `#texte-champ` wrapper with `dictation_textarea`, `hx-swap-oob="true"` when `oob`; the capture forms include it, so one template renders the field (invariant 2).
- `voice_memo_form.html` (new): a separate `<form id="memo-formulaire">` placed before `#texte-formulaire` on both pages (nested forms are invalid HTML), `{{ form_status() }}` first with `data-message` = `ai_input.error.stt_upload_failed` (shown by `request-errors.js` for the middleware's 413 / 415 or a network failure); `hx-post="/memo-vocal"`, `hx-ext="ignore:json-enc"`, `hx-encoding="multipart/form-data"`, `hx-target="this"`, `hx-swap="outerHTML"`, `hx-include="#texte-saisie"`, `hx-request='{"timeout": …}'`, `hx-disabled-elt` covering the file input, the text field `#texte-saisie` and the capture form buttons, `hx-trigger="change from:#memo-fichier"` (default, to confirm: choosing the file starts the upload; there is no submit button, and the re-rendered form is empty so the same file can be chosen again to retry); hidden `cible`; `<input type="file" id="memo-fichier" name="file" accept="…">` labelled « Importer un mémo vocal », hint with the formats and `show.file_size(max_bytes)`; a loading text (« Transcription en cours… »). No script, no inline style.
- `meal_text.html`, `session_text.html`: include `voice_memo_form.html` when `voice_memo`.

**Strings (`fr.json`, additive)**: `voice_memo.label`, `voice_memo.hint` (`{size}`), `voice_memo.size` (`{mebibytes}`, « {mebibytes} Mo »), `voice_memo.loading`, `voice_memo.done`, `voice_memo.done_too_long` (`{max}`); `ai_input.error.stt_no_file`, `stt_too_large` (`{size}`), `stt_unsupported`, `stt_profile`, `stt_rejected`, `stt_empty`, `stt_not_configured`, `stt_upload_failed` (`{size}`). aiport-side failures reuse `ai_input.error.ai_*` (one lookup rule: `ai_input.error.<code>`). The ui-designer writes the texts in `docs/ui-spec.md`.

**CSS**: the memo block rules in `components.css` (shared by both pages), tokens only.

### 4. Responsibility map (`docs/architecture.md`)

New rows: « Audio upload rules (media type, aliases, size, accept, text merge) » → `domain/stt`; « Transcription of a voice memo (checks, aiport call, nothing stored) » → `services/voice_memo`; « In-memory multipart parsing of the upload » → `web/uploads`; « Voice memo route » → `web/routes/voice_memo`. Extended rows: `services/stt` (`transcribe`, `Transcript`, `STT_ERROR_CODES`), `services/aiport` (`POST /api/stt/transcriptions`), `services/aiport_settings` (`stt_limits` cache), `web/security` (the one upload exception), `web/requests` (`stt`), `web/ai` (`require_stt`, `voice_memo`).

### 5. Error handling

| Case | Where | What the user sees | Left behind |
|---|---|---|---|
| No STT profile | page / route | no field; the route answers 404 | nothing |
| File over 25 MiB + 64 KiB | middleware 413 | slot `data-message` « envoi impossible, au plus {size} » | nothing (body refused while counting) |
| File over the aiport limit, under the bound | service | `stt_too_large` with the size | nothing |
| Type not accepted | service, then aiport 415 | `stt_unsupported` | nothing |
| Empty file, no file part | service / route | `stt_no_file` | nothing |
| Profile not granted (limits or 403 / 404) | service / aiport | `stt_profile` | nothing; limits cache dropped |
| 401, 429, 502, 503, 504, unreachable, read timeout | aiport | `ai_input.error.ai_*` | nothing |
| htmx timeout (server stuck) | browser | slot `data-message` | nothing |
| Silence | service | `stt_empty` | nothing |
| Success | — | text appended, focus on it | nothing until « Analyser » (then the A1 / V1 raw input stores the text only) |

The audio exists only in memory: the middleware's buffered body, the parser's in-memory spool and the httpx request, all released at the end of the request. It is never logged (no size, name or text in a log line).

## Rejected options

- **In-page recording** (`MediaRecorder`): needs a secure context (HTTPS) and a script; the user settled on file import over HTTP (D-013, D-210).
- **One upload route per page** (`/repas-texte/memo`, `/seance-texte/memo`): two exceptions to invariant 11 instead of one; the route serves both through `cible`.
- **Base64 audio in a JSON body**: keeps invariant 11 literally but needs a script to read the file (no script for business I/O, D-034), inflates the body by a third, and still needs a large-body exception.
- **The exception keyed on a path prefix, or on any multipart body**: widens the surface; the rule is one exact path, one method, one media type, `HX-Request` required.
- **The middleware reading aiport's `max_file_bytes`**: a network call (or a shared cache) in the security layer; a fixed bound there and the precise limit in the service is simpler and safe.
- **Starlette's `request.form()` as is**: spools a part above 1 MiB to a temporary file on disk, which can survive a crash; the subclass keeps it in memory.
- **A hand-written multipart parser**: a second implementation of a solved, security-sensitive problem; `python-multipart` is what Starlette and aiport use.
- **Forwarding the stream to aiport without buffering**: Upkeep could not check the size, type or profile first, and the middleware already buffers (bounded).
- **Replacing the text field's content**: loses a typed start or a previous memo; append is the default, to confirm.
- **New `LlmError` codes in `LLM_ERROR_CODES`**: the meal and report pages would show messages for codes they never get; `STT_ERROR_CODES` is the transcription-only set.
- **Using the LLM timeout for the transcription**: a long memo legitimately takes longer; aiport's `limits.timeout_seconds` is the contract value.
- **Caching the limits for the process life regardless of settings**: a changed profile or gateway would keep stale limits; the cache follows the effective config and drops on save or on a limits-related failure.
- **Storing the audio or a transcription row**: the roadmap says the audio is forwarded then dropped and only the resulting text is stored, as typed text would be.

## Impacts

Decisions (`docs/decisions.md`, block « Release 2.2.0 — S1 speech-to-text »): D-290 (the one upload exception; supersedes the absolute form of D-034 / invariant 11 and the single 64 KiB limit of D-047 for that route), D-291 (`python-multipart`, in-memory parsing, the audio never stored, never logged), D-292 (`SttPort.transcribe`, the request shape, codes and timeout; refines D-086, D-162, D-210), D-293 (checks and limits cache), D-294 (UI and route), D-295 (tests and the live test).

Docs to update with the code:
- `CLAUDE.md` invariant 11, proposed wording: « **Every non-GET request is JSON** and passes the security middleware, except the one voice memo upload (`POST /memo-vocal`, multipart, D-290); no form-encoded body, no inline script or style, no external resource in pages (D-034). » The « Out of scope » line becomes « Audio recording in the page, photo input, OCR, …; text parsing and voice memo transcription through aiport are the only AI features (D-086, D-210, D-292) ». The commands list mentions `UPKEEP_LIVE_AIPORT_STT_PROFILE` / `UPKEEP_LIVE_AIPORT_STT_AUDIO`.
- `src/upkeep/web/CLAUDE.md` (JSON rule with the exception, new modules, `requests.stt`, `ai.require_stt` / `voice_memo`, templates), `src/upkeep/services/CLAUDE.md` (`stt`, `aiport`, `aiport_settings`, `voice_memo`), `src/upkeep/domain/CLAUDE.md` (`stt`).
- `docs/architecture.md` (map rows above; the security paragraph names the exception), `docs/ui-spec.md` (S1 section, by the ui-designer), `docs/deployment/nas.md` (the STT profile on the aiport page enables the field), `CHANGELOG.md`.
- `pyproject.toml` / `uv.lock`: `python-multipart>=0.0.20`.

Compatibility: no migration, no export change, no settings change; without an STT profile every page renders as in 2.1 / A2.

## Test plan

Fixtures: `tests/fixtures/audio/memo.m4a` (a few bytes, enough for the fake); `tests/support/fake_stt.py` `FakeAiport` (`run`, `models`, `stt_profiles`, `transcribe` with a scripted `Transcript` or `LlmError`, recording the calls), reused by the S1 tests (the A2 test fakes may move to it if the duplicate-code check flags them).

**Unit — `tests/unit/test_stt_domain.py`**
- `media_type`: `audio/x-m4a`, `audio/m4a`, `Audio/MP4; codecs=x` → `audio/mp4`; empty or octet-stream with `memo.M4A` → `audio/mp4`; unknown extension → `application/octet-stream`; no name.
- `upload_problem`: each code in order, octet-stream passes, a type matching only through an alias of `media_types` passes, the boundary (`max_bytes` passes, `+1` refused).
- `effective_max_bytes` (aiport smaller, larger), `accept_attribute` (types, aliases, extensions, stable order), `appended` (blank, trailing spaces, newline join), alias map pinned against the contract list.
- `test_layering.py` still passes (domain pure).

**Unit — `tests/unit/test_aiport_client.py` (extended, `httpx.MockTransport`)**
- Request shape: `POST …/api/stt/transcriptions`, `multipart/form-data`, exactly one `file` part with filename `audio` and the given content type, `profile`, `language` present only when set, bearer header, no JSON body; the read timeout is `timeout_seconds + 30` (from `request.extensions["timeout"]`).
- Answer: `text`, `language`, `id` read; extra fields ignored; invalid JSON or missing `text` → `ai_failed`; empty `text` returned as is.
- Every status: 401 `ai_auth`, 403 / 404 `stt_profile`, 413 `stt_too_large`, 415 `stt_unsupported`, 422 `stt_rejected`, 429 `ai_busy`, 502 / 503 `ai_unavailable`, 504 `ai_timeout`, 500 `ai_failed`, with `upstream_code` read; `httpx.TimeoutException` → `ai_timeout`, `ConnectError` → `ai_unreachable`. The existing `run` / `models` / `stt_profiles` mappings unchanged (regression).
- Log capture: no key, no audio bytes, no text, no file name.

**Unit — `tests/unit/test_security.py` (extended, `FakeApp`)**
- `POST /memo-vocal`, multipart, `HX-Request: true`: passes with a body of 1 MiB and of exactly `MAX_UPLOAD_BYTES`; `MAX_UPLOAD_BYTES + 1` refused 413 by `Content-Length` and, without a length, while counting a chunked body.
- The same multipart body refused 415 when: no `HX-Request`; method `PUT`, `PATCH`, `DELETE`; path `/memo-vocal/`, `/memo-vocal/x`, `/memo-vocalx`, `/MEMO-VOCAL`, `/repas-texte`, `/seance-texte`; `?a=1` keeps the path and passes.
- `POST /memo-vocal` with `application/x-www-form-urlencoded`, `text/plain`, no content type → 415; with JSON → passes the media check and keeps the 64 KiB limit (65 537 bytes → 413).
- Cross-site `Origin` or `Sec-Fetch-Site: cross-site` on the upload → 403; bad `Host` → 400.
- Every other path keeps 64 KiB (`MAX_BODY_BYTES + 1` → 413).

**Unit — `tests/unit/test_uploads.py`**: a 2 MiB part is parsed with `tempfile.TemporaryFile`, `NamedTemporaryFile` and `mkstemp` patched to raise (proves no disk); two `file` parts, three fields, a malformed body → 422; the form is closed after reading.

**Integration — `tests/integration/test_voice_memo_service.py`** (real database, fake factory through `AiportRuntime`)
- No profile → `stt_not_configured`; limits fetched once for two calls, refetched after `save` and after a `stt_unsupported` failure, not cached after an `LlmError`.
- Each pre-check refuses without calling `transcribe` (fake records no call); silence → `stt_empty`; success passes profile, language, normalised type and `limits.timeout_seconds`.
- Row counts of every table unchanged after success and after each failure.

**Integration — `tests/integration/test_voice_memo_web.py`** (TestClient, paired device, `create_app(aiport=…)`)
- Without an STT profile: `/repas-texte` and `/seance-texte` show no memo form; `POST /memo-vocal` → 404. With one: both pages show the form with the size hint, `accept`, the `hx-request` timeout from the fake limits, `hx-ext="ignore:json-enc"`, `hx-encoding`, `hx-include="#texte-saisie"`, a status slot first.
- Uploading `memo.m4a` (`audio/x-m4a`) with `cible=meal` and an existing `text`: `200`, the memo form back with the « ok » slot, `#texte-champ` out of band holding `existing\ntranscript` with the meal label; then `POST /repas-texte` with that text reaches the draft (fake LLM), as in A1. Same for `cible=session` and the V1 parse.
- Each failure (too large by the aiport limit, unsupported type, no file, empty file, silence, each `LlmError` code, timeout) answers `200` with its French message and no `#texte-champ` swap; `raw_input` and every other table unchanged; unknown `cible` → 422; JSON body on `/memo-vocal` → 422.
- Unpaired → 401 / redirect; cross-site origin → 403.
- Every route of `app.routes` with a non-GET method: a multipart body is refused 415 except `POST /memo-vocal`, and a 65 537-byte JSON body is refused 413 everywhere including `/memo-vocal` (route introspection, so a new route is covered automatically).
- The template audit (every `hx-post` in an element holding a slot) passes with the new form.

**E2E — `tests/e2e/test_voice_memo_pages.py`** (Chromium and WebKit, 360 and 1280 px): `set_input_files` with the fixture on each page fills `#texte-saisie` (appended to typed text), the date and meal chosen before are kept, focus is on the text, « Analyser » then reaches the draft; an error message shows in the memo slot; no horizontal scroll at 360 px; no CSP violation in the console.

**Live — `tests/live/test_aiport_live.py` (extended, `live`, excluded by default)**: `test_a_real_aiport_transcribes_a_memo`, skipped without `UPKEEP_LIVE_AIPORT_STT_PROFILE`; the audio is `UPKEEP_LIVE_AIPORT_STT_AUDIO` (a real memo path from the user's shell, non-empty text expected) or else a one-second silent WAV generated in the test with `wave` (a `Transcript` with a `str` text expected, possibly empty). *(user validation)* Import a real Voice Memo on the iPhone.

**Performance**: none new; the page render adds one cached `GET /api/stt/profiles` per user and config (fake in tests).

## UI design

Task: the user dictated a memo on the iPhone (Voice Memos) and wants the words in the text field without retyping, then the usual review and « Analyser ». The one decision: is the transcription right (they read and correct it in the field). Information needed: that the import is running (it can last minutes), that it worked, where the text went, or why it failed and what to do. No approval needed: roadmap S1, D-290 to D-295; no new dependency, script, colour, token or breakpoint.

### Placement and structure (both pages)

The memo form `#memo-formulaire` is a sibling placed between the intro and `#texte-formulaire` (never nested). The text field stays first in the capture form, so the existing autofocus and V1 dictation hint are unchanged; the memo block is a quiet secondary alternative above it.

```
360 px                                  1280 px (column max --text-max, as A1)
+------------------------------+        +--------------------------------------+
| Décrire un repas             |        | Décrire un repas                     |
| intro                        |        | intro                                |
| [slot: message, hidden]      |        | [slot: message, hidden]              |
| Importer un mémo vocal       |        | Importer un mémo vocal               |
| [ Choisir un fichier ] none  |        | [ Choisir un fichier ] none          |
| Formats ... max 25 Mo.       |        | Formats ... max 25 Mo.               |
| (Transcription en cours.)    |        | (Transcription en cours.)            |
|------------------------------|        |--------------------------------------|
| [slot A1]                    |        | existing capture form, unchanged     |
| Ce que vous avez mangé       |        +--------------------------------------+
| textarea ...                 |
+------------------------------+
```

- Components: `form_status()` (first child, `data-message` = `ai_input.error.stt_upload_failed`), `.field` with `label.field__label` « Importer un mémo vocal » for `#memo-fichier`, a native `<input type="file" class="input input--file">` (`aria-describedby="memo-aide"`), `p.field__hint#memo-aide`, `p.loading[role=status]` (existing component, shown by CSS under `.htmx-request`). Hidden `cible`. No submit button: choosing the file starts the upload (`hx-trigger="change"`); after any answer the form is re-rendered with an empty input, so choosing the same file again retries. There is no `voice_memo.submit` key and no « Transcrire » button (§3 agrees).
- `hx-disabled-elt` also covers `#texte-saisie`: the text is read at request time by `hx-include`, and a character typed meanwhile would be lost when the field is swapped. The capture form buttons stay disabled too, so no « Analyser » on a half-merged text.
- Style (`components.css`, tokens only): `.input--file` full width, `min-height: var(--target-min)` (48 px), `::file-selector-button` same height, padding and `--accent` border as secondary `.button`, `margin-inline-end: var(--space-2)`; label and file name wrap (`overflow-wrap: anywhere`); `.memo` has a `--border` bottom separator and block margin below. Light and dark come from tokens; focus ring is the global one.

### States

- Idle: as above. Field absent (no markup, no gap) when no STT profile.
- Loading: the form gets `.htmx-request`: the `.loading` text appears, the file input, the text field and « Analyser » are disabled. Text: « Transcription en cours. Un long mémo peut prendre plusieurs minutes. Gardez cette page ouverte. » (`role=status`, so it is read when it appears). No spinner, no progress bar (no data to show); the existing pulse stops under reduced motion.
- Success (200): the memo form back, empty, slot `kind="ok"` « Transcription ajoutée au texte. Relisez-la avant d’analyser. »; the `#texte-champ` wrapper swapped out of band with `appended` text, label and hints intact; the same sentence in `#annonce` (the one announcement; the slot is not a live region). Focus: `autofocus` on `#texte-saisie` (cursor at the end, so the user reviews and the keyboard opens; accepted on iPhone since the next action is reading and correcting). Variant over 2 000 characters: « Transcription ajoutée, mais le texte dépasse {max} caractères. Raccourcissez-le avant d’analyser. » (the existing `text_too_long` refusal still guards « Analyser »).
- Refusal (200, D-050): the memo form back, slot `kind="error"` with the message, same text in `#annonce`, `autofocus` on `#memo-fichier`; the text field is untouched; typed text and date and meal are untouched (they are outside the memo form).
- Request failure (413 or 415 from the middleware, network, htmx timeout): `request-errors.js` fills the slot with `data-message`, announces it, focuses the first visible field; the form is not swapped, so the input keeps the file name, and choosing another file fires `change`.
- Keyboard and focus order: h1, intro, slot, file input, then the text field, date, meal chips, « Analyser ». The file input is reachable by Tab and opens the picker with Enter or Space.

### Errors (key `ai_input.error.<code>`; aiport-side codes reuse the existing `ai_*` keys)

| Case | Key | French |
|---|---|---|
| Over the limit (Upkeep or aiport) | `stt_too_large` (`{size}`) | Ce fichier est trop volumineux. Taille maximale : {size}. |
| Type not accepted (domain or 415) | `stt_unsupported` | Ce format audio n’est pas accepté. Importez un mémo vocal en m4a, mp3 ou wav. |
| No file or empty file | `stt_no_file` | Le fichier est absent ou vide. Choisissez un mémo vocal. |
| Profile not allowed or not found | `stt_profile` | La transcription n’est pas disponible avec ce profil. Vérifiez le profil de transcription dans les réglages aiport. |
| aiport refuses the file (422) | `stt_rejected` | Le service a refusé ce fichier. Essayez un autre mémo. |
| Silence | `stt_empty` | Aucune parole détectée dans ce mémo. Votre texte n’a pas changé. |
| No STT profile (race with settings) | `stt_not_configured` | La transcription n’est pas configurée. Ajoutez un profil de transcription dans les réglages aiport. |
| Middleware 413 / 415, network, htmx timeout (slot `data-message`) | `stt_upload_failed` (`{size}`) | Envoi ou transcription impossible. Vérifiez la connexion et que le fichier fait au plus {size}, puis réessayez. |
| 401, 429, 502, 503, 504, unreachable, read timeout | existing `ai_auth`, `ai_busy`, `ai_unavailable`, `ai_timeout`, `ai_unreachable`, `ai_failed` | unchanged texts |

No message blames the user for a server fault; each says what to do next. « Profil masqué » (no STT profile) shows no error at all: no field.

### Strings (`fr.json`)

| Key | French |
|---|---|
| `voice_memo.label` | Importer un mémo vocal |
| `voice_memo.hint` (`{size}`) | Fichier audio (m4a, mp3, wav), au plus {size}. Il n’est pas conservé : seul le texte est ajouté ci-dessous. |
| `voice_memo.loading` | Transcription en cours. Un long mémo peut prendre plusieurs minutes. Gardez cette page ouverte. |
| `voice_memo.done` | Transcription ajoutée au texte. Relisez-la avant d’analyser. |
| `voice_memo.done_too_long` (`{max}`) | Transcription ajoutée, mais le texte dépasse {max} caractères. Raccourcissez-le avant d’analyser. |
| `ai_input.error.stt_*` | the table above |

`{size}` is `show.file_size` (« 25 Mo »), `{max}` goes through `number` (U+202F grouping). The existing `ai_input.dictation_hint` stays on the text field untouched.
