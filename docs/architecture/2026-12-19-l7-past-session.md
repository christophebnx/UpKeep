# L7 — Log a session after the fact (design note)

Status: APPROVED FOR AUTONOMOUS MODE. The design narrows D-061 (« any action on a closed session redirects ») and D-067 (« no set is added to a closed session ») to requests that are not in past mode. The roadmap item L7 requires this, so no user approval is needed (CLAUDE.md, rule 6). Reversible choices are marked « default, to confirm » in D-280 to D-286.

## Context

The request: from home or the history, the user chooses a past date, a start time and an optional end time, plus a template or a free session. The session page then works as for a live session (prefill, steppers, ✓, ⭐). Closing keeps the chosen times. A live open session is not disturbed. Records, e1RM, volume, energy and goals count the session at its date. Roadmap: « Release 2.2.0 », L7.

Current state:
- `services/sessions.start` always starts at `now` and returns the open session when one exists (D-061).
- At most one session per user can be open. The partial unique index `uq_session_one_open` and the check `status_ended_at` enforce it (`open` ⇔ `ended_at IS NULL`).
- Only a committed dictated report creates a session on a past day (D-216). It goes through `record_session_in(..., closed=True)`, which closes the session at creation with `ended_at = started_at`. Its sets go through `record_set_in` with `completed_at` = the session start.
- Every logging service (`pick`, `change_exercise`, `set_form`, `confirm_set`, `block`, `unlogged_count`) opens the session row with `writable=True`, so a closed session raises `SessionError("session_closed")`. The routes then answer `HX-Redirect …?terminee=1`.
- `update_set`, `delete_set` and `save_settings` accept a closed session (`require_open=False`) but answer the closed detail (`SummaryView`, `session_detail_exercise.html`), not the live block.
- `show` returns `SummaryView` for any closed session.

A past session cannot be `open`. The unique index would refuse it while a live session is open (criterion 3). A new status or column would need migration `0012` plus a rebuild of the `session` check constraint.

## Chosen design

### Principle: a past session is closed at creation and logged in « past mode »

1. **Creation.** The session is inserted closed, as D-216 does: `started_at` = the chosen local date and start time in `calendar.time_zone` (D-065), stored in UTC. `ended_at` = the chosen end, or `started_at` when no end is given. A closed insert never meets `uq_session_one_open`, so a live open session is untouched and the two coexist. **No migration.** The head stays at whatever A2 sets (`0011`).
2. **Past mode.** The logging view of a closed session is the existing live `SessionView`, reached with `GET /seances/{id}?saisie=1`. Every htmx request from that page carries the header `X-Upkeep-Past: 1`:
   - `session.html` sets `hx-headers='{"X-Upkeep-Past": "1"}'` on the page's root element when `view.session.closed`;
   - htmx inherits the attribute, so no per-form change is needed;
   - it is JSON in an attribute, not script, so the CSP is unchanged (D-034).

   Plain links of the plan (session cards, « Suivant ») append `saisie=1` when `view.session.closed`.

   The services take `past: bool = False`. With `past=True` they:
   - accept a closed session for writes;
   - answer the live block instead of the closed detail.

   Without the marker, every current behaviour is unchanged: a write on a closed session redirects (D-061), and a correction answers the detail (D-067). There is no data marker of « a past session »: any closed session can be completed in past mode. The summary page links to it (D-284).
3. **Set time.** A set confirmed on a closed session gets `completed_at` = the session's `started_at`. On an open session it gets `now`, as today. This is the D-216 rule, made the one rule in `domain/sessions.set_time`.
4. **Closing.** « Terminer la saisie » in past mode runs the existing close flow. `services/sessions.close` is already a no-op on a closed session, so the chosen `started_at` / `ended_at` are kept. The route then redirects to the summary.

### Layers and modules

