# A2 — aiport settings screen (design note)

Status: APPROVED FOR AUTONOMOUS MODE (scope and storage settled by the user on 2026-12-19; supersedes part of D-086 and D-161 through D-270, which the roadmap item itself announces)

## Context

Request: let the user connect Upkeep to aiport from a page (`/reglages/aiport`) instead of editing `config.yaml` and `.env`, with the database value winning field by field over the file defaults, a write-only API key, a « Tester la connexion » check, and changes taking effect without a restart (roadmap « Release 2.2.0 », A2).

Current state:
- `config.AiportSettings` (`base_url`, `model`, `api_key`, `timeout_seconds`) is loaded once from the `aiport:` section and the `.env` key (D-161); a section without the key is a `ConfigError`. The URL rule (`_base_url`), the alias regex (`_AIPORT_ALIAS`) and the timeout range live in `config.py`.
- `cli._llm` builds one `AiportClient` at start; `create_app(..., llm=)` stores it on `app.state.llm`; `templates.globals["ai_enabled"]` is set once in `web/app.py`; `web/requests.llm`, `web/ai.require_llm` and `web/ai.timeout_ms` read `app.state` (the last one reads `Settings.aiport.timeout_seconds`).
- `services/aiport.AiportClient` is the only httpx importer (`POST /api/runs`, D-162).
- `app_setting` is a per-user text key / value table; the export excludes columns listed in `storage/export.SECRET_COLUMNS` (column granularity, not rows).

## Chosen design

### Data: a dedicated table `aiport_setting`, revision `0011`

New root table (`storage/schema.aiport_setting`, migration `storage/migrations/versions/0011_aiport_setting.py`, `revision = "0011"`, `down_revision = "0010"`), at most one row per user:

| Column | Type | Rule |
|---|---|---|
| `id` | integer PK | |
| `user_id` | integer, not null, indexed | unique (`uq_aiport_setting_user_id`) |
| `base_url` | text, null | null = use the file default |
| `model` | text, null | idem |
| `api_key` | text, null | idem (the `.env` key); never exported |
| `timeout_seconds` | integer, null | `CHECK (timeout_seconds IS NULL OR timeout_seconds BETWEEN 5 AND 300)` |
| `stt_profile` | text, null | no file default (new setting) |
| `stt_language` | text, null | no file default; null = aiport decides |
| `updated_at` | text, not null | `domain/timestamps` UTC text |

Why a table and not `app_setting`: `SECRET_COLUMNS` excludes a column, so `("aiport_setting", "api_key")` keeps the key out of JSON and CSV exports with the existing one definition; an `app_setting` row `aiport.api_key` would need a row filter in the export (a second exclusion mechanism). A typed integer timeout gets a `CHECK`. The migration is a plain `create_table` (no batch, no rebuild); its downgrade drops the table (only settings, the file defaults remain; dev only). Postgres-compatible. Export stays `format_version` 2 (D-234: an added table is not a bump).

### Domain: `domain/aiport_settings.py` (new, pure)

- Moved here from `config.py` (one rule, one place; `config` imports them): `ALIAS_PATTERN` (the model alias regex, also used for the STT profile name), `TIMEOUT_RANGE` (5–300), `DEFAULT_TIMEOUT` (60), `base_url(value) -> str | None` (the http(s) URL rule, trailing slash dropped; None when invalid; `config._base_url` raises its `ConfigError` on None).
- `AiportConfig` (frozen): `base_url`, `model`, `api_key` (`repr=False`), `timeout_seconds`, `stt_profile`, `stt_language`, each optional except the timeout; properties `llm_ready` (URL, model and key set) and `stt_ready` (URL, key and profile set).
- `AiportStored` (frozen): the stored row as values, with `has_key: bool` instead of the key for views; the key itself only in `AiportConfig`.
- `effective(defaults: AiportConfig | None, stored: AiportStored | None, stored_key: str | None) -> AiportConfig`: field by field, the stored value when not None, else the default.
- `KEY_ACTIONS = ("keep", "replace", "clear")`, `KEY_MAX = 512`.
- `aiport_draft(raw_url, raw_model, raw_timeout, raw_profile, raw_language, key_action, raw_key) -> AiportDraft` through `catalog.text_input` / `choice_input` / `unit_input` (no private parser): every field optional (empty = cleared, the default applies); problems `bad_url`, `bad_alias` (model and profile), `timeout_range`, `bad_language` (`^[a-z]{2,3}$` after lower-casing, per the confirmed contract), `key_required` (replace with an empty key), `bad_key` (whitespace or control character, over `KEY_MAX`), `invalid_choice` (key action). Every problem at once (`CatalogError`).
- `check_outcome(code: str | None) -> str`: an `LlmError` code (an alias absent from `GET /api/models` is `unknown_alias` too) (or None for success) → outcome key `ok`, `wrong_key` (`ai_auth`), `unknown_alias` (`ai_config`), `unreachable` (`ai_unreachable`), `timeout` (`ai_timeout`), `busy` (`ai_busy`, `ai_unavailable`), `failed` (else). Plus `profile_outcome(profile, granted) -> "ok" | "unknown_profile"` and the not-run outcomes `incomplete` and `no_profile`.

### Storage: `storage/aiport_settings.py` (new)