**domain/**
- `catalog.time_input(problems, name, raw, *, required=True) -> time | None`. It is the one time-of-day field parser: ASCII `HH:MM`, 00:00–23:59, as an `<input type="time">` sends it. A blank field gives `required` when `required`, else no problem. Anything else gives `bad_time`. It sits next to `date_input`, which stays the one date parser.
- `sessions.PastTimes(local_date: str, started_at: datetime, ended_at: datetime)`, a frozen dataclass with aware UTC datetimes.
- `sessions.past_times(problems, raw_date, raw_start, raw_end, now, tz) -> PastTimes | None`. It reports every problem at once:
  - the date goes through `catalog.date_input(problems, "date", raw_date, today)`, where `today = local_start(now, tz)[0]` (`required`, `bad_date`, `date_in_future`);
  - the start goes through `time_input(problems, "start", raw_start)` (`required`, `bad_time`);
  - the end goes through `time_input(problems, "end", raw_end, required=False)` (`bad_time`);
  - when the date and start parse: `started = datetime.combine(day, start, tzinfo=tz).astimezone(UTC)` (fold 0; a time skipped by a DST change is shifted as `zoneinfo` does). `started > now` gives `start_in_future` on `start`;
  - when an end is given and parses: `ended` is built on the same day. `ended <= started` gives `past_end_before_start` on `end` (`end_before_start` already means the nutrition plan period), and `ended > now` gives `end_in_future` on `end`;
  - a session crossing midnight is not supported (an end at 00:30 after a start at 23:30 is « before »). Default, to confirm.

  It returns `PastTimes(day.isoformat(), started, ended or started)`, or None when a problem was added. Seconds are 0. Strict comparison: the start may equal `now`.
- `sessions.set_time(now_text: str, started_at: str, ended_at: str | None) -> str` returns `now_text` when `ended_at is None`, else `started_at` (D-283).

**services/sessions.py**
- `_start_choices(connection, user_id) -> StartPage`: the body of `start_page` after the open-session branch (default location from the latest session, non-archived templates, `last_used`), with `open=None`. `start_page` calls it. New `past_page(engine, user_id) -> StartPage` calls it inside `db.read_transaction`, whatever is open.
- `_insert_plan(connection, session_id, slots)`: the loop over `rules.start_plan(...)` rows, extracted from `start`. Both `start` and `start_past` call it.
- `start_past(engine, user_id, template_id: int | None, location: str | None, raw_date: str | None, raw_start: str | None, raw_end: str | None, now: datetime, tz: tzinfo) -> int` runs in one `engine.begin()` transaction:
  - collects problems from `catalog.choice_input(location)`, `_start_slots` (`template_unavailable`) and `rules.past_times`, then calls `catalog.raise_if`;
  - inserts through `record_session_in` with `template_id` and `ended_at=to_text(times.ended_at)`;
  - calls `_insert_plan` and returns the id.

  It never reads or touches the open session.
- `record_session_in(connection, user_id, *, local_date, location, started_at, time_zone, ended_at: str | None, template_id: int | None = None) -> int`. The `closed: bool` argument is replaced by `ended_at`, so there is one way to say closed. `services/session_text._target_session` passes `ended_at=to_text(started) if closed else None`; its behaviour is unchanged.
- `past: bool = False` (keyword) is added to `show`, `pick`, `change_exercise`, `set_form`, `confirm_set`, `block`, `unlogged_count`, `update_set`, `delete_set` and `save_settings`:
  - `_session_row(..., writable=not past)`;
  - `show(..., past=True)` on a closed session returns `_view(...)`; an open session is shown as today whatever `past` says;
  - `confirm_set` passes `rules.set_time(to_text(now), row.started_at, row.ended_at)` to `record_set_in`;
  - `_answer(connection, user_id, session_row, row_id, *, past=False)` returns `_block` when the session is open or `past`, else `_summary`. `update_set` / `delete_set` / `save_settings` with `past=True` imply `require_open=False`;
  - `record_set_in` is unchanged: it already checks nothing about openness.
- `SessionInfo.closed` already exists. Templates read `view.session.closed` as the « past mode » flag; no new view field is added.

**web/routes/sessions.py**
- `PAST_HEADER = "X-Upkeep-Past"`; `_past(request) -> bool` is `request.headers.get(PAST_HEADER) == "1"`.
- `show_session` takes `saisie: str | None` and passes `past=saisie == "1"`. A closed session without it shows the summary as today.
- Every logging write and stepper route passes `past=_past(request)`, and so does the refusal re-render it calls (`set_form`, `show`, `block`, `detail`): `add_session_exercise`, `change_session_exercise`, `set_form`, `confirm_set`, `update_set`, `delete_set`, `save_settings`, `close_confirm`.
  - `update_set` / `delete_set` take the closed-detail branch only when `where.closed and not past`.
  - `save_settings` catches `session_closed` only when not past.
- `close_session` is unchanged (no-op when closed, then `HX-Redirect /seances/{id}`).

**web/routes/session_past.py** (new router; this area is new: the past form)
- `GET /seance-passee` renders `session_past.html` from `sessions.past_page`, with the date defaulting to yesterday (`requests.today - 1`), the start empty, the end empty, and errors `NO_ERRORS`.
- `POST /seance-passee` takes `PastBody {template_id, location, date, start, end}` (strings, `max_length` 200, JSON through `json-enc`) and calls `sessions.start_past(...)`:
  - success: `204` + `HX-Redirect: /seances/{id}?saisie=1#seance-plan`;
  - `CatalogError`: `200` with `session_past_form.html`, messages per input (D-050), ids `PAST_IDS = {"date": "passee-date", "start": "passee-debut", "end": "passee-fin", "location": "passee-lieu"}` and fallback `passee-modele`.
- The path follows the D-217 precedent: a path under `/seances/` would collide with `/seances/{id}`.

**web/templates and locales**
- `session_past.html` (page) and `session_past_form.html` (fragment, status slot first). They reuse the location chips and template buttons of `home_start_form.html` by extracting them into a macro in a new `_start_choices.html`, which both forms call. The buttons are the submitters, as on home.
- `home.html`: a link « Saisir une séance passée » (`/seance-passee`) in both states: under « Reprendre la séance » when a session is open, and in the start form otherwise.
- `history.html`: the same link in the page head.
- `session.html`, past mode:
  - `hx-headers` on the root element;
  - a notice with the date and times (`session.past_notice`);
  - « Terminer la saisie » instead of « Terminer la séance » (`session_actions.html`, `session_close*.html` receive `past`);
  - plan links in `session_plan.html` and `session_actions.html` carry `saisie=1`.
- `session_summary.html`:
  - a link « Ajouter des séries » (`/seances/{id}?saisie=1`) on every closed session (D-284);
  - when `ended_at == started_at`, it shows the date and start only (`session.summary_when_start`), not « 0 min ».
- `_nav.html` is not touched (U2 rewrites it).
- `fr.json` gains:
  - entry points and form: `home.past_session`, `past.title`, `past.date_label`, `past.start_label`, `past.end_label`, `past.end_hint`;
  - session pages: `session.past_notice`, `session.close_past`, `session.add_sets`, `session.summary_when_start`;
  - errors: `catalog.error.bad_time`, `catalog.error.start_in_future`, `catalog.error.end_in_future`, `catalog.error.past_end_before_start`.

  Texts come from the ui-designer and `docs/ui-spec.md`.

### Responsibilities reused / added to the map

Reused:
- `record_session_in` (extended), `record_set_in`, `start_plan`, `_start_slots`, `choice_input`, `date_input`, `local_start`, `close`;
- the live `SessionView` and all its templates;
- the closed detail.

Added to the responsibility map:
- « Time of day typed in a form »: `domain/catalog.time_input`;
- « Times of a session logged after the fact »: `domain/sessions.past_times`;
- « Completion time of a set (now, or the start of a closed session) »: `domain/sessions.set_time`.

`services/session_text._target_session` also calls `set_time` (implemented), so D-216 and `confirm_set` share the one rule.

Implementation notes: the e2e file is `tests/e2e/test_session_past_flow.py`; `session.summary_when_start` is implemented.

### Data format

No schema change and no migration. The export format is unchanged: a past session is an ordinary closed `session` row (`format_version` 2, D-234).

### Indicators at the session's date (nothing to change, checked)

- **History:** ordered by `started_at`, months by `local_date`.
- **Records (⭐) and e1RM:** `record_history` orders by `(completed_at, id)`, and the sets carry the past start.
- **Progress day table:** `local_date`.
- **Volume:** computed per session.
- **Energy:** `sessions_between` by `local_date`. A closed session uses `ended_at − started_at`. Without an end, the wall time is 0, which gives 180 s per set (D-172), as for a dictated past session.
- **Goals (G1):** read `record_history` and the energy days.
- **Consistency:** `local_date`.
- **Prefill and last settings:** they keep D-062. The latest *other* session by `started_at` may be later than the past date. Default, to confirm.

### Error handling

A refusal writes nothing: one transaction, and every problem is reported before the insert. An unknown or archived template gives `template_unavailable`, as at start. A deleted session in past mode gives 404, as today. A past-mode write on a session that is still open behaves as a normal live write.

## Rejected options

- **A new status (`past` / `editing`) or column, migration `0012`.** It needs a rebuild of the `session` checks and the unique index (as `0008` did), every reader of `status` to be reviewed, and a downgrade path. The closed-at-creation session already has every property L7 needs.
- **Creating the past session `open` when nothing is open.** It fails criterion 3 (a live session open) and would make it « the open session » for home, `start` and the report default target.
- **Allowing logging writes on every closed session with no marker.** The routes could not tell whether to answer the live block or the closed detail for a set edit or a settings change. It would also silently drop D-061's redirect for a session closed from another device.
- **A path prefix (`/seances/{id}/passee/...`) duplicating every logging route.** It doubles the router (invariant 2).
- **A `saisie=1` query on every htmx URL.** About 15 template edits, against one inherited `hx-headers` attribute.
- **Sets spaced in time, or `completed_at` = the end or a clamp of `now`.** Spacing invents data, as D-216 already rejected. `start` keeps D-216's rule, is deterministic, lies inside the session, and `(completed_at, id)` keeps entry order.
- **`ended_at` = the last set on closing when no end was given.** Sets carry no real time, so this would equal the start anyway.
- **Placing the form on home itself.** Home shows only « Reprendre » while a session is open, and would grow by three fields for a rare action.

## Impacts

- Decisions D-280 to D-286 (`docs/decisions.md`, section « Past session (L7…) »). They refine D-061, D-065, D-067, D-172 and D-216, and narrow D-061 / D-067 to non-past-mode requests.
- Docs:
  - `docs/architecture.md`: responsibility map rows above, and the `record_session_in` row;
  - `src/upkeep/{domain,services,web}/CLAUDE.md` module tables: the `catalog`, `sessions`, `session_text` rows, the `routes/sessions.py` and new `routes/session_past.py` rows, templates;
  - `docs/ui-spec.md`: a new « L7 — Past session » section, and the home, history and summary changes;
  - `CHANGELOG.md`.
- No `_nav.html` change and no migration, so no conflict with U2, A2 or S1.
- Compatibility: 2.1.0 databases and snapshots need nothing.

## Test plan

Unit tests:
- `tests/unit/test_catalog.py`, `time_input`: `18:00`, `00:00`, `23:59`; blank when required / optional; `24:00`, `7:5`, `18h`, `１８:００` (non-ASCII digits) give `bad_time`.
- `tests/unit/test_sessions.py` (domain), `past_times`:
  - yesterday 18:00–19:15 gives the UTC times (Brussels winter, +1 h);
  - no end gives `ended == started`;
  - tomorrow gives `date_in_future`;
  - today at a time after `now` gives `start_in_future`;
  - an end after `now` gives `end_in_future`;
  - an end equal to or before the start gives `past_end_before_start`;
  - a bad date plus a bad time give both problems;
  - a DST-transition day (last Sunday of March, 02:30) does not raise.
- `set_time`: open gives `now`; closed gives `started_at`.

Integration tests (`tests/integration/`), mapped to the Done-when criteria:

1. **Yesterday 18:00–19:15 appears in history, records, progress and energy.**
   - `test_session_past.py::test_logged_yesterday_counts_everywhere`: `start_past` (template and free) then `confirm_set` with `past=True`. Asserts:
     - the history item at yesterday's month and date;
     - the summary duration « 1 h 15 » (or the `elapsed` text);
     - sets with `completed_at` = start;
     - ⭐ on a set dominating an earlier session's;
     - `progress.exercise_progress` day table row at yesterday, and e1RM from it;
     - `energy.days_energy` of yesterday including the session's net kcal (MET over 75 min).
   - A goal `e1rm` current value includes the set.
2. **Future date or time refused; end before start refused.**
   - Route tests `POST /seance-passee` for each code: `200`, the message from `fr.json` under the right input, focus id, no session row written.
   - Service test: `CatalogError` carries every problem.
3. **A live session open is untouched.**
   - `test_past_while_live_open`: start a live session, log a set, then `start_past` and log sets in past mode. Asserts:
     - `open_session` is still the live one, with its sets, `started_at` and `status` unchanged;
     - home still shows « Reprendre » for it;
     - `start` still returns the live id;
     - the session report default target is still the live session.
   - Route tests: a write without `X-Upkeep-Past` on the past (closed) session still answers `HX-Redirect …?terminee=1` (D-061 kept). A set edit without the header answers the detail (D-067 kept). With the header, the live block.
   - Closing in past mode keeps `started_at` / `ended_at`.
4. **Export, restore and round trips include a past session.**
   - `tests/support/populated.py` gains `_past_session`: a template session closed at creation through `start_past`, yesterday-like times with a distinct end, two sets with `completed_at = started_at`, and one setting.
   - `test_export_contents.py` asserts that row (`status` closed, `ended_at > started_at`, sets' `completed_at`).
   - The JSON / CSV round trips and `test_restore.py` pick it up through `populate`. Add an explicit assertion that the restored database has the same past session and sets.

Web and browser:
- Route tests:
  - `GET /seance-passee` renders the form, also while a session is open;
  - `GET /seances/{id}?saisie=1` on a closed session renders the plan with `hx-headers` and `saisie=1` links;
  - `GET /seances/{id}` (closed) shows the summary with « Ajouter des séries »;
  - the summary shows only the start when there is no end.
- Security middleware tests are unchanged (a JSON POST); a test asserts `POST /seance-passee` refuses a form-encoded body.
- e2e (Chromium and WebKit, 360 px): home → « Saisir une séance passée » → yesterday 18:00–19:15 → template → ✓ one set with a stepper tap → « Terminer la saisie » → summary shows yesterday 18:00–19:15.
- Performance: `test_session_performance.py` is unchanged (live path). One run confirms that the `past=False` default adds nothing.

## UI design

Task: the user trained earlier (usually yesterday) and did not log it. They want to enter it from the phone or the desktop in a few taps, then log sets as in a live session. Decision served: which day and time, which template. Rule: the frequent path is « yesterday » with a template, so the date is prefilled and only the start time is typed. No new component: native `<input type="date">` and `<input type="time">`, the location chips and template buttons of home, `.field`, `.input`, `.field__error`, `.form-status`, `.tag`, `.button`.

### Entry points

- **Home, session open:** under the « Reprendre » button, in `.actions`, a plain secondary link `a.button` « Saisir une séance passée » to `/seance-passee`. « Reprendre » stays the only primary button.
- **Home, no session open:** last item of `home_start_form.html`, after « Séance libre » and the dictation link, an `a.button` (secondary) with the same text. It sits inside the form like the dictation link: it is a link, not a submitter.
- **History:** in the page head, right of the `h1` at 1280 px, under it at 360 px, an `a.button` with the same text. The empty history state also shows it, beside « Démarrer une séance » (a user migrating from paper starts here).
- **Closed session summary:** `a.button` « Ajouter des séries » in `.actions`, before « Accueil » (primary). It goes to `/seances/{id}?saisie=1`.
- All are 48 px high (`.button`). `_nav.html` is not touched.

### Form `/seance-passee`

Task: pick the day and start, optionally the end, then the template.

Order (the date and times first, because the template button submits):

```
360 px                               1280 px (same single column, max-width of .form)
+--------------------------------+   +---------------------------------------+
| < Accueil                      |   | < Accueil                             |
| Saisir une séance passée       |   | Saisir une séance passée              |
| [status slot]                  |   | [status slot]                         |
| Date                           |   | Date          Début       Fin         |
| [ 18/12/2026            ]      |   | [18/12/2026] [   :   ]  [   :   ]     |
| Heure de début                 |   | Fin (facultatif): sans fin, la durée  |
| [ --:--                 ]      |   |   n'est pas calculée.                 |
| Heure de fin (facultatif)      |   | Lieu  (Salle) (Maison)                |
| [ --:--                 ]      |   | Modèles                               |
| Sans heure de fin, la durée    |   | [ Push ] [ Pull ] [ Legs ]            |
| n'est pas calculée.            |   | [ Séance libre ]                      |
| Lieu                           |   +---------------------------------------+
| (Salle) (Maison)               |
| Modèles                        |
| [ Push            ]            |
| [ Pull            ]            |
| [ Séance libre    ]            |
+--------------------------------+
```

- The three time fields are in a `.field` row: stacked at 360 px, three columns from 40rem (`session_past.css` is not needed; a `.form__row` rule in `components.css`, tokens only).
- Date: `<input type="date" id="passee-date" name="date" required max="{{ today }}" value="{{ yesterday }}">`. The `max` is a helper for the native picker; the server stays the authority (`date_in_future`).
- Start: `<input type="time" id="passee-debut" name="start" required>`, empty. Not prefilled: any default would be a wrong fact on a record the user relies on. End: `id="passee-fin" name="end"`, with `.field__optional` and the hint `past.end_hint` tied by `aria-describedby`.
- The location chips and template buttons come from the shared macro (`_start_choices.html`), so the `:has()` filter by place works as at home. Location default: the latest session's, as `_start_choices` does. The buttons are the submitters: one tap on a template sends date, times, place and template (`hx-post="/seance-passee"`, `hx-target="this"`, `hx-swap="outerHTML"`, `hx-disabled-elt` on the buttons). « Séance libre » sends `template_id` empty.
- Keyboard: the nominal case needs the start time only. On iPhone it is the native time wheel, not the keyboard. Focus order: date, start, end, place chips, template buttons, « Séance libre ». A page load puts no autofocus (the date is already right); after a refusal the first invalid field has `autofocus`.
- Back link « Accueil » (`action.home`, existing) at the top, plain link.

States:
- **Initial:** as above, errors empty, status slot empty.
- **Loading:** `hx-disabled-elt` on the buttons; the request-error script handles timeout and network failure in the slot (D-053).
- **Refusal (200):** the fragment re-renders with the typed values; `field_error` under each bad input (`aria-invalid`, `aria-describedby`), `#annonce` announces the first message, `autofocus` on the first invalid field. Every problem is shown at once (D-281).
- **No template for the place:** the same « Aucun modèle … » line with the link to create one, as on home; « Séance libre » still works.
- **Success:** `204` + `HX-Redirect` to `/seances/{id}?saisie=1#seance-plan`; no success text on the form.
- **Error (server):** the generic error page / slot message of D-053.

Error messages (`catalog.error.<code>`; the input shown in parentheses):
- `required` on date or start: existing generic message (« Ce champ est obligatoire. » if that is the current text; keep the existing key, do not duplicate).
- `bad_date` (date), `date_in_future` (date): existing keys. Check that `date_in_future` reads « La date ne peut pas être dans le futur. »
- `bad_time` (start, end): « Heure invalide. Écrivez-la comme 18:30. »
- `start_in_future` (start): « L'heure de début est dans le futur. »
- `end_in_future` (end): « L'heure de fin est dans le futur. »
- `past_end_before_start` (end): « La fin doit être après le début, le même jour. » (old text: « L'heure de fin doit être après le début, le même jour. »
- `template_unavailable`: existing key.

### Past-mode session page

Task: log sets of a session already finished, with the same speed as live. The page must not be mistaken for a live session, because there is no timer, the date is not today, and the close button does something different.

```
360 px
+--------------------------------+
| Push                           |   h1 (unchanged)
| Salle · débutée à 18:00        |   existing session.meta line is replaced in past mode by:
| [Saisie passée] 18/12/2026,    |   .tag + text, one line, wraps
|  18:00–19:15                   |
| (plan, ✓, steppers: unchanged) |
| ...                            |
| [ Suivant : Squat ]            |
| [ Terminer la saisie ]         |   last item only
+--------------------------------+
```

- Marker: a `.tag` « Saisie passée » followed by the date and times, in the line under the `h1`, in `.muted` text (no colour alone: the word carries the meaning). It replaces `session.meta` in past mode, because « débutée à » is the same fact. Static text, not a live region, not an alert.
- Document title: unchanged (`page_title`). No change of layout, colours or steppers: the user's one-tap ✓ habit stays identical.
- When the end equals the start (no end given): the line shows the date and start only (`session.past_notice_start`).
- Differences from live, all visible: the marker; « Terminer la saisie » instead of « Terminer la séance »; no « Reprendre » link to it on home (it is closed); the closing keeps the typed times, said in the confirm text.
- Close flow: same `session_close.html` / `session_close_confirm.html`, with the labels switched on `view.session.closed`: button `session.close_past`; the confirm sentence about unlogged items is unchanged; the confirm action label is `session.close_past`; the cancel is unchanged. The confirm adds a one-line note `session.close_past_note` (« Les heures saisies sont conservées. »).
- Delete: `session_delete.html` stays (a mistaken past session can be deleted, soft, D-021).
- Keyboard and focus: unchanged; after a ✓ the focus goes to the next ✓ as live. Plan links carry `saisie=1`, so « Suivant » never drops past mode.
- A live session open elsewhere: nothing is shown on the past page; home still shows « Reprendre ». No banner, to keep the page quiet (the two can coexist by design, D-280).

### Closed summary

- « Ajouter des séries » (`a.button`, secondary) in `.actions` above « Accueil ». No confirmation: it is reversible (sets can be deleted).
- Time line: with a distinct end, `session.summary_when` as today (date, start, end, duration). With `ended_at == started_at`: `session.summary_when_start` « 18/12/2026 à 18:00 » and no « 0 min ».
- After closing in past mode the user lands on this summary: it is the success state.

### Styles

- A `.form__row` (grid of three columns from 40rem, one column below) in `components.css`; the form reuses `.start` classes (`.chips`, `.start__templates`, `.start__free`), so the page loads `home.css`.
- `<input type="date|time">` use the existing `.input` (min-height 48 px, tabular figures). Nothing else: no new colour, size or token.
- The history head link: `.page-head` already exists (components.css).

### Strings for `locales/fr.json`

Add to `docs/ui-spec.md` with the keys, in the documentation step (this note does not change ui-spec.md).

- `home.past_session`: « Saisir une séance passée »
- `past.title`: « Saisir une séance passée »
- `past.date_label`: « Date »
- `past.start_label`: « Heure de début »
- `past.end_label`: « Heure de fin »
- `past.end_hint`: « Sans heure de fin, la durée n'est pas calculée. »
- `session.past_tag`: « Saisie passée »
- `session.past_notice`: « {date}, {start}–{end} »
- `session.past_notice_start`: « {date}, {start} »
- `session.close_past`: « Terminer la saisie »
- `session.close_past_note`: « Les heures saisies sont conservées. »
- `session.add_sets`: « Ajouter des séries »
- `session.summary_when_start`: « {date} à {start} »
- `catalog.error.bad_time`: « Heure invalide. Écrivez-la comme 18:30. »
- `catalog.error.start_in_future`: « L'heure de début est dans le futur. »
- `catalog.error.end_in_future`: « L'heure de fin est dans le futur. »
- `catalog.error.past_end_before_start`: « La fin doit être après le début, le même jour. »

`session.past_tag` and `session.past_notice_start` are added to the design note's key list (the architect listed `past.*` and `session.past_notice` only). The labels « Lieu » and « Modèles » reuse `home.location_legend` and `home.templates_heading`; « Séance libre » reuses `home.free_session` and its hint.

### Accessibility and checks

- Every field has a visible `<label for>`; errors tied by `aria-describedby`; contrast and focus from existing tokens; 48 px targets (inputs and buttons).
- 360 px: no horizontal scroll (single column); 1280 px: three-column row, form width capped by `.form`.
- Browser check at review: the e2e of the test plan at 360 px, plus a refusal screenshot (future date, end before start).

### Approval

NEEDS USER APPROVAL: none. The yesterday default, the empty start time and the same-day end are already « default, to confirm » in D-281 and D-285; the link on every closed summary is D-284.