`get(connection, user_id) -> Row | None`, `save(connection, user_id, values, now_text)` (insert or update the one row; `values` the draft's columns; the key column written only for `replace` / `clear`, untouched for `keep`). No rule. `storage/export.SECRET_COLUMNS` gains `("aiport_setting", "api_key")` with the docstring updated (« backups keep it for restore »).

### Services

- `services/stt.py` (new, no I/O, the S1 seam): `SttProfiles(max_file_bytes, max_audio_seconds, timeout_seconds, media_types: tuple[str, ...], profiles: tuple[str, ...])`, `SttPort` protocol (`stt_profiles() -> SttProfiles`, raising `LlmError`; S1 adds `transcribe`). `AiportPort` = `LlmPort` + `SttPort` (protocol), what the factory returns.
- `services/aiport.AiportClient` gains `stt_profiles()`: `GET {base_url}/api/stt/profiles` with the bearer key, read per the confirmed contract below (`limits` the mapping of ints `max_file_bytes`, `max_audio_seconds`, `timeout_seconds` plus `media_types` a tuple of strings; `profiles` the `profile` names; extra fields ignored), same status → code mapping and log line (code and status only). It stays the only httpx importer. A classmethod `from_config(config: AiportConfig)` is the one construction (cli passes it as the factory).
- `services/aiport_settings.py` (new): `AiportRuntime(engine, defaults: AiportConfig | None, factory: Callable[[AiportConfig], AiportPort] | None)`:
  - `config(user_id) -> AiportConfig` — effective settings, cached per user (dict under a `threading.Lock`; routes run in the thread pool); read in a `db.read_transaction` on a miss.
  - `llm(user_id) -> LlmPort | None` — the client when `llm_ready`, built by the factory and cached with the config it was built from (rebuilt only when the effective config changes); `stt(user_id) -> SttSettings | None` (`client`, `profile`, `language`, `timeout_seconds`) when `stt_ready` — what S1 reads.
  - `page(user_id) -> AiportPage` (stored values, `has_key`, the file defaults with `default_has_key`, readiness flags) for the form; never the key.
  - `save(user_id, form, now) -> AiportPage` — `aiport_draft`, one `engine.begin()`, then invalidates the user's cache entry; a `CatalogError` writes nothing.
  - `check(user_id) -> ConnectionReport(llm: str, stt: str)` — on the saved effective settings (the page says so): `incomplete` without a call when not `llm_ready`; else `GET /api/models` (`AiportClient.models() -> tuple[str, ...]`, the granted aliases; no paid run) and `unknown_alias` when the alias is not in it then, when a profile is set, `stt_profiles()` and `profile_outcome`; `no_profile` otherwise. Never inside a transaction. The STT call is skipped (`unreachable` reused) when the run was `unreachable`.
  - `AiportRuntime.fixed(llm: LlmPort | None)` — a runtime that always answers that adapter (existing tests that pass `llm=` keep working; no storage read).

### Config: `config.py`

`AiportSettings.api_key` becomes `str | None`: a section with `base_url` and `model` but no key in `.env` now loads (the page can supply the key); a named `api_key_secret` that is absent stays fine, an empty `.env` value is None. Validation calls the moved domain rules (same messages). `AiportSettings.as_defaults() -> domain AiportConfig` is the one mapping.

### Web

- `web/app.create_app(settings, engine, *, clock, run_scheduler=True, llm=None, aiport=None)`: `app.state.aiport` is `aiport` or `AiportRuntime.fixed(llm)`; `app.state.llm` and the static `ai_enabled` global are removed.
- `web/requests.aiport(request) -> AiportRuntime`; `requests.llm(request)` reads `aiport(request).llm(device_user(request))`; new `requests.ai_enabled(request)` (False when the request has no paired device, e.g. `/appairage` or an error page).
- `web/rendering.render` puts `ai_enabled` in the context when the caller did not (one cached lookup, no query on a cache hit).
- `web/ai.timeout_ms` reads `aiport(request).config(user).timeout_seconds`.
- `web/routes/aiport_settings.py` (new router, not gated by `require_llm`):
  - `GET /reglages/aiport` → `settings_aiport.html` (form, key hint « clé enregistrée » / « clé du fichier .env » / « aucune clé », each file default shown as a hint, the backup note, the check button).
  - `PATCH /reglages/aiport` (`AiportBody`: `base_url`, `model`, `timeout_seconds`, `stt_profile`, `stt_language`, `key_action`, `api_key`, each `str | None`, `max_length` bounded) → `settings_aiport_form.html` saved or refused `200` (D-050). A refused form is re-rendered without the key (the key input always renders empty).
  - `POST /reglages/aiport/verification` → `settings_aiport_check.html` (two lines: LLM, STT; messages `aiport_settings.check.<outcome>`), htmx timeout from `timeout_ms`.
- `settings.html` gains a section « aiport » with a link to `/reglages/aiport` (summary: connected or not). `_nav.html` is not touched (U2).
- Strings: `aiport_settings.*` in `locales/fr.json`, keys added to `docs/ui-spec.md` by the ui-designer.

### CLI

`cli._llm` is replaced by `_aiport_runtime(settings, engine)` → `AiportRuntime(engine, settings.aiport.as_defaults() if settings.aiport else None, AiportClient.from_config)`, passed as `create_app(..., aiport=)`.

### Error handling and secrecy

- The key is never rendered, never in a log line (adapter logs code and status only; no route logs a body), never in an error message (a refused save names fields, not values), never exported. The 422 answer is the stable `{"error": "invalid_request"}` / error page and does not echo the body. `AiportConfig` and `AiportClient` reprs omit it.
- A refused save writes nothing; a failed check writes nothing. An unreachable aiport after a save leaves the entry points visible (readiness is about settings, not reachability) and the existing A1 / V1 error pages apply.
- Snapshots (`VACUUM INTO`) contain the key; restore needs no change. A restored 2.1.0 snapshot is at `0010` and is upgraded to `0011` by `cli._upgrade` (empty table: file defaults apply).

## Rejected options

- `app_setting` rows `aiport.*`: the key would need a row-level export filter beside `SECRET_COLUMNS`, and the timeout would be untyped text.
- Rebuilding the client on every request: no query is needed on a cache hit; a single-process server and a stopped-server restore make the in-memory cache exact.
- Reading `config.yaml` again on save, or writing the page values into `config.yaml` / `.env`: invariant 4 and the user decision (database).
- Testing the unsaved form values: it would send the key again and duplicate validation; the check runs on what is saved.
- A minimal paid `POST /api/runs` for the LLM check: `GET /api/models` (confirmed contract) answers whether the alias is granted at no cost.
- Encrypting the key at rest: the encryption key would sit on the same disk; the snapshot statement on the page is the honest guarantee.
- An `httpx` call in the new service or the web layer: `services/aiport` stays the only importer.

## Impacts

- Decisions D-270 to D-275 (appended to `docs/decisions.md`); D-270 supersedes the settings part of D-086 and the « section without key is an error » part of D-161.
- Docs: `docs/architecture.md` (flow « aiport settings », Configuration paragraph, responsibility map rows: aiport settings rules `domain/aiport_settings`, effective settings and adapter `services/aiport_settings.AiportRuntime`, STT port `services/stt`, aiport settings queries `storage/aiport_settings`, `SECRET_COLUMNS` row, `web/requests` row, `config.AiportSettings` row), the four package `CLAUDE.md` files (`domain`, `storage` incl. migration list, `services`, `web`), `config.example.yaml` comments (the section is now optional defaults), `docs/ui-spec.md` (ui-designer), `CHANGELOG.md`.
- `tests/unit/test_layering.py`: no new allowance (`services/aiport_settings` imports `domain`, `storage`, `services`).
- Compatibility: an existing `aiport:` section with its `.env` key works unchanged (empty table → defaults). Export format 2 unchanged. Restore of 2.1.0 snapshots works through the upgrade.

## Test plan

- Unit `test_aiport_settings` (domain): `effective` field by field (stored wins, None falls back, key separately), `llm_ready` / `stt_ready`, `aiport_draft` every problem code and all-at-once, URL rule cases moved from the config tests, `check_outcome` for each `LLM_ERROR_CODES`, `profile_outcome`.
- Unit `test_config`: a section without key loads (`api_key` None), existing messages unchanged.
- Unit `test_aiport` (adapter, `httpx.MockTransport`): `stt_profiles` success (strings and objects), 401 → `ai_auth`, 404 → `ai_config`, transport error, malformed body → `ai_failed`; the key never in `caplog`.
- Integration `test_aiport_settings_service`: save / page / effective / cache invalidation (a second `llm()` returns a rebuilt client after a save, the same one otherwise); `check` with a fake factory: success, wrong key, unknown alias, unknown profile, unreachable, timeout, incomplete, no profile.
- Integration migration: upgrade `0010` → `0011` keeps every row of a populated `0010` database (row counts per table equal) and creates an empty `aiport_setting`; downgrade drops it; `check` constraint on timeout.
- Integration export: `tests/support/populated.py` adds an `aiport_setting` row with a sentinel key; JSON and CSV contain the table without `api_key` and the sentinel appears nowhere in the bytes; round trips unchanged.
- Integration restore: a snapshot at `0010` (2.1.0 schema) restores and upgrades to `0011`.
- Web (`TestClient`, fake factory, no file `aiport:`): home and session page have no AI entry and `/repas-texte` is 404; after `PATCH /reglages/aiport` with URL, key, alias they appear and the routes answer, without rebuilding the app; clearing them hides them again. The key sentinel never appears in any response of the page, the fragment, a refused save, the check or `caplog`. Refused input re-renders `200` with field messages. `POST …/verification` shows the distinct messages. JSON-only and auth middleware cover the new routes (existing audits). File defaults only: page shows the hints, entry points visible.
- Existing A1 / V1 tests keep passing through `create_app(llm=fake)` (`AiportRuntime.fixed`).
- Live (`@pytest.mark.live`): `tests/live/test_aiport_live.py` gains a `stt_profiles` case read from `UPKEEP_LIVE_AIPORT_*` (plus an optional `UPKEEP_LIVE_AIPORT_STT_PROFILE`).
- Browser: the page at 360 px, keyboard path to « Remplacer » / « Effacer » / « Tester la connexion ».

## Confirmed aiport contract (read from christophebnx/aiport main, 2026-12-19)

- `GET /api/models` → `{"models": [{"alias", "provider", "provider_model", "description", "default", "payload_schema"}]}`: the aliases the caller is granted. « Tester la connexion » checks the LLM alias against this list (no paid run). 401 on a wrong key.
- `GET /api/stt/profiles` → `{"contract_version": 1, "limits": {"max_file_bytes", "max_audio_seconds", "timeout_seconds", "media_types": [..]}, "profiles": [{"profile", "kind", "provider", "model", "description"}]}`. Header `X-AIport-STT-Contract`. 401 on a wrong key.
- STT profile name: same slug as the model alias, `^[a-z0-9][a-z0-9._-]{0,63}$`.
- STT language: a Whisper language code (`en`, `fr`, ...), any case accepted by aiport, lower case after; Upkeep stores it lower case and checks `^[a-z]{2,3}$` (aiport validates the exact list).
- `POST /api/stt/transcriptions` (S1): multipart `file` (exactly one), `profile`, optional `language`; errors `stt_profile_not_found` 404, `stt_profile_not_allowed` 403, `stt_file_too_large` 413, `stt_unsupported_file` 415, `stt_engine_unavailable` 503, `stt_timeout` 504.

## UI design

No approval needed: the page is the roadmap A2 item and the storage decision is the user's (2026-12-19). No new dependency, script, colour or breakpoint. French texts: `docs/ui-spec.md`, « A2 — aiport settings », and `web/locales/fr.json` (`aiport_settings.*`, `settings.aiport_heading`, six `catalog.error.*` codes; already added).

### Task and decision

Task: connect Upkeep to aiport once (desktop, rarely; the phone only to check). Decision: « is it connected and what is missing? ». So the page answers first with the check, not the form: the form is short, the check button follows it, and its result says in plain words what to fix. Nothing here is on the session logging path.

### Layout

360 px (one column, labels above fields, buttons full width, ≥ 48 px, 8 px apart):

```
Réglages  (link back, `.inline-link`)
# Connexion à aiport
intro (muted)
┌ form#aiport-reglages (hx-patch /reglages/aiport) ─────────┐
│ [slot: « Réglages aiport enregistrés. »]                  │
│ Adresse d’aiport  facultatif                              │
│ [ http://...                       ]                      │
│ hint example / « Valeur du fichier : http://nas:8080. »   │
│ Modèle (alias)  facultatif  [ fast ]  hint + file default │
│ ── Clé API (fieldset) ──                                  │
│ Clé enregistrée.  (or Clé du fichier .env utilisée. /     │
│                    Aucune clé.)  La clé n’est jamais…     │
│ (•) Garder  ( ) Remplacer  ( ) Effacer                    │
│ [Nouvelle clé  ••••••••]   (shown only with Remplacer)    │
│ backup note (muted)                                       │
│ Profil de dictée vocale  facultatif  [ ]  hint            │
│ Langue de la dictée  facultatif  [ fr ]  hint             │
│ Délai maximal (secondes)  facultatif  [ 60 ] hint         │
│ [ Enregistrer ]  (primary)                                │
└───────────────────────────────────────────────────────────┘
## Tester la connexion
muted: test uses saved settings, no analysis
[ Tester la connexion ]
#aiport-verification (role=status): 
  Analyse de texte : <message>
  Dictée vocale : <message>
```

1280 px: same single column, form and check capped at `--text-max` (the profile form's rule); no second column (a settings page, not a dashboard).

### Components and helpers reused

`_form_status.html` slot, `_fields.html` (`described`, `field_error`, `field_hint`, `optional`, `oob_announce`), `.form`, `.field`, `.input`, `.choices.choices--row` + `.choice` (the key radios), `.section`, `.actions`, `.button--primary`, `.inline-link`, `.muted`. New templates `settings_aiport.html` (page), `settings_aiport_form.html` (swappable form, `hx-target="this" hx-swap="outerHTML"`), `settings_aiport_check.html` (result fragment). New CSS only in `pages/progress.css`-style small file `pages/aiport.css` (tokens only): the `:has()` reveal of the key input, `.aiport-check` result rows (label above message below 40rem, two columns from 40rem), `.aiport-settings .input` max width `--text-max`. Result rows carry the outcome as text, never as colour alone; the `ok` row uses the existing `.tag`-free plain text with a leading « ✓ » replaced by the label word « Connexion réussie » (no icon, no new colour); failures use the existing error text colour.

### Fields

All optional (empty = the file default applies), `autocomplete="off"`, `spellcheck="false"`, `autocapitalize="none"`, `autocorrect="off"`. Ids and names:

| Id | Name | Input | Notes |
|---|---|---|---|
| `aiport-url` | `base_url` | `type="url"`, `inputmode="url"`, `maxlength="200"`, `enterkeyhint="next"` | hint = example, then the file default line |
| `aiport-modele` | `model` | text, `maxlength="64"` | idem |
| `aiport-cle-garder` / `-remplacer` / `-effacer` | `key_action` | radios in `fieldset#aiport-cle-groupe` | see below |
| `aiport-cle` | `api_key` | `type="password"`, `autocomplete="new-password"`, `maxlength="512"`, `enterkeyhint="done"` | always rendered empty; visible only when `Remplacer` is checked |
| `aiport-profil-stt` | `stt_profile` | text, `maxlength="64"` | no file default: no default line |
| `aiport-langue-stt` | `stt_language` | text, `maxlength="10"` | idem |
| `aiport-delai` | `timeout_seconds` | text, `inputmode="numeric"`, `maxlength="3"` | hint « Entre 5 et 300. » + file default (« Valeur du fichier : 60. ») |

File default hint: the value read from `Settings.aiport` (never the key), or `aiport_settings.default_none` when the file has none. Each hint block is `<id>-aide` (a single `p.field__hint`, the example then the default sentence), so `aria-describedby` stays one hint plus the error.

Key group: `fieldset#aiport-cle-groupe` with legend « Clé API », first a status line (`p`, id `aiport-cle-etat`): `key_stored` when the database holds a key, else `key_env` when only the file side has one, else `key_none`, followed by `key_never_shown`. Radios (`.choices--row`): « Garder » (checked), « Remplacer », « Effacer »; « Effacer » is rendered only when the database holds a key, and then carries `aria-describedby` on a `key_clear_hint` line. When nothing is stored in the database the radios are not rendered: the `api_key` input is always visible, label « Nouvelle clé » → renamed by context to the legend, and the route sets `key_action` to `replace` when a key is typed (absent `key_action`, non-empty `api_key`) and `keep` otherwise; the page sends `key_action` only through the radios. With radios, the input appears through CSS `:has(#aiport-cle-remplacer:checked)` (no script; works in iOS Safari 15.4+, same technique as the home place switch); the input stays in the DOM when hidden but `hidden` state is by CSS `display: none`, so it is skipped by keyboard and screen readers. Choosing « Remplacer » does not move focus (the input is the next tab stop). An unreplaced key is never resent: the key is not in the body unless « Remplacer » is checked (the hidden input is empty anyway).

Backup note under the group, muted, `aiport_settings.key_backup_note`.

### States

- Empty database, no file section: every field empty, hints say « Aucune valeur dans le fichier. », key line « Aucune clé. », check says « Réglages incomplets… » (not an error page). Home and session pages show no AI entry.
- File defaults only: fields empty, hints show the file values; summary on « Réglages » « Configuré : modèle … ».
- Saved: the form is re-rendered, slot « Réglages aiport enregistrés. » (`kind="ok"`) and `#annonce`; the key input is empty and the radio back on « Garder »; the status line reflects the new state; the check result is cleared out of band (it described the old settings): the form swap also returns `#aiport-verification` emptied via `hx-swap-oob`.
- Refused (D-050): `200`, messages under fields by id (`aiport-url`: `bad_url`; `aiport-modele`: `bad_alias`; `aiport-profil-stt`: `bad_alias`; `aiport-langue-stt`: `bad_language`; `aiport-delai`: `timeout_range`; `aiport-cle`: `key_required` / `bad_key`; `aiport-cle-garder`: `invalid_choice`), nothing written, first invalid field focused (`autofocus`), « Remplacer » stays checked when the refusal is about the key and the typed text is not re-rendered. The entered values of the other fields are kept.
- Failure (network, 5xx): slot message from `data-message` (D-053), as the other forms.
- Check: `hx-post="/reglages/aiport/verification"`, `hx-target="#aiport-verification"`, `hx-swap="innerHTML"`, `hx-disabled-elt="this"`, `hx-indicator="#aiport-verification"`; `hx-request` timeout from `timeout_ms`. The group sits in `section[data-request-scope]` with a status slot first (request failures). Loading: while the request runs the region shows « Vérification en cours… » (a `.htmx-indicator`-free text kept in the region's `.aiport-check__running`, hidden by default, shown by CSS on `.htmx-request`; the button is disabled). Result region `#aiport-verification` is `role="status"` `aria-live="polite"`, always in the DOM, empty at first. One `ul.aiport-check` with two `li`: label (« Analyse de texte », « Dictée vocale ») and the outcome message from `aiport_settings.check.<outcome>`; the outcome key is also `data-outcome` for tests. Messages (parameters: `model`, `profile`, `seconds` = the effective timeout):
  - `ok` and `stt_ok`: success; `wrong_key`: ask to replace the key; `unknown_alias`, `unknown_profile`: name the value; `unreachable`: URL or server; `timeout`: says the seconds; `busy` and `failed`: retry; `incomplete`: address, alias and key needed (STT line then `not_run`); `no_profile`: nothing to test (a neutral line, not an error).
  - Failure outcomes put `role="alert"` on their `li` (read at once), success and neutral stay within the polite region.
  - STT is skipped (`unreachable` message reused) when the LLM line was `unreachable`.
- Check with unsaved edits: the intro says it uses the saved settings; no dirty-state logic.

### Keyboard and focus

Tab order: back link, URL, alias, key group (one stop for radios; arrow keys move; then `Nouvelle clé` when « Remplacer » is checked), STT profile, STT language, timeout, « Enregistrer », « Tester la connexion », header links are before main as elsewhere. Enter in a text field submits the save (native form). After a save the focus stays on « Enregistrer »'s place: `autofocus` on the button of the new form is not set (the slot and `#annonce` carry the news, as the profile form). After the check the focus stays on the button (re-enabled), result announced by the live region.

### Link section on « Réglages » (`settings.html`)

New `<section class="section settings" aria-labelledby="aiport-titre">` between « Estimation du 1RM » and « Données »: h2 `settings.aiport_heading` « aiport », muted `aiport_settings.section_intro`, a muted summary line (`summary_ready` with the effective alias when `llm_ready`, else `summary_missing`; readiness, not reachability) and a `.button` link « Régler aiport » → `/reglages/aiport` (48 px). No htmx on that page for it. `_nav.html` untouched.

### Style

Tokens only; no new colour, breakpoint or font. `pages/aiport.css` (a `<link>` in `{% block styles %}` of the two templates that need it): `.aiport-settings .input { max-width: var(--text-max) }`, the key input reveal (`:has()`), `.aiport-check` list (no bullets, `gap: var(--space-2)`; from 40rem a two-column grid `12rem 1fr`), `.aiport-check__running` hidden except under `.htmx-request`. Touch: radios use `.choice` (48 px rows), both buttons 48 px.

### Accessibility checks

Every field has a visible `label` (the group a `legend`); the hint and the error are tied by `aria-describedby`; `aria-invalid` on refused fields; the key input has `autocomplete="new-password"` so Safari does not offer to save or fill the aiport key as a login; results by `role=status` / `role=alert`; outcomes carry words, never colour alone; focus ring unchanged; no horizontal scroll at 360 px (long URL values wrap inside the input, hints wrap).
