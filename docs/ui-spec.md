# UI specification

Global rules first, then one section per screen. The `ui-designer` agent adds each screen's section during its milestone, with every string in French exactly as shown to the user (and its key in `locales/fr.json`). Source rules: `docs/release-1.0.0-brief.md` section 4, appendix A.7, and decisions D-015, D-027, D-034, D-036.

## Global rules

### Platform

- One responsive web app for phone and desktop, rendered on the server (Jinja2) with htmx for partial updates (D-015). No front-end framework, no build step. JavaScript only for htmx configuration, the shared request-error display (`static/js/request-errors.js`, D-053) and charts (`static/js/progress-chart.js` with the vendored Chart.js, progress and body pages, L5, B1).
- Checked at **360 px** (iPhone, Safari / WebKit) and **1280 px** (desktop), in **light and dark** following the system (`prefers-color-scheme`). No horizontal scroll at 360 px.
- No external resource: htmx, `json-enc`, Chart.js and fonts are served from `static/`. No inline script or style (CSP, D-034).

### Appearance

- CSS split: `tokens.css` (colours, type scale, spacing, radii, light and dark values), `base.css`, `components.css`, one file per page.
- One accent colour, neutral greys, one type scale; numbers right-aligned with tabular figures.
- System font stack (no font download).

### Touch and speed

- Touch targets **≥ 48 px** in both dimensions, with at least 8 px between adjacent targets.
- Logging path (L4): 1 tap to confirm an unchanged set, ≤ 3 taps for a modified set, ≤ 3 taps to start a session from a template, no keyboard in the nominal case. Steppers and discrete-value chips replace typing.
- Primary actions sit in the thumb zone (bottom half of the screen at 360 px).

### Accessibility (WCAG 2.2 AA, from Equinox)

- Real `<button>`, `<a>`, `<input>` with `<label>`; native elements before custom widgets (`<dialog>`, `<details>`, `<select>`).
- Text contrast ≥ 4.5:1 and control borders ≥ 3:1, in light and dark.
- Visible 3 px focus ring; full keyboard use on desktop.
- Dialogs use `<dialog>` with `aria-modal`; one shared confirmation dialog where, for a destructive choice, the safe answer has focus and Esc means « non ». From L2, a destructive confirmation that needs no script is an **in-place confirmation** instead (L2 — Components): it replaces the action block holding the button that asked for it, the safe answer « Annuler » has focus, and nothing is deleted until the explicit second button. Confirmation only for what cannot be undone (archiving, removing a field or an alias are not confirmed).
- Invalid fields are marked and their message is tied to them (`aria-describedby`).
- Action results are announced once through a permanent live region.

### States and messages

- Every screen designs its empty, loading, error and success states.
- htmx requests disable their trigger while running (`hx-disabled-elt`). A failed request keeps the form values and shows « Non enregistré, réessayer » (key `error.not_saved`) in the form's `[data-request-status]` slot, clears old field errors and returns focus: a trigger outside any `<form>` (row actions: move up / down, remove an alias, delete) keeps it while still in the page; otherwise the form's first visible field gets it, else the trigger (D-053; a field in a closed `<details>` cannot take focus). Placement and look: L2 — Form status.
- Errors from the server carry stable English codes, mapped to French strings by key (D-036). A missing key shows the key itself.

### Language and units

- French only (D-027), from `locales/fr.json`; no French text in templates or code.
- Units shown: kg, km, m, durations as `m:ss` or `h:mm:ss` (D-029). Decimal separator: comma. Exception from L3: indicative targets show durations in a compact form (« 30 s », « 30 min », L3 — Target text); inputs stay `m:ss`.

## Screens

Added by milestone: L1a (base layout, home, error pages), L1b (pairing), L2 (variables, exercises, search), L3 (templates), L4 (session), L5 (history, progress, RM), L6 (export).

### L1a — Tokens (`static/css/tokens.css`)

Light values on `:root` (with `color-scheme: light dark`), dark values under `@media (prefers-color-scheme: dark)`. Later screens use these tokens only; a new token is added here first.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--color-bg` | `#ffffff` | `#131518` | page background |
| `--color-surface` | `#f3f4f6` | `#1e2126` | header, raised blocks |
| `--color-text` | `#1b1d21` | `#e9ebee` | body text |
| `--color-muted` | `#565c66` | `#a6acb6` | secondary text |
| `--color-border` | `#767d88` | `#7f8792` | control borders |
| `--color-divider` | `#d5d8dd` | `#33373e` | decorative separators only (carry no meaning) |
| `--color-accent` | `#0b57b8` | `#7cb0ff` | the one accent: links, primary button, current item |
| `--color-on-accent` | `#ffffff` | `#0d1726` | text on accent |
| `--color-danger` | `#b42318` | `#ff8f84` | error text and invalid field border |
| `--color-focus` | `#0b57b8` | `#7cb0ff` | 3 px focus ring |

Contrast ratios (WCAG 2.x), required ≥ 4.5:1 for text, ≥ 3:1 for borders and focus:

| Pair | Light on bg / surface | Dark on bg / surface |
|---|---|---|
| text | 16.88 / 15.34 | 15.31 / 13.52 |
| muted | 6.73 / 6.12 | 8.01 / 7.07 |
| accent (link text) | 6.84 / 6.22 | 8.28 / 7.31 |
| danger | 6.57 / 5.97 | 8.29 / 7.31 |
| border | 4.15 / 3.77 | 5.04 / 4.45 |
| focus | 6.84 / 6.22 | 8.28 / 7.31 |
| on-accent on accent | 6.84 | 8.15 |

Type: `--font-sans: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif` (no download). Scale: `--text-sm` 0.875rem / line-height 1.4 (muted notes, codes), `--text-md` 1rem / 1.5 (body, buttons, inputs: never below 1rem, so iOS Safari does not zoom on focus), `--text-lg` 1.25rem / 1.35 (brand, h2), `--text-xl` 1.5rem / 1.25 (h1), `--text-2xl` 2rem / 1.2 (large figures, from L4). Weights 400 and 600 (700 for the brand only).

Spacing (4 px base): `--space-1` 0.25rem, `--space-2` 0.5rem, `--space-3` 0.75rem, `--space-4` 1rem, `--space-6` 1.5rem, `--space-8` 2rem, `--space-12` 3rem. Radii: `--radius-sm` 4px, `--radius-md` 8px. Targets: `--target-min` 48px, `--target-gap` 8px. Layout: `--header-height` 3.5rem (56 px), `--content-max` 72rem, `--text-max` 40rem, side padding `--space-4` below 40rem, `--space-6` from 40rem. Single breakpoint in L1a: `40rem` (640 px).

### L1a — Base layout (`templates/base.html`)

```
360 px                               1280 px
+----------------------------+       +--------------------------------------------------------+
| Upkeep   {nav, L2+} | 56px  | Upkeep                         {nav, L2+}       |
+----------------------------+       +--------------------------------------------------------+
| main, padding 16 px        |       |      main, max 72rem centred, padding 24 px            |
+----------------------------+       +--------------------------------------------------------+
```

- Skip link first in the body, visually hidden until focused, then shown top-left over the header; target `<main id="contenu" tabindex="-1">`.
- Header on `--color-surface`, bottom `--color-divider` line; the brand « Upkeep » is a link to `/` (text `--text-lg`, weight 700, text colour, no underline, ≥ 48 px high), `aria-current="page"` on home. No navigation in L1a: the `nav` block is empty and the `<nav>` element is rendered only when a page fills it.
- Permanent live region at the end of the body: `<div id="annonce" role="status" aria-live="polite" aria-atomic="true">`, visually hidden, empty on load, filled by the server with `hx-swap-oob` (from L2).
- Page title in the tab: `layout.title`.
- Focus ring 3 px `--color-focus`, offset 2 px, on `:focus-visible` of interactive elements only; `<main>`, focused by the skip link, gets no ring. Links in text are underlined.
- Thumb-zone actions: `.actions--thumb` puts the actions at the bottom of the viewport below 40rem only inside a full-height flex `<main>`, so a page using it also sets `{% block main_class %}main--message{% endblock %}` (`.main--message`). The two always go together; later screens reuse the pair.
- Buttons (`.button`, `.button--primary`, also on `<a>`): ≥ 48 × 48 px, 8 px apart, text `--text-md` weight 600; disabled at 50 % opacity.

### L1a — Home (`GET /`, `templates/home.html`)

Task: check the app answers. No business data before L2–L4. **Replaced in L4** by « start or resume a session » (L4 — Home); kept here as the L1a record.

```
360 px                               1280 px
+----------------------------+       +--------------------------------------------------------+
| Upkeep              |       | Upkeep                                          |
+----------------------------+       +--------------------------------------------------------+
| Accueil                    |       |      Accueil                                           |
| Rien à afficher pour       |       |      Rien à afficher pour l’instant.                   |
| l’instant.                 |       |      Les séances et la progression apparaîtront ici.   |
| Les séances et la          |       |      (text column max 40rem)                           |
| progression apparaîtront   |       |                                                        |
| ici.                       |       |                                                        |
+----------------------------+       +--------------------------------------------------------+
```

States: this empty state is the only state in L1a (no loading: full server render; a failure renders the 500 page).

### L1a — Error pages (`templates/error.html`)

Shown for a browser navigation only; requests refused by the security middleware (`invalid_host`, `forbidden_origin`, `unsupported_media_type`, `payload_too_large`) and htmx requests receive JSON codes, never this page. The page reads no data, so it renders when the database fails. No path or user input is echoed.

```
360 px (500 shown)                   1280 px (500 shown)
+----------------------------+       +--------------------------------------------------------+
| Upkeep              |       | Upkeep                                          |
+----------------------------+       +--------------------------------------------------------+
| Erreur du serveur          |       |      Erreur du serveur                                 |
| Une erreur inattendue      |       |      Une erreur inattendue s’est produite.             |
| s’est produite. Réessayez  |       |      Réessayez dans un instant.                        |
| dans un instant.           |       |      Code 500                                          |
| Code 500                   |       |      [ Réessayer ]  [ Retour à l’accueil ]             |
|                            |       |                                                        |
|                            |       |                                                        |
| [       Réessayer        ] |       |                                                        |
| [  Retour à l’accueil    ] |       |                                                        |
+----------------------------+       +--------------------------------------------------------+
```

Below 40rem the actions sit at the bottom of the viewport (thumb zone), stacked, full width, primary first; from 40rem they follow the text in a row. « Réessayer » is a link to the current path and query as sent (still percent-encoded; from L6 the query is kept so a retried `/api/export?format=json` keeps its format, "L6 — Settings: export"; leading slashes collapsed, any byte outside the URL characters percent-encoded, so the link stays same-origin and echoes nothing unsafe; GET), primary; « Retour à l’accueil » is primary when alone, secondary otherwise.

| Case | Title | Message | Actions |
|---|---|---|---|
| 404 | « Page introuvable » | « Cette adresse ne correspond à aucune page. » | « Retour à l’accueil » |
| 500, unhandled exception | « Erreur du serveur » | « Une erreur inattendue s’est produite. Réessayez dans un instant. » | « Réessayer », « Retour à l’accueil » |
| 405 | « Demande non aboutie » | « Cette action n’est pas permise à cette adresse. » | « Retour à l’accueil » |
| other status | « Demande non aboutie » | the code's message if mapped, else « La demande n’a pas pu aboutir. » | « Retour à l’accueil » |

Under the message, muted `--text-sm`: « Code {status} ». Tab order: skip link, brand, actions. No autofocus.

### L1a — Strings (`web/locales/fr.json`)

Apostrophes are typographic (’, U+2019).

| Key | Text |
|---|---|
| `app.name` | Upkeep |
| `layout.title` | {page} · Upkeep |
| `layout.skip_to_content` | Aller au contenu |
| `layout.nav_label` | Navigation principale |
| `home.title` | Accueil |
| `home.empty_title` | Rien à afficher pour l’instant. |
| `home.empty_text` | Les séances et la progression apparaîtront ici. |
| `action.retry` | Réessayer |
| `action.home` | Retour à l’accueil |
| `error.title.not_found` | Page introuvable |
| `error.title.internal` | Erreur du serveur |
| `error.title.generic` | Demande non aboutie |
| `error.status` | Code {status} |
| `error.not_found` | Cette adresse ne correspond à aucune page. |
| `error.internal` | Une erreur inattendue s’est produite. Réessayez dans un instant. |
| `error.method_not_allowed` | Cette action n’est pas permise à cette adresse. |
| `error.generic` | La demande n’a pas pu aboutir. |
| `error.invalid_host` | Adresse du serveur non reconnue. |
| `error.forbidden_origin` | Demande refusée : elle ne provient pas de cette application. |
| `error.unsupported_media_type` | Format de demande non pris en charge. |
| `error.payload_too_large` | Demande trop volumineuse. |
| `error.not_saved` | Non enregistré, réessayer |

In `error.forbidden_origin` the space before « : » is a no-break space (U+00A0). The page title in the tab uses the page's title key as `{page}` (home: `home.title`; errors: their `error.title.*` key).

### L1b — Pairing (`GET` / `POST /appairage`, `templates/pairing.html`, `templates/pairing_form.html`)

Task: make this browser a trusted device, once per device, by typing the code `upkeep device add` printed on the server. Decision: none beyond "type the code and send". Information needed: what to type, where it comes from, whether it worked, and what to do when it did not. Seen on the iPhone (one hand, numeric keypad) and occasionally on the desktop. Public page (D-049): reached by typing the URL printed by the CLI, by a `303` from any protected page when unpaired, or by `HX-Redirect` when an htmx request of a revoked device fails (`401 not_paired`). The page does not say why the user landed here (no `next` parameter, no state): the intro covers first pairing and re-pairing alike.

```
360 px, unpaired                      1280 px, unpaired
+----------------------------+        +--------------------------------------------------------+
| Upkeep              |        | Upkeep                                          |
+----------------------------+        +--------------------------------------------------------+
| Appairer cet appareil      |        |      Appairer cet appareil                             |
| Pour utiliser Upkeep|        |      Pour utiliser Upkeep ici, saisissez le     |
| ici, saisissez le code à 8 |        |      code à 8 chiffres donné par « upkeep device add »   |
| chiffres donné par « upkeep |        |      sur le serveur.        (text column max 40rem)    |
| device add » sur le        |        |                                                        |
| serveur.                   |        |      Code d’appairage                                  |
|                            |        |      +----------------------+                          |
| Code d’appairage           |        |      | 1234 5678            |  form column max 24rem   |
| +------------------------+ |        |      +----------------------+                          |
| | 1234 5678              | |  64px  |      8 chiffres, valable 10 minutes.                   |
| +------------------------+ |        |      [ Appairer ]                                      |
| 8 chiffres, valable 10     |        |                                                        |
| minutes.                   |        |                                                        |
| [        Appairer        ] | 48px   |                                                        |
|  ~~~ iOS numeric keypad ~~ |        |                                                        |
+----------------------------+        +--------------------------------------------------------+

360 px, wrong code                    360 px, already paired (GET with a valid cookie)
+----------------------------+        +----------------------------+
| ...intro...                |        | Upkeep              |
| Code d’appairage           |        +----------------------------+
| +========================+ | 2px    | Appairer cet appareil      |
| |                        | | danger | Cet appareil est déjà      |
| +========================+ |        | appairé.                   |
| Code incorrect. Essais     | danger |                            |
| restants : 4.              |        |                            |
| 8 chiffres, valable 10     |        | [  Ouvrir l’application  ] |
| minutes.                   |        +----------------------------+
| [        Appairer        ] |
+----------------------------+
```

Layout:

- One column: h1, intro (body text colour: it is the instruction), then the form (`.pairing-form`, max width 24rem): label, input, error (when any), hint, submit button. Below 40rem the input and the button are full width.
- **Thumb-zone exception, deliberate.** The submit button sits directly under the input, not at the bottom of the viewport: the iOS numeric keypad (`inputmode="numeric"`) has no return key and covers the bottom half of the screen, so a bottom-anchored button would be hidden behind it while typing. Under the input, it stays visible above the keypad and within thumb reach. The "already paired" state has no keyboard and uses the L1a pair `main--message` + `.actions--thumb`.
- The input shows large digits: `--text-2xl`, tabular figures, letter spacing 0.08em, left aligned with its label, height ≥ 48 px (≈ 64 px with padding). It accepts « 12345678 », « 1234 5678 » and « 1234-5678 » (server `normalise_code`), so the user may copy the code exactly as the CLI printed it.

Form (`templates/pairing_form.html`, the swappable fragment, included by `pairing.html`):

- `<form class="pairing-form" id="appairage-formulaire" hx-post="/appairage" hx-target="this" hx-swap="outerHTML" hx-disabled-elt="#appairage-formulaire button">` (JSON through `json-enc`, set on `<body>`).
- `<label for="code">` « Code d’appairage ».
- `<input id="code" name="code" type="text" inputmode="numeric" autocomplete="one-time-code" enterkeyhint="go" maxlength="9" required autofocus spellcheck="false" autocapitalize="off" autocorrect="off" aria-describedby="…">`: `aria-describedby` is `code-aide`, or `code-erreur code-aide` when a message is shown; then also `aria-invalid="true"`. No `pattern`: a malformed entry gets the server's « Code incorrect » message and is not charged (D-049), one rule in one place. `required` uses the browser's native message for an empty submit (no request).
- Error: `<p id="code-erreur" class="field__error">`, between the input and the hint, so it is read right after the field and seen above the keypad.
- Hint: `<p id="code-aide" class="field__hint">` « 8 chiffres, valable 10 minutes. »
- `<button class="button button--primary">` « Appairer ».

States:

| State | Trigger | What the user sees | Focus / announcement |
|---|---|---|---|
| Unpaired | `GET`, no valid cookie | intro and empty form | input focused (`autofocus`; on iOS the keypad opens on the first tap, as WebKit allows no programmatic keyboard) |
| Sending | form submitted | « Appairer » disabled (50 % opacity) until the answer; text unchanged | — |
| Paired | `POST`, outcome `paired` | `HX-Redirect: /`: htmx loads the home page; this device is now trusted for 400 days of inactivity | the home page loads normally |
| Paired, fallback | a client that ignores `HX-Redirect` | the form replaced by « Cet appareil est appairé. » and a primary link « Ouvrir l’application » to `/` | — |
| Wrong code, attempts known | outcome `wrong_code` with `remaining` | form re-rendered, input empty and `--color-danger` 2 px border, message « Code incorrect. Essais restants : {remaining}. » | input keeps focus (same `id`, `autofocus`); message announced once through `#annonce` (`hx-swap-oob`) |
| Wrong code, otherwise | `wrong_code` without `remaining` (malformed entry, or no live code) | same, message « Code incorrect. Vérifiez les 8 chiffres et réessayez. » | same |
| Expired / used / revoked | outcome `code_expired` | same, message « Ce code n’est plus valable. Générez-en un nouveau sur le serveur. » | same |
| Too many attempts | outcome `too_many_attempts` (fifth wrong guess) | same, message « Trop d’essais : ce code est bloqué. Générez-en un nouveau sur le serveur. » | same |
| Already paired | `GET` with a valid cookie | « Cet appareil est déjà appairé. » and primary « Ouvrir l’application » (thumb zone); no form | no autofocus |
| Server error on `GET` | unhandled exception (e.g. database down) | L1a 500 page, « Réessayer » reloads `/appairage` | — |
| Server or network error on `POST` | 5xx, no answer | **L1b: no swap** (htmx does not swap ≥ 400, D-050); the button is enabled again and the typed code stays in the field. The display of « Non enregistré, réessayer » under the form is settled by L2 for every htmx form, this one included | — |

The input is emptied after every refusal (the code is a secret and a wrong one is better retyped than corrected). The error border and the message text both carry the state; colour is never the only signal.

Revoked device during an htmx action (from L2): the server answers `401 {"error": "not_paired"}` with `HX-Redirect: /appairage`; htmx follows the redirect, so the user lands on this page in the "Unpaired" state with the cookie cleared. A navigation lands here through `303`. `error.not_paired` is the 401 message for the rare browser navigation that gets the error page instead, and for L2's generic htmx error display.

Keyboard and focus order: skip link, brand, code input, « Appairer » (already paired: skip link, brand, « Ouvrir l’application »). Enter in the input submits on desktop. Page title in the tab: `pairing.title`. The brand link stays (unpaired, it leads back here through `303`).

Style (no new token): `components.css` gains the reusable field pieces, also used from L2: `.field` (column, gap `--space-2`), `.field__label` (`--text-md`, weight 600), `.input` (min height `--target-min`, padding `--space-3`, 1 px `--color-border`, `--radius-md`, background `--color-bg`, text `--color-text`, font inherit at ≥ `--text-md` so iOS does not zoom), `.input[aria-invalid="true"]` (`--color-danger` border kept at 1 px plus a 1 px `--color-danger` box-shadow: reads as 2 px with no layout shift), `.field__error` (`--color-danger`, `--text-md`), `.field__hint` (`--color-muted`, `--text-sm`). `pages/pairing.css`: `.pairing-form` (column, gap `--space-3`, max width 24rem, top margin `--space-6`), `.input--code` (`--text-2xl` / `--leading-2xl`, `font-variant-numeric: tabular-nums`, letter spacing 0.08em), below 40rem the form button at 100 % width, from 40rem compact (`align-self: flex-start`).

Strings (`web/locales/fr.json`; typographic apostrophes; a no-break space U+00A0 before « : » and inside « » guillemets):

| Key | Text |
|---|---|
| `pairing.title` | Appairer cet appareil |
| `pairing.intro` | Pour utiliser Upkeep ici, saisissez le code à 8 chiffres donné par « upkeep device add » sur le serveur. |
| `pairing.code_label` | Code d’appairage |
| `pairing.code_hint` | 8 chiffres, valable 10 minutes. |
| `pairing.submit` | Appairer |
| `pairing.wrong_code` | Code incorrect. Vérifiez les 8 chiffres et réessayez. |
| `pairing.wrong_code_remaining` | Code incorrect. Essais restants : {remaining}. |
| `pairing.code_expired` | Ce code n’est plus valable. Générez-en un nouveau sur le serveur. |
| `pairing.too_many_attempts` | Trop d’essais : ce code est bloqué. Générez-en un nouveau sur le serveur. |
| `pairing.paired` | Cet appareil est appairé. |
| `pairing.already_paired` | Cet appareil est déjà appairé. |
| `pairing.open_app` | Ouvrir l’application |
| `error.not_paired` | Cet appareil n’est pas appairé. |

« Essais restants : {remaining} » avoids a plural form (the catalog has none); `{remaining}` is 1 to 4.

### L2 — Header and navigation (`templates/base.html`)

Navigation lists: superseded by « U2 — Header menus ».

Task: reach the two catalog sections from any page, and know where one is. Decision: which section. Information: the section names and the current one.

```
360 px                                1280 px
+------------------------------+      +--------------------------------------------------------------+
| Upkeep Exercices Var. |      |    Upkeep                      Exercices   Variables    |
|               ~~~~~~~~~      |      |                                       ~~~~~~~~~                |
+------------------------------+      +--------------------------------------------------------------+
| main                         |      |    main (brand and h1 start at the same x)                     |
```

- `<header class="site-header">` keeps its full-width surface and divider; its content moves into `<div class="site-header__inner">` with `max-width: var(--content-max)`, `margin-inline: auto` and `padding-inline: var(--page-padding)` (the header itself loses its padding), so brand and `<main>` content share the same left edge at every width (browser check: equal `left` at 1280 px).
- The `nav` block is filled on every protected page by one include `_nav.html` (home included: pairing lands on `/`, which must reach the catalog; on home no link is current, the brand carries `aria-current`); pairing and error pages leave it empty (no `<nav>` rendered). Two links (three from L3: L3 — Header and navigation) in a `<ul class="site-nav__list">` (flex, gap `--target-gap`): « Exercices » → `/exercices`, « Variables » → `/variables`. The matching link gets `aria-current="page"` on its list page **and** its detail / form pages (since U2 the current link comes from the path, not from a `section` key: see « U2 — Grouped navigation menus »).
- Link look: `--text-md` weight 600, text colour, no underline, `min-height: var(--target-min)`, `display: inline-flex; align-items: center`; padding-inline 0 below 40rem (the text is wider than 48 px; this keeps brand + two links within 360 px), `--space-2` from 40rem. Current link: `--color-accent` text and a 3 px `--color-accent` bottom border (inset `box-shadow`, no layout shift): colour plus bar, never colour alone. Hover: underline.
- Fit at 360 px (L2; replaced from L3 by the two-row phone header, L3 — Header and navigation): brand ≈ 150 px + 8 + « Exercices » ≈ 80 + 8 + « Variables » ≈ 75 = 321 px of the 328 px available. `.site-header__inner` is `flex-wrap: wrap` with `justify-content: space-between`, so a wider system font drops the nav to a second 48 px row, left aligned, instead of scrolling horizontally.
- Tab order: skip link, brand, « Exercices », « Variables » (« Séances types » from L3), main.

### L2 — Form status and request errors (D-053, `templates/_form_status.html`, `static/js/request-errors.js`)

One slot per htmx form or action group carries both outcomes of a request: the failure written by the script, and the server's success message. It is never the place for refused input (that stays next to the field, D-050).

```
+--------------------------------------+
| Non enregistré, réessayer            |  <- slot, first child of the form: danger text, 600,
+--------------------------------------+     1 px danger border, radius-md, padding space-3
Libellé
[ Siège                             ]  <- focus returns here (first field)
...
[ Enregistrer ]
```

- Markup (macro `form_status(message="", kind="")`): `<p class="form-status" data-request-status{% if kind %} data-kind="{{ kind }}"{% endif %}{% if not message %} hidden{% endif %}>{{ message }}</p>`.
- **Placement: the first child of the `<form>` (or of the `[data-request-scope]` container), above the first field.** D-053 returns focus to the first field, so the message sits right above the focused element: on a phone, scrolling to the focused field brings the message into view with it; at the bottom it would be off screen. One exception (L4 fix loop 1): the next-set form of the session page puts its slot in the action bar right after the ✓, so a failed ✓ leaves the ✓ in place and the message just under it, both in view (`docs/ui-spec.md` "L4 — Session page", next-set form).
- Failure (script): text from `<body data-not-saved>` (`error.not_saved`, « Non enregistré, réessayer »), or from the slot's own `data-message` when present (search form only, `error.search_failed`, « Recherche impossible, réessayer »: nothing is saved by a search). The script sets `data-kind="error"`, removes `hidden`, writes the same text in `#annonce`, clears `aria-invalid` and old `.field__error` in the scope, then moves focus: a trigger outside any `<form>` that is still in the document keeps it; otherwise the scope's first visible enabled `input` / `select` / `textarea`, else the trigger. Values stay as typed; the trigger is enabled again.
- Success (server, after a `PATCH` that saved): the re-rendered form carries the slot with `kind="ok"` and the success text (e.g. « Modifications enregistrées. »), and the same text goes to `#annonce` out of band. Creations, deletions and archive changes do not use the success slot: the page or block they change is the confirmation (see each screen).
- Clearing: at `htmx:beforeRequest` from the same scope the slot is hidden, emptied and loses `data-kind`; a successful swap replaces the whole form, so stale field errors and messages never survive a new answer.
- Look (`components.css`): `.form-status` `--text-md`, weight 600, padding `--space-3`, `--radius-md`, 1 px border; `[data-kind="error"]`: `--color-danger` text and border; `[data-kind="ok"]`: `--color-text` text, `--color-border` border. The text carries the meaning; the colour repeats it. Below 40rem (`pages/catalog.css`), a shown slot has `margin-bottom: var(--space-3)` so it does not touch the heading or field under it.
- Pairing form (L1b): the slot is added as the first child of `.pairing-form`; a 5xx or network failure on `POST /appairage` now shows « Non enregistré, réessayer » above the code input, the typed code is kept, focus on the input.
- Not paired (`401` + `HX-Redirect`): no message, the browser lands on `/appairage` (L1b).

### L2 — Components (`components.css`)

Reused by every catalog page and by L3–L5. No new token; new breakpoint `64rem` (two columns on detail pages).

| Component | Markup | Look |
|---|---|---|
| Page head | `<div class="page-head">` h1, then optional primary action | flex, wrap, `justify-content: space-between`, gap `--space-3`; below 40rem the action is full width under the h1 |
| Section | `<section class="section" aria-labelledby="…">` with an `h2` | top margin `--space-8`, h2 then a muted intro (`--text-sm`) |
| List of rows | `<ul class="rows">` of `<li>` holding one `<a class="row">` | each row a link to the detail, `min-height: var(--target-min)`, padding `--space-3` 0, `--color-divider` line between rows; title weight 600 in text colour, meta `--text-sm` muted on the next line below 40rem, in grid columns from 40rem; hover background `--color-surface`; focus ring on the whole row |
| Tag | `<span class="tag">` | `--text-sm`, muted text, 1 px `--color-border`, `--radius-sm`, padding 0 `--space-2`; used for « Archivé », « Mesure », « Réglage » |
| Choice | `<label class="choice"><input type="checkbox|radio"> text</label>` | the whole label is the target: `min-height: var(--target-min)`, flex, gap `--space-3`; input 1.25rem, `accent-color: var(--color-accent)`; groups in `<fieldset class="choices">` with a `<legend class="field__label">`, no border |
| Select / textarea | `<select class="input">`, `<textarea class="input">` | same as `.input`; textarea `min-height: 10rem`, `resize: vertical` |
| Optional mark | `<span class="field__optional">` after the label text | muted, weight 400: « facultatif » |
| Danger button | `.button.button--danger` | transparent, `--color-danger` text and border (6.57 / 8.29:1) |
| Inline actions | `<div class="actions actions--inline">` | `.actions` with no top margin; buttons keep their size |
| In-place confirmation | `<div class="confirm" role="group" aria-labelledby="…">` fragment swapped in place of the action block holding the button that asked (`hx-get`, `hx-swap="outerHTML"` on the block: its slot and explanation are replaced with it, so the confirmation stands alone where the button was) | 1 px `--color-danger` border, `--radius-md`, padding `--space-4`: question (weight 600), consequence, then « Annuler » (secondary, `autofocus`) and the danger button; « Annuler » swaps the original block back (`hx-get` of the same confirmation route with `?annuler=1`, which answers the block) and focus returns to the button that asked |
| Status slot | `.form-status` (above) | |

Focus after an htmx swap: the fragment marks the element that should receive focus with `autofocus` (htmx 2 focuses it after the swap); ids are stable (`champ-{id}-monter`…) so htmx also keeps focus on an element that is still present.

Two-column detail pages (from `64rem`): `.detail` grid `minmax(0, 1fr) minmax(0, 1fr)`, gap `--space-8`; forms stay within `--text-max`. Below 64rem one column, in DOM order.

### L2 — Units: display and input (D-055)

Values are typed and shown in display units; `domain/units` converts. A number and its unit are joined by `unit.with_value` (« {number} {unit} », no-break space). Numbers in lists and summaries use tabular figures; numeric columns are right aligned.

| Kind | Shown | Label unit | Input | `inputmode` | Hint key |
|---|---|---|---|---|---|
| reps, `int` | `12` (`int` with its free unit: `5 niveau`) | — / the variable's unit | digits | `numeric` | — |
| weight (core and variable) | `16 kg`, `2,5 kg`, `1,25 kg` | `kg` | number, `,` or `.` | `decimal` | `unit.hint.weight` |
| distance | `400 m`, `5,2 km` | `km` | bare number = km, or `500 m`, `5,2 km` | `text` (needs « m ») | `unit.hint.distance` |
| duration | `0:45`, `1:30`, `1:02:00` | `m:ss` | `m:ss`, `h:mm:ss`, or seconds | `text` (needs « : ») | `unit.hint.duration` |
| `decimal` | exactly `scale` decimals: `2,50` + its unit | the variable's unit | ≤ scale decimals | `decimal` | `unit.hint.decimal` |
| `bool` | « Oui » / « Non » | — | select | — | — |
| `enum` | the value's label | — | select of labels (value = key) | — | — |
| `text` | as typed | — | text | `text` | — |

Discrete values are shown once with the unit at the end: « 16 · 20 · 24 kg ». Input fields carry `autocomplete="off"`, `spellcheck="false"`, `enterkeyhint="done"`. A unit-parse refusal (`not_a_number`, `too_many_decimals`, `negative`, `too_large`, `bad_duration`) is a field error under that input, never a 422.

**Numbers (U1, D-200, D-201).** Every number with 4 or more integer digits is shown with U+202F between groups of three (« 2 200 kcal », « 1 234,5 kg »); the decimal mark stays the comma; durations and paces, dates, years and ids are never grouped. The number and its unit stay joined by a no-break space. Inputs accept digits with or without a space, U+00A0 or U+202F; server-written values (steppers, edit forms, chips) are grouped; a bad grouping is a field error. In the discrete-values list a regular space separates values. Chart ticks, tooltips and the data table follow the same rule, and write a negative number with U+2212 (« −1 200 », D-390). Examples elsewhere in this file written « 2200 » are to be read grouped.

### L2 — Exercise list and search (`GET /exercices`, `templates/exercises.html`, `templates/exercise_results.html`)

Task: find an exercise to edit it, or check it exists before creating it. Decision: which row to open, or « Nouvel exercice ». Information: name, movement, equipment, location; archived ones only on demand. Mostly desktop; at the gym the user may search on the phone.

```
360 px, q empty (grouped)             1280 px, q = « dc » (ranked, flat)
+------------------------------+      +--------------------------------------------------------------+
| Upkeep Exercices Var. |      |    Upkeep                      Exercices   Variables    |
+------------------------------+      +--------------------------------------------------------------+
| Exercices                    |      |    Exercices                               [ Nouvel exercice ] |
| [      Nouvel exercice     ] |      |                                                              |
| Rechercher un exercice       |      |    Rechercher un exercice                                    |
| [ Q                        ] |      |    [ dc                              ]  form max 40rem       |
| Nom ou alias, par ex. « DC » |      |    Nom ou alias, par ex. « DC » ou « bench ».                 |
| ou « bench ».                |      |    [ ] Afficher les archivés                                  |
| [ ] Afficher les archivés    |      |                                                              |
|                              |      |    Développé couché (barre)  Poussée horizontale  Barre  Salle |
| Musculation                  |      |    Développé couché haltères Poussée horizontale Haltères S.&M.|
| Squat au rack (barre)        |      |    Développé militaire halt. Poussée verticale  Haltères S.&M. |
| Squat · Barre · Salle        |      |    ...                                                       |
| ---------------------------- |      |                                                              |
| Développé couché (barre)     |      |                                                              |
| Poussée horizontale · Barre  |      |                                                              |
| · Salle                      |      |                                                              |
+------------------------------+      +--------------------------------------------------------------+
```

- Page head: h1 « Exercices », primary link-button « Nouvel exercice » → `/exercices/nouveau`.
- Search form: `<form role="search" class="search" action="/exercices" method="get" hx-get="/exercices/recherche" hx-target="#resultats" hx-swap="innerHTML" hx-trigger="input changed delay:200ms from:find input[name=q], search from:find input[name=q], change from:find input[name=archives], submit">`. A plain `GET` form, so it works without htmx; htmx replaces only the results. Children: the status slot with `data-message="{{ t('error.search_failed') }}"`; `<label for="q">` « Rechercher un exercice »; `<input class="input" id="q" name="q" type="search" value="{{ q }}" autocomplete="off" spellcheck="false" autocapitalize="off" autocorrect="off" enterkeyhint="search" maxlength="80" aria-describedby="q-aide">`; hint `q-aide`; choice « Afficher les archivés » (`name="archives" value="1"`). No submit button: results follow typing; Enter (or the keyboard's « Rechercher ») triggers `submit`, which htmx turns into the same `GET`. No autofocus (screen-reader users keep the page context; one Tab after the nav).
- The fragment answer sets `HX-Replace-Url: /exercices?q=…[&archives=1]`, so reload and Back show the same results; a navigation to `/exercices?q=dc` renders the page with the field filled and the ranked results.
- Results container `<div id="resultats">` (not a live region; the count is announced through `#annonce`).
  - `q` empty: groups by category in vocabulary order (Musculation, Kettlebell, Poids du corps, Cardio, Intervalles), each an `h2` and a `.rows` list sorted by normalised name; empty categories omitted.
  - `q` not empty: one flat `.rows` list in rank order (at most 20), no headings.
  - Row: `<a class="row" href="/exercices/{id}">` name (weight 600), then meta: movement · equipment · location (missing parts left out); « Archivé » tag after the name when archived. From 40rem the row is one line on a grid `minmax(0,2fr) minmax(0,1.5fr) minmax(0,1fr) minmax(0,1fr)` (name, movement, equipment, location; fixed tracks, never `auto`, so each row being its own grid still lines up with the others), names and texts left aligned, ellipsis never: long names wrap.
- Announcement: each fragment answer for a non-empty `q` fills `#annonce` out of band with « Résultats : {count} » (debounce 200 ms, so typing does not chatter).

States:

| State | What the user sees | Focus / announcement |
|---|---|---|
| Loaded, `q` empty | grouped list | — |
| Typing | previous results stay until the answer replaces them (< 100 ms on the LAN); no spinner | focus stays in the field |
| Results | ranked list | « Résultats : 3 » |
| No match | « Aucun exercice ne correspond à « {query} ». » then muted « Essayez un autre mot, une abréviation ou un alias. » | « Résultats : 0 » |
| Catalog empty (no exercise, or all archived and the box unchecked) | « Aucun exercice. » and muted « Créez votre premier exercice avec « Nouvel exercice ». » | — |
| Archived shown | archived rows interleaved, each with the « Archivé » tag | — |
| Request failed (5xx, network, timeout) | previous results kept; « Recherche impossible, réessayer » in the slot above the label | text announced; focus on the search field |
| Page failure | L1a 500 page | — |

Tab order: skip link, brand, nav, « Nouvel exercice », search field, « Afficher les archivés », rows.

### L2 — New exercise (`GET /exercices/nouveau`, page `templates/exercise_new.html` including `templates/exercise_form.html` in create mode)

Task: add an exercise the catalog lacks. Decision: name, category (it sets the starting fields), location. Information: what each choice changes.

```
360 px                                1280 px
+------------------------------+      +--------------------------------------------------------------+
| Nouvel exercice              |      |    Nouvel exercice                                           |
| Nom                          |      |    Nom                                                       |
| [                          ] |      |    [                                ]  form max 40rem        |
| Catégorie                    |      |    Catégorie                                                 |
| ( ) Musculation              |      |    ( ) Musculation   ( ) Kettlebell   ( ) Poids du corps     |
| ( ) Kettlebell               |      |    ( ) Cardio        ( ) Intervalles                          |
| ( ) Poids du corps           |      |    Elle fixe les champs de départ, modifiables ensuite.      |
| ( ) Cardio                   |      |    Lieu                                                      |
| ( ) Intervalles              |      |    ( ) Salle  ( ) Maison  (o) Salle et maison                |
| Elle fixe les champs de ...  |      |    Mouvement  facultatif                                     |
| Lieu                         |      |    [ Tirage horizontal              ]                         |
| ( ) Salle                    |      |    Équipement  facultatif                                    |
| ( ) Maison                   |      |    [ Haltères                       ]                         |
| (o) Salle et maison          |      |    [ Créer l’exercice ]  [ Annuler ]                          |
| Mouvement  facultatif        |      |                                                              |
| [                          ] |      |                                                              |
| Équipement  facultatif       |      |                                                              |
| [                          ] |      |                                                              |
| [    Créer l’exercice      ] |      |                                                              |
| [         Annuler          ] |      |                                                              |
+------------------------------+      +--------------------------------------------------------------+
```

- `<form class="form" id="exercice-formulaire" hx-post="/exercices" hx-disabled-elt="#exercice-formulaire button" hx-target="this" hx-swap="outerHTML">`; status slot first.
- Nom: `.input`, `maxlength="80"`, `required`, `autocomplete="off"`, `autocapitalize="sentences"`, `autofocus` (the user came here to type it).
- Catégorie: `fieldset.choices` of five radios, `required`, **no preselection** (it decides the starting fields, so it must be a choice, not a default). From 40rem the choices flow in a wrapping row. Hint « Elle fixe les champs de départ, modifiables ensuite. »
- Lieu: three radios, « Salle et maison » preselected (most exercises of the test catalog, `tests/support/catalog.py`, fit it; fewer taps).
- Mouvement and Équipement: `.input` with `list="mouvements"` / `list="equipements"` (`<datalist>` of the user's existing values from `services.exercises.suggestions`), `maxlength="40"`, optional mark, hints. Typing « tirage horizontal » is stored as the existing « Tirage horizontal » (D-054); no message.
- Actions (`.actions`, below 40rem full width stacked): primary « Créer l’exercice », link-button « Annuler » → `/exercices`.

States: refused input → `200` form re-rendered with values kept, each problem under its field (`aria-invalid`, `aria-describedby="{id}-erreur {id}-aide"`), focus on the first invalid field (`autofocus` on it), first message announced (D-050). Name taken: « Un exercice porte déjà ce nom (archivés compris). » under Nom. Success → `HX-Redirect: /exercices/{id}` (the detail page, with its default fields, is the confirmation). Failure → status slot (D-053).

### L2 — Exercise detail (`GET /exercices/{id}`, `templates/exercise.html`)

Task: shape how this exercise is logged (its fields, their steps, defaults and order), keep it findable (aliases), retire it (archive). Decision per section; the fields are the heart of it.

```
360 px                                1280 px (from 64rem: two columns)
+------------------------------+      +--------------------------------------------------------------+
| Kettlebell swing   [Archivé] |      |    Kettlebell swing                                          |
|                              |      |                                                              |
| Informations                 |      |    Informations                 | Champs                     |
| Nom [ Kettlebell swing     ] |      |    Nom [ Kettlebell swing   ]   | Ce qui est noté pendant la |
| Catégorie (o) Kettlebell ... |      |    Catégorie ( ) ... (o) KB     | séance, dans cet ordre.    |
| ...                          |      |    Lieu ...                     | 1 Répétitions              |
| [       Enregistrer        ] |      |    Mouvement [ Charnière   ]    |   Obligatoire · Pas : 1    |
|                              |      |    Équipement [ Kettlebell ]    |   [Monter][Descendre]      |
| Champs                       |      |    [ Enregistrer ]              |   > Modifier               |
| Ce qui est noté pendant la   |      |                                 | 2 Charge                   |
| séance, dans cet ordre.      |      |    Alias                        |   Obligatoire · Valeurs :  |
| 1  Répétitions               |      |    Autres noms pour la recherche|   16 · 20 · 24 kg          |
|    Obligatoire · Pas : 1     |      |    Swing [Retirer] KB swing [R.]|   [Monter][Descendre]      |
|    [Monter] [Descendre]      |      |    Nouvel alias                 |   > Modifier               |
|    > Modifier Répétitions    |      |    [               ] [Ajouter]  | Ajouter un champ           |
| 2  Charge                    |      |                                 | [ Choisir…        v] [Ajouter]
|    Obligatoire · Valeurs :   |      |                                 | Créer une variable         |
|    16 · 20 · 24 kg           |      | ------------------------------------------------------------ |
|    [Monter] [Descendre]      |      |    Archivage                                                 |
|    > Modifier Charge         |      |    Un exercice archivé disparaît ... [ Archiver ]            |
| Ajouter un champ             |      +--------------------------------------------------------------+
| [ Choisir…               v ] |
| [         Ajouter          ] |
| Créer une variable           |
| Alias ...                    |
| Archivage ...                |
+------------------------------+
```

Order in the DOM (and on the phone): h1, Informations, Champs, Alias, Archivage. From 64rem: grid areas `"info fields" "aliases fields" "archive archive"`; focus order follows the rows (info → fields → aliases → archive).

**Header.** h1 = the exercise name (also the tab title). `<span id="exercice-etat">` after it holds the « Archivé » tag when archived (updated out of band by archive / restore).

**Informations** (`templates/exercise_form.html`, edit mode): same fields as creation, prefilled, no autofocus; category hint replaced by « La changer ne modifie pas les champs. ». `hx-patch="/exercices/{id}"`. Button « Enregistrer » (primary). Saved → form re-rendered with the slot « Modifications enregistrées. » (`kind="ok"`), announced; the h1 and tab title follow a rename on the next page load (the h1 is also updated out of band).

**Champs** (`templates/exercise_fields.html`, one `[data-request-scope]` section with its status slot first): intro « Ce qui est noté pendant la séance, dans cet ordre. », then an `<ol class="fields">`; each `<li class="field-row" id="champ-{id}">`:

- Line 1: position number (muted, tabular), the field name (weight 600: « Répétitions », « Charge », « Durée », « Distance », or the variable label), then for a variable its scope tag (« Mesure » / « Réglage ») and « Archivée » when the variable is archived (it stays linked; L4 hides it).
- Line 2, muted `--text-sm`: « Obligatoire » or « Facultatif » · « Pas : 2,5 kg » or « Valeurs : 16 · 20 · 24 kg » · « Par défaut : 20 kg » (parts absent when unset).
- Line 3: `.actions--inline` « Monter » and « Descendre » (`hx-post …/deplacement`, `{"direction": "up"|"down"}`, `aria-label` « Monter {field} » / « Descendre {field} »; label in name: the visible word starts the accessible name). First row: « Monter » `disabled`; last row: « Descendre » `disabled`. After a move the fragment puts `autofocus` on the same button of the moved field, or on its other move button when the same one is now disabled, or on its « Modifier » summary when the field is alone (both buttons disabled); `#annonce`: « {field} : position {position} sur {total}. ».
- `<details class="field-row__edit">` with `<summary class="button">` « Modifier » + visually hidden « {field} » (≥ 48 px). Inside, one form `hx-patch="…/champs/{field_id}"` (status slot first):
  - Choice « Obligatoire ».
  - Numeric kinds (reps, weight, duration, distance; variables `int`, `decimal`, `weight`, `distance`, `duration`): `fieldset.choices` legend « Saisie pendant la séance », radios « Par pas » / « Valeurs proposées » (`name="mode"`; checked from the stored params; « Par pas » when neither). Then « Pas ({unit}) » and « Valeurs proposées ({unit}) » inputs; CSS shows only the input of the checked mode (`.field-row__edit:has([value=values]:checked) .only-step { display: none }` and the reverse). The route passes the domain only the input of the chosen mode, so `increment_with_discrete` cannot arise from the page. Values hint « Séparées par des espaces : 16 20 24. » (`inputmode="text"`: the iOS decimal pad has no space); splitting on spaces / « ; » and parsing each value is `domain/catalog.field_params`'s, each refused value named in the message.
  - « Valeur par défaut ({unit}) »: numeric input for numeric kinds; `<select>` (« Aucune » + labels by key) for `enum`; `<select>` (« Aucune », « Oui », « Non ») for `bool`; text input for `text`. Hint « Proposée quand l’exercice n’a pas encore d’historique. »
  - Unit in labels: kg, km, m:ss, or the variable's free unit; no parentheses when there is none (`field.step_label` vs `field.step_label_unit`). Unit hint under the input per the units table.
  - `.actions--inline`: primary « Enregistrer », danger « Retirer ce champ » (`hx-delete`, no confirmation: the stored values are kept and the field can be added again) with hint « Les valeurs déjà enregistrées sont conservées. ».
  - Refused input → the fields fragment re-rendered with this row's `<details open>`, values kept, messages under the inputs, `autofocus` on the first invalid one. Saved → row summary updated, `<details>` closed, `autofocus` on its summary, `#annonce` « Modifications enregistrées. ».
- « Ajouter un champ » form (`hx-post …/champs`): `<label>` « Ajouter un champ », `<select class="input" name="source" required>`: first option « Choisir… » (empty), `<optgroup>` « Quantités de base » (core quantities not yet linked), « Mesures » and « Réglages » (non-archived variables not yet linked, by label); button « Ajouter ». When nothing is left: the select is replaced by muted « Tous les champs disponibles sont déjà ajoutés. ». Below, link « Créer une variable » → `/variables/nouvelle?exercice={id}`. After the variable is created the user returns to `/exercices/{id}?ajout={variable_id}`, where that variable is preselected in this select and the select has `autofocus` (one tap, « Ajouter », to link it). Added → the new row is rendered `<details open>` with `autofocus` on « Obligatoire » (the next step is almost always its parameters, e.g. the 16 / 20 / 24 kg of a kettlebell), `#annonce` « Champ ajouté : {field}. ».
- Removing the last measure is a refusal of input (D-050), not a request failure: « Un exercice garde au moins une mesure : ce champ ne peut pas être retiré. » under that row's « Retirer ce champ » (`aria-describedby`), row open, focus on the button. Removed → row gone, `autofocus` on the next row's summary (or the « Ajouter un champ » select when none), `#annonce` « Champ retiré : {field}. ».

**Alias** (`templates/exercise_aliases.html`, `[data-request-scope]` with its slot first): intro « Autres noms pour la recherche. »; `<ul class="aliases">` of chips (`.tag`-like, text colour, `--text-md`) each followed by a button « Retirer » (`aria-label` « Retirer l’alias {alias} », `hx-delete`, no confirmation); empty: muted « Aucun alias. ». Form `hx-post …/alias`: label « Nouvel alias », input (`maxlength="60"`, `autocomplete="off"`, `autocapitalize="off"`, `enterkeyhint="done"`), hint « Par ex. « DC » ou « Bench press ». », button « Ajouter » (from 40rem on the input's line). Added → chip appended, input emptied with `autofocus` (aliases often come in twos), `#annonce` « Alias ajouté : {alias}. ». Removed → `autofocus` on the alias input, `#annonce` « Alias retiré : {alias}. ». Refused: `alias_taken`, `alias_is_name`, `required`, `too_long` under the input. Below 40rem the hint sits under the label, before the input and button line (CSS `order`; DOM order unchanged). A chip never widens the page: `.alias` shrinks (`min-width: 0`, `max-width: 100%`) and its text breaks anywhere (`overflow-wrap: anywhere`). The input and the « Ajouter un champ » select carry `min-width: 0`: a select is otherwise as wide as its longest option (a long variable label overflowed 360 px).

**Archivage** (`[data-request-scope]`, slot first, full width): active → « Un exercice archivé disparaît des listes et de la recherche ; son historique est conservé. » and secondary « Archiver » (`hx-post …/archive`, no confirmation: reversible). Archived → « Exercice archivé : il n’apparaît plus dans les listes ni la recherche. Son historique est conservé. » and primary « Restaurer » (`hx-delete …/archive`). The answer swaps this block, updates `#exercice-etat` out of band, puts `autofocus` on the new button and announces « Exercice archivé. » / « Exercice restauré. ». An archived exercise stays fully editable. The buttons of this block and of the variable's archive block sit `--space-4` below the explanation.

States of the page: loaded (fields always ≥ 1); archived (tag + block); unknown or foreign id → L1a 404 page; each action's failure → its scope's slot (D-053), focus per the slot rule.

### L2 — Variable list (`GET /variables`, `templates/variables.html`)

Task: see the shared measures and settings, open one, or create one. Information: label, type and unit, how many exercises use it.

```
360 px                                1280 px
+------------------------------+      +--------------------------------------------------------------+
| Variables                    |      |    Variables                             [ Nouvelle variable ]|
| Mesures et réglages créés    |      |    Mesures et réglages créés par vous, partagés entre        |
| par vous, partagés entre     |      |    exercices.                     Afficher les archivées      |
| exercices.                   |      |                                                              |
| [    Nouvelle variable     ] |      |    Mesures                                                   |
| Afficher les archivées       |      |    Résistance           Nombre entier · niveau  Exercices liés : 1 |
|                              |      |    Réglages                                                  |
| Mesures                      |      |    Siège                Liste de choix          Exercices liés : 2 |
| Résistance                   |      |                                                              |
| Nombre entier · niveau ·     |      |                                                              |
| Exercices liés : 1           |      |                                                              |
| Réglages                     |      |                                                              |
| Siège                        |      |                                                              |
| Liste de choix ·             |      |                                                              |
| Exercices liés : 2           |      |                                                              |
+------------------------------+      +--------------------------------------------------------------+
```

- Page head: h1 « Variables », primary « Nouvelle variable » → `/variables/nouvelle`. Muted intro under it.
- Archived toggle: a plain link « Afficher les archivées » → `/variables?archivees=1` (and « Masquer les archivées » → `/variables`); no form needed, 48 px high.
- Two groups, h2 « Mesures » (scope `set`) then « Réglages » (`setting`); an empty group is omitted. Rows sorted by normalised label: `<a class="row">` label (weight 600) + « Archivée » tag; meta: type label · unit (when it has one: free unit, or « kg » / « km » / « m:ss » for the typed kinds) · « Exercices liés : {count} » (count tabular, right aligned in its column from 40rem; grid `minmax(0,2fr) minmax(0,2fr) minmax(0,1fr)`, fixed tracks so columns align across rows).

States: list; empty (« Aucune variable. » + muted « Une variable ajoute une mesure (résistance, élastique…) ou un réglage (hauteur du siège…) à vos exercices. »; the primary button stays in the page head); archived shown (rows with « Archivée »); page failure → L1a 500.

### L2 — Variable create and edit (`GET /variables/nouvelle`, `GET /variables/{id}`, `templates/variable.html`, `templates/variable_form.html`)

Task: define a measure or a setting once, so several exercises can use it; later rename it, add choices, or retire it. Decision: role (per set or per exercise), type, unit, choices. Information: what each role means, what can no longer change once values exist, which exercises are affected.

```
360 px, create (type = Liste de choix)    1280 px, edit (from 64rem: two columns)
+------------------------------+      +--------------------------------------------------------------+
| Nouvelle variable            |      |    Siège                                                     |
| Pour l’exercice « Presse à   |      |    Une modification s’applique à tous les exercices liés.    |
| cuisses ».                   |      |    Libellé                      | Exercices liés             |
| Libellé                      |      |    [ Siège              ]       | Presse à cuisses           |
| [ Siège                    ] |      |    Rôle  Réglage                | Développé couché machine   |
| Rôle                         |      |    Ne peut plus changer : ...   |                            |
| ( ) Mesure                   |      |    Type  Liste de choix         | Archivage et suppression   |
|     Notée à chaque série...  |      |    Valeurs                      | Des valeurs sont           |
| (o) Réglage                  |      |    Valeur 1 [ 1   ]             | enregistrées : elle ne peut|
|     Noté une fois par ...    |      |      Utilisée dans l’historique | pas être supprimée, ...    |
| Type                         |      |    Valeur 2 [ 2   ] [ ] Retirer | [ Archiver ]               |
| [ Liste de choix         v ] |      |    ...                          |                            |
| Valeurs, une par ligne       |      |    Ajouter des valeurs, une par |                            |
| +------------------------+   |      |    ligne [                ]     |                            |
| | 1                      |   |      |    [ Enregistrer ]              |                            |
| | 2  ...                 |   |      |                                 |                            |
| +------------------------+   |      +--------------------------------------------------------------+
| Dans l’ordre d’affichage,... |
| [   Créer la variable      ] |
| [         Annuler          ] |
+------------------------------+
```

Form (`hx-post="/variables"` or `hx-patch="/variables/{id}"`, status slot first, max `--text-max`):

- « Libellé »: `.input`, `maxlength="40"`, `required`, autofocus on create only; hint « Tel qu’affiché pendant la séance, par ex. Siège. ». The code is never shown (D-054).
- « Rôle »: radios « Mesure » (hint « Notée à chaque série, par ex. la résistance du vélo. ») / « Réglage » (hint « Noté une fois par exercice et par séance, par ex. la hauteur du siège. »), `required`, no preselection.
- « Type »: `<select class="input" required>`: « Choisir… » then the eight types; labels of the typed kinds carry their unit (« Poids (kg) », « Distance (km) », « Durée (m:ss) »).
- Conditional fields, shown with CSS `:has()` on the type select (`.variable-form:has(option[value="enum"]:checked) .only-enum { display: block }`, hidden by default; both target engines support `:has`, no script). The route passes the domain only the fields of the chosen type, so hidden values never refuse a save.
  - `int`, `decimal`: « Unité » (`maxlength="12"`, optional mark, hint « Par ex. niveau, cm. Laisser vide si aucune. »).
  - `decimal`: « Décimales » `<select>` 1 / 2 / 3, default 1.
  - `enum`, create: `<textarea class="input" name="values" rows="6">` « Valeurs, une par ligne », hint « Dans l’ordre d’affichage, par ex. 1 à 10. » (« Siège » 1–10: ten short lines, or a paste).
  - `enum`, edit: `fieldset` « Valeurs »: one row per existing value in its order: `<label>` « Valeur {position} », input with the label (`maxlength="40"`) and a hidden input with its key (D-054: key kept, label editable), then either the choice « Retirer » (+ visually hidden label) or, when the key is in `used_enum_keys`, muted « Utilisée dans l’historique » and no checkbox (the refusal `enum_value_in_use` is prevented, not reported). Then a textarea « Ajouter des valeurs, une par ligne » appended at the end. Reordering existing values is not offered in L2 (new values go last; see design note).
- Frozen once values exist (`has_values`): Rôle, Type and Décimales are shown as read-only text (« Rôle » then « Réglage ») with the muted hint « Ne peut plus changer : des valeurs sont enregistrées. », not as disabled controls.
- Edit only, above the form: muted « Une modification s’applique à tous les exercices liés. » when at least one exercise is linked.
- From an exercise (`?exercice={id}`): muted line « Pour l’exercice « {name} ». » under the h1; « Annuler » returns to that exercise; success redirects to `/exercices/{id}?ajout={variable_id}`.
- Actions: create « Créer la variable » (primary) + « Annuler » link-button; edit « Enregistrer ». Saved (edit) → slot « Modifications enregistrées. », announced; h1 updated out of band.

Edit page, second column (one column below 64rem, after the form):

- « Exercices liés »: `.rows` of links to each exercise (archived ones tagged); empty: muted « Aucun exercice lié. Ajoutez la variable depuis la page d’un exercice, section Champs. ».
- « Archivage et suppression » (`[data-request-scope]`, slot first):

| Variable | Text | Buttons |
|---|---|---|
| active, no stored value | « Une variable archivée n’est plus proposée pour les exercices ; ses liens et son historique sont conservés. » + « Aucune valeur enregistrée : elle peut aussi être supprimée. » | « Archiver » (secondary), « Supprimer… » (danger) |
| active, with values | first sentence + « Des valeurs sont enregistrées : elle ne peut pas être supprimée, seulement archivée. » | « Archiver » only (no delete button at all) |
| archived | « Variable archivée : elle n’est plus proposée pour les exercices. Ses liens et son historique sont conservés. » (+ the deletable sentence when no value) | « Restaurer » (primary), « Supprimer… » when no value |

- Archive / restore: block swapped, « Archivée » tag beside the h1 out of band, `autofocus` on the new button, `#annonce` « Variable archivée. » / « Variable restaurée. ».
- « Supprimer… » → `GET /variables/{id}/suppression` swaps the in-place confirmation: « Supprimer « {label} » ? » then « Elle sera retirée des exercices liés. Cette action est définitive. » (or « Cette action est définitive. » with no link), « Annuler » (`autofocus`; `GET /variables/{id}/suppression?annuler=1` swaps the block back, `autofocus` on « Supprimer… ») and danger « Supprimer la variable » (`hx-delete`). Deleted → `HX-Redirect: /variables` (the row is gone; the explicit confirmation just before is the acknowledgement). If values appeared meanwhile: block re-rendered in its "with values" state with the refusal « Des valeurs sont enregistrées : la variable ne peut être qu’archivée. » announced, focus on « Archiver ». If the variable is the last measure of a linked exercise: block re-rendered with the refusal « Cette variable est la seule mesure de : {exercises}. Ajoutez-leur d’abord une autre mesure. » announced, focus on « Archiver ».

States: create empty; refused input (per field, focus on the first invalid, D-050); saved; frozen; archived; deletable / not deletable; unknown id → 404; failures → slot (D-053).

### L2 — Strings (`web/locales/fr.json`)

Typographic apostrophes (’); a no-break space (U+00A0) before « : », « ? » and inside « » guillemets, and between a number and its unit.

| Key | Text |
|---|---|
| `nav.exercises` | Exercices |
| `nav.variables` | Variables |
| `action.save` | Enregistrer |
| `action.cancel` | Annuler |
| `action.add` | Ajouter |
| `action.remove` | Retirer |
| `action.archive` | Archiver |
| `action.restore` | Restaurer |
| `action.move_up` | Monter |
| `action.move_down` | Descendre |
| `action.edit` | Modifier |
| `form.optional` | facultatif |
| `form.choose` | Choisir… |
| `form.none` | Aucune |
| `status.saved` | Modifications enregistrées. |
| `tag.archived_m` | Archivé |
| `tag.archived_f` | Archivée |
| `error.search_failed` | Recherche impossible, réessayer |
| `error.invalid_request` | Demande non valable. |
| `unit.kg` | kg |
| `unit.km` | km |
| `unit.m` | m |
| `unit.duration` | m:ss |
| `unit.with_value` | {number} {unit} |
| `unit.hint.weight` | En kg, par ex. 2,5. |
| `unit.hint.distance` | En km (0,5) ou en mètres (500 m). |
| `unit.hint.duration` | En m:ss, h:mm:ss ou secondes : 1:30 ou 90. |
| `unit.hint.decimal` | Décimales au plus : {scale}. |
| `field.yes` | Oui |
| `field.no` | Non |
| `quantity.reps` | Répétitions |
| `quantity.weight` | Charge |
| `quantity.duration` | Durée |
| `quantity.distance` | Distance |
| `exercise.category.strength` | Musculation |
| `exercise.category.kettlebell` | Kettlebell |
| `exercise.category.bodyweight` | Poids du corps |
| `exercise.category.cardio` | Cardio |
| `exercise.category.intervals` | Intervalles |
| `exercise.location.gym` | Salle |
| `exercise.location.home` | Maison |
| `exercise.location.both` | Salle et maison |
| `variable.type.int` | Nombre entier |
| `variable.type.decimal` | Nombre décimal |
| `variable.type.duration` | Durée (m:ss) |
| `variable.type.distance` | Distance (km) |
| `variable.type.weight` | Poids (kg) |
| `variable.type.enum` | Liste de choix |
| `variable.type.bool` | Oui / non |
| `variable.type.text` | Texte |
| `variable.scope.set` | Mesure |
| `variable.scope.setting` | Réglage |
| `variable.scope.set_hint` | Notée à chaque série, par ex. la résistance du vélo. |
| `variable.scope.setting_hint` | Noté une fois par exercice et par séance, par ex. la hauteur du siège. |
| `catalog.group.core` | Quantités de base |
| `catalog.group.set` | Mesures |
| `catalog.group.setting` | Réglages |
| `exercises.title` | Exercices |
| `exercises.new` | Nouvel exercice |
| `exercises.search_label` | Rechercher un exercice |
| `exercises.search_hint` | Nom ou alias, par ex. « DC » ou « bench ». |
| `exercises.show_archived` | Afficher les archivés |
| `exercises.results` | Résultats : {count} |
| `exercises.no_match` | Aucun exercice ne correspond à « {query} ». |
| `exercises.no_match_hint` | Essayez un autre mot, une abréviation ou un alias. |
| `exercises.empty_title` | Aucun exercice. |
| `exercises.empty_text` | Créez votre premier exercice avec « Nouvel exercice ». |
| `exercise.new_title` | Nouvel exercice |
| `exercise.name_label` | Nom |
| `exercise.category_label` | Catégorie |
| `exercise.category_hint_new` | Elle fixe les champs de départ, modifiables ensuite. |
| `exercise.category_hint_edit` | La changer ne modifie pas les champs. |
| `exercise.location_label` | Lieu |
| `exercise.pattern_label` | Mouvement |
| `exercise.pattern_hint` | Par ex. Tirage horizontal. Sert à regrouper les exercices dans les menus. |
| `exercise.equipment_label` | Équipement |
| `exercise.equipment_hint` | Par ex. Barre, Haltères, Machine. |
| `exercise.create` | Créer l’exercice |
| `exercise.section_info` | Informations |
| `exercise.section_fields` | Champs |
| `exercise.fields_intro` | Ce qui est noté pendant la séance, dans cet ordre. |
| `exercise.section_aliases` | Alias |
| `exercise.aliases_intro` | Autres noms pour la recherche. |
| `exercise.alias_label` | Nouvel alias |
| `exercise.alias_hint` | Par ex. « DC » ou « Bench press ». |
| `exercise.alias_remove` | Retirer l’alias {alias} |
| `exercise.no_alias` | Aucun alias. |
| `exercise.section_archive` | Archivage |
| `exercise.archive_text` | Un exercice archivé disparaît des listes et de la recherche ; son historique est conservé. |
| `exercise.archived_text` | Exercice archivé : il n’apparaît plus dans les listes ni la recherche. Son historique est conservé. |
| `exercise.announce_archived` | Exercice archivé. |
| `exercise.announce_restored` | Exercice restauré. |
| `exercise.announce_alias_added` | Alias ajouté : {alias}. |
| `exercise.announce_alias_removed` | Alias retiré : {alias}. |
| `exercise.announce_field_added` | Champ ajouté : {field}. |
| `exercise.announce_field_removed` | Champ retiré : {field}. |
| `exercise.announce_field_moved` | {field} : position {position} sur {total}. |
| `field.add_label` | Ajouter un champ |
| `field.add_none` | Tous les champs disponibles sont déjà ajoutés. |
| `field.new_variable` | Créer une variable |
| `field.required` | Obligatoire |
| `field.optional` | Facultatif |
| `field.step` | Pas : {value} |
| `field.values` | Valeurs : {values} |
| `field.default` | Par défaut : {value} |
| `field.move_up_named` | Monter {field} |
| `field.move_down_named` | Descendre {field} |
| `field.mode_legend` | Saisie pendant la séance |
| `field.mode_step` | Par pas |
| `field.mode_values` | Valeurs proposées |
| `field.step_label` | Pas |
| `field.step_label_unit` | Pas ({unit}) |
| `field.values_label` | Valeurs proposées |
| `field.values_label_unit` | Valeurs proposées ({unit}) |
| `field.values_hint` | Séparées par des espaces : 16 20 24. |
| `field.default_label` | Valeur par défaut |
| `field.default_label_unit` | Valeur par défaut ({unit}) |
| `field.default_hint` | Proposée quand l’exercice n’a pas encore d’historique. |
| `field.remove` | Retirer ce champ |
| `field.remove_hint` | Les valeurs déjà enregistrées sont conservées. |
| `variables.title` | Variables |
| `variables.intro` | Mesures et réglages créés par vous, partagés entre exercices. |
| `variables.new` | Nouvelle variable |
| `variables.show_archived` | Afficher les archivées |
| `variables.hide_archived` | Masquer les archivées |
| `variables.linked_count` | Exercices liés : {count} |
| `variables.empty_title` | Aucune variable. |
| `variables.empty_text` | Une variable ajoute une mesure (résistance, élastique…) ou un réglage (hauteur du siège…) à vos exercices. |
| `variable.new_title` | Nouvelle variable |
| `variable.for_exercise` | Pour l’exercice « {name} ». |
| `variable.label_label` | Libellé |
| `variable.label_hint` | Tel qu’affiché pendant la séance, par ex. Siège. |
| `variable.scope_legend` | Rôle |
| `variable.type_label` | Type |
| `variable.unit_label` | Unité |
| `variable.unit_hint` | Par ex. niveau, cm. Laisser vide si aucune. |
| `variable.scale_label` | Décimales |
| `variable.values_label` | Valeurs, une par ligne |
| `variable.values_hint` | Dans l’ordre d’affichage, par ex. 1 à 10. |
| `variable.values_legend` | Valeurs |
| `variable.value_label` | Valeur {position} |
| `variable.value_in_use` | Utilisée dans l’historique |
| `variable.values_add_label` | Ajouter des valeurs, une par ligne |
| `variable.frozen_hint` | Ne peut plus changer : des valeurs sont enregistrées. |
| `variable.shared_hint` | Une modification s’applique à tous les exercices liés. |
| `variable.create` | Créer la variable |
| `variable.section_linked` | Exercices liés |
| `variable.no_linked` | Aucun exercice lié. Ajoutez la variable depuis la page d’un exercice, section Champs. |
| `variable.section_archive` | Archivage et suppression |
| `variable.archive_text` | Une variable archivée n’est plus proposée pour les exercices ; ses liens et son historique sont conservés. |
| `variable.archived_text` | Variable archivée : elle n’est plus proposée pour les exercices. Ses liens et son historique sont conservés. |
| `variable.deletable_text` | Aucune valeur enregistrée : elle peut aussi être supprimée. |
| `variable.in_use_text` | Des valeurs sont enregistrées : elle ne peut pas être supprimée, seulement archivée. |
| `variable.delete` | Supprimer… |
| `variable.confirm_delete_title` | Supprimer « {label} » ? |
| `variable.confirm_delete_text_linked` | Elle sera retirée des exercices liés. Cette action est définitive. |
| `variable.confirm_delete_text` | Cette action est définitive. |
| `variable.confirm_delete` | Supprimer la variable |
| `variable.announce_archived` | Variable archivée. |
| `variable.announce_restored` | Variable restaurée. |
| `catalog.error.required` | À renseigner. |
| `catalog.error.too_long` | {max} caractères au plus. |
| `catalog.error.invalid_choice` | Choix non valable. |
| `catalog.error.name_taken` | Un exercice porte déjà ce nom (archivés compris). |
| `catalog.error.not_a_number` | Nombre attendu, par ex. 2,5. |
| `catalog.error.too_many_decimals` | Trop de décimales. |
| `catalog.error.negative` | La valeur doit être positive. |
| `catalog.error.too_large` | Valeur trop grande. |
| `catalog.error.bad_duration` | Durée attendue en m:ss, h:mm:ss ou secondes. |
| `catalog.error.must_be_positive` | Doit être supérieur à zéro. |
| `catalog.error.increment_with_discrete` | Choisissez un pas ou des valeurs proposées, pas les deux. |
| `catalog.error.duplicate_value` | Valeur en double : {value}. |
| `catalog.error.too_many_values` | {max} valeurs au plus. |
| `catalog.error.values_required` | Au moins une valeur. |
| `catalog.error.default_not_in_values` | La valeur par défaut doit faire partie des valeurs proposées. |
| `catalog.error.enum_value_in_use` | Valeur utilisée dans l’historique : elle ne peut pas être retirée. |
| `catalog.error.frozen_after_use` | Ne peut plus changer : des valeurs sont enregistrées. |
| `catalog.error.last_measure` | Un exercice garde au moins une mesure : ce champ ne peut pas être retiré. |
| `catalog.error.variable_last_measure` | Cette variable est la seule mesure de : {exercises}. Ajoutez-leur d’abord une autre mesure. |
| `catalog.error.already_linked` | Ce champ est déjà dans l’exercice. |
| `catalog.error.alias_taken` | Cet alias existe déjà. |
| `catalog.error.alias_is_name` | L’alias est identique au nom. |
| `catalog.error.variable_in_use` | Des valeurs sont enregistrées : la variable ne peut être qu’archivée. |

Problem codes are the domain's (`domain/catalog`, `domain/units`): the developer uses exactly these codes; a code without a key renders the key (D-036), and the "every `t()` key exists" test covers templates. Tab titles: `exercises.title`, `exercise.new_title`, `variables.title`, `variable.new_title`; detail pages use the exercise name / variable label as `{page}` (base template accepts a ready text as well as a key).

### L3 — Header and navigation (`templates/_nav.html`, `base.css`, `components.css`)

Superseded by « U2 — Header menus ».

Task: reach the three management sections from any page. (Phone layout replaced from L5 by three rows: L5 — Tokens, components and header.) A third link « Séances types » → `/seances-types` (`section = "templates"`, `aria-current` on the list, new, and detail pages) does not fit beside the brand at 360 px: brand ≈ 150 + « Exercices » ≈ 80 + « Variables » ≈ 75 + « Séances types » ≈ 115 + 3 × 8 = 444 px for 328 px.

```
360 px (below 40rem: two rows)        1280 px (one row, unchanged)
+------------------------------+      +--------------------------------------------------------------+
| Upkeep                | 48   |    Upkeep          Exercices  Variables  Séances types |
| Exercices  Variables  Séances| 48   |                                                ~~~~~~~~~~~~~ |
| types  (one line, see below) |      +--------------------------------------------------------------+
|                      ~~~~~~~ |
+------------------------------+
| main                         |
```

- Below 40rem the nav always takes its own row under the brand (`.site-nav { flex-basis: 100% }`), links left aligned on the page edge with a gap of `--space-4` (80 + 75 + 115 + 2 × 16 = 302 px of 328): a deterministic layout instead of L2's wrap fallback, so the header does not jump between pages. `.site-nav__list` keeps `flex-wrap: wrap` as the last fallback for a very wide system font (a third 48 px row, never a horizontal scroll). Every link stays ≥ 48 px high; the 16 px gap exceeds `--target-gap`.
- Cost: the header is 97 px high on the phone (two 48 px rows and the divider), at the top of the page only (not sticky). The bottom of the screen stays free for the L4 session screen. `.main--message` (pages without nav: pairing, errors) keeps `--header-height`; a page with nav that later needs the full-height layout (L4) must account for the second row.
- Rejected: a menu button with `<details>` (one more tap on every navigation and a widget to make accessible), shortened labels (« Séances » will mean history in L5; « S. types » is unreadable), a horizontally scrolling nav (hides a section, breaks the no-scroll rule in spirit).
- From 40rem: one row as in L2 (brand left, links right, `--space-2` padding): 150 + 96 + 91 + 131 + 24 ≈ 492 px, fits from 640 px.
- Tab order: skip link, brand, « Exercices », « Variables », « Séances types », main.

### L3 — Target text (`web/display.Display.target`, `domain/units.compact_duration`)

One formatter for every indicative target (D-059), reused by L4. Built from the parts present, in this order:

| Target (canonical) | Shown |
|---|---|
| sets 4, reps 6–8 | « 4 × 6–8 » |
| sets 3, reps 10 | « 3 × 10 » |
| sets 3, duration 30 s, reps 12 | « 3 × 30 s / 12 » |
| sets 1, duration 1800 s | « 1 × 30 min » |
| sets 3, reps 10, note « par côté » | « 3 × 10 · par côté » |
| sets 3, duration 30 s, reps 3, note « par côté » | « 3 × 30 s / 3 · par côté » |
| sets 5, distance 400 m | « 5 × 400 m » |
| reps 8–10, no sets | « 8–10 » |
| sets 4 only | « Séries : 4 » |
| note only | « par côté » |
| empty | nothing (no line at all) |

- Parts: duration, distance, reps, joined by « / » (brief notation); reps « {min}–{max} » with an en dash, or one number when min = max. `×` only when sets and at least one part are present; between number and `×` a no-break space on both sides, so « 4 × 6–8 » never breaks.
- **Compact durations in targets** (decided for L3): a target is a plan read at a glance, and the brief writes « 30 s » and « 30 min »; « 30:00 » reads as thirty hours as easily as thirty minutes. `domain/units.compact_duration(seconds)` returns the text key and numbers, `Display.target` joins them; every other duration (inputs, logged values, L4 steppers) stays `m:ss` / `h:mm:ss` (D-055).

| Seconds | Shown | Key |
|---|---|---|
| < 60 | « 45 s » | `duration.compact.seconds` |
| < 3600, whole minutes | « 30 min » | `duration.compact.minutes` |
| < 3600, otherwise | « 1 min 30 » (seconds on two digits) | `duration.compact.minutes_seconds` |
| ≥ 3600, whole hours | « 1 h » | `duration.compact.hours` |
| ≥ 3600, whole minutes | « 1 h 15 » (minutes on two digits) | `duration.compact.hours_minutes` |
| ≥ 3600, with seconds | « 1:15:30 » (D-055 form, rare) | — |

- Inputs keep D-055: the duration input of a target is prefilled `0:30` / `30:00` and accepts `m:ss`, `h:mm:ss` or seconds; its hint says so. Reading « 30 min » and editing `30:00` is the accepted cost of one parser.
- Distances use `Display.value` (« 400 m », « 5 km »).

### L3 — Template list (`GET /seances-types`, `templates/session_templates.html`)

Task: see the templates in the order the session start (L4) will offer them, open one, create one, change the order. Decision: which to open, or which to move. Information: name, location, size (number of slots).

```
360 px                                1280 px
+------------------------------+      +--------------------------------------------------------------+
| Upkeep                |      |    Upkeep          Exercices  Variables  Séances types |
| Exercices Variables Séances t|      +--------------------------------------------------------------+
+------------------------------+      |    Séances types                     [ Nouvelle séance type ] |
| Séances types                |      |    Proposées dans cet ordre au démarrage d’une séance.       |
| [  Nouvelle séance type    ] |      |    Afficher les archivées                                    |
| Proposées dans cet ordre au  |      |                                                              |
| démarrage d’une séance.      |      |    Salle A — Squat & poussée…   Salle   Blocs : 6  [Monter][Descendre]
| Afficher les archivées       |      |    Salle B — Charnière & pou…   Salle   Blocs : 6  [Monter][Descendre]
|                              |      |    Maison — Kettlebell, barr…   Maison  Blocs : 6  [Monter][Descendre]
| Salle A — Squat & poussée    |      |    Cardio — Course 30 min   Salle et m. Blocs : 1  [Monter][Descendre]
| horizontale                  |      |                                                              |
| Salle · Blocs : 6            |      |    Archivées  (only with the toggle on)                      |
| [ Monter ] [ Descendre ]     |      |    Salle 1  [Archivée]          Salle   Blocs : 2            |
| ---------------------------- |      +--------------------------------------------------------------+
| Salle B — Charnière & ...    |
| Salle · Blocs : 6            |
| [ Monter ] [ Descendre ]     |
+------------------------------+
```

- Page head: h1 « Séances types », primary link-button « Nouvelle séance type » → `/seances-types/nouvelle`. Muted intro « Proposées dans cet ordre au démarrage d’une séance. » (it explains why the order matters).
- Toggle: link « Afficher les archivées » → `/seances-types?archivees=1`, « Masquer les archivées » → `/seances-types` (as variables).
- Active list `<section id="seances-types-liste" data-request-scope>` (the swappable fragment of `POST …/deplacement`, `templates/session_templates_list.html`), status slot first, then `<ul class="rows">` in stored order. Each `<li class="template-row" id="seance-type-{id}">`: `<a class="row row--template" id="seance-type-{id}-lien" href="/seances-types/{id}">` name (weight 600), meta location (`LOCATION_KEYS`, the exercise location words) · « Blocs : {count} » (tabular); then `.actions--inline` « Monter » / « Descendre » (`hx-post …/deplacement`, `{"direction": "up"|"down"}`, `hx-target="#seances-types-liste"`, `hx-swap="outerHTML"`, `hx-disabled-elt="this"`, `aria-label` « Monter {name} » / « Descendre {name} », ids `seance-type-{id}-monter` / `-descendre`; first « Monter » and last « Descendre » `disabled`; one template: no move buttons, and a move request for it focuses the row link `seance-type-{id}-lien`). The buttons are siblings of the link, never inside it.
- From 40rem the `<li>` is a grid `minmax(0, 1fr) auto` (link | buttons, centred vertically) and the link a grid `minmax(0, 3fr) minmax(0, 1fr) minmax(0, 1fr)` (name, location, count right aligned), fixed tracks so rows align. Below 40rem the buttons sit under the link (the link keeps its full width and 48 px).
- Archived (toggle on): a second section, h2 « Archivées », rows with the « Archivée » tag, no move buttons (their order is set when restored: last), in name order.
- After a move: fragment re-rendered, `autofocus` on the same button of the moved row, or on its other button when the same one is now disabled (L2 rule); `#annonce` « {name} : position {position} sur {total}. ».

States:

| State | What the user sees | Focus / announcement |
|---|---|---|
| Loaded | rows in order | — |
| Empty (no active template) | « Aucune séance type. » and muted « Une séance type liste les exercices et les menus proposés au démarrage d’une séance. »; the page-head button stays | — |
| Only archived ones, toggle off | the empty state, and the toggle link shown | — |
| Archived shown | second section | — |
| Moving | the clicked button disabled until the answer | — |
| Move failed | order unchanged, « Non enregistré, réessayer » in the list's slot | focus kept on the clicked button (D-053, trigger outside a form) |
| Unknown id in a move (deleted meanwhile) | 404 → same slot message | same |
| Page failure | L1a 500 page | — |

Tab order: skip link, brand, nav, « Nouvelle séance type », toggle, then per row: link, « Monter », « Descendre ».

### L3 — New template (`GET /seances-types/nouvelle`, `templates/session_template_new.html` including `templates/session_template_form.html` in create mode)

Task: name a new template and say where it is done. Decision: name and location (the location filters the L4 start screen, so it is a choice, not a default).

```
360 px                                1280 px
+------------------------------+      +--------------------------------------------------------------+
| Nouvelle séance type         |      |    Nouvelle séance type                                      |
| Nom                          |      |    Nom                                                       |
| [                          ] |      |    [                                ]  form max 40rem        |
| Par ex. Salle A ou Haut du   |      |    Par ex. Salle A ou Haut du corps.                         |
| corps.                       |      |    Lieu                                                      |
| Lieu                         |      |    ( ) Salle   ( ) Maison   ( ) Salle et maison              |
| ( ) Salle                    |      |    Le démarrage d’une séance propose les séances types du    |
| ( ) Maison                   |      |    lieu choisi.                                              |
| ( ) Salle et maison          |      |    [ Créer la séance type ]  [ Annuler ]                     |
| Le démarrage d’une séance... |      |                                                              |
| [  Créer la séance type    ] |      |                                                              |
| [         Annuler          ] |      |                                                              |
+------------------------------+      +--------------------------------------------------------------+
```

- `<form class="form" id="seance-type-formulaire" hx-post="/seances-types" hx-target="this" hx-swap="outerHTML" hx-disabled-elt="#seance-type-formulaire button">`, status slot first.
- « Nom »: `<input class="input" id="seance-nom" name="name" maxlength="60" required autocomplete="off" autocapitalize="sentences" autofocus aria-describedby="seance-nom-aide">`, hint « Par ex. Salle A ou Haut du corps. ».
- « Lieu »: `fieldset.choices.choices--row` (id `seance-lieu`), radios `name="location"` « Salle » / « Maison » / « Salle et maison » (values `gym` / `home` / `both`), `required`, **no preselection** (design note §1); hint « Le démarrage d’une séance propose les séances types du lieu choisi. ».
- Actions (`.actions`, stacked full width below 40rem): primary « Créer la séance type », link-button « Annuler » → `/seances-types`.
- Refused → form re-rendered `200`, values kept, messages under fields, `autofocus` on the first invalid one, first message in `#annonce` (D-050): « À renseigner. » (`required`), « 60 caractères au plus. » (`too_long`), « Une séance type porte déjà ce nom (archivées comprises). » (`template_name_taken`), « Choix non valable. » (`invalid_choice`). Created → `HX-Redirect: /seances-types/{id}` (the empty template page is the confirmation). Failure → slot (D-053).

### L3 — Template detail (`GET /seances-types/{id}`, `templates/session_template.html`)

Task: shape what a session from this template offers: which exercises and menus, in which order, with which indicative target; rename it, set its place, retire it. The slots are the heart of the page.

```
360 px                                1280 px (from 64rem: Blocs | Informations + Archivage)
+------------------------------+      +--------------------------------------------------------------+
| Salle A — Squat & poussée    |      |    Salle A — Squat & poussée horizontale                     |
| horizontale                  |      |    Salle                                                     |
| Salle                        |      |    Blocs                               | Informations         |
|                              |      |    Dans l’ordre de la séance. ...      | Nom [ Salle A — … ]  |
| Blocs                        |      |    1 Squat au rack (barre)             | Lieu (o) Salle ...   |
| Dans l’ordre de la séance.   |      |      4 × 6–8                           | [ Enregistrer ]      |
| Un bloc est un exercice ou   |      |      [Monter][Descendre] [Modifier]    |                      |
| un menu d’exercices au choix.|      |    2 Développé couché (barre)          | Archivage            |
| 1 Squat au rack (barre)      |      |      4 × 6–8                           | Une séance type      |
|   4 × 6–8                    |      |      [Monter][Descendre] [Modifier]    | archivée n’est plus  |
|   [Monter] [Descendre]       |      |    3 Tirage horizontal  [Menu]         | proposée ...         |
|   [Modifier]                 |      |      Rowing barre au rack · Rowing     | [ Archiver ]         |
| 3 Tirage horizontal  [Menu]  |      |      assis machine · Tirage horiz. p.  |                      |
|   Rowing barre au rack ·     |      |      3 × 8–10                          |                      |
|   Rowing assis machine ·     |      |      [Monter][Descendre] [Modifier]    |                      |
|   Tirage horizontal poulie   |      |    ...                                 |                      |
|   3 × 8–10                   |      |    Ajouter un bloc                     |                      |
|   [Monter] [Descendre]       |      |    Type (o) Exercice ( ) Menu          |                      |
|   [Modifier]                 |      |    Exercice [ Choisir…          v ]    |                      |
| ...                          |      |    [ Ajouter le bloc ]                 |                      |
| Ajouter un bloc              |      |                                        |                      |
| Informations ...             |      |                                        |                      |
| Archivage ...                |      |                                        |                      |
+------------------------------+      +--------------------------------------------------------------+
```

Order in the DOM (and on the phone): h1, location line, Blocs, Informations, Archivage. From 64rem: grid `minmax(0, 3fr) minmax(0, 2fr)`, areas `"slots info" "slots archive"`; focus order follows the DOM. The slots come first because they are what the user comes to change; name and location are set once at creation.

**Header.** h1 `<span id="seance-type-titre">{name}</span><span id="seance-type-etat">` (« Archivée » tag when archived, updated out of band). Under it, muted `<p id="seance-type-lieu">` the location word (updated out of band after a save).

**Blocs** (`templates/session_template_slots.html`, `<section id="blocs" class="section" data-request-scope>`, the fragment of every slot and option route; status slot first): h2 « Blocs », muted intro « Dans l’ordre de la séance. Un bloc est un exercice précis ou un menu d’exercices au choix. ». One `<datalist id="mouvements">` (movement patterns, D-054) for every menu-name input of the fragment. Then `<ol class="slots">`; each `<li class="slot" id="bloc-{id}">`:

- Line 1 `.slot__head`: position (muted, tabular), then
  - exercise slot: the exercise name (weight 600), « Archivé » tag when archived;
  - menu slot: the menu name (weight 600) then the tag « Menu ».
- Menu only, line 2 `.slot__options` (muted `--text-sm`): the options in order joined by « · », each archived option followed by « (archivé) ». It is a reading summary; options are edited inside « Modifier ».
- Target line `.slot__target` (text colour, tabular figures): `Display.target`; absent when the target is empty.
- Skipped warning (muted `--text-sm`, only when it applies, D-058): exercise slot with an archived exercise « Ignoré en séance : l’exercice est archivé. »; menu whose options are all archived « Ignoré en séance : tous ses exercices sont archivés. ».
- `.actions--inline` « Monter » / « Descendre » (as the list: `hx-post …/blocs/{slot_id}/deplacement`, `hx-target="#blocs"`, `aria-label` « Monter {name} » / « Descendre {name} », ids `bloc-{id}-monter` / `-descendre`, ends disabled), then `<details class="slot__edit">` with `<summary class="button" id="bloc-{id}-modifier">` « Modifier » + visually hidden « {name} ». `{name}` is the exercise name or the menu name.

Inside « Modifier » (`templates/session_template_slot_form.html`):

1. Slot form `hx-patch="/seances-types/{id}/blocs/{slot_id}"` (`class="slot-form"`, status slot first):
   - Exercise slot: « Exercice » `<select class="input" id="bloc-{id}-exercice" name="exercise_id" required>`: non-archived exercises grouped by movement pattern (`<optgroup>` per pattern in name order, then « Sans mouvement »), current one selected. When the current exercise is archived it is the first option, selected, labelled « {name} (archivé) », so a target can be saved without changing it (the service accepts an unchanged archived exercise; it refuses only a newly chosen one, `exercise_unavailable`).
   - Menu slot: « Nom du menu » `<input class="input" id="bloc-{id}-menu" name="label" maxlength="40" required list="mouvements" autocomplete="off" autocapitalize="sentences">`, hint « Par ex. Tirage horizontal ou Bras. ».
   - `<fieldset class="target">` legend « Objectif indicatif » + optional mark, muted intro « Proposé quand l’exercice n’a pas encore d’historique. » (L4 prefill rule). Inputs, all optional, `autocomplete="off"`, `spellcheck="false"`, `enterkeyhint="done"`:
     - « Séries » `id="bloc-{id}-series" name="sets" inputmode="numeric" maxlength="2"`;
     - « Répétitions » `id="bloc-{id}-reps" name="reps" inputmode="text" maxlength="12"` (the iOS number pad has no dash), hint « Un nombre ou une plage : 10 ou 8-10. »;
     - « Durée (m:ss) » `id="bloc-{id}-duree" name="duration" inputmode="text"`, hint `unit.hint.duration`;
     - « Distance (km) » `id="bloc-{id}-distance" name="distance" inputmode="text"`, hint `unit.hint.distance`;
     - « Note » `id="bloc-{id}-note" name="note" maxlength="40"`, hint « Par ex. par côté. ».
     Prefilled with `reps_text` and `Display.input_text` (`0:30`, `400 m`). Layout: one column below 40rem; from 40rem a two-column grid (Séries | Répétitions, Durée | Distance, Note full width), `align-items: start` so hints do not misalign rows. Emptying every input clears the target.
   - `.actions--inline`: primary « Enregistrer », danger « Retirer ce bloc » (`hx-delete`, `hx-target="#blocs"`, `hx-disabled-elt="this"` so a double tap cannot show « Non enregistré » over a removal that succeeded, no confirmation: the slot is soft deleted, sessions already done keep their exercises, and the slot can be added again), hint under it « Les séances déjà faites ne changent pas. ».
2. Menu only, options editor `<div class="menu-options" data-request-scope>` (slot first): h3 « Exercices proposés », muted « Dans l’ordre où ils sont proposés pendant la séance. ». `<ol class="options">`; each `<li class="option" id="option-{option_id}">`: name (+ « Archivé » tag), then `.actions--inline` « Monter » / « Descendre » / « Retirer » (`aria-label` « Monter {exercise} », « Descendre {exercise} », « Retirer {exercise} du menu »; ids `option-{id}-monter` / `-descendre` / `-retirer`; ends disabled). With a single option there is no « Retirer » and a muted line « Un menu garde au moins un exercice : retirez le bloc pour le supprimer. » (the `last_option` refusal is prevented, the server keeps it as a backstop shown under the list).
3. Menu only, add-option form `hx-post="…/blocs/{slot_id}/options"` (`class="add-field"`, the L2 add pattern, slot first): label « Ajouter un exercice au menu », `<select class="input" id="bloc-{id}-option-ajout" name="exercise_id" required>` « Choisir… » then non-archived exercises not yet in this menu, grouped by movement pattern, **the group whose pattern matches the menu name (after normalisation) first**, so « Tirage horizontal » lists its rowing variants on top; button « Ajouter ». At 12 options, or when no exercise is left, the select is replaced by muted « 12 exercices au plus dans un menu. » / « Tous les exercices disponibles sont déjà dans ce menu. » (same id, `tabindex="-1"`); after a refused add-option it takes the focus and references the message under it with `aria-describedby` (D-053: the focus is never lost).

**Ajouter un bloc** (form `class="add-slot"`, `hx-post="/seances-types/{id}/blocs"`, `hx-target="#blocs"`, slot first; h3 « Ajouter un bloc »):

- `fieldset.choices.choices--row` legend « Type »: radios `name="kind"` « Exercice » (`exercise`, checked by default: the cheap, frequent case) / « Menu » (`menu`), ids `bloc-ajout-exercice-type` / `bloc-ajout-menu-type`.
- « Nom du menu » (`id="bloc-ajout-menu"`, `list="mouvements"`, `maxlength="40"`), shown only when « Menu » is checked (`.add-slot:has(input[name="kind"][value="menu"]:checked) .only-menu`, hidden by default, as the L2 `:has()` switches; the route passes `label` only for a menu).
- « Exercice » `<select id="bloc-ajout-exercice" name="exercise_id" required>`: « Choisir… », non-archived exercises grouped by movement pattern; hint `bloc-ajout-exercice-aide`, shown for both kinds (the select always references it, and the kind switch is CSS only): « Pour un menu, le premier exercice proposé ; les autres s’ajoutent ensuite. ».
- Button « Ajouter le bloc » (primary; below 40rem full width).
- At 30 slots the form content is replaced by muted « 30 blocs au plus : retirez-en un pour en ajouter. »; with no non-archived exercise at all: muted « Aucun exercice disponible. » and a link « Créer un exercice » → `/exercices/nouveau`. The muted line has its own id `bloc-ajout-etat` (`tabindex="-1"`): it takes the add form's focus (after removing the last slot) and, after a refused add, the focus and the refusal message, linked with `aria-describedby`.

**Results and focus in Blocs** (the fragment marks the target with `autofocus`; announcements out of band in `#annonce`):

| Action | Result | Focus | Announcement |
|---|---|---|---|
| Add an exercise slot | new last row, its « Modifier » open | « Séries » of the new slot (next step: its target) | « Bloc ajouté : {name}. » |
| Add a menu | new last row, « Modifier » open | the menu's « Ajouter un exercice au menu » select (next step: more options) | same |
| Save a slot | row summary updated, `<details>` closed | its « Modifier » summary | « Modifications enregistrées. » |
| Refused slot input | row `<details open>`, values kept, messages under inputs | first invalid input | first message |
| Refused add | add form values kept, messages under inputs (a muted form: the message under its line) | first invalid input (a muted form: `bloc-ajout-etat`) | first message |
| Move a slot | rows reordered | same button of the moved row (other one at an end; a lone slot: its « Modifier ») | « {name} : position {position} sur {total}. » |
| Remove a slot | row gone, positions renumbered | next row's « Modifier », else the previous row's, else the « Exercice » radio of the add form (its muted line `bloc-ajout-etat` when the form is muted) | « Bloc retiré : {name}. » |
| Add an option | option last in the list, menu stays open | the add-option select again (options come in threes) | « Ajouté au menu : {exercise}. » |
| Move an option | menu stays open | same button of the moved option (other one at an end; a lone option: the add-option select or its muted line) | « {exercise} : position {position} sur {total}. » |
| Remove an option | menu stays open | next option's « Retirer », else the previous one's, else the add-option select | « Retiré du menu : {exercise}. » |
| Request failed | nothing changed, « Non enregistré, réessayer » in the nearest slot | D-053 (row buttons keep focus; forms: first visible field) | same text |

Empty template: instead of the list, « Aucun bloc pour l’instant. » and muted « Ajoutez un exercice ou un menu ci-dessous. »; the add form follows.

**Informations** (`templates/session_template_form.html`, edit mode, `hx-patch="/seances-types/{id}"`): h2 « Informations », same Nom and Lieu as creation, prefilled, no autofocus, button « Enregistrer ». Saved → slot « Modifications enregistrées. » (`kind="ok"`), announced; `#seance-type-titre` and `#seance-type-lieu` updated out of band. Refusals as at creation.

**Archivage** (`templates/session_template_archive.html`, `<section id="seance-type-archivage" data-request-scope>`, slot first): h2 « Archivage »; active → « Une séance type archivée n’est plus proposée au démarrage d’une séance ; les séances déjà faites sont conservées. » and secondary « Archiver » (no confirmation: reversible); archived → « Séance type archivée : elle n’est plus proposée au démarrage d’une séance. La restaurer la place en dernier. » and primary « Restaurer ». The answer swaps the block, updates `#seance-type-etat` out of band, puts `autofocus` on the new button, announces « Séance type archivée. » / « Séance type restaurée. ». An archived template stays fully editable. No delete (invariant 8).

States of the page: loaded; empty (no slot); archived (tag + block); slots with archived exercises (tags, skipped warnings); 30 slots (add form replaced); unknown, foreign → L1a 404 page; each action's failure → its scope's slot (D-053).

Keyboard and focus order: skip link, brand, nav; per slot « Monter », « Descendre », « Modifier » (and, when open, the slot form, the options and the add-option form); the add-slot form; Informations; Archivage. Enter in a text input submits its own form. Tab titles: `templates.title`, `template.new_title`; the detail page uses the template name as `{page}`.

### L3 — Style (`static/css/pages/templates.css`, `base.css`, `components.css`)

No new token, no new breakpoint.

- `base.css` / `components.css`: below 40rem `.site-nav { flex-basis: 100% }` and `.site-nav__list { gap: var(--space-4) }`; unchanged from 40rem.
- `pages/templates.css` (each template page also links `pages/catalog.css` for `.toggle-link`, `.empty`, `.catalog-intro`, `.add-field`):
  - `.template-row`: column, gap `--space-2`, padding-bottom `--space-3` below 40rem; from 40rem grid `minmax(0, 1fr) auto`, `align-items: center`, gap `--space-4`. `.row--template` from 40rem grid `minmax(0, 3fr) minmax(0, 1fr) minmax(0, 1fr)`, metas at `--text-md`, count `tabular-nums`, right aligned.
  - `.slots`, `.slot`: the L2 `.fields` / `.field-row` look (column, gap `--space-2`, padding `--space-3` 0, divider between rows), with `.slot__head` position muted tabular and name weight 600; `.slot__options` and the skipped warning muted `--text-sm`; `.slot__target` `tabular-nums`. `.slot__edit > summary` as `.field-row__edit > summary`. From 40rem « Modifier » sits on the line of « Monter » / « Descendre » (wireframe): `.slot` is `display: flow-root` with `--space-2` between children, `.slot > .actions` floats left with `margin-inline-end: --target-gap`, the summary flows beside it, and `.slot__edit > :not(summary)` clears it, so opening the form moves nothing and the form takes the full width below. Long names and option lists wrap (`overflow-wrap: anywhere` on `.slot__options` and option names); never an ellipsis.
  - `.slot-form`: column, gap `--space-3`, margin-top `--space-3`. `.target`: `fieldset` without border, `min-width: 0`; its inputs in one column, from 40rem `display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: var(--space-3); align-items: start`, the note field `grid-column: 1 / -1`.
  - `.menu-options`: margin-top `--space-4`, top `--color-divider` line, padding-top `--space-3`; `h3` at `--text-md` weight 600. `.options` / `.option`: list without bullets; option name then its `.actions--inline` (from 40rem on one line: `display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between`).
  - `.add-slot`: like `.form` (column, gap `--space-4`, max `--text-max`), margin-top `--space-6`; `.only-menu { display: none }`, `.add-slot:has(input[name="kind"][value="menu"]:checked) .only-menu { display: flex }`; below 40rem its button full width.
  - From 64rem `.template-detail` grid `minmax(0, 3fr) minmax(0, 2fr)`, areas `"slots info" "slots archive"`, gap 0 `--space-8`, `align-items: start`.
- From 40rem a `.template-row` has `padding-block: --space-2` so the 48 px buttons of two rows do not touch; the detail grid has `grid-template-rows: auto 1fr` so Archivage follows Informations instead of stretching to the slots' height (developer, L3).
- 360 px check: a menu with 12 options, the longest template name of the test catalog (« Salle B — Charnière & poussée verticale ») and a slot whose « Modifier » is open fit without horizontal scroll; selects carry `min-width: 0`.

### L3 — Strings (`web/locales/fr.json`)

Same typography as L2: typographic apostrophes; a no-break space (U+00A0) before « : », « ? », inside « » guillemets, between a number and its unit, and on both sides of « × » in `target.sets_times`.

| Key | Text |
|---|---|
| `nav.templates` | Séances types |
| `templates.title` | Séances types |
| `templates.intro` | Proposées dans cet ordre au démarrage d’une séance. |
| `templates.new` | Nouvelle séance type |
| `templates.show_archived` | Afficher les archivées |
| `templates.hide_archived` | Masquer les archivées |
| `templates.archived_heading` | Archivées |
| `templates.slot_count` | Blocs : {count} |
| `templates.empty_title` | Aucune séance type. |
| `templates.empty_text` | Une séance type liste les exercices et les menus proposés au démarrage d’une séance. |
| `template.new_title` | Nouvelle séance type |
| `template.name_label` | Nom |
| `template.name_hint` | Par ex. Salle A ou Haut du corps. |
| `template.location_label` | Lieu |
| `template.location_hint` | Le démarrage d’une séance propose les séances types du lieu choisi. |
| `template.create` | Créer la séance type |
| `template.section_info` | Informations |
| `template.section_slots` | Blocs |
| `template.slots_intro` | Dans l’ordre de la séance. Un bloc est un exercice précis ou un menu d’exercices au choix. |
| `template.no_slot_title` | Aucun bloc pour l’instant. |
| `template.no_slot_text` | Ajoutez un exercice ou un menu ci-dessous. |
| `template.tag_menu` | Menu |
| `template.option_archived` | {name} (archivé) |
| `template.slot_skipped_exercise` | Ignoré en séance : l’exercice est archivé. |
| `template.slot_skipped_menu` | Ignoré en séance : tous ses exercices sont archivés. |
| `template.move_up_named` | Monter {name} |
| `template.move_down_named` | Descendre {name} |
| `template.exercise_label` | Exercice |
| `template.no_pattern_group` | Sans mouvement |
| `template.menu_label` | Nom du menu |
| `template.menu_hint` | Par ex. Tirage horizontal ou Bras. |
| `template.target_legend` | Objectif indicatif |
| `template.target_intro` | Proposé quand l’exercice n’a pas encore d’historique. |
| `template.sets_label` | Séries |
| `template.reps_label` | Répétitions |
| `template.reps_hint` | Un nombre ou une plage : 10 ou 8-10. |
| `template.duration_label` | Durée (m:ss) |
| `template.distance_label` | Distance (km) |
| `template.note_label` | Note |
| `template.note_hint` | Par ex. par côté. |
| `template.remove_slot` | Retirer ce bloc |
| `template.remove_slot_hint` | Les séances déjà faites ne changent pas. |
| `template.options_heading` | Exercices proposés |
| `template.options_intro` | Dans l’ordre où ils sont proposés pendant la séance. |
| `template.option_remove_named` | Retirer {name} du menu |
| `template.last_option_hint` | Un menu garde au moins un exercice : retirez le bloc pour le supprimer. |
| `template.add_option_label` | Ajouter un exercice au menu |
| `template.options_full` | 12 exercices au plus dans un menu. |
| `template.options_none_left` | Tous les exercices disponibles sont déjà dans ce menu. |
| `template.add_slot_heading` | Ajouter un bloc |
| `template.kind_legend` | Type |
| `template.kind_exercise` | Exercice |
| `template.kind_menu` | Menu |
| `template.first_option_hint` | Pour un menu, le premier exercice proposé ; les autres s’ajoutent ensuite. |
| `template.add_slot` | Ajouter le bloc |
| `template.slots_full` | 30 blocs au plus : retirez-en un pour en ajouter. |
| `template.no_exercise` | Aucun exercice disponible. |
| `template.create_exercise` | Créer un exercice |
| `template.section_archive` | Archivage |
| `template.archive_text` | Une séance type archivée n’est plus proposée au démarrage d’une séance ; les séances déjà faites sont conservées. |
| `template.archived_text` | Séance type archivée : elle n’est plus proposée au démarrage d’une séance. La restaurer la place en dernier. |
| `template.announce_archived` | Séance type archivée. |
| `template.announce_restored` | Séance type restaurée. |
| `template.announce_moved` | {name} : position {position} sur {total}. |
| `template.announce_slot_added` | Bloc ajouté : {name}. |
| `template.announce_slot_removed` | Bloc retiré : {name}. |
| `template.announce_option_added` | Ajouté au menu : {name}. |
| `template.announce_option_removed` | Retiré du menu : {name}. |
| `target.sets_times` | {sets} × {parts} |
| `target.sets_only` | Séries : {sets} |
| `target.reps_range` | {min}–{max} |
| `target.with_note` | {target} · {note} |
| `duration.compact.seconds` | {seconds} s |
| `duration.compact.minutes` | {minutes} min |
| `duration.compact.minutes_seconds` | {minutes} min {seconds} |
| `duration.compact.hours` | {hours} h |
| `duration.compact.hours_minutes` | {hours} h {minutes} |
| `catalog.error.template_name_taken` | Une séance type porte déjà ce nom (archivées comprises). |
| `catalog.error.too_many_slots` | 30 blocs au plus par séance type. |
| `catalog.error.too_many_options` | 12 exercices au plus dans un menu. |
| `catalog.error.option_taken` | Cet exercice est déjà dans ce menu. |
| `catalog.error.last_option` | Un menu garde au moins un exercice : retirez le bloc pour le supprimer. |
| `catalog.error.exercise_unavailable` | Exercice archivé ou introuvable : choisissez-en un autre. |
| `catalog.error.target_sets_range` | Entre 1 et 20 séries. |
| `catalog.error.target_reps_format` | Un nombre ou une plage, par ex. 10 ou 8-10. |
| `catalog.error.target_reps_range` | Entre 1 et 100 répétitions. |
| `catalog.error.target_reps_order` | Le premier nombre doit être le plus petit. |

Reused keys: `action.save`, `action.cancel`, `action.add`, `action.remove`, `action.archive`, `action.restore`, `action.move_up`, `action.move_down`, `action.edit`, `form.optional`, `form.choose`, `status.saved`, `tag.archived_m` (exercises), `tag.archived_f` (templates), `exercise.location.*` (location words), `unit.hint.duration`, `unit.hint.distance`, `catalog.error.required`, `catalog.error.too_long` (name 60, menu name 40, note 40), `catalog.error.invalid_choice`, the `domain/units` codes (`bad_duration`, `not_a_number`, `too_many_decimals`, `negative`, `too_large`, `must_be_positive`).

Problem code for a taken template name: `template_name_taken` (not `name_taken`, whose text names an exercise); the template service raises it, including from the `NameTakenError` race branch. The target note's length refusal uses the existing `too_long` (`{max}` = 40), not a new `text_too_long`.

### L4 — Components (`components.css`, `pages/session.css`)

Design reasons: design note `docs/architecture/2026-11-03-l4-session-logging.md`, "UI design". No new token, no new breakpoint.

| Component | Markup | Look |
|---|---|---|
| Choice chips | `<fieldset class="chips">` with a `<legend>`, then `<label class="chip"><input type="radio" class="chip__input"> text</label>` | the native radio is visually hidden (clip, still focusable and announced), the label is the target: `min-height` and `min-width: var(--target-min)`, padding 0 `--space-3`, 1 px `--color-border`, `--radius-md`, `--text-md` weight 600, centred text, tabular figures; gap `--target-gap`, `flex-wrap: wrap`. Checked (`:has(:checked)`): `--color-accent` background and border, `--color-on-accent` text. Focus: the 3 px ring on the chip through `:has(:focus-visible)`. One tab stop per group, arrows move inside (native radios). Used for location, set type, discrete values, `bool`, and `enum` fields with ≤ 12 values (a `<select class="input">` above) |
| Stepper | `<div class="stepper">`: `<label for>` then `<div class="stepper__row">` `[button −] [input] [button +]` | label `.field__label`; buttons `.button.stepper__button` 56 × 56 px (`calc(var(--target-min) + var(--space-2))`), glyph « − » / « + » at `--text-xl`; input `.input.stepper__input`: flex 1, `min-width: 0`, height 56 px, `--text-2xl` / `--leading-2xl`, weight 600, centred, `tabular-nums`. Row gap `--target-gap`. Error and hint under the row |
| Confirm button | `<button class="button button--primary button--confirm" id="exercice-{row}-valider">` | full width, `min-height` 56 px, `--text-lg`; a « ✓ » glyph before the text through `::before { content: "✓" / ""; margin-inline-end: var(--space-2) }` (decorative, the text names the action) |
| Set row | `<li class="set-row" id="serie-{id}">` | number (muted, tabular, 2ch), the set text (`tabular-nums`), tags (type when not work, « Record »), then « Modifier » on the right; min-height 48 px; divider between rows. Below 40rem the tags wrap under the text; never an ellipsis. Open, the `<details>` spans the row on the grid's next line: « Modifier » at the right edge, the edit form at the row's full width (no `display: contents`, L4 fix loop 1) |
| Record tag | `<span class="tag tag--record">` « Record » | `.tag` with `--color-accent` text and border (6.84 / 8.28:1) and a « ★ » before it (`::before { content: "★" / "" }`): the word carries the meaning, the star and the colour repeat it |
| Neutral confirmation | `.confirm.confirm--neutral` | the L2 in-place confirmation with a `--color-border` border, for a final but non-destructive choice (closing a session); the confirming button is primary, not danger |

Field labels with a unit use `session.field_unit` (« Charge (kg) », « Durée (m:ss) », « Distance (km) »); fields without unit use the quantity word or the variable label. Inputs: `autocomplete="off"`, `spellcheck="false"`, `enterkeyhint="done"`, `inputmode` per the L2 units table, text ≥ 1rem.

### L4 — Home: start or resume (`GET /`, `templates/home.html`)

Task: start the right session in one tap, or return to the one running. Decision: which template (or none), at which place. Information: the place (preselected), the templates of that place in the user's order, which one was done last.

```
360 px, no open session                  1280 px, no open session
+------------------------------+         +--------------------------------------------------------------+
| Upkeep                |         |    Upkeep          Exercices  Variables  Séances types |
| Exercices Variables Séances t|         +--------------------------------------------------------------+
+------------------------------+         |    Nouvelle séance                    (column max 40rem)      |
| Nouvelle séance              |         |    Lieu                                                      |
| Lieu                         |         |    [■ Salle ] [ Maison ]                                     |
| [■ Salle ] [ Maison ]        |         |    Séance type                                               |
| Séance type                  |         |    [ Salle A — Squat & poussée horizontale   Dernière séance ]|
| +--------------------------+ |         |    [ Salle B — Charnière & poussée verticale                ]|
| | Salle A — Squat &        | | 64px    |    [ Cardio — Course 30 min                                 ]|
| | poussée horizontale      | |         |    [ Séance libre ]                                          |
| | [Dernière séance]        | |         |    Sans séance type : vous ajoutez les exercices un à un.    |
| +--------------------------+ |         +--------------------------------------------------------------+
| | Salle B — Charnière &    | |
| | poussée verticale        | |         360 px, a session is open
| +--------------------------+ |         +------------------------------+
| | Cardio — Course 30 min   | |         | Séance en cours              |
| +--------------------------+ |         | Salle A — Squat & poussée    |
| [       Séance libre       ] |         | horizontale                  |
| Sans séance type : vous      |         | Salle · commencée à 18:42    |
| ajoutez les exercices un à un|         | Exercices : 2 · Séries : 7   |
+------------------------------+         | [   Reprendre la séance    ] |
                                         +------------------------------+
```

No open session — one form `<form class="start" id="demarrer" hx-post="/seances" hx-disabled-elt="#demarrer button">` (status slot first):

- h1 « Nouvelle séance ».
- `fieldset.chips` legend « Lieu »: radios `name="location"` « Salle » (`gym`) / « Maison » (`home`), the default checked (last session's place, else Salle). Changing it sends nothing: the template buttons are filtered by CSS `:has()` (`.start:has([name=location][value=home]:checked) .start__template[data-location=gym] { display: none }` and the reverse; `both` always shown), the L2 / L3 switch pattern.
- Legend-like heading `<h2 id="start-templates">` « Séance type », then one `<button class="button start__template" name="template_id" value="{id}" data-location="{gym|home|both}">` per non-archived template in template order: full width, left aligned, `min-height` 64 px, name weight 600 (wraps, never an ellipsis); the template of the latest session carries the tag « Dernière séance » (the user alternates A / B). json-enc sends the submitter's `template_id` and the checked `location`.
- `<button class="button" name="template_id" value="">` « Séance libre » (secondary, full width below 40rem), hint « Sans séance type : vous ajoutez les exercices un à un. ».
- No template for the checked place: a muted line per place, shown by the same switch: « Aucune séance type pour la salle. » / « Aucune séance type pour la maison. » and a link « Nouvelle séance type » → `/seances-types/nouvelle`. « Séance libre » stays.
- Started → `HX-Redirect: /seances/{id}#seance-plan` (L4 fix loop 1: the page opens scrolled to the plan, `scroll-margin-top` `--space-2`, so the first ✓ is above the fold at 360 × 640 instead of at 664–720 px). A session already open (double tap, other device) → the same redirect to it. Refused (`template_unavailable`, `invalid_choice`) → form re-rendered `200`, the message under the template heading, announced. Failure → slot « Non enregistré, réessayer », buttons enabled again.

Open session — no form, nothing to start (one open session at a time): h1 « Séance en cours », the template name or « Séance libre » (weight 600), muted « Salle · commencée à 18:42 » and « Exercices : 2 · Séries : 7 » (rows with a live set; live sets), then the primary link-button « Reprendre la séance » → `/seances/{id}` (full width below 40rem). The phone page uses `main--message` + `.actions--thumb` with the header height of the two-row header (`.main--nav` sets `min-height: calc(100dvh - 2 * var(--target-min) - 1px)` below 40rem; `3 *` from L5, three-row header), so « Reprendre la séance » sits at the bottom of the screen.

Tab order: skip link, brand, nav, location chips, template buttons, « Séance libre ». Tab title `home.title` (« Accueil »). The L1a empty state (`home.empty_title`, `home.empty_text`) is removed.

### L4 — Session page (`GET /seances/{id}`, `templates/session.html`, `session_exercise.html`, `session_set_form.html`, `session_pending_menu.html`, `session_search.html`, `session_search_results.html`, `session_close_confirm.html`)

Task: log the set just done, exactly, then the next. Decision per set: confirm as prefilled, or adjust then confirm. Information: exercise and set number, prefilled values, set type, settings, sets already done today with their records.

**One current item.** The page is the plan in display order (template slots, then added exercises); every item is a one-line card except the current one, expanded in place. Current = `?exercice={row_id}` or `?menu={slot_id}` when valid, else the row of the latest live set, else the first item. A card is a link `/seances/{id}?exercice={row_id}#exercice-{row_id}` (menu: `?menu={slot_id}#menu-{slot_id}`).

```
360 px, current = Développé couché, 2 sets done        1280 px (one column, max 40rem)
+------------------------------+                       +--------------------------------------------------------------+
| Salle A — Squat & poussée    |  h1                   |    Salle A — Squat & poussée horizontale                     |
| horizontale                  |                       |    Salle · commencée à 18:42                                 |
| Salle · commencée à 18:42    |                       |    1 Squat au rack (barre)                                   |
| ---------------------------- |                       |      4 × 6–8 · Séries : 4 · Records : 1                      |
| 1 Squat au rack (barre)      |  card (link)          |    2 Développé couché (barre)                                |
|   4 × 6–8 · Séries : 4 ·     |                       |      4 × 6–8                                                 |
|   Records : 1                |                       |      Réglages : Banc 3                                ▸      |
| ---------------------------- |                       |      1  8 × 60 kg                        [ Modifier ]        |
| 2 Développé couché (barre)   |  current, h2          |      2  8 × 62,5 kg   ★ Record           [ Modifier ]        |
|   4 × 6–8                    |                       |      Série 3                                                 |
| Réglages : Banc 3          ▸ |  <details>            |      [Échauffement] [■ Travail] [Test RM]                    |
| 1  8 × 60 kg      [Modifier] |                       |      Répétitions          Charge (kg)                        |
| 2  8 × 62,5 kg    [Modifier] |                       |      [−] [   8   ] [+]    [−] [ 62,5 ] [+]                   |
|    ★ Record                  |                       |      Autres valeurs ▸                                        |
| Série 3                      |  h3                   |      [ ✓ Valider la série 3                              ]   |
| [Échauffement][■Travail]     |  chips                |      [ Suivant : Tirage horizontal                       ]   |
| [Test RM]                    |                       |    3 Tirage horizontal [Menu]                                |
| Répétitions                  |                       |      À choisir · 3 × 8–10                                    |
| [ − ] [      8      ] [ + ] |  56 px                 |    ...                                                       |
| Charge (kg)                  |                       |    [ Ajouter un exercice ]                                   |
| [ − ] [    62,5     ] [ + ] |                        |    [ Terminer la séance ]                                    |
| Autres valeurs             ▸ |  only with optional    +--------------------------------------------------------------+
| [ ✓ Valider la série 3     ] |  56 px, primary
| [ Suivant : Tirage horizon.] |  secondary link
| ---------------------------- |
| 3 Tirage horizontal  [Menu]  |
|   À choisir · 3 × 8–10       |
| 4 Jambes unilatéral  [Menu]  |
| 5 Curl barre EZ · 3 × 10–12  |
| 6 Gainage  [Menu]            |
| [   Ajouter un exercice  ▸ ] |
| [   Terminer la séance     ] |
+------------------------------+
```

At 1280 px the stepper fields of a block sit two per row from 40rem (`grid-template-columns: repeat(2, minmax(0, 1fr))`, gap `--space-4`); below 40rem one per row. Everything else is the same DOM.

**Page head.** h1 = template name, or « Séance libre »; muted `session.meta` « Salle · commencée à 18:42 » (local time in the session's zone).

**Plan** `<ol class="session-plan" id="seance-plan">` (the fragment answered by pick, add and change). Each `<li>`:

- Card of a row: `<a class="row session-card">` number (muted tabular, display order 1..n), name (weight 600, « Archivé » tag when archived), meta (muted `--text-sm`) parts joined by « · »: target (`Display.target`, slot rows only), « Séries : {n} » when n > 0, « Records : {n} » when n > 0.
- Card of a pending menu: number, menu name + tag « Menu », meta « À choisir » · target.
- The current item: `<li aria-current="step">` holding the expanded block below.

**Current exercise block** `<section class="session-block" id="exercice-{row}" aria-labelledby="exercice-{row}-titre">` (`session_exercise.html`, the fragment of ✓, edit and delete):

1. h2 `exercice-{row}-titre` the exercise name (+ « Archivé » tag); muted target line when the row comes from a slot with a target.
2. « Changer d’exercice » — only while the row holds no fact (no set, deleted included, no setting): `<details class="session-change">` with summary `.button` « Changer d’exercice »; inside, a `[data-request-scope]` with its slot, muted « Aucune série enregistrée : vous pouvez choisir un autre exercice. » and, for a menu row, the other available options as full-width buttons (`hx-patch …/exercices/{row}`, `name="exercise_id"`); for an added row, the search of « Ajouter un exercice » in change mode (`?ligne={row}`). Answer: the plan, this row current with the new exercise, focus on its ✓, « Exercice choisi : {name}. ». Refusal `exercise_has_sets` (a set was logged from another device): message in the slot area under the summary, focus on the summary.
3. Settings — only when the exercise has non-archived setting variables: `<details class="session-settings">`, summary (48 px, full width, chevron) « Réglages : Siège 4 · Dossier 2 » (`session.settings_summary`; a variable without value shows « — »). Inside, `<form hx-patch="/seances/{id}/exercices/{row}/reglages" hx-trigger="change" hx-target="this" hx-swap="outerHTML">`, slot first, hint « Enregistrés à chaque changement et repris à la prochaine séance. », then per variable: chips (`enum` ≤ 12 values, `bool`, discrete values) or a plain input (numbers, text: saved on `change`, i.e. when the field is left). No save button: a changed but unsaved setting would otherwise be replaced by the server's prefill at the first ✓. Saved → the form re-rendered with slot « Réglages enregistrés. » (`kind="ok"`), the summary text updated out of band, focus kept (same ids), same text announced. Refused → message under the input. The settings are prefilled values (D-062): they are shown, not asked.
4. Sets of today `<ol class="set-list">` (absent when none), heading visually hidden « Séries de la séance ». Each set row: number, `Display.set_text`, type tag « Échauffement » / « Test RM » (work sets carry none), « Record » tag when ⭐ (recomputed on every render), and `<details class="set-row__edit">` with `<summary class="button" id="serie-{id}-modifier">` « Modifier » + visually hidden « la série {n} ».
5. Next-set form (`session_set_form.html`, below), ending with the block's action bar.

**Set texts** (`Display.set_text`, values through `Display.value`, durations `m:ss`):

| Fields of the set | Text |
|---|---|
| reps and load | « 8 × 62,5 kg » (no-break spaces around ×) |
| reps only | « 12 rép. » |
| duration (hold, round) | « 0:45 » |
| duration and distance (cardio) | « 30:00 · 5,2 km » |
| load only | « 24 kg » |
| + measure variables | « 30:00 · 5,2 km · Résistance 8 » (`session.set.variable`; `enum` by label, `bool` « Oui » / « Non ») |

**Next-set form** `<form class="set-form" id="exercice-{row}-serie" data-request-focus="trigger" hx-post="/seances/{id}/series" hx-target="#exercice-{row}" hx-swap="outerHTML show:#exercice-{row}-actions:bottom" hx-disabled-elt="#exercice-{row}-serie button">`, children in order:

1. (No slot here: the form's status slot (D-053) sits in the action bar right after the ✓, item 6, so a failure message never pushes the ✓ below the fold; L4 fix loop 1, the one exception to "slot first".)
2. Hidden `session_exercise_id`. h3 « Série {n} » (`intervals`: « Tour {n} »), `n` = live sets + 1.
3. Set type: `fieldset.chips.chips--row`, legend visually hidden « Type de série », radios `name="type"` « Échauffement » (`warmup`) / « Travail » (`work`) / « Test RM » (`rm_test`, `strength` only), checked from the prefill. (« Échauffement » + « Travail » + « Test RM » ≈ 321 px of 328 at 360 px; a wider font wraps the third chip.)
4. Fields in `exercise_field` order, required fields and core quantities visible:
   - numeric with an increment → stepper; « − » `id="exercice-{row}-{field}-moins"`, « + » `…-plus`, `type="button"`, `name="pas" value="{field}:down|up"`, `hx-get="/seances/{id}/exercices/{row}/serie"`, `hx-include="closest form"`, `hx-target="#exercice-{row}-serie"`, `hx-swap="outerHTML"`, `hx-sync="closest form:replace"`, `hx-disabled-elt="#exercice-{row}-valider"`, `aria-label` « Diminuer {field} de {step} » / « Augmenter {field} de {step} » (« Augmenter Charge de 2,5 kg »). « − » is `disabled` at 0.
   - discrete values → chips (« 16 », « 20 », « 24 », legend « Charge (kg) »); a prefilled value outside the list is an extra checked chip at its sorted place.
   - numeric with neither → plain `.input` (keyboard).
   - `bool`, `enum` → chips (or select); `text` → input, `maxlength="40"`.
   - Field names: `{field}` = `reps`, `weight`, `duration`, `distance` or `var_{id}`; input ids `exercice-{row}-{field}`.
   - A required field left empty by the prefill (first use, no default) carries the hint « Première fois : saisissez la valeur. »: the keyboard fallback of D-062.
5. Optional variables in `<details class="set-form__more">`, summary (chevron, as the settings summary) « Autres valeurs » or « Autres valeurs : Résistance 8 » (the current values); rendered `open` when the step that produced it targeted one of its fields or a refusal is inside.
6. Action bar, last child of the form, `<div class="session-block__actions" id="exercice-{row}-actions">`: the ✓ `<button type="submit" class="button button--primary button--confirm" id="exercice-{row}-valider">` « Valider la série {n} » (`intervals`: « Valider le tour {n} »), then the form's status slot (hidden while empty; « Non enregistré, réessayer » lands right under the ✓, scrolled fully into view if it is not, and the focus stays on the ✓ so the retry is one more tap in place: `data-request-focus="trigger"`, L4 fix loop 2), then the secondary link-button « Suivant : {name} » (the next item's card URL) or, on the last item, the secondary `type="button"` « Terminer la séance » (`hx-get="/seances/{id}/cloture" hx-target="#fin-de-seance" hx-swap="outerHTML show:#fin-de-seance:bottom" hx-disabled-elt="this"`).

Layout by category (template branches only):

| Category | Form fields (usual) | Set row | Heading / ✓ |
|---|---|---|---|
| `strength`, `kettlebell` | Répétitions stepper, Charge stepper or chips (16 · 20 · 24 kg) | « 8 × 62,5 kg » | « Série 3 » / « Valider la série 3 » |
| `bodyweight` | Répétitions stepper (+ Charge when weighted) or Durée stepper (plank) | « 12 rép. », « 10 × 10 kg », « 0:45 » | same |
| `cardio` | Durée stepper, Distance stepper (+ Résistance in « Autres valeurs ») | « 30:00 · 5,2 km » | same |
| `intervals` | Durée (work) stepper | « 0:30 » with number = round | « Tour 4 » / « Valider le tour 4 » |

**Edit / delete a confirmed set** (inside `set-row__edit`; open, the `<details>` spans the row's first line over the number and the text, so « Modifier » does not move, and the form takes the full width under it; the action column is at least `calc(var(--target-min) * 2 + var(--space-4))` wide so the text keeps its width, L4 fix loop 2): `<form class="set-edit" id="serie-{id}-form" hx-patch="/series/{id}" hx-target="#exercice-{row}" hx-swap="outerHTML" hx-disabled-elt="#serie-{id}-form button">`, slot first, type chips, every field as plain input or chips (no steppers: a correction is rare and the keyboard is accepted there), optional fields visible, `.actions--inline` primary « Enregistrer » and danger « Supprimer la série » (`hx-delete="/series/{id}"`, same target; no confirmation: soft delete, the set can be logged again, D-061/§6). Saved → `<details>` closed, row text and stars recomputed, focus on its « Modifier », « Série 2 modifiée. ». Deleted → row gone, rows renumbered, next form's number updated, focus on the next row's « Modifier » (else the previous one's, else the ✓), « Série 2 supprimée. ». Refused → the row's `<details open>`, messages under the inputs, focus on the first invalid one.

**Current pending menu** `<section class="session-block" id="menu-{slot}">` (`session_pending_menu.html`): h2 menu name + tag « Menu », muted target, muted « Choisissez l’exercice du jour. », then `<form class="menu-pick" id="menu-{slot}-choix" hx-post="/seances/{id}/exercices" hx-target="#seance-plan" hx-swap="outerHTML show:.session-block:top" hx-disabled-elt="#menu-{slot}-choix button">` (slot first, hidden `slot_id`) with one full-width submit button per available option in menu order (`name="exercise_id" value="{id}"`: json-enc sends the submitter, as the home start form), name weight 600, 56 px. The plan has a single `.session-block` (the current item), so `show:.session-block:top` scrolls the new block to the top. One tap. Then « Suivant : {name} » as for a row (skipping a menu is allowed: it stays « À choisir »). Refused (`slot_already_picked`: picked from another device; `exercise_unavailable`) → the plan re-rendered with the message in this menu's slot and focus on its first button (or on the row now holding the slot).

**Add an exercise** `<details class="session-add" id="ajout">` after the plan (rendered `open` when the plan is empty): summary `.button` full width « Ajouter un exercice ». Inside:

- Search form as L2 (`role="search"`, plain `GET` fallback, `hx-get="/seances/{id}/recherche"`, `hx-target="#ajout-resultats"`, same triggers, slot with `data-message` = `error.search_failed`), label « Rechercher un exercice », hint `exercises.search_hint`. No autofocus (it would open the keyboard: the nominal path is the list).
- `<div id="ajout-resultats" data-request-scope>` (outside the search form, so a failed add shows « Non enregistré, réessayer », not the search text): slot first; q empty → h3 « Récents » (up to 20, newest first) then h3 « Tous les exercices » (the rest by name), each hidden when empty; q not empty → one ranked list. Each result is a `<button class="row session-result" name="exercise_id" value="{id}" hx-post="/seances/{id}/exercices" hx-target="#seance-plan" hx-swap="outerHTML show:.session-block:top" hx-disabled-elt="this">`: name (600), meta category · equipment. Rendered with the page for q empty (no request to open it). Change mode (`?ligne={row}`): same rows, `hx-patch="…/exercices/{row}"`.
- No match: `exercises.no_match` + `exercises.no_match_hint`; empty catalog: `exercises.empty_title` and a link « Nouvel exercice » → `/exercices/nouveau`. Results count announced as L2.
- Added → the plan with the new row current (last), focus on its ✓, « Exercice ajouté : {name}. », `<details>` closed.

**Close** `<section id="fin-de-seance" class="section" data-request-scope>` at the end: slot, secondary « Terminer la séance » (full width below 40rem), `hx-get="/seances/{id}/cloture"`, `hx-target="#fin-de-seance"`, `hx-swap="outerHTML show:#fin-de-seance:bottom"`, `hx-disabled-elt="#fin-de-seance button"`. The confirmation (`.confirm.confirm--neutral`, `role="group"`): « Terminer la séance ? », « Vous ne pourrez plus y ajouter de séries. », when some items have no live set « Exercices sans série : {count}. », then « Annuler » (`autofocus`, `hx-disabled-elt="#fin-de-seance button"`, `?annuler=1` puts the block back, focus on « Terminer la séance ») and primary « Terminer » (`hx-post="/seances/{id}/cloture"` → `HX-Redirect: /seances/{id}`, the summary).

States of the session page:

| State | What the user sees | Focus / announcement |
|---|---|---|
| Fresh from a template | first item current, no set; fixed slots as cards, menus « À choisir » | — |
| Free session / no item | `.empty` « Aucun exercice pour l’instant. » + muted « Ajoutez un exercice ci-dessous. »; « Ajouter un exercice » open | — |
| Resumed (reload, home) | the same state rebuilt from the database; current = row of the latest set | — |
| Stepping | the value changes in place; ✓ disabled until the answer (< 100 ms on the LAN) | focus kept on « + » / « − » |
| Confirming | every button of the form disabled (50 %), labels unchanged | — |
| Confirmed | new set row (with « Record » when ⭐), form for set n + 1 prefilled, action bar scrolled to the bottom of the viewport | the ✓; « Série 3 enregistrée : 8 × 62,5 kg. » (+ « Nouveau record. ») |
| Refused input | block re-rendered `200`, values kept, message under each field (`aria-invalid`, `aria-describedby`), « Renseignez au moins une valeur. » for an empty set (under the h3, on the form) | first invalid input; first message |
| Request failed (5xx, network, 10 s timeout, 404 of a row deleted elsewhere) | nothing changed, values as typed, « Non enregistré, réessayer » in the form's slot right under the ✓ (fully in view), ✓ enabled again | D-053 refinement (L4 fix loop 2): the ✓ for a failed ✓, the « + » / « − » for a failed step; same text |
| Session closed meanwhile (other device) | `HX-Redirect: /seances/{id}?terminee=1`: the summary with the notice « Cette séance est terminée : la dernière action n’a pas été enregistrée. » | notice `role="alert"` |
| Archived exercise in a row | « Archivé » tag; logging works | — |
| Archived variable | hidden, never sent | — |
| Unknown, foreign or deleted session | L1a 404 page | — |
| Page failure | L1a 500 page | — |

Tab order: skip link, brand, nav, cards and the current block in plan order (inside the block: « Changer d’exercice », settings summary, each « Modifier », type chips, each field (−, input, +), « Autres valeurs », ✓, « Suivant »), « Ajouter un exercice », « Terminer la séance ». Tab title: the h1 text (`{page}`).

### L4 — Session summary (`GET /seances/{id}` of a closed session, `templates/session_summary.html`)

Task: see what was done. Information: when and how long, per exercise the counted sets, volume and records, the totals.

```
360 px                                   1280 px
+------------------------------+         +--------------------------------------------------------------+
| Salle A — Squat & poussée    |         |    Salle A — Squat & poussée horizontale                     |
| horizontale                  |         |    Séance terminée · Salle                                   |
| Séance terminée · Salle      |         |    03/11/2026 · 18:42–19:51 · 1 h 09                          |
| 03/11/2026 · 18:42–19:51 ·   |         |    +-----------+-----------+-------------+-----------+       |
| 1 h 09                       |         |    | 6         | 22        | 8450 kg     | 2         |       |
| +-----------+-----------+    |         |    | Exercices | Séries    | Volume      | Records   |       |
| | 6         | 22        |    |         |    +-----------+-----------+-------------+-----------+       |
| | Exercices | Séries    |    |         |    Squat au rack (barre)                                     |
| +-----------+-----------+    |         |    Séries : 4 · Échauffements : 2 · Volume : 1920 kg ·     |
| | 8450 kg   | 2         |    |         |    Records : 1                                               |
| | Volume    | Records   |    |         |    1 8 × 40 kg [Échauffement] ...                            |
| +-----------+-----------+    |         |    ...                                                       |
| Squat au rack (barre)        |         |    [ Retour à l’accueil ]                                    |
| Séries : 4 · Échauffements : |         +--------------------------------------------------------------+
| 2 · Volume : 1920 kg ·       |
| Records : 1                  |
| 1 8 × 40 kg   [Échauffement] |
| 3 8 × 62,5 kg  ★ Record      |
| ...                          |
| [   Retour à l’accueil     ] |
+------------------------------+
```

- h1 template name or « Séance libre »; muted « Séance terminée · Salle »; muted `Display.local_date` · start–end `Display.local_time` · duration (`Display.duration_compact`: summaries are read at a glance like targets; set rows keep `m:ss`).
- Totals `<dl class="summary-totals">`: tiles (2 × 2 below 40rem, 4 in a row from 40rem; `--color-surface`, `--radius-md`, padding `--space-3`): figure `--text-2xl` weight 600 tabular, label muted `--text-sm` under it: « Exercices » (rows with at least one live set), « Séries » (live work and RM-test sets), « Volume » (Σ load volume, `Display.value` kg; tile absent when 0), « Records ».
- Per exercise with a live set, in plan order, `<section>` h2 name, muted meta parts joined by « · »: « Séries : {n} » (when > 0), « Échauffements : {n} » (when > 0), the volume of its category (only its non-zero parts, none without a counted set: a warm-up-only exercise reads « Échauffements : 2 »), « Records : {n} » (when > 0). Then the read-only set rows (number, text, tags; no « Modifier »: correction is L5).

| Category | Volume meta |
|---|---|
| `strength`, `kettlebell` | « Volume : 1920 kg » |
| `bodyweight` | « Répétitions : 36 », + « Volume : 360 kg » when weighted, « Durée : 1 min 30 » for holds |
| `cardio` | « Distance : 5,2 km · Durée : 30 min » |
| `intervals` | « Tours : 8 · Durée : 4 min » |

- No set at all: `.empty` « Aucune série enregistrée. ».
- `?terminee=1`: the notice `.form-status[data-kind="error"]` `role="alert"` under the meta.
- Action: primary link-button « Retour à l’accueil » (`.actions`, full width below 40rem). Tab title `session.summary_title` « Séance terminée ».

### L4 — Tap counts (browser test, WebKit 360 px)

Counted by the `Taps` helper (every click; any `fill` / `type` / `press` fails the nominal path). Preconditions: one earlier « Salle A » session at the gym with history and settings on « Presse à cuisses ».

| Action | Taps | Sequence | Target |
|---|---|---|---|
| Start « Salle A », place preselected | 1 | template button | ≤ 3 |
| Start with the other place | 2 | « Maison », template | ≤ 3 |
| Resume from home | 1 | « Reprendre la séance » | — |
| Confirm an unchanged set | 1 | ✓ | 1 |
| Confirm after one step | 2 | « + », ✓ | ≤ 3 |
| Confirm after two steps or two fields | 3 | « + », « + », ✓ | ≤ 3 |
| Confirm with another discrete load | 2 | chip, ✓ | ≤ 3 |
| Confirm a warm-up set (type changed) | 2 | « Échauffement », ✓ | ≤ 3 |
| Go to the next exercise | 1 | « Suivant : … » | — |
| Go to a pending menu and pick | 2 | « Suivant : … », option | — |
| Pick in the current menu | 1 | option | — |
| Add a recent exercise | 2 | « Ajouter un exercice », result | — |
| Change a setting chip | 2 | settings summary, chip | — |
| Delete a set | 2 | « Modifier », « Supprimer la série » | — |
| Edit a set (keyboard allowed: correction) | 3 + typing | « Modifier », field, « Enregistrer » | — |
| Close from the last exercise | 2 | « Terminer la séance », « Terminer » | — |

The test also checks at 360 × 640: after each ✓ the next ✓ is inside the viewport's lower half; every target ≥ 48 × 48 px; no horizontal scroll; during the ✓ request the ✓ is disabled; on an aborted ✓ (`page.route` abort) the values stay, « Non enregistré, réessayer » is shown and the ✓ is enabled.

### L4 — Style (`components.css`, `pages/home.css`, `pages/session.css`)

- `components.css`: `.chips`, `.chip`, `.chip__input` (visually hidden radio), `.confirm--neutral` (`--color-border` border).
- `pages/home.css` (replaces the L1a rules): `.start` (column, gap `--space-4`, max `--text-max`), `.start__template` (full width, `justify-content: flex-start`, text left, `min-height: 4rem`, padding `--space-3` `--space-4`, wraps), the place switch, `.main--nav` (below 40rem `min-height: calc(100dvh - 2 * var(--target-min) - 1px)`, flex column) for the resume state with `.actions--thumb`.
- `pages/session.css`: `.session-plan` (list, divider between items), `.session-card` (L2 `.row`), `.session-block` (column, gap `--space-4`, padding-block `--space-4`), `.set-list`, `.set-row` (grid `2ch minmax(0, 1fr) auto`, gap `--space-2`, `align-items: center`; `.set-row__edit` in column 3, `[open]` on `1 / -1` with its summary `margin-inline-start: auto`, the edit form full width below), `.session-settings__summary` (flex, 48 px; the native marker is hidden and a muted `::before` chevron « ▸ » / « ▾ » when open, alt text empty), `.set-form` (column, gap `--space-4`; fields in a 2-column grid from 40rem), `.stepper`, `.stepper__row`, `.stepper__button`, `.stepper__input`, `.button--confirm`, `.session-block__actions` (column, gap `--target-gap`, full width), `.tag--record`, `.session-add` and `.session-result` (button reset to the `.row` look, full width, left aligned), `.summary-totals` (grid 2 columns, 4 from 40rem, gap `--space-2`).
- Page width: home and session pages one column, `max-width: var(--text-max)`. Long names wrap (`overflow-wrap: anywhere`); never an ellipsis.
- 360 px check: the longest names of the test catalog (« Tirage horizontal poulie », « Relevé de jambes suspendu », « Salle B — Charnière & poussée verticale »), three set-type chips, a 10-value « Siège » chip group (two rows) and an open set edit fit without horizontal scroll.

### L4 — Strings (`web/locales/fr.json`)

Same typography as L2 / L3: typographic apostrophes; a no-break space (U+00A0) before « : », « ? », « ! », inside « » guillemets, between a number and its unit, and on both sides of « × ». Times are joined by an en dash without spaces (« 18:42–19:51 »).

| Key | Text |
|---|---|
| `home.start_title` | Nouvelle séance |
| `home.location_legend` | Lieu |
| `home.templates_heading` | Séance type |
| `home.last_used` | Dernière séance |
| `home.free_session` | Séance libre |
| `home.free_session_hint` | Sans séance type : vous ajoutez les exercices un à un. |
| `home.no_template_gym` | Aucune séance type pour la salle. |
| `home.no_template_home` | Aucune séance type pour la maison. |
| `home.open_title` | Séance en cours |
| `home.open_counts` | Exercices : {exercises} · Séries : {sets} |
| `home.resume` | Reprendre la séance |
| `session.free_title` | Séance libre |
| `session.meta` | {location} · commencée à {time} |
| `session.item_sets` | Séries : {count} |
| `session.item_records` | Records : {count} |
| `session.menu_pending` | À choisir |
| `session.menu_intro` | Choisissez l’exercice du jour. |
| `session.change_exercise` | Changer d’exercice |
| `session.change_intro` | Aucune série enregistrée : vous pouvez choisir un autre exercice. |
| `session.settings_summary` | Réglages : {values} |
| `session.no_value` | — |
| `session.settings_hint` | Enregistrés à chaque changement et repris à la prochaine séance. |
| `session.settings_saved` | Réglages enregistrés. |
| `session.sets_heading` | Séries de la séance |
| `session.set_named` | la série {n} |
| `session.set.reps_weight` | {reps} × {weight} |
| `session.set.reps` | {reps} rép. |
| `session.set.variable` | {label} {value} |
| `session.set_type_legend` | Type de série |
| `session.set_type.warmup` | Échauffement |
| `session.set_type.work` | Travail |
| `session.set_type.rm_test` | Test RM |
| `session.record` | Record |
| `session.next_set` | Série {n} |
| `session.next_round` | Tour {n} |
| `session.field_unit` | {field} ({unit}) |
| `session.step_down` | Diminuer {field} de {step} |
| `session.step_up` | Augmenter {field} de {step} |
| `session.first_value_hint` | Première fois : saisissez la valeur. |
| `session.more_fields` | Autres valeurs |
| `session.more_fields_values` | Autres valeurs : {values} |
| `session.confirm_set` | Valider la série {n} |
| `session.confirm_round` | Valider le tour {n} |
| `session.next_item` | Suivant : {name} |
| `session.delete_set` | Supprimer la série |
| `session.add_exercise` | Ajouter un exercice |
| `session.recent_heading` | Récents |
| `session.all_heading` | Tous les exercices |
| `session.empty_title` | Aucun exercice pour l’instant. |
| `session.empty_text` | Ajoutez un exercice ci-dessous. |
| `session.close` | Terminer la séance |
| `session.close_confirm_title` | Terminer la séance ? |
| `session.close_confirm_text` | Vous ne pourrez plus y ajouter de séries. |
| `session.close_unlogged` | Exercices sans série : {count}. |
| `session.close_confirm` | Terminer |
| `session.announce_set_saved` | Série {n} enregistrée : {text}. |
| `session.announce_set_record` | Série {n} enregistrée : {text}. Nouveau record. |
| `session.announce_set_updated` | Série {n} modifiée. |
| `session.announce_set_deleted` | Série {n} supprimée. |
| `session.announce_picked` | Exercice choisi : {name}. |
| `session.announce_added` | Exercice ajouté : {name}. |
| `session.summary_title` | Séance terminée |
| `session.summary_meta` | Séance terminée · {location} |
| `session.summary_when` | {date} · {start}–{end} · {duration} |
| `session.total_exercises` | Exercices |
| `session.total_sets` | Séries |
| `session.total_volume` | Volume |
| `session.total_records` | Records |
| `session.summary.sets` | Séries : {count} |
| `session.summary.warmups` | Échauffements : {count} |
| `session.summary.records` | Records : {count} |
| `session.summary.volume` | Volume : {value} |
| `session.summary.reps` | Répétitions : {count} |
| `session.summary.duration` | Durée : {value} |
| `session.summary.distance` | Distance : {value} |
| `session.summary.rounds` | Tours : {count} |
| `session.summary_empty` | Aucune série enregistrée. |
| `session.closed_notice` | Cette séance est terminée : la dernière action n’a pas été enregistrée. |
| `date.numeric` | {day}/{month}/{year} |
| `catalog.error.empty_set` | Renseignez au moins une valeur. |
| `catalog.error.template_unavailable` | Séance type archivée ou introuvable : choisissez-en une autre. |
| `catalog.error.slot_already_picked` | Un exercice est déjà choisi pour ce menu. |
| `catalog.error.exercise_has_sets` | Des séries ou réglages sont enregistrés : l’exercice ne peut plus être changé. |

Removed: `home.empty_title`, `home.empty_text` (L1a placeholder). Implementation notes (L4 developer): the chip list of a discrete, `bool` or `enum` field is built by `Display.choices` (an optional field gets a « — » chip first, a value off the list is appended last); the change-exercise search of an added row loads on the first opening of its `<details>` (`hx-trigger="toggle once"`, no script); the « Exercices » tile counts exercises with a live set; « Récents » includes the exercises of the current session. The L4 forms disable every button of the form through an id selector (`#exercice-{row}-serie button`, `#demarrer button`, `#serie-{id}-form button`, `#menu-{slot}-choix button`, `#fin-de-seance button`), never `find button`: htmx's `find` takes the first match only, which on the set form is the « − » stepper, not the ✓. The older forms (L1b to L3) follow the same rule from L6 (L6 — Forms disable every button). Reused: `home.title`, `exercise.location.gym` / `.home` (place words), `template.tag_menu`, `tag.archived_m`, `action.edit`, `action.save`, `action.cancel`, `action.home`, `templates.new`, `exercises.search_label`, `exercises.search_hint`, `exercises.no_match`, `exercises.no_match_hint`, `exercises.empty_title`, `exercises.new`, `exercises.results`, `error.search_failed`, `error.not_saved`, `quantity.*`, `unit.*`, `field.yes` / `field.no`, `duration.compact.*`, `catalog.error.required`, `catalog.error.too_long`, `catalog.error.invalid_choice`, `catalog.error.exercise_unavailable`, the `domain/units` codes. Problem codes of L4 use the one `catalog.error.<code>` prefix of `web/forms.form_errors` (the design note's `session.error.*` placeholder is not used). `date.numeric` takes two-digit `{day}` and `{month}`. `session_closed` has no message: it is a redirect, and the summary shows `session.closed_notice`.

### L5 — Tokens, components and header (`tokens.css`, `components.css`, `_nav.html`)

The header part is superseded by « U2 — Header menus »; token added by U2: `--z-nav-panel: 10` (nav panel stacking).

Design reasons: design note `docs/architecture/2026-11-03-l5-tracking.md`, "UI design". No new breakpoint.

New tokens (chart series; each ≥ 4.5:1 on bg and surface, so text-grade and above the 3:1 non-text rule):

| Token | Light | Dark | Light on bg / surface | Dark on bg / surface |
|---|---|---|---|---|
| `--chart-1` | `#0b57b8` | `#7cb0ff` | 6.84 / 6.22 | 8.28 / 7.31 |
| `--chart-2` | `#b04a00` | `#ffa25c` | 5.49 / 4.99 | 9.21 / 8.13 |
| `--chart-3` | `#1f7a3a` | `#5fd38a` | 5.38 / 4.89 | 9.73 / 8.59 |
| `--chart-4` | `#9c2f8f` | `#f08ad8` | 6.53 / 5.93 | 8.13 / 7.17 |
| `--chart-5` | `#00707a` | `#4fd1d9` | 5.84 / 5.30 | 9.98 / 8.81 |
| `--chart-6` | `#5b5f00` | `#d9d55a` | 6.81 / 6.19 | 11.86 / 10.47 |

Series *i* always pairs colour `--chart-{i}` with a shape (Chart.js `pointStyle`: circle, rectRot, rect, triangle, crossRot, star; legend glyphs « ● ◆ ■ ▲ ✕ ★ »): never colour alone.

| Component | Markup | Look |
|---|---|---|
| Data table | `<table class="data-table">` with `<caption>` (visible or `.visually-hidden`), `<th scope="col">`, first cell of a row `<th scope="row">` | `--text-sm`, full width, cells padding `--space-2` `--space-2`, `--color-divider` line between rows, header muted weight 600; numeric columns `.num` (right, tabular); no cell wraps a number and its unit (no-break space). Wrapped in `<div class="data-table__scroll" role="region" tabindex="0" aria-labelledby="{caption id}">` with `overflow-x: auto`: the last fallback for a very wide font; the 360 px layout must not need it (browser check) |
| Inline link | `<a class="inline-link">` | a text link as a 48 px target: `display: inline-flex; align-items: center; min-height: var(--target-min)`, underlined, accent |
| Chip grid | `.chips.chips--grid6` | `display: grid; grid-template-columns: repeat(6, minmax(var(--target-min), 1fr))`, gap `--target-gap`: 6 × 48 + 5 × 8 = 328 px, two exact rows of six at 360 |
| Success notice on a page | `<p class="form-status" data-kind="ok" role="status">` | the slot look, outside a form (after a redirect) |

**Header (replaces the L3 phone layout).** Five links in two groups:

```
360 px (below 40rem: three rows)       1280 px (one row)
+------------------------------+       +--------------------------------------------------------------------------+
| Upkeep                | 48    |  Upkeep     Historique  Progression    Exercices  Variables  Séances types |
| Historique  Progression      | 48    |                    ~~~~~~~~~~                                              |
| ~~~~~~~~~~                   |       +--------------------------------------------------------------------------+
| Exercices  Variables  Séances| 48
| types (one line)             |
+------------------------------+
```

- `_nav.html`: one `<nav>` (unchanged label), two `<ul class="site-nav__list">`: first `site-nav__list--tracking` with « Historique » → `/historique` (`section = "history"`) and « Progression » → `/progression` (`section = "progress"`), then « Exercices », « Variables », « Séances types » as in L3. Link look unchanged (L2).
- Below 40rem: `.site-nav` takes its own row (`flex-basis: 100%`, L3) and is a column of the two lists, each a 48 px row, gap `--space-4` between links (row 2: 80 + 16 + 95 = 191 px; row 3: 302 px, of 328). Each list keeps `flex-wrap: wrap` (a very wide font adds a row, never a horizontal scroll). Header height on the phone: 145 px (3 × 48 + divider), not sticky; nothing fixed at the bottom of the screen.
- From 40rem: brand left, both lists on one row on the right, `--space-6` between the lists, `--target-gap` between links, links padded `--space-2`; ≈ 715 px in all, so one row from ≈ 760 px; below that the header wraps the whole nav to a second row (L2 fallback).
- `aria-current="page"`: « Historique » on `/historique` and on a closed session's page (the history detail); « Progression » on `/progression` and `/progression/{id}`; nothing on `/reglages`, home and an open session.
- Home (L4 resume state): `.main--nav` becomes `min-height: calc(100dvh - 3 * var(--target-min) - 1px)` below 40rem. Since U2 (one row of four menus under the brand, header 97 px at 360 px) it is `calc(100dvh - 2 * var(--target-min) - 1px)` again (R4).
- Tab order: skip link, brand, « Historique », « Progression », « Exercices », « Variables », « Séances types », main.

### L5 — History (`GET /historique`, `templates/history.html`, `templates/history_page.html`)

Task: find a session to check or correct it; see whether training is regular. Decision: which session to open. Information: weekday and date, template, place, size, exercises; sessions per week.

```
360 px                                  1280 px (column max 40rem for the week chart, list full content width)
+------------------------------+        +---------------------------------------------------------------------+
| (header, 3 rows)             |        | (header)                                                            |
+------------------------------+        +---------------------------------------------------------------------+
| Historique                   |  h1    |  Historique                                                         |
| Séance supprimée.            |  ?supprimee=1 only                                                           |
| Régularité                   |  h2    |  Régularité                                                         |
| Cette semaine : 2            |        |  Cette semaine : 2                                                  |
| Séances par semaine, moyenne |        |  Séances par semaine, moyenne sur 12 semaines : 2,8                 |
| sur 12 semaines : 2,8        |        |   3  2  4  3  0  3  2  3  4  3  3  2                                 |
|  3 2 4 3 0 3 2 3 4 3 3 2     |        |   █  ▆  █  █  _  █  ▆  █  █  █  █  ▒                                 |
|  █ ▆ █ █ _ █ ▆ █ █ █ █ ▒     |  56 px |  18/08 25/08 ...                                 10/11              |
| 12 dernières semaines, la    |        |  12 dernières semaines, la semaine en cours à droite.               |
| semaine en cours à droite.   |        |                                                                     |
| Novembre 2026                |  h2    |  Novembre 2026                                                      |
| Salle A — Squat & poussée    |  row   |  lun. 03/11 · 18:42   Salle A — Squat & poussée horiz.  Séries : 22 |
| horizontale     [En cours]   |        |  Salle                Squat au rack · Développé couché  8450 kg      |
| lun. 03/11 · 18:42 · Salle   |        |  ...                                                                |
| Séries : 22 · Volume :       |        |  [ Plus anciennes ]                                                 |
| 8450 kg                      |        +---------------------------------------------------------------------+
| Squat au rack (barre) ·      |
| Développé couché (barre) · … |
| ---------------------------- |
| ...                          |
| [      Plus anciennes      ] |
+------------------------------+
```

- h1 « Historique ». After a session delete (`?supprimee=1`): « Séance supprimée. » (L5 success notice) under the h1.
- **Régularité** `<section class="section" aria-labelledby="regularite-titre">`, shown when the user has at least one session: « Cette semaine : {count} », « Séances par semaine, moyenne sur 12 semaines : {value} » (`Display.decimal1`, one decimal, comma; the wording avoids singular / plural agreement), then the week chart `<ol class="week-chart" aria-label="Séances par semaine, 12 dernières semaines">`, oldest first, 12 `<li>`: the count (visible, tabular, centred, `--text-sm`), a decorative bar `<span class="week-chart__bar week-chart__bar--{0..7}" aria-hidden="true">` (heights 2, 8, 16, … 56 px; 7 = « 7 et plus »; 0 is a 2 px `--color-divider` line so empty weeks show), and the week label: visually hidden below 40rem, shown under the bar from 40rem (`Display.week`, « 27/10 », muted `--text-sm`). Each `<li>` carries the accessible text « Semaine du 27/10 : 3 » (« Semaine du 10/11 (en cours) : 2 » for the current week). Bars `--color-accent`; the current week's bar is outlined (1 px accent border, `--color-surface` fill) and the caption under the chart says « 12 dernières semaines, la semaine en cours à droite. » (position and text carry the meaning). 12 equal columns, gap `--space-1`: ≈ 23 px each at 360.
- **List**: one `<section aria-labelledby>` per month, `h2` « Novembre 2026 » (`Display.month`, first letter capitalised by CSS), then `<ul class="rows history-list">`. Each item one `<a class="row history-item" href="/seances/{id}">`:
  - `.row__title`: template name or « Séance libre » (wraps), tag « En cours » for an open session;
  - meta line 1: « lun. 03/11 · 18:42 · Salle » (`history.item_when` + place; a no-break space before the place's « · », so the line never ends with one);
  - meta line 2: « Séries : 22 · Volume : 8450 kg » (counted sets; volume only when > 0), or « Aucune série » for a session with no live set; each count is a `.history-item__count` that never wraps inside (« Volume : » stays with its value), the « · » a `.history-item__sep` between them;
  - meta line 3: names of the exercises with a live set, joined by a no-break space + « · » + space, so a wrapped line never starts with « · » (never an ellipsis); absent when none.
  - From 40rem: grid `9rem minmax(0, 1fr) 10rem`: when and place | title and exercise names | counts right aligned, tabular, one count per line (`.history-item__sep` hidden).
- **« Plus anciennes »**: `<div id="historique-suite" data-request-scope>` with the slot, then `<a class="button" href="/historique?avant={id}" hx-get="/historique?avant={id}" hx-target="#historique-suite" hx-swap="outerHTML" hx-disabled-elt="this">` (full width below 40rem). The answer appends the next ≤ 20 items: a month already started on screen continues as a heading-less `.rows` list right under it; a new month gets its `h2`. The first new link has `autofocus`; « Séances chargées : {count} » is announced. Absent on the last page. Without htmx it is a plain link to the next page, which always starts with its month heading.

States:

| State | What the user sees | Focus / announcement |
|---|---|---|
| No session at all | `.empty` « Aucune séance pour l’instant. » + muted « Les séances apparaîtront ici dès la première. » + link-button « Nouvelle séance » → `/`; no Régularité section | — |
| Sessions, none in 12 weeks | the chart with 12 zero lines, « Cette semaine : 0 », average « 0,0 » | — |
| One page or less | list, no « Plus anciennes » | — |
| Loading the next page | button disabled, no spinner (< 1 s) | — |
| Next page failed | « Non enregistré, réessayer » in the `#historique-suite` slot, button enabled | the button (trigger outside a form) |
| After a delete | « Séance supprimée. » under the h1; the session is gone from the list and the chart | notice `role="status"` |
| Page failure | L1a 500 page | — |

Tab order: skip link, header, session links in order, « Plus anciennes ». The week chart has no tab stop (text, not controls). Tab title `history.title`.

Implementation notes (L5 developer): « Régularité » is shown on the first page only (a plain-link page `?avant=` starts with its month heading and the list); each week `<li>` holds its accessible text in a visually hidden span, the count, bar and week label are `aria-hidden`; a malformed `?avant=` is a 422.

### L5 — Session detail and corrections (`GET /seances/{id}` closed, `session_summary.html`, `session_detail_exercise.html`, `session_delete_confirm.html`)

Task: fix a set or a setting logged wrong; delete a session that should not exist. Decision: which set; delete or not. Information: every live set with type tag and ⭐, the settings, the totals.

```
360 px                                   1280 px (one column, max 40rem)
+------------------------------+         +--------------------------------------------------------------+
| Salle A — Squat & poussée    |         |    Salle A — Squat & poussée horizontale                     |
| horizontale                  |         |    Séance terminée · Salle                                   |
| Séance terminée · Salle      |         |    03/11/2026 · 18:42–19:51 · 1 h 09                          |
| 03/11/2026 · 18:42–19:51 ·   |         |    [ 6 Exercices ][ 22 Séries ][ 8450 kg Volume ][ 2 Records ]|
| 1 h 09                       |         |    Squat au rack (barre)                                     |
| [6 Exercices][22 Séries]     |         |    Séries : 4 · Échauffements : 2 · Volume : 1920 kg          |
| [8450 kg Vol.][2 Records]    |         |    Voir la progression                                        |
| Squat au rack (barre)        |  h2     |    Réglages : Barre 5                                    ▸   |
| Séries : 4 · Échauffements : |         |    1  8 × 40 kg  [Échauffement]                [ Modifier ]   |
| 2 · Volume : 1920 kg         |         |    3  8 × 62,5 kg ★ Record                     [ Modifier ]   |
| Voir la progression          |  48 px  |    ...                                                       |
| Réglages : Barre 5         ▸ |         |    [ Retour à l’accueil ]                                    |
| 1  8 × 40 kg      [Modifier] |         |                                                              |
|    [Échauffement]            |         |    [ Supprimer la séance ]                                   |
| 3  8 × 62,5 kg    [Modifier] |         +--------------------------------------------------------------+
|    ★ Record                  |
| ...                          |
| [   Retour à l’accueil     ] |
|                              |  section gap (32 px)
| [   Supprimer la séance    ] |  danger
+------------------------------+
```

- Head and totals as L4 — Session summary; the totals `<dl class="summary-totals" id="seance-totaux">` are re-rendered out of band after each correction (records and volume change). « Exercices » counts the exercises with a live set (`SummaryView.exercise_count`): a section emptied by deleting its last set stays on screen until reload but no longer counts.
- Per exercise with a live set: `<section class="session-block session-detail" id="exercice-{row}" aria-labelledby="exercice-{row}-titre">` (the correction fragment): h2 name (+ « Archivé »), the L4 meta line, `<a class="inline-link" href="/progression/{exercise_id}">` « Voir la progression », then the L4 settings `<details>` when the exercise has non-archived setting variables (same form, same `PATCH …/reglages`, hint « Corrections enregistrées à chaque changement. »), then the L4 set list with « Modifier » and the edit form (same macro, same ids `serie-{id}-…`, same « Enregistrer » / « Supprimer la série »; keyboard accepted, no steppers). No next-set form, no ✓, no « Changer d’exercice ».
- Corrections validate against the exercise's current fields; the stars, the meta line and the totals are recomputed in the answer.
- Last live set of an exercise deleted: the section stays with `.empty` « Plus aucune série pour cet exercice. »; focus on its « Voir la progression ».
- Actions: primary « Retour à l’accueil » (L4). Then, after a `--space-8` gap, `<section id="seance-suppression" data-request-scope>`: slot, danger button « Supprimer la séance » (full width below 40rem; `hx-get="/seances/{id}/suppression" hx-target="#seance-suppression" hx-swap="outerHTML"`). The in-place confirmation (L2, danger border, `role="group"`): « Supprimer la séance ? », « Elle disparaîtra de l’historique, des records et de la progression. La suppression ne peut pas être annulée. », « Annuler » (`autofocus`; `?annuler=1` puts the button back, focus on it) and danger « Supprimer la séance » (`hx-delete="/seances/{id}"` → `HX-Redirect: /historique?supprimee=1`).
- **Open session** (L4 page): the same `#seance-suppression` block after `#fin-de-seance`, `--space-8` above it.

States (added to L4 — Session summary):

| State | What the user sees | Focus / announcement |
|---|---|---|
| Set corrected | row text and ⭐ updated, `<details>` closed, totals updated | the row's « Modifier »; « Série 2 modifiée. » |
| Set deleted | row gone, rows renumbered, totals updated | next « Modifier », else previous, else « Voir la progression »; « Série 2 supprimée. » |
| Correction refused | row `<details open>`, messages under inputs | first invalid input; first message |
| Setting corrected | slot « Réglages enregistrés. », summary text updated | kept; same text |
| Correction failed / set deleted elsewhere (404) | « Non enregistré, réessayer » in the form's slot | D-053 |
| Delete asked | the confirmation in place of the button | « Annuler » |
| Session deleted | `/historique` with « Séance supprimée. » | notice |
| Deleted session reopened (old tab, link) | L1a 404 page | — |

Tab order: skip link, header, totals (no stops), per exercise « Voir la progression », settings summary, each « Modifier », then « Retour à l’accueil », « Supprimer la séance ».

Implementation notes (L5 developer): a setting correction on a closed session answers the settings form itself (the L4 form targets `this`; summary text and announcement out of band), which keeps the focus on the changed input; set corrections answer the whole exercise section. The set rows and edit forms are one macro (`_set_list.html`) shared with the open block. A set changed from an open session's page while another device closed it keeps the L4 redirect (`?terminee=1`).

### L5 — Progress index (`GET /progression`, `templates/progress_index.html`)

Task: open the exercise to review. Information: name, category, last date, number of sessions.

```
360 px                                  1280 px
+------------------------------+        +----------------------------------------------------------------+
| Progression                  |  h1    |  Progression                                     [ Réglages ]  |
| [         Réglages         ] |        |  Développé couché (barre)   Musculation   03/11/2026   Séances : 14 |
| Développé couché (barre)     |  row   |  Course à pied              Cardio        01/11/2026   Séances : 9  |
| Musculation · 03/11/2026 ·   |        |  ...                                                           |
| Séances : 14                 |        +----------------------------------------------------------------+
| ---------------------------- |
| ...                          |
+------------------------------+
```

- Page head: h1 « Progression », secondary link-button « Réglages » → `/reglages` (full width under the h1 below 40rem).
- `.rows` of `<a class="row" href="/progression/{id}">`, most recent first: title name (+ « Archivé »), meta « Musculation · 03/11/2026 · Séances : 14 » (category, `Display.local_date` of the last session, `progress.item_sessions`). From 40rem one line, grid `minmax(0, 2fr) minmax(0, 1fr) 7rem 8rem` (name, category, date, count right aligned).
- Empty: `.empty` « Aucune progression pour l’instant. » + muted « Elle apparaîtra après votre première série enregistrée. » + link-button « Nouvelle séance » → `/`.
- Tab order: header, « Réglages », rows. Tab title `progress.title`.

### L5 — Progress of an exercise (`GET /progression/{exercise_id}`, `templates/progress.html`, `templates/progress_rm.html`, `static/js/progress-chart.js`)

Task: see whether the exercise progresses and what the max is now. Decision (strength): which load to use, whether to retest. Information in order of use: last performance, RM, the main indicator over time, records.

```
360 px, strength                         1280 px, strength (from 64rem: 1fr | 2fr)
+------------------------------+         +------------------------------------------------------------------------+
| Développé couché (barre)     |  h1     |  Développé couché (barre)                                              |
| Musculation · Fiche de       |         |  Musculation · Fiche de l’exercice                                     |
| l’exercice                   |         |  +----------------------+  +--------------------------------------------+ |
| Dernière performance         |  h2     |  | Dernière performance |  | Évolution                                  | |
| 03/11/2026 · Salle A — …     |  link   |  | 03/11/2026 · Salle A |  | Meilleur 1RM estimé de chaque jour et 1RM  | |
| 1  8 × 40 kg [Échauffement]  |         |  | 1 8 × 40 kg  [Éch.]  |  | mesurés, en kg.                            | |
| 2  8 × 62,5 kg               |         |  | 2 8 × 62,5 kg        |  | ● 1RM estimé (Epley)  ◆ 1RM mesuré         | |
| RM (répétition maximale)     |  h2 #rm |  | RM                   |  | [ chart 320 px high ]                      | |
| 1RM                 105 kg   |         |  | 1RM          105 kg  |  | 48 jours, du 05/11/2025 au 03/11/2026.     | |
| Mesuré · test en séance du   |         |  | Mesuré · saisie du … |  | Dernière valeur : 102,5 kg ; meilleure :   | |
| 12/10/2026                   |         |  | Estimation (Epley) : |  | 107,5 kg.                                  | |
| Estimation (Epley) : 107,5 kg|         |  | 107,5 kg             |  | Voir les données ▸                         | |
| ▌Estimation supérieure au    |         |  | ▌Estimation sup. …   |  | Records                                    | |
| ▌test du 12/10/2026          |         |  | Formule : Epley ·    |  | Charge max par nombre de répétitions       | |
| 5RM                  92,5 kg |         |  | Changer              |  | Rép.  Charge    Date                       | |
| Mesuré · saisie du 01/10/2026|         |  | Saisir un RM mesuré ▸|  | 1     100 kg    12/10/2026                 | |
| Formule d’estimation : Epley |         |  +----------------------+  | ...                                        | |
| · Changer                    |         |                            +--------------------------------------------+ |
| [ Saisir un RM mesuré      ▸]|         +------------------------------------------------------------------------+
| Évolution                    |  h2
| Meilleur 1RM estimé de chaque|
| jour et 1RM mesurés, en kg.  |
| ● 1RM estimé (Epley)         |
| ◆ 1RM mesuré                 |
| [ chart 328 × 240 ]          |
| 48 jours, du 05/11/2025 au   |  figcaption
| 03/11/2026. Dernière valeur :|
| 102,5 kg ; meilleure : 107,5…|
| Voir les données           ▸ |
| Records                      |  h2
| ...                          |
+------------------------------+
```

**Head.** h1 exercise name (+ « Archivé »); muted line: category · `<a class="inline-link" href="/exercices/{id}">` « Fiche de l’exercice ». Tab title: the exercise name.

**Layout.** `<div class="progress">`: `<div class="progress__side">` (last performance; RM for strength) then `<div class="progress__main">` (chart, records). Below 64rem one column in that order; from 64rem grid `minmax(0, 1fr) minmax(0, 2fr)`, gap `--space-8`. Visual order = DOM order = tab order.

**Dernière performance** (`section`, h2): a link `<a class="inline-link" href="/seances/{id}">` « 03/11/2026 · Salle A — Squat & poussée horizontale » (or « Séance libre »), then the read-only L4 set rows (number, `Display.set_text`, type tags, ⭐). Empty: muted « Aucune série enregistrée pour cet exercice. ».

**RM** (strength only, `<section id="rm" aria-labelledby="rm-titre">`, the fragment of the RM routes, slot first): h2 « RM (répétition maximale) ».

- `<ul class="rm-rows">`, one `<li>` per row of `rm_table` (1RM always, then each measured n ascending): line 1 flex `space-between`: « 1RM » (weight 600) and the shown value (`--text-lg`, weight 600, tabular); then muted `--text-sm` lines:
  - origin (`Display.rm_origin`): « Mesuré · saisie du 01/10/2026 », « Mesuré · test en séance du 12/10/2026 », or « Estimé (Epley) · d’après 5 × 92,5 kg du 28/10/2026 »;
  - for a measured row with an estimate: « Estimation (Epley) : 107,5 kg »;
  - the flag, when D-069 raises it: `<p class="rm-flag">` « Estimation supérieure au test du 12/10/2026 » (weight 600, text colour, 3 px `--color-accent` left border, padding-inline `--space-3`; the words carry the meaning).
- No measure and no estimable set: muted « Aucun RM pour l’instant : saisissez un test, ou enregistrez des séries de travail de 1 à 12 répétitions. » (no rows).
- Muted line « Formule d’estimation : Epley · » + `<a class="inline-link" href="/reglages">` « Changer » (visually hidden « la formule »).
- `<details class="rm-add" id="rm-saisie">`, summary `.button` full width below 40rem, id `rm-saisir`, « Saisir un RM mesuré » (`open` when the answer carries a refusal). Inside `<form class="form" id="rm-form" hx-post="/rm/{exercise_id}" hx-target="#rm" hx-swap="outerHTML" hx-disabled-elt="#rm-form button">`: slot; `fieldset.chips.chips--grid6` legend « Nombre de répétitions », radios `name="n"` 1 … 12, « 1 » checked; field « Charge (kg) » (`session.field_unit`), `input.input` `name="weight"` `inputmode="decimal"`, hint `unit.hint.weight`, empty; field « Date du test », `<input class="input" type="date" name="date" value="{today}" max="{today}">`; primary « Enregistrer la mesure ». Saved → section re-rendered, `<details>` closed, focus on `#rm-saisir`, « 1RM mesuré enregistré : 105 kg. ». Refused → `200`, messages under the inputs (`rm_reps_range` under the chips' legend, `required` / unit codes / `must_be_positive` under the weight, `bad_date` / `date_in_future` under the date).
- « Mesures saisies » (h3 `.rm-measures__heading`, `margin-top: var(--space-6)`, only when a manual entry exists): `<ul class="rows">` newest first, each `<li>` a flex row: « 1RM · 100 kg · 12/10/2026 » (tabular) and a danger `.button` « Supprimer » (visually hidden « la mesure 1RM du 12/10/2026 »; `hx-delete="/rm/mesures/{id}" hx-target="#rm" hx-swap="outerHTML" hx-disabled-elt="this"`; no confirmation: re-entering takes three fields, like a set delete in L4). Deleted → section re-rendered, focus on the next measure's « Supprimer », else `#rm-saisir`, « Mesure supprimée. ». RM-test sets are not listed here: they are corrected in their session.

**Évolution** (`section`, h2 « Évolution »):

1. Muted intro by main series (`progress.chart_intro.*`), `.chart-note` (`--text-sm`, as the caption; the one-day text `progress.chart_one_point` uses the same class).
2. Legend `<ul class="chart-legend">` only with ≥ 2 series: per series `<li class="chart-legend__item chart-legend__item--{i}">` with the label; the glyph (● ◆ ■ ▲ ✕ ★ by index) in `--chart-{i}` through `::before` (alt text empty). Flex wrap, gap `--space-3`, `--text-sm`.
3. `<figure class="chart-figure">`: `<div class="chart" hidden>` `<canvas data-chart-src="/api/progression/{id}" role="img" aria-labelledby="evolution-titre evolution-resume"></canvas></div>`, `<p class="chart__error" data-chart-error hidden>` « Graphique indisponible. Les données restent consultables ci-dessous. », `<figcaption id="evolution-resume" class="muted">` « 48 jours, du 05/11/2025 au 03/11/2026. » + (single main series) « Dernière valeur : 102,5 kg ; meilleure : 107,5 kg. ». `.chart` height `15rem` below 64rem, `20rem` from 64rem, width 100 %, `font-size: var(--text-sm)`; the script removes `hidden` before drawing.
4. `<details class="chart-data">` summary (chevron, as the L4 settings summary, 48 px) « Voir les données », then the data table, caption visually hidden « Valeurs par jour, de la plus récente à la plus ancienne », newest first:

| Category | Columns (all but Date right aligned) |
|---|---|
| `strength` | Date · 1RM estimé · 1RM mesuré (only when any) · Volume |
| `kettlebell` | Date · Charge · Rép. max (one row per day and load) |
| `bodyweight` | Date · Rép. max (holds: Durée max) · Total rép. (holds: none) |
| `cardio` | Date · Distance (when the exercise has one) · Durée · Allure (when both) |
| `intervals` | Date · Tours · Travail |

Dates `Display.local_date` (« 03/11/2026 »); empty cell « — ». A column of weights, distances or paces carries its unit in the header (`progress.col.with_unit`: « 1RM estimé (kg) », « Distance (km) », « Allure (min/km) »; `Display.column_unit`) and its cells hold the number only (`Display.column_cell`, `units.column_number`: « 117,5 », a distance in km even under 1 km « 0,4 », « 5:20 »); headers may wrap. Per-set values (max reps, max duration) as `m:ss` / numbers; per-day sums (durations of a day) compact (« 30 min », L4 summary rule). The table has no side padding on its outer cells, so every table fits 328 px at 360 (strength with « 1RM mesuré », cardio with distance and pace).

Chart drawing (`progress-chart.js`, Chart.js): type line; series *i*: colour `--chart-{i}`, `pointStyle` *i*, line 2 px, point radius 4; a `kind: "points"` series (1RM mesuré) `showLine: false`, radius 5; `spanGaps: true`; `animation: false`; `responsive: true`, `maintainAspectRatio: false`; `locale` from `<html lang>`; `plugins.legend.display: false`; `interaction: {mode: "index", intersect: false}`; x category labels « 03/11 » (`autoSkip`, `autoSkipPadding: 12`: no overlap at 360 with ~100 days), y title from `axis`; y ticks by the JSON `scale`: `decimal` (Chart.js `fr` numbers), `count` (`precision: 0`, never « 6,0 »), `duration` (values in seconds, ticks every JSON `step` seconds, a clock-round step from `units.chart_duration_step`, written `m:ss` / `h:mm:ss` like every duration, D-029); ticks and titles `--color-muted`, grid `--color-divider`, tooltip background `--color-surface`, text `--color-text`, border 1 px `--color-border`; tooltip line from the JSON `tooltip` (« {label} : {value} kg »), `{value}` the series' server-written `texts` entry (« 102,5 », a duration `m:ss` / `h:mm:ss`, « Durée max : 1:35 »; only axis ticks are written by the script), `usePointStyle: true` (the series' shape), title from the JSON `titles` (« 03/11 », the full « 03/11/2026 » when the chart spans two calendar years). Font family and size read from `.chart`'s computed style. Tokens re-read on `prefers-color-scheme` change.

Chart states:

| State | What the user sees |
|---|---|
| No counted set | intro hidden; muted « Le graphique apparaîtra après la première séance avec cet exercice. »; no canvas, legend, table |
| One day | muted « Une seule journée enregistrée : le graphique apparaîtra dès la deuxième. »; no canvas; table with one row |
| Loading (JS) | the empty box, no spinner (< 1 s) |
| Ready | chart; `data-chart-state="ready"` |
| JSON or Chart.js failed | box hidden again, « Graphique indisponible. Les données restent consultables ci-dessous. » shown; caption and table stay |
| JavaScript off | no box; caption and table |

**Records** (`section`, h2 « Records »; counted sets of live sessions; each date is `<a class="inline-link" href="/seances/{id}">` with visually hidden « séance du »):

| Category | Shown |
|---|---|
| `strength` | table « Charge max par nombre de répétitions »: Rép. · Charge · Date, rows 1 … 12 with data, then « 13 et plus »; then « Meilleur volume en une séance » |
| `kettlebell` | table « Répétitions max par charge »: Charge · Rép. · Date; « Meilleure densité » (only with durations); « Meilleur volume en une séance » |
| `bodyweight` | « Répétitions max en une série », « Durée max », « Charge ajoutée max » (only when weighted), « Répétitions en une séance » |
| `cardio` | « Distance max », « Durée max », « Meilleure allure » (« 5:20 /km »), « Meilleure vitesse » (« 11,3 km/h ») (both only with sets holding distance and duration) |
| `intervals` | « Tours en une séance », « Travail en une séance » |

Single records: `<dl class="records">`, each item `dt` label, `dd` value (weight 600, tabular) and the date link; below 40rem label on one line, value and date on the next; from 40rem grid `minmax(0, 1fr) 8rem 8rem`. Table rows ≥ 48 px (the date link). A record absent (no data) is not listed. No record at all: muted « Aucun record pour l’instant. ».

States of the page:

| State | What the user sees |
|---|---|
| Exercise with history | as above |
| Strength exercise, no history | « Aucune série enregistrée pour cet exercice. », RM section (entry possible), chart and records empty texts |
| Exercise with one session | last performance, RM from that session, one-day chart text, records |
| No RM yet (strength) | `rm.no_data` text, « Saisir un RM mesuré » |
| Only an estimate | 1RM row « Estimé (Epley) · d’après … » |
| Measured, estimate higher and later | measured value shown, « Estimation (Epley) : … » and the flag |
| Archived exercise | « Archivé » tag; page works |
| Unknown or foreign id | L1a 404 page |

Tab order: header, « Fiche de l’exercice », last-performance link, (strength) « Changer », « Saisir un RM mesuré » and its form, each « Supprimer »; « Voir les données »; record date links. The canvas takes no tab stop.

Implementation notes (L5 developer): the chart is drawn (canvas, legend, scripts) when the series hold at least two distinct days in all (a kettlebell chart counts the days of every load); the caption counts those days. The tooltip key reads « {label} : {value} {unit} » (no-break space before the colon only); a unit-less series (reps, rounds, durations) drops the unit. Fix loop 1: duration axes read `m:ss` / `h:mm:ss` (axis title `progress.axis.duration` « Durée »; `progress.unit.minutes` removed); records `dd` is a flex row with a `--space-3` gap between value and date link (a grid with the same gap from 40rem). `Display.pace`, `speed` and `density` are one helper, `Display.rate(kind, value)`, and table / record values go through `Display.cell`. Chart.js 4.6.1 was checked in Chromium under the unchanged CSP: no `<style>` element, no violation; it sizes the canvas through the CSSOM only. The RM-test measurements are read from `record_history` (no separate `rm_test_sets` query).

### P1 — Évolution des séances (`#evolution-seances`, `progress.html`; D-380 to D-386)

Wireframes, states and design reasons: design note `docs/architecture/2026-12-23-p1-session-evolution.md`, « UI design ». Task: see whether sets, reps, load, time, distance or a numeric variable grow over the sessions.

- A `section` of `.progress__main` after « Évolution », before « Records »: h2 `#seances-titre`, muted intro, series switch, h3 `#seances-serie` (shown series label; visually hidden when the switch is there), chart, caption, data table.
- **Switch**: `<nav class="chart-switch" aria-label="Valeur affichée">` of `.button` links `?serie={key}#evolution-seances` (at least 48 × 48 px, wrapping, never sideways scroll), only with two series or more; the shown one has `aria-current="true"`, a 2 px accent border, bold and underline. No htmx. Absent or unknown `serie`: the first series. The class is shared with « Corps ».
- **Series**, in order: « Séries », « Répétitions (total) », « Répétitions (meilleure série) », « Charge max » (axis « Charge (kg) »), « Durée totale » (axis « Durée », compact values « 30 min »), « Distance totale » (axis « Distance (km) »), then each numeric variable under its own label (value with scale and free unit, axis = label). Count values are numbers only; other values carry their unit.
- **Chart**: the L5 figure with one series, no legend; caption « {count} jours, du {first} au {last}. Dernière valeur : {value}. », plus « Réglage : valeur de la dernière séance du jour. » or « Valeur la plus haute du jour. » for a variable.
- **Table**: « Voir les données », closed; « Date » and the shown series, newest first, numbers right-aligned tabular, unit in the cell.
- **States**: one day: « Une seule journée … » with the latest value and note, table of one row, no chart. No counted set: « Aucune série de travail enregistrée pour cet exercice. » only. Chart failure: the L5 message, table stays. Without script: caption, table and switch work.
- Tab order: after the « Évolution » table summary, the switch links, the table summary (and its open region), then the records.

| Key | Text |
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

### L5 — Settings (`GET /reglages`, `templates/settings.html`)

Task: choose the 1RM formula. Information: names, expressions, the current one.

```
360 px                                  1280 px (column max 40rem)
+------------------------------+        +---------------------------------------------------+
| Réglages                     |  h1    |  Réglages                                         |
| Estimation du 1RM            |  h2    |  Estimation du 1RM                                |
| Sert à estimer les RM à      |        |  Sert à estimer les RM à partir des séries de     |
| partir des séries de travail |        |  travail de 1 à 12 répétitions. Les RM mesurés    |
| de 1 à 12 répétitions. …     |        |  ne changent pas.                                 |
| (●) Epley  par défaut        |  48+   |  (●) Epley  par défaut                            |
|     charge × (1 + rép. / 30) |        |      charge × (1 + rép. / 30)                     |
| ( ) Brzycki                  |        |  ( ) Brzycki                                      |
|     charge × 36 / (37 − rép.)|        |      charge × 36 / (37 − rép.)                    |
| ...                          |        |  ...                                              |
| Une série d’une répétition   |        |  Une série d’une répétition compte pour sa charge,|
| compte pour sa charge, …     |        |  quelle que soit la formule.                      |
| [   Voir la progression    ] |        |  [ Voir la progression ]                          |
+------------------------------+        +---------------------------------------------------+
```

- `<form class="form" id="reglages-formule" hx-patch="/reglages" hx-trigger="change" hx-target="this" hx-swap="outerHTML">` (no save button, L4 settings pattern): slot first; muted intro (`.section__intro`, `--text-sm` like the « Données » intro; L6 fix loop 1); `<fieldset class="choices">` legend « Formule », five `<label class="choice">` radios `name="rm_formula"` (`epley`, `brzycki`, `lombardi`, `oconner`, `wathan`), each text: name (weight 600, « Epley » followed by the tag « par défaut ») and the expression on the next line (muted `--text-sm`, tabular). The current one checked. Then muted « Une série d’une répétition compte pour sa charge, quelle que soit la formule. ».
- Saved → form re-rendered, slot « Formule enregistrée : Brzycki. » (`kind="ok"`), focus kept on the radio (ids `formule-{key}`), same text announced. Refused (`invalid_choice`) → message under the legend. Failure → D-053.
- Secondary link-button « Voir la progression » → `/progression` (full width below 40rem).
- Tab order: header, the radio group (one stop, arrows inside), « Voir la progression ». Tab title `settings.title`.

### L5 — Exercise sheet link (`templates/exercise.html`)

The page head gains a secondary link-button « Voir la progression » → `/progression/{id}` (full width under the h1 below 40rem), every exercise, archived included.

### L5 — Units of computed values (`domain/units`, `web/display.Display`)

| Value | Shown | Key |
|---|---|---|
| e1RM, RM, loads | `Display.value` weight, 100 g precision: « 102,5 kg », « 105 kg » | `unit.with_value` |
| pace (s/km) | « 5:20 /km » (`m:ss`, no-break space before « /km ») | `unit.pace` |
| speed (m/h) | « 11,3 km/h » (one decimal) | `unit.speed` |
| density | « 12,5 rép./min » (one decimal) | `unit.density` |
| weekly average | « 2,8 » (one decimal) | — |
| chart values | numbers in kg, km or counts formatted by Chart.js with the `fr` locale; durations in seconds written `m:ss` / `h:mm:ss` by the chart script (`units.chart_number`) | — |
| per-session sums of durations | compact, « 4 min », « 1 h 15 » | `duration.compact.*` |
| per-set durations | `m:ss` / `h:mm:ss` | — |

### L5 — Style (`tokens.css`, `components.css`, `pages/history.css`, `pages/progress.css`)

- `tokens.css`: `--chart-1` … `--chart-6` (L5 — Tokens).
- `components.css`: the two-list nav (L5 — Header), `.data-table` and `.data-table__scroll`, `.inline-link`, `.chips--grid6`.
- `pages/history.css`: `.week-chart` (grid `repeat(12, minmax(0, 1fr))`, gap `--space-1`, `align-items: end`, height of the bar zone 56 px), `.week-chart__count`, `.week-chart__bar` (`--color-accent`, `--radius-sm` top corners), `--0` … `--7` (2, 8, 16, 24, 32, 40, 48, 56 px; `--0` in `--color-divider`), `.week-chart__item--current .week-chart__bar` (1 px accent border, `--color-surface` fill), `.week-chart__week` (visually hidden below 40rem, muted `--text-sm` centred from 40rem), `.history-list`, `.history-item` (grid from 40rem), month heading `h2::first-letter { text-transform: uppercase }`.
- `pages/progress.css`: `.progress` (grid from 64rem), `.progress__side`, `.progress__main`, `.chart` (height 15rem / 20rem from 64rem, `position: relative`), `.chart-legend` and `--1` … `--6` glyphs, `.chart__error`, `.chart-data`, `.records`, `.rm-rows`, `.rm-flag`, `.rm-add`, settings `.choice` second line.
- Progress and settings pages link `pages/catalog.css` (`.empty`) and `pages/session.css` (set rows); `progress.html` alone loads `chart.umd.min.js` and `progress-chart.js` (`defer`) through `{% block scripts %}`.
- 360 px check: the longest names of the test catalog, the history item, the 12-column week chart, the RM rows with flag, two rows of six chips, every data table (strength with « 1RM mesuré », cardio) and the records tables fit without horizontal scroll (page and `.data-table__scroll`); every target ≥ 48 × 48 px except text inside the week chart (no control).

### L5 — Strings (`web/locales/fr.json`)

Typography as L4: typographic apostrophes; no-break space (U+00A0) before « : », « ; », « ? », inside « », between a number and its unit, before « /km ». Month and weekday names lowercase (headings capitalise through CSS).

| Key | Text |
|---|---|
| `nav.history` | Historique |
| `nav.progress` | Progression |
| `date.short` | {day}/{month} |
| `date.month.1` … `date.month.12` | janvier, février, mars, avril, mai, juin, juillet, août, septembre, octobre, novembre, décembre |
| `date.weekday.1` … `date.weekday.7` | lun., mar., mer., jeu., ven., sam., dim. (ISO: 1 = Monday) |
| `history.title` | Historique |
| `history.deleted_notice` | Séance supprimée. |
| `history.consistency_heading` | Régularité |
| `history.this_week` | Cette semaine : {count} |
| `history.week_average` | Séances par semaine, moyenne sur 12 semaines : {value} |
| `history.weeks_label` | Séances par semaine, 12 dernières semaines |
| `history.week_item` | Semaine du {date} : {count} |
| `history.week_item_current` | Semaine du {date} (en cours) : {count} |
| `history.weeks_caption` | 12 dernières semaines, la semaine en cours à droite. |
| `history.month_heading` | {month} {year} |
| `history.item_when` | {weekday} {date} · {time} |
| `history.open_tag` | En cours |
| `history.no_sets` | Aucune série |
| `history.more` | Plus anciennes |
| `history.loaded` | Séances chargées : {count} |
| `history.empty_title` | Aucune séance pour l’instant. |
| `history.empty_text` | Les séances apparaîtront ici dès la première. |
| `session.settings_hint_closed` | Corrections enregistrées à chaque changement. |
| `session.exercise_no_sets` | Plus aucune série pour cet exercice. |
| `session.delete` | Supprimer la séance |
| `session.delete_confirm_title` | Supprimer la séance ? |
| `session.delete_confirm_text` | Elle disparaîtra de l’historique, des records et de la progression. La suppression ne peut pas être annulée. |
| `progress.title` | Progression |
| `progress.link` | Voir la progression |
| `progress.settings_link` | Réglages |
| `progress.item_sessions` | Séances : {count} |
| `progress.empty_title` | Aucune progression pour l’instant. |
| `progress.empty_text` | Elle apparaîtra après votre première série enregistrée. |
| `progress.sheet_link` | Fiche de l’exercice |
| `progress.last_heading` | Dernière performance |
| `progress.last_session` | {date} · {name} |
| `progress.last_empty` | Aucune série enregistrée pour cet exercice. |
| `progress.chart_heading` | Évolution |
| `progress.chart_intro.e1rm` | Meilleur 1RM estimé de chaque jour et 1RM mesurés, en kg. |
| `progress.chart_intro.reps_by_load` | Répétitions max en une série, pour chaque charge. |
| `progress.chart_intro.max_reps` | Répétitions max en une série, chaque jour. |
| `progress.chart_intro.max_duration` | Durée max d’une série, chaque jour. |
| `progress.chart_intro.distance` | Distance totale de chaque jour, en km. |
| `progress.chart_intro.duration` | Durée totale de chaque jour. |
| `progress.chart_intro.rounds` | Tours effectués chaque jour. |
| `progress.series.e1rm` | 1RM estimé ({formula}) |
| `progress.series.measured_1rm` | 1RM mesuré |
| `progress.series.load` | {load} |
| `progress.series.max_reps` | Répétitions max |
| `progress.series.max_duration` | Durée max |
| `progress.series.distance` | Distance |
| `progress.series.duration` | Durée |
| `progress.series.rounds` | Tours |
| `progress.axis.weight` | Charge (kg) |
| `progress.axis.reps` | Répétitions |
| `progress.axis.distance` | Distance (km) |
| `progress.axis.duration` | Durée |
| `progress.axis.rounds` | Tours |
| `progress.chart_tooltip` | {label} : {value} {unit} |
| `progress.chart_span` | {count} jours, du {first} au {last}. |
| `progress.chart_latest` | Dernière valeur : {value} ; meilleure : {best}. |
| `progress.chart_one_point` | Une seule journée enregistrée : le graphique apparaîtra dès la deuxième. |
| `progress.chart_empty` | Le graphique apparaîtra après la première séance avec cet exercice. |
| `progress.chart_error` | Graphique indisponible. Les données restent consultables ci-dessous. |
| `progress.data_toggle` | Voir les données |
| `progress.data_caption` | Valeurs par jour, de la plus récente à la plus ancienne |
| `progress.col.date` | Date |
| `progress.col.e1rm` | 1RM estimé |
| `progress.col.measured` | 1RM mesuré |
| `progress.col.volume` | Volume |
| `progress.col.load` | Charge |
| `progress.col.reps` | Rép. |
| `progress.col.max_reps` | Rép. max |
| `progress.col.total_reps` | Total rép. |
| `progress.col.max_duration` | Durée max |
| `progress.col.distance` | Distance |
| `progress.col.duration` | Durée |
| `progress.col.pace` | Allure |
| `progress.col.rounds` | Tours |
| `progress.col.work` | Travail |
| `progress.col.with_unit` | {label} ({unit}) |
| `progress.col.unit_pace` | min/km |
| `progress.records_heading` | Records |
| `progress.records_empty` | Aucun record pour l’instant. |
| `progress.session_of` | séance du |
| `progress.reps_13_plus` | 13 et plus |
| `progress.record.max_load_by_reps` | Charge max par nombre de répétitions |
| `progress.record.max_reps_by_load` | Répétitions max par charge |
| `progress.record.session_volume` | Meilleur volume en une séance |
| `progress.record.density` | Meilleure densité |
| `progress.record.max_reps` | Répétitions max en une série |
| `progress.record.max_duration` | Durée max |
| `progress.record.max_added_load` | Charge ajoutée max |
| `progress.record.session_reps` | Répétitions en une séance |
| `progress.record.max_distance` | Distance max |
| `progress.record.best_pace` | Meilleure allure |
| `progress.record.best_speed` | Meilleure vitesse |
| `progress.record.session_rounds` | Tours en une séance |
| `progress.record.session_work` | Travail en une séance |
| `unit.pace` | {value} /km |
| `unit.speed` | {value} km/h |
| `unit.density` | {value} rép./min |
| `rm.heading` | RM (répétition maximale) |
| `rm.label` | {n}RM |
| `rm.origin.manual` | Mesuré · saisie du {date} |
| `rm.origin.rm_test` | Mesuré · test en séance du {date} |
| `rm.origin.estimated` | Estimé ({formula}) · d’après {set} du {date} |
| `rm.estimate_beside` | Estimation ({formula}) : {value} |
| `rm.flag` | Estimation supérieure au test du {date} |
| `rm.no_data` | Aucun RM pour l’instant : saisissez un test, ou enregistrez des séries de travail de 1 à 12 répétitions. |
| `rm.formula_line` | Formule d’estimation : {formula} · |
| `rm.formula_change` | Changer |
| `rm.formula_change_named` | la formule |
| `rm.add` | Saisir un RM mesuré |
| `rm.reps_legend` | Nombre de répétitions |
| `rm.date_label` | Date du test |
| `rm.submit` | Enregistrer la mesure |
| `rm.saved` | {n}RM mesuré enregistré : {value}. |
| `rm.measures_heading` | Mesures saisies |
| `rm.measure_text` | {n}RM · {value} · {date} |
| `rm.delete` | Supprimer |
| `rm.measure_named` | la mesure {n}RM du {date} |
| `rm.deleted` | Mesure supprimée. |
| `rm.formula.epley` | Epley |
| `rm.formula.brzycki` | Brzycki |
| `rm.formula.lombardi` | Lombardi |
| `rm.formula.oconner` | O’Conner |
| `rm.formula.wathan` | Wathan |
| `rm.formula_text.epley` | charge × (1 + rép. / 30) |
| `rm.formula_text.brzycki` | charge × 36 / (37 − rép.) |
| `rm.formula_text.lombardi` | charge × rép. ^ 0,10 |
| `rm.formula_text.oconner` | charge × (1 + rép. / 40) |
| `rm.formula_text.wathan` | 100 × charge / (48,8 + 53,8 × e ^ (−0,075 × rép.)) |
| `settings.title` | Réglages |
| `settings.formula_heading` | Estimation du 1RM |
| `settings.formula_intro` | Sert à estimer les RM à partir des séries de travail de 1 à 12 répétitions. Les RM mesurés ne changent pas. |
| `settings.formula_legend` | Formule |
| `settings.default_tag` | par défaut |
| `settings.formula_single` | Une série d’une répétition compte pour sa charge, quelle que soit la formule. |
| `settings.formula_saved` | Formule enregistrée : {formula}. |
| `catalog.error.rm_reps_range` | Entre 1 et 12 répétitions. |
| `catalog.error.bad_date` | Date non valable. |
| `catalog.error.date_in_future` | La date ne peut pas être dans le futur. |
| `catalog.error.rm_not_strength` | Les RM ne concernent que les exercices de musculation. |

« × », « − » (U+2212) and « ^ » in formula texts take no-break spaces on both sides. Reused: `session.summary.sets`, `session.summary.volume`, `session.summary_title`, `session.settings_saved`, `session.announce_set_updated`, `session.announce_set_deleted`, `session.delete_set`, `session.record`, `session.set_type.*`, `session.field_unit`, `home.free_session`, `home.start_title` (link « Nouvelle séance »), `exercise.location.*`, `exercise.category.*`, `tag.archived_m`, `action.cancel`, `action.home`, `action.save`, `unit.hint.weight`, `unit.with_value`, `date.numeric`, `duration.compact.*`, `quantity.weight`, `unit.kg`, `catalog.error.required`, `catalog.error.must_be_positive`, `catalog.error.invalid_choice`, the `domain/units` codes, `error.not_saved`. The design note's `Display.week` « sem. du 27/10 » is replaced by `date.short` « 27/10 » plus `history.week_item` (accessible text).

### L6 — Settings: export (`GET /reglages`, `templates/settings.html`; `GET /api/export?format=json|csv`, D-074)

Task: take a complete copy of the data out of the app, to keep it or to open it in another tool. Decision: which format (a spreadsheet, or one complete file for a program). Information: what each format is for, that everything is included, that the numbers are in canonical units, and that this is not the way to restore the app. Rare task, done on the desktop more often than on the phone; nothing is written, so no confirmation.

```
360 px                                  1280 px (column max 40rem)
+------------------------------+        +---------------------------------------------------+
| Réglages                     |  h1    |  Réglages                                         |
| Estimation du 1RM            |  h2    |  Estimation du 1RM                                |
| ... (L5 formula form)        |        |  ... (L5 formula form)                            |
| Données                      |  h2    |  Données                                          |
| Une copie complète de vos    |        |  Une copie complète de vos données, à garder ou à |
| données, … archivés et       |        |  ouvrir dans un autre logiciel, …                 |
| supprimés compris.           |        |                                                   |
| [    Exporter en JSON      ] |  48    |  [ Exporter en JSON ]  Un seul fichier, complet et|
| Un seul fichier, complet et  |        |                        sans perte, …              |
| sans perte, …                |        |  [ Exporter en CSV  ]  Un fichier zip avec un     |
| [    Exporter en CSV       ] |  48    |                        tableau par type …         |
| Un fichier zip avec un       |        |  Les poids sont en grammes, les durées en …       |
| tableau par type …           |        |  Cet export ne sert pas à restaurer …             |
| Les poids sont en grammes, … |        |                                                   |
| Cet export ne sert pas à …   |        |  [ Voir la progression ]                          |
| [   Voir la progression    ] |        |                                                   |
+------------------------------+        +---------------------------------------------------+
```

- A second `<section class="section settings" id="donnees" aria-labelledby="donnees-titre">` after the formula section, before the « Voir la progression » actions: h2 `id="donnees-titre"` « Données », then `<p class="muted">` intro (`.section > h2 + .muted`: small text under the heading).
- `<ul class="exports">`, two `<li class="export">`, JSON first (the complete format):
  - `<a class="button export__link" id="export-json" href="/api/export?format=json" aria-describedby="export-json-aide">` « Exporter en JSON », then `<p class="muted export__hint" id="export-json-aide">` its hint.
  - The same for CSV: `id="export-csv"`, `href="/api/export?format=csv"`, `export-csv-aide`.
  - Plain links (D-074): no htmx, no script, **no `download` attribute**. The server's `Content-Disposition: attachment` makes the browser save the file and stay on « Réglages »; without `download`, a failure is an ordinary navigation that shows the error page instead of a broken download (Chromium reports a `download` failure only in its download bar, with no explanation), and an unpaired browser follows the `303` to pairing.
  - Secondary buttons (no accent): nothing here is the page's main action.
- Then two `<p class="muted export__note">`: the units sentence and the restore sentence.
- Files: `upkeep-<UTC YYYYMMDDTHHMMSSZ>.json` (`application/json; charset=utf-8`) and `upkeep-<UTC YYYYMMDDTHHMMSSZ>-csv.zip` (`application/zip`); content D-072 / D-073. The names are not shown on the page (the browser shows them).

States:

| State | User sees | Focus |
|---|---|---|
| Default | the section as drawn; always present (the export of an empty database is valid) | — |
| Downloading | the browser's own download indicator (desktop bar or list; Safari on iOS asks where to save, then Files); the page does not change | stays on the link |
| Done | the file in the browser's downloads (iOS: Files → Téléchargements); no message in the page, none needed | stays on the link |
| Server failure (500) | the error page (L1a — Error pages): « Erreur du serveur », `error.internal`, « Code 500 », « Réessayer » then « Retour à l’accueil ». « Réessayer » must lead to the same export: the retry link keeps the request's query (`/api/export?format=json`), never `/api/export` alone, which would answer 422. A retry that succeeds downloads the file without navigating (`Content-Disposition: attachment`), so the error page stays displayed; the browser's download indicator is the only sign of success | error page, as L1a |
| Unknown or missing `format` (typed URL only) | error page `422`, `error.invalid_request` « Demande non valable. », « Retour à l’accueil » | as L1a |
| Unpaired browser | `303` to `/appairage` | as L1b |

Layout and style (`pages/progress.css`, tokens only, no new colour; light and dark come from the tokens):

- `.exports`: no list style, `margin-top: var(--space-4)`, flex column, `gap: var(--space-4)`.
- `.export`: below 40rem a column, the button full width (`width: 100%`) and the hint under it (`margin-top: var(--space-1)`, `--text-sm`). From 40rem a grid `grid-template-columns: 12rem minmax(0, 1fr)`, `column-gap: var(--space-4)`, `align-items: center`: button left (fixed width, so the two buttons align), hint right.
- `.export__note`: `margin-top: var(--space-3)`, `--text-sm`, `max-width: var(--text-max)` (the section's `.settings`).
- Targets: each link-button ≥ 48 px high (`.button`), 16 px between the two (≥ 8 px rule). No horizontal scroll at 360 px: the longest label « Exporter en JSON » fits a full-width button.

Keyboard and focus: Tab order header, the formula radio group (one stop), « Exporter en JSON », « Exporter en CSV », « Voir la progression ». Enter on a link starts the download; focus stays on it. Each link's hint is read with it (`aria-describedby`). No live announcement: the page does not change and the browser reports the download.

Browser check (Chromium and WebKit, 360 / 1280, light / dark): the page checks of `/reglages` pass with the section; a click on « Exporter en JSON » fires a download whose name ends in `.json` (Chromium).

### L6 — Forms disable every button (`hx-disabled-elt`)

Every htmx form disables all its buttons during its request through an id selector `#<form id> button` (L4 rule), never `find button` (htmx's `find` takes the first match only). Ids, existing ones kept, new ones added where the form had none:

| Template | Form | `hx-disabled-elt` |
|---|---|---|
| `pairing_form.html` | `id="appairage-formulaire"` (new) | `#appairage-formulaire button` |
| `variable_form.html` | `variable-formulaire` | `#variable-formulaire button` |
| `exercise_form.html` | `exercice-formulaire` | `#exercice-formulaire button` |
| `exercise_fields.html` (« Ajouter un champ ») | `id="champ-ajout-formulaire"` (new) | `#champ-ajout-formulaire button` |
| `exercise_field_form.html` | `{prefix}-formulaire` | `#{prefix}-formulaire button` |
| `exercise_aliases.html` | `id="alias-formulaire"` (new) | `#alias-formulaire button` |
| `session_template_form.html` | `seance-type-formulaire` | `#seance-type-formulaire button` |
| `session_template_slots.html` (add a slot) | `id="bloc-ajout-formulaire"` (new) | `#bloc-ajout-formulaire button` |
| `session_template_slot_form.html` (slot) | `{prefix}-formulaire` | `#{prefix}-formulaire button` |
| `session_template_slot_form.html` (add an option) | `id="{prefix}-option-ajout-formulaire"` (new) | `#{prefix}-option-ajout-formulaire button` |

No visible change other than every button of the form being disabled (`.button[disabled]`) while the request runs; the new ids style nothing (classes unchanged). A template audit test fails on any `find button`.

### L6 — Strings (`web/locales/fr.json`)

Typographic apostrophes (’); a no-break space (U+00A0) before « : ».

| Key | Text |
|---|---|
| `settings.data_heading` | Données |
| `settings.data_intro` | Une copie complète de vos données, à garder ou à ouvrir dans un autre logiciel. Les éléments archivés et supprimés sont compris. |
| `settings.export_json` | Exporter en JSON |
| `settings.export_json_hint` | Un seul fichier, complet et sans perte, pour un autre logiciel ou un programme. |
| `settings.export_csv` | Exporter en CSV |
| `settings.export_csv_hint` | Un fichier zip avec un tableau par type de données, à ouvrir dans Excel, Numbers ou LibreOffice. |
| `settings.export_units` | Les poids y sont en grammes, les durées en secondes et les distances en mètres. |
| `settings.export_not_backup` | Cet export ne sert pas à restaurer l’application : les sauvegardes quotidiennes du serveur s’en chargent. |

Reused: `settings.title`, `progress.link`, and on the error page `error.title.internal`, `error.internal`, `error.status`, `error.invalid_request`, `action.retry`, `action.home`.

## C1 — Shared core (profile and goals)

Design reasons, wireframes at 360 and 1280 px, states and focus: design note `docs/architecture/2026-12-16-c1-shared-core.md`, « UI design ». Everything here is in roadmap C1 and brief §4.1 / §5: no approval needed. No new dependency, script, colour or breakpoint.

### C1 — Header (`templates/_nav.html`)

Superseded by « U2 — Header menus ».

Tracking list gains « Objectifs » → `/objectifs` (`section = "goals"`, `aria-current="page"` on every `/objectifs…` page), after « Progression ». Phone row 2 is about 279 px of 328: one line. Tab order: skip link, brand, Historique, Progression, Objectifs, Exercices, Variables, Séances types, main.

### C1 — Settings: Profil (`GET /reglages`, `PATCH /reglages/profil`, `templates/settings.html`, `templates/settings_profile.html`)

- Section order: Profil, Estimation du 1RM, Données, « Voir la progression ». `<section class="section settings" aria-labelledby="profil-titre">`.
- `<form class="form settings-profile" id="reglages-profil" hx-patch="/reglages/profil" hx-target="this" hx-swap="outerHTML" hx-disabled-elt="#reglages-profil button">`: slot first, muted `.section__intro`, four optional fields (each with the `optional()` tag), one primary « Enregistrer » (an explicit button, not save-on-change: two typed fields).
- Fields: `profil-taille` (`name="height"`, text, `inputmode="decimal"`, cm with one decimal, hint `unit.hint.length`); `profil-naissance` (`name="birth_date"`, `type="date"`, `max` today, native picker); sex `fieldset.choices.choices--row` `#profil-sexe` with radios `name="sex"`: `female`, `male`, `""` « Non précisé » (the way to clear it; checked when nothing stored), ids `profil-sexe-female`, `profil-sexe-male`, `profil-sexe-aucun`; `profil-facteur` (`name="sedentary_factor"`, text, `inputmode="decimal"`, « 1,20 » shown only when stored). All `autocomplete="off"`, `spellcheck="false"`.
- An emptied field clears its value; everything empty is valid. Refused: `200`, messages under the fields, focus and announcement on the first invalid one (D-050). Saved: slot « Profil enregistré. » + `#annonce`. Failure: D-053.
- Tab order: height, birth date, sex (one stop), factor, « Enregistrer », formula group, export links, « Voir la progression ».

### C1 — Objectifs list (`GET /objectifs`, `templates/goals.html`)

- h1 « Objectifs »; `.page-head` primary link-button « Ajouter un objectif » → `/objectifs/nouveau`. `?supprime=1`: `<p class="form-status" data-kind="ok" role="status">` « Objectif supprimé. ».
- One section per family (h2: Corps, Performance, Nutrition), `<ul class="rows">`: active goals by deadline (none last), then h3 « Atteints et abandonnés » and the closed goals (muted, status `.tag`). A family without goal: « Aucun objectif. ». No goal at all: no sections, `.empty` « Aucun objectif. » + hint text + the add button. Active rows gain their progress line (see « G1 — Objectifs rows »).
- Row: `<a class="row row--goal" href="/objectifs/{id}">` (whole row one 48 px target; edit, status and delete are on the goal page). Title (`Display.goal_title`: the name, else « Poids » or « 1RM · Développé couché »), target (`Display.goal_target`: « ≤ 85 kg », « ≤ 20 % », « ≤ 6:00 /km sur ≥ 10 km », « ≥ 100 kg »), deadline « Échéance : 30/06/2027 » or « Sans échéance »; with a name, a further muted line with `Display.goal_subject` (« Meilleure allure · Course »); an archived exercise adds the « Archivé » tag. From 40rem a grid: title | target | deadline, last two right-aligned, tabular.
- Tab order: header, « Ajouter un objectif », rows in page order.

### C1 — Choose the metric (`GET /objectifs/nouveau`, `templates/goal_new.html`)

h1 « Nouvel objectif », muted « Que voulez-vous atteindre ? ». Per family an h2 and a `ul.rows` of `<a class="row" href="/objectifs/nouveau?metrique={key}">` (metric label, one tap). « Annuler » `.button` → `/objectifs`. An unknown `metrique` shows this page.

### C1 — Goal form (`GET /objectifs/nouveau?metrique=…`, `GET /objectifs/{id}`; `templates/goal_new.html`, `goal.html`, `goal_form.html`)

- `<form id="objectif-formulaire" class="form goal-form" hx-post="/objectifs"` (create) / `hx-patch="/objectifs/{id}"` (edit) `hx-target="this" hx-swap="outerHTML" hx-disabled-elt="#objectif-formulaire button">`, slot first. Create: hidden `metric_key`; edit: no hidden field.
- Order: metric as text (create: `.inline-link` « Changer » to the chooser; edit: muted `goal.metric_fixed`, the metric never changes); « Exercice » (performance only; `select#objectif-exercice` `name="exercise_id"` `required`, placeholder « Choisir… », `_exercise_select` groups, only allowed non-archived exercises, edit keeps the current one even archived, suffixed « (archivé) »; none allowed: the form shows only the muted explanation with link « Voir les exercices » and « Annuler »; comparator, target, minimum distance, deadline, name and submit are hidden); « Sens » (`fieldset.choices.choices--row`, radios `name="comparator"` « Au plus » / « Au moins », the metric's first checked; a single allowed comparator: no field, the target label becomes « Cible (au moins) »); « Cible » (`#objectif-cible`, `name="target"`, text, `inputmode="decimal"`, `text` for pace, `required`, `maxlength="12"`, hint by kind); « Distance minimale » (`best_pace` only, `#objectif-distance-min`, `name="min_distance"`, `inputmode="text"`, required, « 10 » km or « 500 m »); « Échéance » (`type="date"` `#objectif-echeance`, optional, `min` today on create or when the stored deadline is not past, otherwise no `min`); « Nom » (`#objectif-nom`, `maxlength="60"`, optional).
- Hints (`unit.hint.*`): percent, length, energy, nutrient, pace new; weight and distance reused. Nominal path: one tap on a metric, one typed number, one tap on « Créer l’objectif ».
- Error ids: `comparator` → `objectif-sens-at_most`, `target` → `objectif-cible`, `exercise` → `objectif-exercice`, `min_distance` → `objectif-distance-min`, `deadline` → `objectif-echeance`, `name` → `objectif-nom`. Refused: `200`, message under the field, first invalid focused.
- Create: primary « Créer l’objectif » and « Annuler » (→ `/objectifs`); success `HX-Redirect: /objectifs`. Edit: primary « Enregistrer », success slot « Modifications enregistrées. » + announce.
- Edit sections after the form: « Statut » (`goal_status.html`, `#objectif-statut`, `data-request-scope`): slot, the current status `.tag`, active → « Marquer comme atteint » `#objectif-atteint` and « Abandonner l’objectif » `#objectif-abandonne`; otherwise « Rouvrir l’objectif » `#objectif-rouvrir`; `hx-patch="/objectifs/{id}/statut"` with `hx-vals='{"status": "reached"}'` (`abandoned`, `active`), `hx-target="#objectif-statut"`, `hx-swap="outerHTML"`, `hx-disabled-elt="#objectif-statut button"`; saved: slot « Statut enregistré : Atteint. », announced, `autofocus` on the first button of the new state; no confirmation (reversible). « Suppression » (`goal_delete.html` / `goal_delete_confirm.html`, `#objectif-suppression`, `session_delete*.html` pattern): `.button--danger` « Supprimer l’objectif » → `.confirm` (« Annuler » autofocus, danger « Supprimer ») → `DELETE` → `HX-Redirect: /objectifs?supprime=1`.
- Tab order: exercise, comparator group, target, minimum distance, deadline, name, primary, then status buttons, delete.
- 404 error page for an unknown, deleted or foreign goal. Every button ≥ 48 px, 8 px apart; no horizontal scroll at 360 px.

### C1 — Style (`pages/goals.css`)

Tokens only. `.row--goal` grid from 40rem `minmax(0, 1fr) auto auto`, `column-gap: var(--space-4)`, `align-items: baseline`; `.goal__target`, `.goal__deadline` right-aligned, tabular; `.goals-closed .row__title` regular weight; `.goal-metric` semibold; `.settings-profile .input` max width `--text-max`. All else reuses `.field`, `.choices`, `.rows`, `.row`, `.tag`, `.confirm`, `.empty`, `.actions`, `.inline-link`, `.form-status`.

### C1 — Strings (`web/locales/fr.json`)

Typographic apostrophes (’); no-break space before « : » and between a value and its unit. Reused: `settings.title`, `action.save`, `action.cancel`, `status.saved`, `form.optional`, `form.choose`, `tag.archived_m`, `unit.hint.weight`, `unit.hint.distance`, `catalog.error.required`, `invalid_choice`, `too_long`, `must_be_positive`, `bad_date`, `date_in_future`, `exercise_unavailable`, the unit-parse codes, `nav.*`.

| Key | Text |
|---|---|
| `nav.goals` | Objectifs |
| `goals.title` | Objectifs |
| `goals.add` | Ajouter un objectif |
| `goals.family.body` / `.performance` / `.nutrition` | Corps / Performance / Nutrition |
| `goals.family_empty` | Aucun objectif. |
| `goals.empty_title` | Aucun objectif. |
| `goals.empty_text` | Fixez une cible, par exemple 85 kg ou un 1RM de 100 kg : elle apparaît ici avec son échéance. |
| `goals.closed_heading` | Atteints et abandonnés |
| `goals.deadline` | Échéance : {date} |
| `goals.no_deadline` | Sans échéance |
| `goals.deleted_notice` | Objectif supprimé. |
| `goals.status.active` / `.reached` / `.abandoned` | En cours / Atteint / Abandonné |
| `goal.new_title` | Nouvel objectif |
| `goal.choose_metric` | Que voulez-vous atteindre ? |
| `goal.edit_title` | Modifier l’objectif |
| `goal.change_metric` | Changer |
| `goal.metric_fixed` | La mesure ne change pas : supprimez l’objectif pour en créer un autre. |
| `goal.exercise_label` | Exercice |
| `goal.exercise_archived` | {name} (archivé) |
| `goal.no_exercise_allowed` | Aucun exercice n’enregistre ce qu’il faut : {needs}. |
| `goal.no_exercise_link` | Voir les exercices |
| `goal.comparator_legend` | Sens |
| `comparator.at_most` / `.at_least` | Au plus / Au moins |
| `comparator.at_most_symbol` / `.at_least_symbol` | ≤ / ≥ |
| `goal.target_label` | Cible |
| `goal.target_label_with` | Cible ({comparator}) |
| `goal.min_distance_label` | Distance minimale |
| `goal.min_distance_hint` | Seules les séries d’au moins cette distance comptent, par ex. 10 km. |
| `goal.deadline_label` | Échéance |
| `goal.name_label` | Nom |
| `goal.name_hint` | Sinon le nom est déduit de la mesure. |
| `goal.create` | Créer l’objectif |
| `goal.target_text` | {comparator} {value} |
| `goal.pace_target_text` | {comparator} {pace} sur ≥ {distance} |
| `goal.subject` | {metric} · {exercise} |
| `goal.status_heading` | Statut |
| `goal.mark_reached` | Marquer comme atteint |
| `goal.mark_abandoned` | Abandonner l’objectif |
| `goal.reopen` | Rouvrir l’objectif |
| `goal.status_saved` | Statut enregistré : {status}. |
| `goal.delete_heading` | Suppression |
| `goal.delete` | Supprimer l’objectif |
| `goal.delete_confirm_title` | Supprimer cet objectif ? |
| `goal.delete_confirm_text` | Il disparaîtra de la liste. La suppression ne peut pas être annulée. |
| `goal.delete_confirm` | Supprimer |
| `unit.hint.percent` | En %, par ex. 20 ou 20,5. |
| `unit.hint.length` | En cm, par ex. 95,5. |
| `unit.hint.energy` | En kcal par jour, par ex. 2200. |
| `unit.hint.nutrient` | En g par jour, par ex. 50 ou 0,5. |
| `unit.hint.pace` | En m:ss par km, par ex. 6:00. |
| `settings.profile_heading` | Profil |
| `settings.profile_intro` | Sert à estimer votre dépense d’énergie. Tout est facultatif. |
| `profile.height_label` | Taille (cm) |
| `profile.birth_date_label` | Date de naissance |
| `profile.sex_legend` | Sexe |
| `profile.sex.female` / `.male` / `profile.sex_unset` | Femme / Homme / Non précisé |
| `profile.sedentary_label` | Facteur d’activité |
| `profile.sedentary_hint` | Entre 1,00 et 1,50 ; 1,20 pour un travail de bureau. Vide : 1,20. |
| `profile.saved` | Profil enregistré. |
| `catalog.error.unknown_metric` | Mesure inconnue. |
| `catalog.error.exercise_required` | Choisissez un exercice. |
| `catalog.error.exercise_not_allowed` | Cet exercice n’enregistre pas les mesures nécessaires : {needs}. |
| `catalog.error.deadline_past` | L’échéance ne peut pas être dans le passé. |
| `catalog.error.percent_too_large` | Le pourcentage ne peut pas dépasser 100. |
| `catalog.error.out_of_range_weight` | Le poids doit être compris entre {min} et {max} kg. (D-114) |
| `catalog.error.out_of_range_percent` | La valeur doit être comprise entre {min} et {max} %. (D-114) |
| `catalog.error.out_of_range_length` | La mesure doit être comprise entre {min} et {max} cm. (D-114) |
| `catalog.error.height_range` | La taille doit être comprise entre 100 et 250 cm. |
| `catalog.error.age_range` | L’âge doit être compris entre 10 et 120 ans. |
| `catalog.error.sedentary_range` | Le facteur doit être compris entre 1,00 et 1,50. |

A pace typed without « : » (« 6 ») is refused with `catalog.error.bad_pace` under the target. A per-field text `catalog.error.<code>.<field>` overrides `catalog.error.<code>` when it exists (`catalog.error.not_a_number.height`: « Nombre attendu en cm, par ex. 175,5. »; `catalog.error.not_a_number.measured_kcal`, U1: « Nombre entier de kcal attendu, par ex. 2 200. », with U+202F).

`{needs}` = the quantity words (`quantity.*`) joined by « , » (« poids, répétitions »), given as the `Problem` parameter by the service. Dropped from the design note's list: `goals.intro`, `goals.add_family`, `goals.progress_later`, `goal.save`, `goal.saved`, `goal.delete_cancel`.

## N3 — Recipes and daily food log

Design reasons, wireframes at 360 and 1280 px, states, focus: design note `docs/architecture/2026-12-16-n3-recipes-and-food-log.md`, « UI design ». In roadmap N3 and brief §4.4 / §4.6 / §8: no approval needed. No new dependency, script, colour, token or breakpoint; new files `pages/food_log.css`, `pages/recipes.css`. (This section sits before N1 only to keep parallel edits apart.)

### U2 — Header menus (`templates/_nav.html`, `web/navigation.py`; supersedes the N3, N1, B1, L5, L3 and L2 header layouts)

Design reasons and rejected options: `docs/architecture/2026-12-19-u2-grouped-navigation.md`; decisions D-260 to D-264.

- Four native `<details class="site-nav__menu" name="site-nav">` menus, no script, none open on load: « Sport » (Historique, Séances types, Exercices, Variables), « Nutrition » (Journal, Aliments, Recettes, Plans, Exclusions), « Progression » (Progression, Objectifs, Corps), « Config » (Réglages, aiport). The one definition is `navigation.MENUS`; every listed page is two taps away (open a menu, tap a link).
- Current marking from the path (`navigation.current`, longest prefix), not from a `section` key: the link has `aria-current="page"` (markup `<a class="site-nav__link" href="…" aria-current="page">`), its menu summary gets `site-nav__summary--current` (accent colour and an inset 3 px bottom bar, shown with the menu closed). `/` and unknown paths mark nothing. The open session page counts as Sport / Historique.
- Phone (below 40rem): the summaries share one row under the brand (`justify-content: space-between`), at `--text-sm` semibold (`--text-base` did not fit 328 px), 48 px high, with a CSS chevron `::after` that turns when open. The nav row has the full gap `--space-2`. Header: two 48 px rows, 97 px at 360 px, not sticky.
- Panel (`ul.site-nav__panel`): overlays the page, so the page does not move. Phone: `position: absolute` under the nav row, full width, `--color-bg`, 1 px `--color-divider` border, `z-index: var(--z-nav-panel)` (new token, 10). Links are 48 px rows (`padding-inline: var(--space-4)`); the current link has an inset 3 px bar on the inline start.
- From 40rem: the summaries sit on the brand row after the brand (`--text-md`); each menu is `position: relative` and its panel opens under its summary (`min-width: 12rem`); the last menu's panel is right-aligned so it never overflows.
- Keyboard and screen reader: Tab reaches the four summaries, then the links of an open menu; Enter / Space toggle. Esc and an outside tap do not close a menu (no script); the summary toggles it. `name="site-nav"` makes menus exclusive in Safari 17.2+ and Chromium 120+; older engines may leave several open (D-262). `layout.nav_label` stays the `nav` label.

### N3 — Day view (`GET /nutrition[/{date}]`, `GET /nutrition?date=`, `food_log_day.html`, `food_log_meal.html`, `food_log_totals.html`, `food_log_complete.html`)

- Date title, nav « Précédent » / « Aujourd’hui » / « Suivant » (links, 3-column grid on the phone; no « Précédent » on 0001-01-01, no « Suivant » on 9999-12-31), `<details>` « Choisir une date » with a GET form (`<input type="date" name="date">`, « Afficher »): `GET /nutrition?date=` answers 303 to `/nutrition/{date}`, invalid date 404.
- Order on the phone: nav, `#jour-panneaux` (day totals, one `section.panel` per panel from `day_panels`), four meal sections (« Petit-déjeuner », « Déjeuner », « Collation », « Dîner »), `#jour-complet`. From 64rem: meals left, panels right (22rem).
- Totals: energy large, then protéines, glucides, lipides; `<details>` « Autres nutriments ». An incomplete key shows « partiel » under the value. Per-meal total: energy only.
- Entry = `<details class="entry">`; summary: name, tags (« Archivé » / « Archivée », « Recette »), « un bol · 200 g · Estimé », energy. Open: edit form (quantity, precision, meal select), « Enregistrer », then « Retirer » (`button--danger`, separate from « Enregistrer »; soft delete, no confirmation).
- Complete block: « Marquer la journée complète » / « Journée complète. » + « Rouvrir la journée » (reversible, no confirmation). Future day: viewable, no add button, no complete block, notice.
- Every write answers the meal section, `#jour-panneaux` and `#annonce`; every form and action group has the status slot first and `hx-disabled-elt="find button"`.

### N3 — Add entry (`GET /nutrition/{date}/ajout|recherche|saisie`, `POST /nutrition/{date}/entrees`; `food_log_add.html`, `food_log_results.html`, `food_log_entry_form.html`)

- « Ajouter un aliment » per meal opens the panel (heading focused, search not focused: no keyboard). Recent foods of the meal first; search by name and alias. Each result row: a name button (opens the quantity form) and portion chips as submit buttons (`name="portion_id"`; a recipe has « 1 portion », `name="servings" value="1"`, one serving). A chip logs with precision « Estimé »: 2 taps from the day view. Name then « Ajouter »: 3 taps.
- Quantity form: portion chips (radio) incl. « Au poids », grams stepper (step 10) or servings stepper (step 0,5, start 1) in the L4 stepper markup, precision chips « Pesé » / « Estimé » (default « Estimé »), confirm « ✓ Ajouter » (`button--confirm`, as L4), « Retour à la recherche ». A portion change or `pas` tap re-renders with `GET` (no write).
- After a log: panel closed, focus on « Ajouter un aliment », announcement « Ajouté : … ». Archived foods are never offered.

### N3 — Recipes (`/recettes`, `/recettes/nouvelle`, `/recettes/{id}`)

- List: `.row--recipe` rows « Bolognaise maison », « 4 portions · 412 kcal par portion », « Voir les archivées » link, empty state.
- Form: « Nom », « Nombre de portions » (prefilled 4), « Poids cuit total (g) » (optional). Created → recipe page.
- Page: nutrients table (« Par portion », « Pour 100 g », « Recette entière » from 40rem only), ingredients (rows with « Modifier » / « Retirer », add by search + « Poids (g) » per result, foods only), « Modifier la recette », « Alias », « Archivage ». Edits refresh the nutrients out of band. Intro states that editing updates the past days (D-141).

### N3 — Strings (`web/locales/fr.json`)

Additive. Reused: `action.add`, `action.save`, `action.cancel`, `action.remove`, `action.edit`, `action.archive`, `action.restore`, `status.saved`, `form.optional`, `tag.archived_m`, `tag.archived_f`, `error.search_failed`, `foods.results`, `food.alias_*`, `food.archived_announce`, `food.restored_announce`, `nutrient.*`, `unit.hint.grams`, `catalog.error.date_in_future`, `food_archived`, `must_be_positive`.

| Key | Text |
|---|---|
| `nav.recipes` | Recettes |
| `nav.menu.sport` / `nav.menu.nutrition` / `nav.menu.progress` / `nav.menu.config` | Sport / Nutrition / Progression / Config (U2) |
| `nav.journal` / `nav.plans` / `nav.exclusions` | Journal / Plans / Exclusions (U2) |
| `nav.settings` / `nav.aiport` | Réglages / aiport (U2) |
| `meal.breakfast` / `.lunch` / `.snack` / `.dinner` | Petit-déjeuner / Déjeuner / Collation / Dîner |
| `precision.weighed` / `precision.estimated` | Pesé / Estimé |
| `food_log.title` | Nutrition |
| `food_log.day_nav` | Jour |
| `food_log.prev` / `food_log.next` | Précédent / Suivant |
| `food_log.today` | Aujourd’hui |
| `food_log.pick_date` | Choisir une date |
| `food_log.date_label` | Date |
| `food_log.go` | Afficher |
| `food_log.future_notice` | Jour à venir : la saisie n’est pas ouverte. |
| `food_log.totals_heading` | Total du jour |
| `food_log.more_nutrients` | Autres nutriments |
| `food_log.partial` | partiel |
| `food_log.partial_hint` | Partiel : au moins une entrée n’a pas cette valeur. (N5; was « au moins un aliment saisi ») |
| `food_log.empty_meal` | Rien de saisi. |
| `food_log.add` | Ajouter un aliment |
| `food_log.add_label` | Ajouter un aliment : {meal} |
| `food_log.add_heading` | Ajouter au {meal} (`meal` in lower case; « au petit-déjeuner », « à la collation » by a `food_log.add_heading.<meal>` key per meal if the article differs) |
| `food_log.close` | Fermer |
| `food_log.search_label` | Rechercher un aliment ou une recette |
| `food_log.search_hint` | Nom ou alias, par ex. « lentille » ou « bolo ». |
| `food_log.recent` | Récents |
| `food_log.recent_empty` | Aucun aliment récent. Cherchez un aliment ci-dessus. |
| `food_log.no_match` | Aucun aliment ne correspond à « {query} ». |
| `food_log.no_match_hint` | Créez-le, ou essayez un autre mot. |
| `food_log.new_food` / `food_log.new_recipe` | Nouvel aliment / Nouvelle recette |
| `food_log.tag_recipe` | Recette |
| `food_log.chip_text` | {portion} · {grams} |
| `food_log.chip_aria` | Ajouter {food}, {portion}, {meal} |
| `food_log.recipe_chip` | 1 portion |
| `food_log.pick_aria` | Choisir la quantité de {food} |
| `food_log.form_heading` | Quantité : {food} |
| `food_log.edit_heading` | Modifier l’entrée |
| `food_log.portion_legend` | Quantité |
| `food_log.by_weight` | Au poids |
| `food_log.grams_label` | Quantité (g) |
| `food_log.servings_label` | Portions |
| `food_log.servings_hint` | Par ex. 1 ou 0,5. |
| `food_log.more` / `food_log.less` | Augmenter la quantité / Diminuer la quantité (reuse the L4 stepper keys when identical) |
| `food_log.precision_legend` | Précision |
| `food_log.meal_label` | Repas |
| `food_log.back` | Retour à la recherche |
| `food_log.entry_line` | {quantity} · {precision} |
| `food_log.entry_aria` | {food}, {quantity}, {energy} |
| `food_log.remove_label` | Retirer l’entrée {food} |
| `food_log.added` | Ajouté : {food}, {quantity}, {meal}. |
| `food_log.saved` | Entrée modifiée : {food}. |
| `food_log.removed` | Entrée retirée : {food}. |
| `food_log.complete_hint` | Marquez la journée quand tout est saisi : elle servira aux moyennes. |
| `food_log.complete_button` | Marquer la journée complète |
| `food_log.complete_status` | Journée complète. |
| `food_log.reopen_button` | Rouvrir la journée |
| `food_log.complete_announce` / `food_log.reopen_announce` | Journée marquée complète. / Journée rouverte. |
| `recipes.title` | Recettes |
| `recipes.new` | Nouvelle recette |
| `recipes.empty_title` | Aucune recette. |
| `recipes.empty_text` | Une recette regroupe des ingrédients et un nombre de portions : vous la saisissez ensuite en une portion. |
| `recipes.show_archived` / `recipes.show_active` | Voir les archivées / Voir les recettes |
| `recipes.row_energy` | {energy} par portion |
| `recipes.row_unknown` | énergie inconnue |
| `recipe.servings_count.one` / `.other` | {count} portion / {count} portions |
| `recipe.new_title` | Nouvelle recette |
| `recipe.name_label` / `recipe.name_hint` | Nom / Par ex. « Bolognaise maison ». |
| `recipe.servings_label` / `recipe.servings_hint` | Nombre de portions / Combien de portions la recette donne, de 1 à 100. |
| `recipe.cooked_label` / `recipe.cooked_hint` | Poids cuit total (g) / Facultatif : le plat fini, pesé. Sans lui, la somme des ingrédients sert de poids total. |
| `recipe.create` | Créer la recette |
| `recipe.edit_heading` | Modifier la recette |
| `recipe.saved_announce` | Recette enregistrée. |
| `recipe.meta` | {servings} · {total} ({origin}) · portion ≈ {serving} |
| `recipe.origin.cooked` / `recipe.origin.sum` | pesé cuit / somme des ingrédients |
| `recipe.values_heading` | Valeurs nutritionnelles |
| `recipe.col_serving` / `recipe.col_100g` / `recipe.col_whole` | Par portion / Pour 100 g / Recette entière |
| `recipe.values_empty` | Ajoutez des ingrédients pour voir les valeurs. |
| `recipe.ingredients_heading` | Ingrédients |
| `recipe.ingredients_intro` | Les valeurs viennent des ingrédients. Modifier la recette met à jour les journées où elle a été saisie. |
| `recipe.no_ingredient` | Aucun ingrédient. |
| `recipe.ingredient_search` | Ajouter un ingrédient |
| `recipe.ingredient_hint` | Cherchez un aliment, par ex. « tomate ». |
| `recipe.grams_label` | Poids (g) |
| `recipe.item_line` | {grams} · {energy} |
| `recipe.item_remove_label` | Retirer l’ingrédient {food} |
| `recipe.item_added` / `recipe.item_saved` / `recipe.item_removed` | Ingrédient ajouté : {food}, {grams}. / Ingrédient modifié : {food}. / Ingrédient retiré : {food}. |
| `recipe.archive_text` | Une recette archivée disparaît de la recherche ; les journées où elle a été saisie restent lisibles. Pour changer la recette sans toucher au passé, créez-en une nouvelle et archivez celle-ci. |
| `recipe.archived_text` | Recette archivée : elle n’apparaît plus dans la recherche. Les journées où elle a été saisie restent lisibles. |
| `recipe.archived_notice` | Recette archivée : restaurez-la pour la modifier. |
| `recipe.archived_announce` / `recipe.restored_announce` | Recette archivée. / Recette restaurée. |
| `catalog.error.quantity_required` | Indiquez une quantité. |
| `catalog.error.quantity_both` | Une quantité en grammes ou en portions, pas les deux. |
| `catalog.error.servings_not_recipe` | Les portions ne valent que pour une recette. |
| `catalog.error.entry_too_large` | Une entrée ne dépasse pas 5 000 g. |
| `catalog.error.food_unavailable` | Cet aliment est archivé : restaurez-le pour le saisir. |
| `catalog.error.portion_unavailable` | Cette portion n’existe plus. |
| `catalog.error.recipe_empty` | Cette recette n’a pas d’ingrédient. |
| `catalog.error.recipe_name_taken` | Vous avez déjà un aliment ou une recette de ce nom. |
| `catalog.error.servings_range` | De 1 à 100 portions. |
| `catalog.error.cooked_weight_too_large` | Un poids cuit ne dépasse pas 50 000 g. |
| `catalog.error.ingredient_is_recipe` | Une recette ne peut pas contenir une recette. |
| `catalog.error.ingredient_taken` | Cet ingrédient est déjà dans la recette. |
| `catalog.error.ingredient_too_large` | Un ingrédient ne dépasse pas 20 000 g. |

## B1 — Body (« Corps »)

Design reasons, wireframes at 360 and 1280 px, states and focus: design note `docs/architecture/2026-12-16-b1-body.md`, « UI design ». Everything here is in roadmap B1 and brief §4.2 / §5: no approval needed. No new dependency, script, colour or breakpoint.

### B1 — Header (`templates/_nav.html`, `base.css`)

Superseded by « U2 — Header menus ».

Tracking list gains « Corps » → `/corps` (`section = "body"`, `aria-current="page"` on every `/corps…` page), after « Objectifs ». At 360 px the four links total about 299 px of text; below 40rem the tracking list alone uses a column gap of `--space-2` (8 px): 323 px of 328, one line; `flex-wrap: wrap` with no row gap stays as the designed fallback, so a further link (N1) goes to a second 48 px row, never a horizontal scroll. `.main--nav` uses `min-height`. Tab order: skip link, brand, Historique, Progression, Objectifs, Corps, Exercices, Variables, Séances types, main.

### B1 — « Corps » (`GET /corps`, `templates/body.html`, `body_quick_form.html`)

- Order: h1 « Corps », notice (`?enregistree=<metric_key>`: `form-status` ok « Mesure enregistrée : Poids, 99,3 kg. »), « Poids du jour » (quick log), « Dernières valeurs », « Composition », « Cohérence des objectifs », « Évolution ».
- Quick log `form#corps-saisie.body-quick` (`hx-post="/corps/mesures"`, `hx-target="this"`, `hx-swap="outerHTML"`, `hx-disabled-elt`), slot first, hidden `metric_key=body.weight` and `measured_on` (today). L4 stepper markup: input `#corps-poids` (`name="value"`, text, `inputmode="decimal"`, `maxlength="8"`, prefilled with the last weight), buttons `hx-get="/corps/saisie?metrique=body.weight&pas=up|down"` (no write, 0,1 kg), primary « Enregistrer ». Taps: unchanged 1, ±0,1 kg 2, ±0,2 kg 3, no keyboard. Muted « Dernière mesure : … » above; « Poids déjà saisi aujourd’hui… » when a weight exists today. No reading: empty input, keyboard fallback. Refused: `200`, message under `#corps-poids`, focus and announcement (D-050); failed: D-053.
- Latest values `ul.rows.body-latest` (non-link rows): label, value (right, tabular), « Tendance : … » (weight and body fat, from the second day, else « Tendance après deux jours de mesures. »), then « le 15/12 · Balance · Confiance élevée » or « le 02/12 · origine inconnue » (never omitted). Only metrics with a reading. `.actions`: « Ajouter une mesure », « Toutes les mesures ».
- Composition: `dl` « Masse maigre » / « Masse grasse (kg) », muted basis with both dates, muted formula (« Masse maigre = poids × (1 − masse grasse) »); missing weight or body fat: one sentence and a link.
- Coherence: with a goal pair and both measurements, `table.data-table.body-coherence` (columns Maintenant / Objectif; rows Poids, Masse grasse, Masse maigre, Masse grasse (kg)), the sentence « 15 kg à perdre, dont 14 kg de graisse. », then `.tag` + reason: « Cohérent » (`coherent`), « À vérifier » (`lean_gain_too_fast`, `lean_loss_large`), « À savoir » (`lean_gain_needs_time`): state by text, not colour. `missing_goal` / `missing_measurement`: sentence(s) and, for goals, link « Voir les objectifs ». Hidden with no measurement.
- Chart: h2 `#evolution-titre`; switch `nav` of two `.button` links « Poids » / « Masse grasse » (`?metrique=`, `aria-current="true"`: the shown one has a 2 px accent border, bold weight and an underline, not colour alone) only when both have readings; L5 legend, figure and canvas (`data-chart-src="/api/corps/graphique?metrique=…"`), `[data-chart-error]`, caption, `details.chart-data` table (Date, Mesure, Tendance). Scripts only with ≥ 2 days; one day: « Le graphique apparaît à partir de deux jours de mesures. ».
- Derived values (trend, lean and fat mass, changes, rate) are computed exactly in `domain/body` and rounded to the display step (`STEP_BY_KIND`: 0,1 kg, 0,1 %) only at presentation through `rounded_to_step`: `Display.mass`, `derived_metric_value`, `derived_cell` for the page text and the data table, `charts.chart_json(step_of=)` for the chart: « 99,8 kg », never « 99,801 kg ». Stored readings and goal targets are shown as stored. The quick-form and weight hints use `body.hint.weight` (« En kg, par ex. 72,5. »); the coherence table's first header cell holds a visually hidden « Mesure ».
- Empty (no measurement): `.empty` « Aucune mesure. » + hint, the quick form and the two links; nothing else.
- Tab order: Diminuer, input, Augmenter, Enregistrer, Ajouter une mesure, Toutes les mesures, links in composition and coherence, chart switch, table summary.

### B1 — Measurement list (`GET /corps/mesures`, `templates/body_measurements.html`, `body_measurements_page.html`)

h1 « Mesures », `.page-head` link « Ajouter une mesure » (`/corps/mesures/nouvelle?retour=/corps/mesures`). Native GET filter form (`select#mesures-filtre` `name="metrique"`, « Afficher »). Month groups (h2 `show.month`) of `ul.rows` with `a.row.row--measurement` (whole row a link to the edit page): date, metric, value (right, tabular), origin (`Display.provenance`), note on one line truncated. 50 per page, « Voir plus de mesures » (`hx-get ?avant=`, first new link `autofocus`, count announced). `?supprimee=1`: « Mesure supprimée. ». Empty: « Aucune mesure. » + add link; filtered empty: « Aucune mesure de ce type. ».

### B1 — Measurement form (`GET /corps/mesures/nouvelle`, `GET /corps/mesures/{id}`; `body_measurement_new.html`, `body_measurement.html`, `body_measurement_form.html`)

- No or unknown `metrique`: chooser (`ul.rows` of links, weight and body fat first, « Annuler »).
- `form#mesure-formulaire.form.measurement-form` (`hx-post="/corps/mesures"` / `hx-patch="/corps/mesures/{id}"`, `hx-target="this"`, `hx-swap="outerHTML"`, `hx-disabled-elt`), slot first; hidden `metric_key` and `retour` on create. Order: metric text (create: « Changer »; edit: muted `measurement.metric_fixed`), « Valeur » `#mesure-valeur` (text, `inputmode="decimal"`, `required`, hint by kind), « Date » `#mesure-date` (`type="date"`, `max` today, default today), `details#mesure-precisions` « Méthode, confiance, note » (closed on create; open on edit when one is set and after a refusal inside): « Méthode » `fieldset.choices.choices--row#mesure-methode` radios `name="method"` (« Non précisée » `""` first, then the metric's methods, ids `mesure-methode-inconnue`, `mesure-methode-<key>`), « Confiance » (same, ids `mesure-confiance-inconnue`, `-low`, `-medium`, `-high`), « Note » `#mesure-note` (`maxlength="200"`, optional).
- Error to id: `value` → `mesure-valeur`, `measured_on` → `mesure-date`, `method` → `mesure-methode-inconnue`, `confidence` → `mesure-confiance-inconnue`, `note` → `mesure-note`. Refused: `200`, first invalid focused and announced; failed: D-053.
- Create: « Enregistrer la mesure » and « Annuler » (to `retour`); success `HX-Redirect` to `retour`. Edit: link « Retour aux mesures », « Enregistrer », success slot « Modifications enregistrées. » + announce; section « Suppression » (`#mesure-suppression`, `goal_delete*` pattern): `.button--danger` « Supprimer la mesure » → `.confirm` (« Annuler » autofocus) → `DELETE` → `HX-Redirect: /corps/mesures?supprimee=1`. Unknown, deleted or foreign id: 404 error page.

### B1 — States

| Screen | State | User sees |
|---|---|---|
| Corps | no measurement | `.empty`, quick form empty, add links |
| Corps | one day | latest values, « Tendance après deux jours de mesures. », composition from raw values, no chart |
| Corps | saved | notice « Mesure enregistrée : Poids, 99,3 kg. » |
| Corps | chart failed | `[data-chart-error]`, data table kept |
| Quick log | refused / failed | message under the field, focus / « Non enregistré, réessayer » (D-053), value kept |
| Coherence | missing goal / measurement | explanatory sentence (+ link) |
| Coherence | flagged | tag « À vérifier » + reason with numbers |
| List | empty / filtered empty / deleted | `.empty` / « Aucune mesure de ce type. » / notice |
| Form | refused / saved / created | per-field message, `200` / slot « Modifications enregistrées. » / redirect |
| Suppression | confirm | `.confirm`, « Annuler » focused |

### B1 — Style (`pages/body.css`, `components.css`, `base.css`)

Tokens only. Right-aligned tabular numbers on `.body-latest__value`, composition `dd`, coherence cells. Grids from 40rem: `.body-latest .row` `minmax(0,1fr) auto auto`; `.row--measurement` `auto minmax(0,1fr) auto minmax(0,1fr)`. `.row--static` = `.row` without link affordance. The `.stepper*` rules move from `session.css` to `components.css` (pure move). Tracking-list gap rule in `base.css` (see Header). 48 px targets, 8 px apart; light and dark from tokens.

### B1 — Strings (`web/locales/fr.json`, additive)

Typographic apostrophes (’); no-break space before « : » and between a value and its unit. Reused: `action.save`, `action.cancel`, `status.saved`, `form.optional`, `unit.hint.weight` / `percent` / `length`, `metric.body.*`, `provenance.*` (method and confidence labels, `provenance.unknown`), `goal.change_metric` not reused (own key below), `catalog.error.*` (`required`, unit codes, `out_of_range_weight` / `_percent` / `_length` (D-114), `bad_date`, `date_in_future`, `invalid_choice`, `too_long`, `unknown_metric`).

| Key | Text |
|---|---|
| `nav.body` / `body.title` | Corps |
| `body.empty_title` | Aucune mesure. |
| `body.empty_text` | Saisissez votre poids du jour : la tendance et la masse maigre apparaissent après quelques jours de mesures. |
| `body.saved_notice` | Mesure enregistrée : {metric}, {value}. |
| `body.quick.heading` | Poids du jour |
| `body.quick.label` | Poids (kg) |
| `body.hint.weight` | En kg, par ex. 72,5. |
| `body.quick.last` | Dernière mesure : {value} le {date}. |
| `body.quick.today_again` | Poids déjà saisi aujourd’hui : la valeur du jour sera la moyenne des mesures. |
| `body.quick.decrease` / `.increase` | Diminuer de {step} / Augmenter de {step} |
| `body.latest_heading` | Dernières valeurs |
| `body.measured_on` | le {date} |
| `body.trend` | Tendance : {value} |
| `body.trend_later` | Tendance après deux jours de mesures. |
| `body.add` | Ajouter une mesure |
| `body.all_measurements` | Toutes les mesures |
| `body.composition.heading` | Composition |
| `body.composition.lean` / `.fat` | Masse maigre / Masse grasse (kg) |
| `body.composition.basis` | D’après le poids du {weight_date} et la masse grasse du {fat_date}. |
| `body.composition.formula` | Masse maigre = poids × (1 − masse grasse) |
| `body.composition.needs_body_fat` | Ajoutez une mesure de masse grasse pour calculer la masse maigre. |
| `body.composition.needs_weight` | Ajoutez une mesure de poids pour calculer la masse maigre. |
| `body.composition.add_body_fat` | Ajouter la masse grasse |
| `body.coherence.heading` | Cohérence des objectifs |
| `body.coherence.col_measure` | Mesure (visually hidden label of the table's first header cell) |
| `body.coherence.col_now` / `.col_goal` | Maintenant / Objectif |
| `body.coherence.change_loss` | {weight} à perdre, dont {fat} de graisse. |
| `body.coherence.change_other` | Variation visée : poids {weight}, graisse {fat}, masse maigre {lean}. |
| `body.coherence.tag.coherent` / `.flag` / `.info` | Cohérent / À vérifier / À savoir |
| `body.coherence.coherent` | Les deux objectifs sont cohérents : la masse maigre visée reste proche de l’actuelle. |
| `body.coherence.lean_gain_too_fast` | Gain de masse maigre de {gain} d’ici le {date} : {rate} par mois, au-delà du rythme plausible de {plausible} par mois. |
| `body.coherence.lean_gain_needs_time` | Gain de masse maigre de {gain} sans échéance : comptez au moins {months} mois, au rythme plausible de {plausible} par mois. |
| `body.coherence.lean_loss_large` | Perte de masse maigre de {loss} ({now} aujourd’hui, {goal} visés) : cela suppose de perdre du muscle. Revoyez la masse grasse ou le poids visés. |
| `body.coherence.missing_goal` | Il faut un objectif de poids et un objectif de masse grasse pour vérifier leur cohérence. |
| `body.coherence.missing_weight_goal` / `.missing_body_fat_goal` | Il manque un objectif de poids. / Il manque un objectif de masse grasse. |
| `body.coherence.missing_measurement` | Il faut une mesure de poids et une de masse grasse pour vérifier les objectifs. |
| `body.coherence.goals_link` | Voir les objectifs |
| `body.chart.heading` | Évolution |
| `body.chart.reading` / `.trend` | Mesure / Tendance |
| `body.chart.switch` | Mesure affichée |
| `body.chart.span` | {count} jours de mesures, du {first} au {last}. |
| `body.chart.one_point` | Le graphique apparaît à partir de deux jours de mesures. |
| `body.chart.error` | Le graphique n’a pas pu être chargé. Les valeurs sont dans le tableau. |
| `body.chart.table_toggle` | Voir les valeurs en tableau |
| `body.chart.column_date` | Date |
| `body.measurements.title` | Mesures |
| `body.measurements.filter_label` / `.filter_apply` | Mesure / Afficher |
| `body.measurements.more` | Voir plus de mesures |
| `body.measurements.loaded` | {count} mesures de plus affichées. |
| `body.measurements.empty` / `.empty_filtered` | Aucune mesure. / Aucune mesure de ce type. |
| `body.measurements.deleted_notice` | Mesure supprimée. |
| `measurement.new_title` | Nouvelle mesure |
| `measurement.choose_metric` | Que voulez-vous mesurer ? |
| `measurement.edit_title` | Modifier la mesure |
| `measurement.change_metric` | Changer |
| `measurement.metric_fixed` | La mesure ne change pas : supprimez-la pour en saisir une autre. |
| `measurement.value_label` / `.date_label` | Valeur / Date |
| `measurement.details` | Méthode, confiance, note |
| `measurement.method_label` / `.confidence_label` / `.note_label` | Méthode / Confiance / Note |
| `measurement.method_unknown` | Non précisée (also used for the confidence group) |
| `measurement.note_hint` | 200 caractères au plus. |
| `measurement.create` | Enregistrer la mesure |
| `measurement.back` | Retour aux mesures |
| `measurement.delete_heading` | Suppression |
| `measurement.delete` | Supprimer la mesure |
| `measurement.delete_confirm_title` | Supprimer cette mesure ? |
| `measurement.delete_confirm_text` | Elle disparaîtra de la liste, de la tendance et du graphique. La suppression ne peut pas être annulée. |
| `measurement.delete_confirm` | Supprimer |

## N1 — Food reference and portions

Design reasons, wireframes at 360 and 1280 px, states and focus: design note `docs/architecture/2026-12-16-n1-food-reference.md`, « UI design ». Everything here is in roadmap N1 and brief §4.4 / §5: no approval needed. No new dependency, script, colour, token or breakpoint. Foods pages link `catalog.css` then `pages/foods.css` (the new file); only `foods.css` is new.

### N1 — Header (`templates/_nav.html`)

Superseded by « U2 — Header menus ».

The catalog list gains « Aliments » → `/aliments` (`section = "foods"`, `aria-current="page"` on every `/aliments…` page), after « Séances types ». At 360 px the catalog row (302 px of 328) cannot take a fourth link: it wraps to a fourth 48 px row (header 193 px, not sticky; L5 `flex-wrap` rule, deterministic). From 40rem about 806 px: one row at 1280 px; below about 850 px the L2 fallback wraps the nav under the brand. Tab order: skip link, brand, Historique, Progression, Objectifs, Exercices, Variables, Séances types, Aliments, main.

### N1 — Food list and search (`GET /aliments`, `GET /aliments/recherche`, `templates/foods.html`, `food_results.html`)

- Same structure as the exercise list: `.page-head` (h1 « Aliments », primary link-button « Nouvel aliment » → `/aliments/nouveau`), `form[role=search].search` (label « Rechercher un aliment », `input#q type=search name=q`, hint « Nom ou alias, par ex. « lentille » ou « poulet ». », checkbox `archives` « Afficher les archivés »; trigger `input changed delay:200ms`, `search`, `change`, `submit`; slot with `data-message` `error.search_failed`), `div#resultats`.
- No query: personal foods by name in one `ul.rows` (no category groups). With a query: ranked results (CIQUAL foods appear from N2).
- Row `a.row.row--food` (the whole row is the 48 px target): title (name, « Archivé » tag), state (`show.food_state`, « Cru » / « Cuit » / « Tel que vendu », absent when not stated), energy « 116 kcal pour 100 g » (`foods.row_energy`; « inconnu pour 100 g » when null), a `.tag` with the source label when not manual (`provenance.source.*`: « CIQUAL », « Estimation par IA »). Phone: title, then one muted line « Cuit · 116 kcal pour 100 g ». From 40rem: grid title | state | energy (right, tabular).
- States: empty (`.empty`: « Aucun aliment. » + text + the add button), no match (« Aucun aliment ne correspond à « {query} ». », hint, link-button « Nouvel aliment »), results announced in `#annonce` (« Résultats : 2 »), request failure in the slot (D-053). Tab order: « Nouvel aliment », search, checkbox, rows.

### N1 — New food (`GET /aliments/nouveau`, `templates/food_new.html` including `food_form.html`)

h1 « Nouvel aliment », then the form. `POST /aliments` (JSON); success `HX-Redirect: /aliments/{id}`; refusal `200` (D-050).

- `<form id="aliment-formulaire" class="form food-form" hx-post="/aliments" hx-target="this" hx-swap="outerHTML" hx-disabled-elt="#aliment-formulaire button">`, slot first (edit: `hx-patch="/aliments/{id}"`).
- « Nom » `aliment-nom` (`name="name"`, `maxlength="160"`, `autocomplete="off"`, `autocapitalize="sentences"`, `required`; `autofocus` on create), hint « Par ex. « Lentilles vertes, cuites ». ».
- « État » `fieldset.choices.choices--row#aliment-etat`, radios `name="state"` ids `aliment-etat-raw` / `-cooked` / `-as_sold`, none checked on create, first `required`.
- `fieldset.food-nutrients` legend « Valeurs pour 100 g », `aria-describedby="aliment-valeurs-aide"`: `<p id="aliment-valeurs-aide" class="field__hint">` with `food.nutrients_hint` then `food.unknown_hint`. Rows (`div.nutrient`, `div.nutrient--sub` for the two sub-lines) in `metrics.NUTRIENTS` order, each `label.field__label` + `input.input#aliment-nutriment-{key}` `name="{key}"` (the JSON key is the nutrient key), `type="text"`, `autocomplete="off"`, `spellcheck="false"`, `maxlength="9"`, `inputmode="numeric"` for energy (whole kcal) and `decimal` for the seven others, `enterkeyhint="next"` (last: `done`); only energy `required`. The error sits under its row (`field_error`).
- « Confiance dans ces valeurs » + `optional()`, `fieldset.choices.choices--row#aliment-confiance`, radios `name="confidence"` ids `aliment-confiance-low|medium|high|none` (`none` value `""`, « Non précisée », checked when empty).
- Edit only: muted `food.source_fixed` (« Origine : Saisi à la main. Elle ne change pas quand vous corrigez les valeurs. »).
- Actions: create primary « Créer l’aliment » and « Annuler » → `/aliments`; edit primary « Enregistrer ». Saved (edit): slot « Modifications enregistrées. », `#annonce`, focus on « Enregistrer » (`aliment-enregistrer`, `autofocus` on the saved response).
- Refused: message under the field, `aria-invalid`, first invalid field `autofocus`, every typed text kept. Error id map: `name` → `aliment-nom`, `state` → `aliment-etat-raw`, nutrient → `aliment-nutriment-{key}`, `confidence` → `aliment-confiance-low`. `part_exceeds_total` is shown under the part. The spellings « 0,5 », « 0.5 », « ,5 », « 12 » are accepted (D-055).
- Tab order: name, state (one stop), the eight inputs, confidence (one stop), primary, « Annuler ».

### N1 — Food detail (`GET /aliments/{id}`, `templates/food.html`)

Order in the DOM and on screen, one column of at most `--text-max`: h1 (name) with `<span id="aliment-etat">` holding the « Archivé » tag; muted line « Cuit · Saisi à la main · Confiance moyenne » (`show.food_state`, `show.provenance`; « origine inconnue » when null) and, for CIQUAL, « Code CIQUAL : {code} »; « Pour 100 g »; « Portions »; « Alias »; « Modifier l’aliment »; « Archivage ».

- **Values** (`section`, h2 « Pour 100 g »): `table.data-table.food-values` with a visually hidden `<caption>` « Valeurs nutritionnelles pour 100 g », no `thead` (the h2 is the visible caption, no repeated « Pour 100 g »), eight `tbody` rows in `NUTRIENTS` order: `th scope="row"` (`nutrient.<key>`; the two sub-lines indented), `td.num` `show.nutrient(key, value)` (« 116 kcal », « 8,9 g », or muted « inconnu »). An unknown value is never shown as 0.
- **Portions** (`food_portions.html`, `section#aliment-portions[data-request-scope]`, slot first): h2, intro « Vos mesures habituelles, pour saisir sans peser. », `ul.fields` of `li.field-row#portion-{id}` (name, muted line « 200 g · 232 kcal », or « 200 g · énergie inconnue »; `.actions--inline`: `details.field-row__edit` with `summary.button#portion-{id}-modifier` « Modifier » + hidden label and a form `hx-patch="/aliments/{id}/portions/{pid}"` with « Portion » and « Poids (g) » and « Enregistrer »; button « Retirer » `hx-delete`, `aria-label` « Retirer la portion {label} », no confirmation: soft delete, easy to recreate). Empty: muted « Aucune portion. » + « Ajoutez par ex. « un bol », 200 g. ». Add form (`#portion-formulaire`, `hx-post="/aliments/{id}/portions"`, `hx-target="#aliment-portions"`, `hx-swap="outerHTML"`): « Portion » (`#portion-nouvelle`, `name="label"`, `maxlength="40"`, hint « Par ex. « un bol » ou « une cuillère à soupe ». ») and « Poids (g) » (`#portion-grammes`, `name="grams"`, `inputmode="numeric"`, hint `unit.hint.grams`), button « Ajouter ». Phone: stacked; from 40rem one line.
- Focus and announcements: added → `autofocus` on `#portion-nouvelle` (emptied), « Portion ajoutée : un bol, 200 g. »; edited → `autofocus` on `portion-{id}-modifier`, `<details>` closed, « Portion modifiée : un bol. »; removed → `autofocus` on `#portion-nouvelle`, « Portion retirée : un bol. »; refused → the row `<details open>` or the add form, first invalid field focused.
- **Alias** (`food_aliases.html`, `section#aliment-alias`): copy of the exercise alias block with `/aliments/{id}/alias`, intro « Autres noms pour la recherche. », hint « Par ex. « lentilles » ou « pdt ». », empty « Aucun alias. », « Alias ajouté : {alias}. » (focus the emptied input) and « Alias retiré : {alias}. ».
- **Modifier l’aliment** (editable food only): `<details class="food-edit" id="aliment-modifier">`, `<summary class="button">` « Modifier l’aliment », the form of N1 — New food in edit mode prefilled; `open` after a refusal or a save. CIQUAL food: no `<details>`, muted `food.ciqual_note`. Archived food: muted `food.archived_notice`; no form, and no add, edit or remove control in Portions and Alias (the lists stay readable).
- **Archivage** (`food_archive.html`, `section#aliment-archivage`, exercise pattern): active → « Un aliment archivé disparaît de la recherche ; ses entrées passées restent lisibles. » + secondary « Archiver » (`hx-post …/archive`); archived → « Aliment archivé : il n’apparaît plus dans la recherche. Ses entrées passées restent lisibles. » + primary « Restaurer » (`hx-delete …/archive`). Updates `#aliment-etat` out of band, `autofocus` on the new button, announces « Aliment archivé. » / « Aliment restauré. ». No confirmation (reversible).
- States: loaded, archived, CIQUAL, all nutrients unknown, no portion, no alias, unknown or foreign id (404 page), each action's failure in its scope slot (D-053).

### N1 — Style (`static/css/pages/foods.css`, new)

Tokens only. `.row--food` (grid from 40rem `minmax(0, 1fr) auto auto`, `column-gap: var(--space-4)`, `align-items: baseline`; `.food__energy` right-aligned, tabular); `.food-values` (`max-width: var(--text-max)`, sub-line `th` padded `--space-4`, `.food-unknown` in `--color-muted`); `.food-form`, `.portions`, `.food-edit` max width `--text-max`; `.food-nutrients` (fieldset reset; `.nutrient` grid `minmax(0, 1fr) 8rem` with `align-items: center`, `.nutrient--sub` padded `--space-4` with a 2 px `--color-divider` left border; labels wrap, inputs `min-width: 0`); `.food-edit > summary` reuses `.button`. Everything else reuses `.field`, `.choices`, `.rows`, `.row`, `.tag`, `.empty`, `.actions`, `.data-table`, `.field-row`, `.aliases`, `.alias-form`, `.form-status`. Light and dark by tokens; checked at 360 and 1280 px, targets ≥ 48 px, no horizontal scroll, no inline script or style.

### N1 — Strings (`web/locales/fr.json`)

Additive. Reused: `action.add`, `action.cancel`, `action.save`, `action.edit`, `action.remove`, `action.archive`, `action.restore`, `status.saved`, `form.optional`, `tag.archived_m`, `error.search_failed`, `provenance.*`, `catalog.error.required`, `too_long`, `invalid_choice`, `must_be_positive`, `not_a_number`, `too_many_decimals`.

| Key | Text |
|---|---|
| `nav.foods` | Aliments |
| `foods.title` | Aliments |
| `foods.new` | Nouvel aliment |
| `foods.search_label` | Rechercher un aliment |
| `foods.search_hint` | Nom ou alias, par ex. « lentille » ou « poulet ». |
| `foods.show_archived` | Afficher les archivés |
| `foods.results` | Résultats : {count} |
| `foods.no_match` | Aucun aliment ne correspond à « {query} ». |
| `foods.no_match_hint` | Essayez un autre mot ou un alias, ou créez cet aliment. |
| `foods.empty_title` | Aucun aliment. |
| `foods.empty_text` | Créez votre premier aliment avec « Nouvel aliment » : ses valeurs pour 100 g, puis vos portions. |
| `foods.row_energy` | {energy} pour 100 g |
| `food.new_title` | Nouvel aliment |
| `food.name_label` | Nom |
| `food.name_hint` | Par ex. « Lentilles vertes, cuites ». |
| `food.state_legend` | État |
| `food.state.raw` / `.cooked` / `.as_sold` | Cru / Cuit / Tel que vendu |
| `food.nutrients_legend` | Valeurs pour 100 g |
| `food.nutrients_hint` | Énergie en kcal (nombre entier), le reste en g, par ex. 12,5 ou 0,01. L’énergie est obligatoire. |
| `food.unknown_hint` | Laisser vide si inconnu (≠ 0) |
| `food.label_kcal` | {nutrient} (kcal) |
| `food.label_g` | {nutrient} (g) |
| `food.confidence_legend` | Confiance dans ces valeurs |
| `food.confidence_none` | Non précisée |
| `food.source_fixed` | Origine : {source}. Elle ne change pas quand vous corrigez les valeurs. |
| `food.create` | Créer l’aliment |
| `food.edit_heading` | Modifier l’aliment |
| `food.ciqual_note` | Valeurs CIQUAL en lecture seule. Vos alias et vos portions restent modifiables. |
| `food.archived_notice` | Aliment archivé : restaurez-le pour le modifier. |
| `food.ciqual_code` | Code CIQUAL : {code} |
| `food.values_heading` | Pour 100 g |
| `food.values_caption` | Valeurs nutritionnelles pour 100 g |
| `nutrient.energy` / `.protein` / `.carbohydrate` / `.sugars` / `.fat` / `.saturated_fat` / `.fibre` / `.salt` | Énergie / Protéines / Glucides / dont sucres / Lipides / dont acides gras saturés / Fibres / Sel |
| `nutrient.unknown` | inconnu |
| `food.section_portions` | Portions |
| `food.portions_intro` | Vos mesures habituelles, pour saisir sans peser. |
| `food.no_portion` | Aucune portion. |
| `food.no_portion_hint` | Ajoutez par ex. « un bol », 200 g. |
| `food.portion_line` | {grams} · {energy} |
| `food.portion_energy_unknown` | énergie inconnue |
| `food.portion_label` | Portion |
| `food.portion_label_hint` | Par ex. « un bol » ou « une cuillère à soupe ». |
| `food.portion_grams_label` | Poids (g) |
| `unit.hint.grams` | En g, nombre entier, par ex. 200. |
| `food.portion_remove` | Retirer la portion {label} |
| `food.portion_added` | Portion ajoutée : {label}, {grams}. |
| `food.portion_saved` | Portion modifiée : {label}. |
| `food.portion_removed` | Portion retirée : {label}. |
| `food.section_aliases` | Alias |
| `food.aliases_intro` | Autres noms pour la recherche. |
| `food.no_alias` | Aucun alias. |
| `food.alias_label` | Nouvel alias |
| `food.alias_hint` | Par ex. « lentilles » ou « pdt ». |
| `food.alias_remove` | Retirer l’alias {alias} |
| `food.alias_added` | Alias ajouté : {alias}. |
| `food.alias_removed` | Alias retiré : {alias}. |
| `food.section_archive` | Archivage |
| `food.archive_text` | Un aliment archivé disparaît de la recherche ; ses entrées passées restent lisibles. |
| `food.archived_text` | Aliment archivé : il n’apparaît plus dans la recherche. Ses entrées passées restent lisibles. |
| `food.archived_announce` / `food.restored_announce` | Aliment archivé. / Aliment restauré. |
| `catalog.error.food_name_taken` | Vous avez déjà un aliment de ce nom. |
| `catalog.error.food_read_only` | Un aliment CIQUAL ne se modifie pas. |
| `catalog.error.food_archived` | Aliment archivé : restaurez-le d’abord. |
| `catalog.error.energy_too_high` | L’énergie ne peut pas dépasser 900 kcal pour 100 g. |
| `catalog.error.nutrient_above_100g` | Pas plus de 100 g pour 100 g. |
| `catalog.error.part_exceeds_total.sugars` | Les sucres ne peuvent pas dépasser les glucides. |
| `catalog.error.part_exceeds_total.saturated_fat` | Les acides gras saturés ne peuvent pas dépasser les lipides. |
| `catalog.error.portion_taken` | Cette portion existe déjà. |
| `catalog.error.portion_too_large` | Une portion ne dépasse pas 5 000 g. |
| `catalog.error.too_many_decimals.energy` | Nombre entier de kcal attendu, par ex. 116. |
| `catalog.error.too_many_decimals.grams` | Nombre entier de grammes attendu, par ex. 200. |
| `catalog.error.not_a_number.grams` | Nombre entier de grammes attendu, par ex. 200. |

`part_exceeds_total` has one key per part (`.sugars`, `.saturated_fat`, a per-field override of `forms.form_errors`), no parameter. Existing strings to reword neutrally, because foods share the code: `catalog.error.alias_taken` « Cet alias existe déjà. », `catalog.error.alias_is_name` « L’alias est identique au nom. ». A nutrient value typed with more than three decimals reuses `too_many_decimals` (`unit.hint.decimal` is not used here: the form hint already states the format).

## N2 — CIQUAL import: personal copy and attribution

Design reasons and wireframes: design note `docs/architecture/2026-12-16-n2-ciqual-import.md`, « UI design ». Roadmap N2, D-088, D-134, D-135: no approval needed. No new dependency, script, colour, token or breakpoint; only a few rules in `pages/foods.css`. The import itself is a CLI command: no screen.

### N2 — CIQUAL food page (`templates/food_edit.html`, `food_values.html`)

- `section#aliment-edition`, CIQUAL (not archived) branch: muted `food.ciqual_note`, muted `food.copy_hint`, then `a.button#aliment-copier` « Créer ma version » → `GET /aliments/{id}/copie`. Same place as « Modifier l’aliment » on a personal food. Archived: unchanged (`food.archived_notice`, no link).
- Attribution: `p.muted.food-attribution` at the end of `section#aliment-valeurs` when the source is `ciqual` or the food is a copy: `food.ciqual_attribution` (`{date}` = `show.local_date(release)`) or `food.ciqual_attribution_undated`. Text only, no link.

### N2 — Copy page (`GET /aliments/{id}/copie`, `templates/food_copy.html`; `POST` same path)

- h1 `food.copy_title`, muted `food.copy_intro`, `food_form.html` with `copy_of` (post to `/aliments/{id}/copie`, primary « Créer ma version », « Annuler » → `/aliments/{id}`), the attribution after the form. Prefilled from the CIQUAL food: name as published, nutrients (unknown = empty), state none selected, confidence « Non précisée ». Autofocus « Nom »; first invalid field after a refusal.
- Success `204` + `HX-Redirect: /aliments/{copy_id}`. Refusal `200` with the N1 messages (`too_long` for a CIQUAL name over 160 characters, `required` for state and unknown energy, `food_name_taken`). Failure: D-053 slot. 404 for a personal, archived or foreign food.
- Tab order: name, state, eight inputs, confidence, « Créer ma version », « Annuler ».

### N2 — A copy's page (`templates/food_meta.html`)

When `copied_from_id` is set: second muted line `p#aliment-origine`: « Copie de » + link to the original (`min-height: var(--target-min)`), after the source line (which stays « Saisi à la main »). The attribution closes the values section. The copy is a personal food: editable, same page as N1.

### N2 — Strings (additive)

| Key | Text |
|---|---|
| `food.copy_action` | Créer ma version |
| `food.copy_hint` | Pour corriger ces valeurs, créez votre version : l’original reste inchangé, ses portions sont copiées, pas ses alias. |
| `food.copy_title` | Copie de {name} |
| `food.copy_intro` | Corrigez les valeurs, choisissez l’état, puis enregistrez : l’aliment CIQUAL reste tel que publié. |
| `food.copied_from` | Copie de |
| `food.ciqual_attribution` | Source : table de composition nutritionnelle Ciqual de l’Anses, version du {date}. Licence Ouverte / Etalab 2.0. |
| `food.ciqual_attribution_undated` | Source : table de composition nutritionnelle Ciqual de l’Anses. Licence Ouverte / Etalab 2.0. |
| `catalog.error.food_not_ciqual` | Seul un aliment CIQUAL peut être copié. |

### N2 — Style (`foods.css`)

`.food-attribution` max width `--text-max`; `.food-origin a` inline-flex, `min-height: var(--target-min)`; `.page-head h1` `overflow-wrap: anywhere` on foods pages. Checked at 360 and 1280 px, light and dark, with the 191-character CIQUAL name; targets ≥ 48 px.

## A1 — Text meal parsing (`/repas-texte`)

Design reasons, wireframes at 360 and 1280 px, states, focus: design note `docs/architecture/2026-12-16-a1-text-meal-parsing.md`, « UI design ». In brief §6 / §7: no approval needed. No new dependency, script, colour, token or breakpoint; new file `pages/meal_text.css`. Every route is 404 without aiport settings (`app.state.llm` None), and the entry links are not rendered.

### A1 — Entry points (`food_log_add.html`, `food_log_day.html`)

- Meal add panel: secondary link-button « Décrire en texte » beside « Fermer » (`aria-label` « Décrire en texte : {meal} »), to `/repas-texte?date=&repas=`.
- Day view: one secondary link-button « Décrire un repas en texte » between the day nav and the totals, to `/repas-texte?date=`. Neither on a future day. No header item.

### A1 — Capture (`GET /repas-texte`, `POST /repas-texte`; `meal_text.html`, `meal_text_recent.html`)

- h1 « Décrire un repas », intro, form `#texte-formulaire` (slot first): textarea « Ce que vous avez mangé » (`maxlength` 2000, `required`, autofocus, hint with an example), « Date » (`<input type="date">`, default today or `date`), « Repas » (four chips, preselected from `repas` or the local time), primary « Analyser le texte ». Long timeout on the request, `hx-disabled-elt` on button and textarea.
- Loading: text « Analyse en cours. Cela peut prendre jusqu’à une minute. » shown by CSS under `.htmx-request`; the text stays in the field. Success redirects to the draft page whatever the outcome. Refusals: `text_required`, `text_too_long` under the textarea; date errors under the date; request failure: « Non enregistré, réessayer », text kept.
- « Textes récents »: `ul.rows` of links to the draft page: « 16 déc. · Déjeuner », status tag (« En cours », « À valider », « Échec », « Ajouté »), the first 80 characters, « 2 éléments ». Empty: « Aucun texte pour l’instant. ».

### A1 — Draft (`GET /repas-texte/{id}` parsed; `meal_text_draft.html`, `meal_text_row.html`, `meal_text_results.html`, `meal_text_estimate.html`)

- Page: h1 « Vérifier le repas »; day and meal with `<details>` « Changer le jour ou le repas » (date, meal select); « Votre texte »; one form wrapping the rows and the commit bar.
- One `fieldset.draft-row` per item, the legend « Vous avez écrit : « … » ». State tag by text: « Reconnu », « À vérifier », « À compléter », plus the reasons in words; `check` and `unresolved` also carry a 4 px left border. Food name with « Recette », « Estimé par l’IA » and « Confiance moyenne / faible » tags; include checkbox « Ajouter cette ligne » (checked unless unresolved, where it is disabled); portion chips and grams stepper (step 10) or servings stepper (step 0,5), as N3; kcal right. Every change is a `GET` re-render of the row plus the total out of band; nothing is written before the commit.
- « Changer d’aliment » (`<details>`): « Autres propositions » (up to three, one tap), search field, results with portion chips. Unresolved rows: « Choisir un aliment ».
- Dish not in the reference: its parts as nested rows with « Quantités estimées par l’IA, à vérifier. »; choosing a food for the dish replaces them.
- « Retenir pour la prochaine fois » (checked by default; only on a corrected row) with one line per correction saying what is stored (alias, portion, portion rewritten; « Les entrées passées ne changent pas. » on a rewrite).
- « Estimer avec l’IA » (unresolved rows only, POST, long timeout, « Estimation en cours. »): opens the N1 food form prefilled with the notice « Valeurs estimées par l’IA, approximatives : confiance faible. Vérifiez-les avant d’enregistrer. », « Enregistrer l’aliment » / « Annuler ». Saved: the row resolves to the new food, `check`.
- Commit bar: « Total des lignes ajoutées » and primary « Ajouter au journal » (sticky at the bottom on the phone). Success: redirect to `/nutrition/{date}#repas-{meal}`. Refusal: the draft re-rendered `200`, message on the row, picks kept.
- « Supprimer ce texte »: L2 in-place confirmation « Supprimer ce texte ? Les aliments déjà ajoutés restent dans le journal. ».

### A1 — Failed, pending, empty, committed

- `failed`: h1 « L’analyse a échoué », alert with the sentence for the stored code (`ai_input.error.*`), the kept text, primary « Réessayer », « Écrire un autre texte », « Supprimer ce texte ».
- `pending`: h1 « Analyse non terminée », « Le résultat n’est pas encore arrivé. Rechargez la page dans un instant ou réessayez. », same actions. No polling.
- Parsed with no item: « Aucun aliment repéré dans ce texte. », « Réessayer », « Écrire un autre texte ».
- `committed`: h1 « Repas ajouté », summary line (the entries written, on the committed day and meal, D-169), the text, link « Voir la journée » to that day; read-only.

### A1 — Style (`pages/meal_text.css`)

`.draft-row` (`--check`, `--unresolved`), `.draft-row__change`, `.draft-row__dish`, `.commit-bar` (sticky below 64rem), `.loading`, `.row--raw`, `.when`; otherwise N3 / N1 classes. Checked at 360 and 1280 px, light and dark, targets ≥ 48 px, no horizontal scroll.

### A1 — Strings (`web/locales/fr.json`, additive)

Reused: `action.retry`, `action.cancel`, `error.not_saved`, `food_log.date_label`, `food_log.meal_label`, `food_log.search_label`, `food_log.search_hint`, `food_log.no_match`, `food_log.new_food`, `food_log.grams_label`, `food_log.servings_label`, `food_log.portion_legend`, `food_log.by_weight`, `food_log.more`, `food_log.less`, `food_log.partial`, `food_log.tag_recipe`, `meal.*`, `provenance.confidence.*`, `catalog.error.date_in_future`, `catalog.error.bad_date`, `nutrient.*`.

| Key | Text |
|---|---|
| `meal_text.title` | Décrire un repas |
| `meal_text.intro` | Écrivez ce que vous avez mangé, comme vous le diriez. Vous vérifiez avant que rien ne soit ajouté. |
| `meal_text.entry_day` | Décrire un repas en texte |
| `meal_text.entry_panel` | Décrire en texte |
| `meal_text.entry_panel_aria` | Décrire en texte : {meal} |
| `meal_text.text_label` | Ce que vous avez mangé |
| `meal_text.text_hint` | Par ex. « une assiette de pâtes bolognaise et un yaourt ». Jusqu’à 2 000 caractères. |
| `meal_text.submit` | Analyser le texte |
| `ai_input.loading` | Analyse en cours. Cela peut prendre jusqu’à une minute. |
| `meal_text.recent_heading` | Textes récents |
| `meal_text.recent_empty` | Aucun texte pour l’instant. |
| `meal_text.recent_line` | {date} · {meal} |
| `meal_text.items_count.one` / `.other` | {count} élément / {count} éléments |
| `meal_text.status.pending` / `.parsed` / `.failed` / `.committed` | En cours / À valider / Échec / Ajouté |
| `meal_text.draft_title` | Vérifier le repas |
| `meal_text.when` | {date} · {meal} |
| `meal_text.change_when` | Changer le jour ou le repas |
| `meal_text.your_text` | Votre texte |
| `meal_text.draft_intro` | Vérifiez chaque ligne. Les lignes marquées demandent votre attention. |
| `meal_text.said` | Vous avez écrit : « {text} » |
| `meal_text.state.ok` / `.check` / `.unresolved` | Reconnu / À vérifier / À compléter |
| `meal_text.reason.food_medium` | Plusieurs aliments possibles. |
| `meal_text.reason.food_low` | Aliment proposé avec peu de certitude. |
| `meal_text.reason.quantity_low` | Quantité estimée à partir du texte. |
| `meal_text.reason.no_food` | Aucun aliment trouvé dans votre référence. |
| `meal_text.reason.no_quantity` | Quantité à indiquer. |
| `meal_text.include` | Ajouter cette ligne |
| `meal_text.include_label` | Ajouter « {name} » au journal |
| `meal_text.change_food` | Changer d’aliment |
| `meal_text.change_food_aria` | Changer l’aliment de « {name} » |
| `meal_text.choose_food` | Choisir un aliment |
| `meal_text.alternatives` | Autres propositions |
| `meal_text.pick_aria` | Choisir {food} pour « {name} » |
| `meal_text.dish_unknown` | Ce plat n’est pas dans votre référence : ses ingrédients sont proposés ligne par ligne. |
| `meal_text.parts_hint` | Quantités estimées par l’IA, à vérifier. |
| `meal_text.remember` | Retenir pour la prochaine fois |
| `meal_text.remember_alias` | « {alias} » désignera {food}. |
| `meal_text.remember_portion` | « {label} » vaudra {grams} pour {food}. |
| `meal_text.remember_portion_rewrite` | « {label} » passera de {old} à {new} pour {food}. |
| `meal_text.remember_past` | Les entrées passées ne changent pas. |
| `meal_text.estimate_button` | Estimer avec l’IA |
| `meal_text.estimate_hint` | Dernier recours : l’IA estime les valeurs d’un aliment absent de votre référence. |
| `meal_text.estimate_loading` | Estimation en cours. |
| `meal_text.estimate_warning` | Valeurs estimées par l’IA, approximatives : confiance faible. Vérifiez-les avant d’enregistrer. |
| `meal_text.estimate_save` | Enregistrer l’aliment |
| `meal_text.estimate_tag` | Estimé par l’IA |
| `meal_text.food_created` | Aliment créé : {food}. |
| `meal_text.total` | Total des lignes ajoutées |
| `meal_text.commit` | Ajouter au journal |
| `meal_text.discard` | Supprimer ce texte |
| `meal_text.discard_confirm` | Supprimer ce texte ? Les aliments déjà ajoutés restent dans le journal. |
| `meal_text.discard_yes` | Supprimer le texte |
| `meal_text.another` | Écrire un autre texte |
| `meal_text.empty_result` | Aucun aliment repéré dans ce texte. |
| `ai_input.failed_title` | L’analyse a échoué |
| `ai_input.pending_title` | Analyse non terminée |
| `ai_input.pending_text` | Le résultat n’est pas encore arrivé. Rechargez la page dans un instant ou réessayez. |
| `meal_text.committed_title` | Repas ajouté |
| `meal_text.committed_text` | {count} éléments ajoutés le {date}, {meal}. |
| `meal_text.view_day` | Voir la journée |
| `ai_input.error.ai_unreachable` | Le serveur d’IA est injoignable. Vérifiez qu’il est démarré. |
| `ai_input.error.ai_timeout` | Le serveur d’IA a mis trop de temps à répondre. |
| `ai_input.error.ai_auth` | La clé du serveur d’IA est refusée. Vérifiez le réglage. |
| `ai_input.error.ai_config` | Le modèle d’IA configuré n’est pas disponible. Vérifiez le réglage. |
| `ai_input.error.ai_busy` | Le serveur d’IA est surchargé. Réessayez dans un instant. |
| `ai_input.error.ai_unavailable` | Le fournisseur d’IA est indisponible. Réessayez plus tard. |
| `ai_input.error.ai_refused` | Le serveur d’IA a refusé ce texte. |
| `ai_input.error.ai_failed` | Le serveur d’IA a répondu de façon inattendue. |
| `ai_input.error.invalid_answer` | La réponse de l’IA était illisible. Réessayez. |
| `catalog.error.text_required` | Écrivez ce que vous avez mangé. |
| `catalog.error.text_too_long` | Le texte ne dépasse pas 2 000 caractères. |
| `catalog.error.raw_input_committed` | Ce texte est déjà ajouté au journal. |
| `catalog.error.raw_input_not_parsed` | Ce texte n’est pas encore analysé. |
| `catalog.error.dish_and_parts` | Un plat et ses ingrédients ne s’ajoutent pas ensemble. |
| `catalog.error.nothing_to_commit` | Rien à ajouter : choisissez au moins une ligne. |
## N4 — Nutrition plans and exclusions

Design reasons, wireframes at 360 and 1280 px, states, focus: design note `docs/architecture/2026-12-16-n4-nutrition-plans.md`, « UI design ». In roadmap N4 and brief §4.4 / §4.6: no approval needed. No new dependency, script, colour, token or breakpoint; new file `pages/plans.css`, additions to `pages/food_log.css`. No header link: `/plans` is reached from the day view panel and « Objectifs », `/exclusions` from `/plans` and the day view.

### N4 — Day view plan panel (`food_log_plan.html`, `section.panel#jour-plan`, appended by `day_panels`, out of band after every write)

- With a plan: `h2` « Plan du jour », the plan title as a link to `/plans/{id}`, then one `li.plan-row[data-state]` per judged nutrient: label, « eaten / target » (« 1640 / 2200 kcal »; caps « 58 / ≤ 50 g », minimum « 12 / ≥ 30 g »), and a state line: « Restant : 560 kcal », « Dépassé de 120 kcal », « Sous le plafond : 12 g », « Plafond dépassé : 8 g », « Manque : 10 g », « Minimum atteint ». « partiel » is appended when the value is partial.
- Not colour only: `over_cap` has a `⚠` glyph (`aria-hidden`), semibold text and a 4 px `--color-danger` left border; `exceeded` of a target stays neutral (D-152); `below_minimum` is neutral.
- Energy, protein, carbohydrate, fat are shown; sugars, saturated fat, fibre, salt sit in `<details>` « Autres nutriments », open by default when a cap is exceeded.
- Footer links « Gérer les plans » and « Aliments exclus ». No plan: « Aucun plan pour ce jour. » and « Définir un plan » (`/plans/nouveau?debut={date}`). A past or future day shows the plan covering it, titled by its period.

### N4 — Exclusion warnings (`food_log_meal.html`, `food_log_results.html`, `food_log_entry_form.html`)

- Tag after the name: « Refusé » (`tag--warn`: 1 px `--color-danger` border) or « À limiter » (plain `.tag`); « contient : {ingrédient} » in the muted line when matched through an ingredient.
- Results: the tag shows before logging; chips still log in one tap (never blocking); chip `aria-label` gains « . Aliment refusé » / « . Aliment à limiter ».
- Quantity form: `p.warning[role=note]` under the `h3`: « Aliment refusé. Vous pouvez l’ajouter quand même. » / « Aliment à limiter. », and the link « Voir les exclusions ».
- After a log: `#annonce` gets « Attention : aliment refusé. » / « Attention : aliment à limiter. » appended; the write and its status are unchanged.

### N4 — Plans (`GET /plans`, `GET /plans/nouveau`, `GET` / `PATCH /plans/{id}`, delete; `plans.html`, `plan_new.html`, `plan.html`, `plan_form.html`)

- List: sections « En cours », « À venir », « Passés » (empty ones omitted); `a.row.row--plan` with title (name, else period), period, energy; primary « Nouveau plan »; link « Aliments exclus »; empty state; `?supprime=1` notice.
- Form: « Nom » (optional, 60), « Début » (`type="date"`, required), « Fin » (`type="date"`, optional); fieldset « Cibles par jour » with eight decimal fields in `NUTRIENTS` order, hint = role (« Cible », « Plafond : à ne pas dépasser », « Minimum : à atteindre »); only energy is required. Successor note « Le plan en cours (depuis le …) se terminera le …. » when the new plan would close one. `plan_overlap` under « Début », `end_before_start` under « Fin », range errors under the target; success redirects to `/plans/{id}`; edit saved: « Modifications enregistrées. ». The edit page warns that past days are re-judged.
- Delete: `confirm_delete.html` pattern, soft, `HX-Redirect: /plans?supprime=1`. Ending a plan is setting « Fin », not a button.
- Two columns for the targets from 40rem; one column on the phone.

### N4 — Exclusions (`GET /exclusions`, `GET /exclusions/recherche`, `POST` / `PATCH` / `DELETE`; `exclusions.html`, `exclusions_list.html`, `exclusion_results.html`)

- Lists « Refusés » then « À limiter »; a row: food (tags « Archivé(e) », « Recette ») or « mot : porc », a kind `<select>` (hidden label, `hx-patch` on change, 48 px) and « Retirer » (no confirmation, reversible).
- Add by food: search; each result has « Refuser » and « À limiter » submit buttons (48 px): one tap. Add by word: « Mot », « Type » chips (« Refusé » default), « Ajouter le mot ». Refusals under the field.
- Focus: after a removal the list `h2`; after a kind change the same select; announcements below.

### N4 — Goals page (`goals.html`, `goal_new.html`)

- « Nutrition » family: the plan active today as a row (title, period, targets text, tag « En cours »), or « Aucun plan en cours. » and « Définir un plan »; link « Tous les plans ». Legacy nutrition goals follow. Chooser: « Définir un plan nutritionnel » instead of the nutrition metric rows.

### N4 — Style (`pages/plans.css`, `pages/food_log.css`; tokens only)

`.plan-rows`, `.plan-row` (grid label | value, tabular right), `.plan-row__state`, `.plan-row[data-state="over_cap"]`, `.tag--warn`, `.warning`, `.row--plan` (grid from 40rem), `.plan-targets` (two columns from 40rem), `.plan-today`. Checked at 360 and 1280 px, light and dark: no horizontal scroll, targets ≥ 48 px, focus ring visible.

### N4 — Strings (`web/locales/fr.json`, additive)

Reused: `action.save`, `action.cancel`, `action.remove`, `action.add`, `status.saved`, `form.optional`, `tag.archived_m`, `tag.archived_f`, `food_log.tag_recipe`, `food_log.more_nutrients`, `nutrient.*`, `goals.family.nutrition`.

| Key | Text |
|---|---|
| `plan.panel_heading` | Plan du jour |
| `plan.none_day` | Aucun plan pour ce jour. |
| `plan.define` | Définir un plan |
| `plan.manage` | Gérer les plans |
| `plan.exclusions_link` | Aliments exclus |
| `judgement.remaining` | Restant : {amount} |
| `judgement.exceeded` | Dépassé de {amount} |
| `judgement.under_cap` | Sous le plafond : {amount} |
| `judgement.over_cap` | Plafond dépassé : {amount} |
| `judgement.below_minimum` | Manque : {amount} |
| `judgement.minimum_met` | Minimum atteint |
| `plan.target_cap` / `plan.target_minimum` | ≤ {value} / ≥ {value} |
| `plan.period_between` | du {start} au {end} |
| `plan.period_since` | depuis le {start} |
| `plan.current_tag` | En cours |
| `plans.title` | Plans |
| `plans.new` | Nouveau plan |
| `plans.current` / `plans.upcoming` / `plans.past` | En cours / À venir / Passés |
| `plans.empty_title` | Aucun plan. |
| `plans.empty_text` | Un plan fixe vos cibles par jour : énergie, protéines, plafonds de sucres et de sel, minimum de fibres. |
| `plans.all` | Tous les plans |
| `plans.deleted_notice` | Plan supprimé. |
| `plan.new_title` | Nouveau plan |
| `plan.name` / `plan.name_hint` | Nom / Facultatif. Sans nom, la période sert de titre. |
| `plan.start` / `plan.end` | Début / Fin |
| `plan.start_hint` | Un plan en cours sans date de fin se termine la veille du nouveau. |
| `plan.end_hint` | Laissez vide pour un plan sans fin. |
| `plan.closes_note` | Le plan en cours (depuis le {start}) se terminera le {end}. |
| `plan.targets_legend` | Cibles par jour |
| `plan.role.target` / `.cap` / `.minimum` | Cible / Plafond : à ne pas dépasser / Minimum : à atteindre |
| `plan.create` | Créer le plan |
| `plan.edit_note` | Modifier ce plan change le jugement des jours déjà passés. Pour changer les cibles à partir d’une date, créez un plan qui commence ce jour-là. |
| `plan.delete` | Supprimer le plan |
| `plan.delete_confirm` | Supprimer le plan {title} ? Les journées passées ne seront plus jugées. Les aliments saisis restent. |
| `exclusion_kind.refused` / `.limited` | Refusé / À limiter |
| `exclusion.tag_via` | contient : {name} |
| `exclusion.warning.refused` | Aliment refusé. Vous pouvez l’ajouter quand même. |
| `exclusion.warning.limited` | Aliment à limiter. |
| `exclusion.see` | Voir les exclusions |
| `food_log.chip_excluded.refused` / `.limited` | Aliment refusé. / Aliment à limiter. |
| `food_log.entry_excluded.refused` / `.limited` | aliment refusé / aliment à limiter |
| `food_log.added_excluded.refused` / `.limited` | Attention : aliment refusé. / Attention : aliment à limiter. |
| `exclusions.title` | Aliments exclus |
| `exclusions.intro` | Un aliment refusé ou à limiter affiche un avertissement dans le journal. Il n’est jamais bloqué. |
| `exclusions.refused_heading` / `exclusions.limited_heading` | Refusés / À limiter |
| `exclusions.none` | Aucun. |
| `exclusions.empty_title` | Aucune exclusion. |
| `exclusions.term_label` | mot : {term} |
| `exclusions.kind_label` | Type de {target} |
| `exclusions.remove_aria` | Retirer l’exclusion {target} |
| `exclusions.add_heading` | Ajouter une exclusion |
| `exclusions.search` / `exclusions.search_hint` | Rechercher un aliment ou une recette / Nom ou alias, par ex. « lardons ». |
| `exclusions.refuse` / `exclusions.limit` | Refuser / À limiter (aria: `exclusions.refuse_aria` Refuser {food}, `exclusions.limit_aria` Limiter {food}) |
| `exclusions.term` / `exclusions.term_hint` | Mot / Un mot ou une expression, par ex. « porc » : il correspond aussi à « porcs » et aux recettes qui en contiennent. |
| `exclusions.kind` | Type |
| `exclusions.add_term` | Ajouter le mot |
| `exclusions.added` | Exclusion ajoutée : {target}, {kind}. |
| `exclusions.changed` | Type changé : {target}, {kind}. |
| `exclusions.removed` | Exclusion retirée : {target}. |
| `goals.nutrition_plan_none` | Aucun plan en cours. |
| `goals.nutrition_plan_define` | Définir un plan nutritionnel |
| `goals.nutrition_plan_hint` | Les cibles nutritionnelles se règlent dans un plan. |
| `catalog.error.plan_overlap` | Ces dates chevauchent un autre plan. Terminez-le ou changez les dates. |
| `catalog.error.end_before_start` | La fin ne peut pas précéder le début. |
| `catalog.error.nutrition_in_plan` | Les cibles nutritionnelles se règlent dans un plan. |
| `catalog.error.exclusion_target_required` | Cherchez un aliment ou tapez un mot. |
| `catalog.error.exclusion_target_both` | Choisissez un aliment ou un mot, pas les deux. |
| `catalog.error.exclusion_taken` | Déjà dans la liste. |
| `catalog.error.out_of_range_energy` | Entre {min} et {max} kcal. |
| `catalog.error.out_of_range_nutrient` | Entre {min} et {max} g. |

## E1 — Energy and daily balance

Design reasons, wireframes at 360 and 1280 px, every state, focus order and the full string table: design note `docs/architecture/2026-12-16-e1-energy.md`, « UI design ». Roadmap E1 and brief §4.5 / §4.6: no approval needed. No new dependency, script, colour, token, breakpoint or stylesheet (`.energy-*` rules in `components.css`). Choices marked « default, to confirm » are reversible.

### E1 — Day energy panel (`food_log_energy.html`, `section.panel#jour-energie`, via `web/routes/food_log.day_panels`)

- Second panel of `#jour-panneaux`, re-rendered out of band by every day write. Large figure « Reste » (« Dépassé de » when over), then `dl.totals` rows « Objectif », « Mangé », « Dépensé à l’exercice », « Dépense totale », « Bilan » (« déficit de … » / « excédent de … » / « à l’équilibre »).
- « Séances »: one 48 px link row per session of the day (gross, net, « estimée » or « mesurée · Appareil »). `<details>` « Comment c’est calculé »: basal formula (Katch-McArdle with lean mass, weight date and body-fat date, or Mifflin-St Jeor with its inputs), sedentary factor, per exercise the kcal line, rest share, measured override with its source.
- States: no plan (no target, no remaining), no session, no weight (« sans l’exercice », link « Saisir un poids »), incomplete profile (link « Compléter le profil »), `per_km` without distance. Missing data is a muted note, never an error.

### E1 — Session « Énergie » section (`session_energy.html`, closed session page; `PATCH /seances/{id}/energie`)

- After the exercise blocks: estimate (« 800 kcal brut · 707 net · estimée »), or measured with source and « Estimation remplacée ». `<details>` « Saisir la mesure d’une montre » / « Modifier la mesure »: « Calories mesurées (kcal) » (numeric keyboard), chips « Appareil » (preselected) / « Saisie manuelle », « Enregistrer », « Effacer la mesure » (no confirmation, reversible). Closed sessions only (default, to confirm).
- Saved or cleared: section re-rendered, focus on its summary, announced. Refused: `200`, field message (`catalog.error.out_of_range_energy`), `<details open>`.

### E1 — Exercise form (`exercise_form.html`)

- « Méthode énergétique » select (« Selon la catégorie », « Course : 1 kcal par kg et par km », « MET », « Non compté ») and « Valeur MET » shown only for « MET » (CSS `:has()`). Hint lists the category defaults from `domain/energy`. Detail page: one muted « Énergie : … » line.

### E1 — Home

- `/` unchanged by E1; G1 adds the goal summary below the start / resume block (see « G1 — Home summary »).

### E1 — Strings

Additive keys `energy.*`, `energy_formula.*`, `energy_method.*`, `catalog.error.met_range`; the table is in the design note, « UI design » §5.

## G1 — Goal progress and forecast

Design reasons, wireframes at 360 and 1280 px, states and the full string table: design note `docs/architecture/2026-12-16-g1-goal-progress.md`, « UI design ». Roadmap G1, brief §1, §4.3, §4.6, §8, D-185: no approval needed. No new dependency, script, chart, colour, token, breakpoint or stylesheet (rules added to `pages/goals.css` and `pages/home.css`). Read-only: no new route, no non-GET request.

### G1 — Objectifs rows (`goals.html`)

- Active goals gain a line `.goal__progress`: current value with its basis (« 100,0 kg (tendance) »), « reste 15,0 kg » or the tag « Cible atteinte »; weight goals add the ETA range (« entre le 3 mars et le 20 avril 2027 ») or its state, and the tag « peu fiable » when unreliable. Under the h1: « 9 jours complets sur 14 » (minimum 7 in the hint). The plan row of « Nutrition » gains « Énergie : 4 jours sur 5 · Sucres : 3 jours sur 5 ». Closed goals keep the C1 row. The row stays one 48 px link.

### G1 — Goal page « Progression » (`goal_progress.html`, before the form in `goal.html`)

- `h2` « Progression », then `dl.goal-facts`: current value (large), origin (trend vs latest reading with dates; measured 1RM with date, estimate with formula and source set, the flag « estimation au-dessus du dernier test », link « Voir la progression »; qualifying set and minimum distance; legacy nutrition average), « Reste », « Cible atteinte » with its hint, the ETA range with « peu fiable » and the reliability, the deadline requirement when the latest date is after it. `<details>` « Comment c’est calculé »: remaining × 7 700 kcal/kg, rate and its source (plan or recent average), band ± 25 %, reliability rule, links to `/nutrition` and `/plans`. Missing data is a muted state, never an error. Units trim trailing zeros (« 100 kg », « reste 15 kg »; the examples in the design note keep one decimal); kcal have no thousands separator (« 7700 kcal/kg »). Saving the goal or changing its status swaps the section out of band, so it never shows a stale value.

### G1 — Home summary (`home_summary.html`, `GET /`)

- Below the start / resume block, three `h2` sections: « Mes objectifs » (active body and performance goals: title, current, gap; link « Tous les objectifs »), « Aujourd’hui » (Mangé with « partiel », Dépensé, Cible, Reste; link « Ouvrir le journal »; no plan: « Aucun plan pour aujourd’hui. » and « Définir un plan »), « À ce rythme » (first weight goal's ETA and reliability; else « Aucun objectif de poids. »). One column up to 64 rem, three columns from 64 rem. No request, no live region.

### G1 — Style (`pages/goals.css`, `pages/home.css`; tokens only)

`.goal__progress`, `.goal-facts`, `.goal-flag` (same rules as `.rm-flag`), `.goal-how`, `.summary`. `home.html` also loads `goals.css`. Checked at 360 and 1280 px, light and dark: no horizontal scroll, targets ≥ 48 px, focus ring visible, no state by colour alone.

### G1 — Strings

Additive keys `goal.progress.*`, `goal.basis.*`, `goal.how`, `forecast.*`, `reliability.*`, `adherence.*`, `home.summary.*`; the table is in the design note, « UI design » §7.

## N8 — Logged energy balance on the goal page

Design reasons, wireframes at 360 and 1280 px, states and the full string table: design note `docs/architecture/2026-12-19-n8-logged-energy-balance.md`, « UI design ». Covered by roadmap N8 and D-340 to D-346; the defaults marked there stay « default, to confirm ». No new dependency, script, colour, token, breakpoint or stylesheet (rules in `pages/goals.css`; `goal.html` also loads `progress.css` for the chart box, legend and data table, as `body.html` does). Read-only: no form, no non-GET request.

### N8 — Section « Bilan énergétique » (`goal_balance.html`, after « Progression » in `goal.html`; `body.weight` and `body.body_fat` goals only)

- `h2` « Bilan énergétique », then the verdict line (large): « Déficit cumulé : −14 000 kcal ≈ −1,8 kg de gras estimé » (surplus « Excédent cumulé : +… », zero « Bilan cumulé : 0 kcal »), muted « sur 20 jours comptés du 21/11 au 19/12 ».
- `dl.goal-facts`: « Estimé (bilan du journal) », « Mesuré, poids (tendance) », « Mesuré, masse grasse » (only when known), then the measured span. No weight change: « Pas assez de pesées sur la période » and « Ajouter une pesée » (`/corps`).
- Note « 8 jours non comptés : 6 non marqués complets, 1 énergie partielle, 1 sans dépense (poids ou profil manquant). » (zero reasons omitted), link « Ouvrir le journal », and E1's profile and weight links when days lack an expenditure.
- Chart (drawn from two days and one counted day): legend (colour and marker shape), estimated cumulative change (broken on uncounted days), measured weight and fat mass (span gaps), axis « Variation (kg) »; error text keeps the table as the fallback. `<details>` « Voir les valeurs en tableau »: every day of the range, newest first, kcal and kg columns, a reason in place of numbers on an uncounted day. `<details>` « Comment c’est calculé » (reuses `goal.how`).
- Empty state (no counted day): « Aucun jour complet depuis le début de l’objectif. » and « Compléter le journal » (`/nutrition`); no chart, no table; the measured rows and the uncounted note remain when they exist.
- Closed goal: the range ends at the status date. A status change swaps the section out of band, without the legend and chart (the chart script runs on page load only); the table stays and the chart is back on the next load.
- Accepted deviations: plural keys are `.one` / `.other`; direct links `/corps` and `/reglages` (E1 texts) instead of the `_energy_notes` macro; the fat-mass column and row exist only when a fat-mass change is known.
- Checked at 360 and 1280 px, light and dark: no horizontal page scroll (the table scrolls in its wrapper), targets at least 48 px, focus ring visible, no series told by colour alone.

### N8 — Strings

Additive keys `goal.balance.*`; the table is in the design note, « UI design ».

## V1 — Voice dictation: session reports (`/seance-texte`) and dictation-friendly meal field

Design reasons, wireframes at 360 and 1280 px, states, focus and every string: design note `docs/architecture/2026-12-17-v1-voice-dictation.md`, « UI design » (the strings table there is the V1 addition to `fr.json`). No approval needed: no new dependency, script, colour, token or breakpoint; reuses the A1 draft classes and the L4 steppers; new file `pages/session_text.css`. Every route is 404 without aiport settings and the entry links are not rendered. Voice is the keyboard's microphone typing into a text field: no audio, no microphone permission, no script of ours.

- **Entry points**: home with no open session, secondary link « Dicter une séance » after « Séance libre »; open session page, secondary link « Dicter des séries » after « Ajouter un exercice ». No navigation item; the food log day view is untouched.
- **Capture**: h1 « Dicter une séance »; dictation textarea « Ce que vous avez fait » (`rows` 6, about 9 lines tall at 360 px, 16 px font, `autocapitalize="sentences"`, `autocorrect="off"`, `spellcheck="false"`, `autocomplete="off"`, `enterkeyhint="enter"`, `maxlength` 2000, autofocus); hints « Touchez le micro du clavier pour dicter. Relisez avant d'analyser. » and an example; « Date » (not in the future); primary « Analyser le texte » with the long-wait loading text, text kept on failure; recent reports with status tags. The same textarea macro and hint serve the A1 meal field.
- **Draft**: target block (« Séance en cours » or « Nouvelle séance » on the chosen day; a past day or a second open session creates a closed session, today with none open leaves it open; day and place under « Changer le jour ou le lieu »); one fieldset per exercise: what was said, state tag (« Reconnu », « À vérifier », « À compléter »), resolved exercise, one-tap alternatives, search by name or alias, link « Créer un exercice » (no silent creation); one block per set: include checkbox, type chips, the exercise's measure steppers (nothing prefilled from history), dropped quantity noted « 80 kg dit, mais Tractions n'enregistre pas de charge. »; « Retenir pour la prochaine fois » for an alias; sticky commit bar « Ajouter N séries » with a live count. Commit redirects to the session; a refusal re-renders the draft `200` with the message on the set.
- **Failed, pending, committed**: shared `_ai_failed.html` with the stored error sentence (`ai_input.error.*`, including the unreadable answer after one retry), « Votre texte est conservé. », « Réessayer »; committed: « Séance mise à jour », « Voir la séance ».
- Targets at least 48 px, no horizontal scroll at 360 px, light and dark, focus order and announcements as in the design note.

## N5 — Quick macro entry

Design reasons, wireframes at 360 and 1280 px, states, focus: design note `docs/architecture/2026-12-17-n5-quick-macro-entry.md`, « UI design ». Covered by roadmap N5 and D-230 to D-234; the defaults marked there stay « default, to confirm ». No new dependency, script, colour, token, breakpoint or CSS file (rules go in `pages/food_log.css`).

### N5 — Entry point (`food_log_add.html`)

- « Saisie rapide » (secondary `.button`, 48 px) is the first control of a meal's add panel, above the search: « Ajouter un aliment » then « Saisie rapide » = two taps. `GET /nutrition/{date}/rapide?repas=` replaces the panel with the form (navigation: 303 to the day); no write.

### N5 — Form (`food_log_quick_form.html`, `POST /nutrition/{date}/rapides`, `PATCH` / `DELETE /nutrition/rapides/{id}`)

- Order: status slot, heading « Saisie rapide : Déjeuner », one-line intro, « Énergie (kcal) » (required, focused, numeric keyboard), « Protéines (g) », « Glucides (g) », « Lipides (g) » (decimal keyboard; three columns from 40rem), `<details>` « Autres nutriments » (dont sucres, dont acides gras saturés, Fibres, Sel; open when filled or in error), « Libellé » (optional, 60 characters), then « Ajouter » (`button--confirm`) and « Retour à la recherche ». Edit mode adds « Repas » and ends with « Enregistrer » and « Retirer » (`button--danger`, no confirmation, soft delete).
- Text inputs, no stepper; the thousands separator is accepted (« 1 200 », D-200); empty means unknown, never zero.
- Refusal: `200`, form re-rendered, typed values kept, one message per invalid field, first invalid field focused. Ranges per entry: energy 1 to 5 000 kcal, other nutrients 0 to 500 g; « Au plus 5 000 kcal pour une saisie rapide. », « Au plus 500 g pour une saisie rapide. ».
- Success: meal section, day panels and `#annonce` refresh out of band; focus on « Ajouter un aliment » (edit: the row).

### N5 — Meal row (`food_log_meal.html`)

- After the food entries of the meal, same `details.entry` markup: label or « Saisie rapide », tag « Rapide », energy right; muted line « Estimé · P 40 g · G 90 g · L 30 g » with known macros only (unknown left out, never « 0 g »). Edit form loads on `toggle once`. The meal's « Rien de saisi. » and total follow `entries or quick_entries`.
- Totals panel: an energy-only entry makes the macros « partiel »; `food_log.partial_hint` becomes « Partiel : au moins une entrée n’a pas cette valeur. ».

### N5 — Strings (`web/locales/fr.json`)

Additive except `food_log.partial_hint`: `food_log.quick_*` and `catalog.error.quick_energy_too_high` / `quick_nutrient_too_large`; the table with French texts is in the design note, « UI design », « Strings ».

## N6 — Quantities by portion count (D-310 to D-316; design note `docs/architecture/2026-12-19-n6-portion-count.md`, « UI design »)

Task: say « 2 œufs » or « 1,5 tranche » instead of grams, in the day log and in recipe ingredients. No new dependency, script, colour, token or breakpoint. Defaults (step 0,5, start 1, max 50, count 1 shown as before) stay « default, to confirm » (D-311, D-314).

### N6 — Quantity fields (`_quantity_fields.html`, shared by `food_log_entry_form.html` and `recipe_item_form.html`)

- Portion radio chips « {portion} · {grams} » plus « Au poids » last (only when the food has live portions). A checked portion shows the count stepper « Nombre de portions » (step 0,5, start 1, L4 stepper markup, `inputmode="decimal"`, hint « Par ex. 2 ou 1,5. ») and a muted result line « Soit 100 g. »; « Au poids » shows the grams stepper (day log), « Poids (g) » plain input (ingredient), or servings for a recipe. One quantity at a time; a chip or stepper tap re-renders with `GET`, nothing written.
- Switching to « Au poids » prefills the grams just computed (GET parameter `depuis` = the portion left); switching to a portion starts at count 1 (or the stored count for the stored portion). A removed stored portion on edit is the checked chip with the tag « supprimée »: unchanged count (or nothing typed) saves with the stored grams, changed count is refused « Cette portion n’existe plus. » (field `portion`, shown by the chips in both forms).
- The fieldset legend is « Quantité » (shared with the A1 meal-text row); the count reads « 1,5 ». After a re-render the tapped stepper button or chip keeps focus (`autofocus`, `forms.tapped_control`). Ingredient form re-render: `GET /recettes/{id}/ingredients/saisie` (no write).
- Day view: the two-taps rule holds (« Ajouter un aliment », then a portion chip logs one portion, count 1, row « un bol · 200 g »). Row texts: count 1 « un bol · 200 g », other count « 2 × un bol · 400 g », grams « 200 g ». Ingredient list: « 2 × un œuf · 100 g · 140 kcal ».
- Refusals (`200`, typed text kept, `aria-invalid`, focus on the count field, ids `…-nombre`): 0, negative or above 50 → « Indiquez un nombre de portions supérieur à 0 et de 50 au plus. »; not a number; more than two decimals; grams rounding to 0; above 5 000 g (entry) or 20 000 g (ingredient).
- 360 px: single column, chips wrap, stepper row `− input +` with 48 px buttons, no horizontal scroll; ingredient submit full width under the stepper, beside it from 40rem.

### N6 — Strings (`web/locales/fr.json`)

`food_log.count_label`, `count_hint`, `count_result`, `counted_text`, `portion_removed`; `recipe.item_line` placeholder renamed `{quantity}`; `catalog.error.portion_count_range`, `portion_required`, `not_a_number.count`, `too_many_decimals.count`, `must_be_positive.count`. Texts in the design note, « UI design », « Strings ». Style: `.quantity__result` in `components.css`, count-mode row in `recipes.css`.

## L7 — Past session (`/seance-passee`, D-280 to D-286; design note `docs/architecture/2026-12-19-l7-past-session.md`)

Task: the user trained earlier (usually yesterday) and did not log it: enter it in a few taps, then log sets as in a live session. No new component: native `<input type="date">` and `<input type="time">`, the chips and template buttons of home, `.field`, `.input`, `.tag`, `.button`.

### L7 — Entry points

- Home, session open: secondary `a.button` « Saisir une séance passée » under « Reprendre la séance » (the only primary button). No session open: last item of `home_start_form.html`, a link, not a submitter.
- History: `a.button` in the page head (under the `h1` at 360 px) and beside « Démarrer une séance » in the empty state.
- Closed summary: `a.button` « Ajouter des séries » in `.actions`, before « Accueil », to `/seances/{id}?saisie=1`, on every closed session, no confirmation.
- `_nav.html` is not touched.

### L7 — Form (`GET /seance-passee`, `session_past.html`, `session_past_form.html`)

- Order: « Accueil » back link, h1, status slot, then `.form__row` (date, start, end: stacked at 360 px, three columns from 40rem; the rule is in `components.css`), the location chips and the template buttons or « Séance libre » (macro `_start_choices.html`, shared with the home form). The buttons submit (`hx-post="/seance-passee"`, `hx-disabled-elt`), so the times come first.
- Date `id="passee-date"`, `required`, `max` = today (a picker helper; the server decides), prefilled with yesterday. Start `id="passee-debut"`, `required`, never prefilled (a default would be a false fact). End `id="passee-fin"`, optional, hint `past.end_hint` by `aria-describedby`.
- Refusal: `200`, the form re-rendered with the typed values, every problem at once under its input, `#annonce` announces the first, `autofocus` on the first invalid field. Success: `204` + `HX-Redirect: /seances/{id}?saisie=1#seance-plan`.
- Errors (`catalog.error.*`): `bad_time` « Heure invalide. Écrivez-la comme 18:30. »; `start_in_future` « L’heure de début est dans le futur. »; `end_in_future` « L’heure de fin est dans le futur. »; `past_end_before_start` « La fin doit être après le début, le même jour. » (`end_before_start` stays the plan period's message); `required`, `bad_date`, `date_in_future` and `template_unavailable` are the existing keys.

### L7 — Past mode (`GET /seances/{id}?saisie=1`, `session.html`)

- The live logging page of a closed session, unchanged in layout, steppers and ✓. A `.tag` « Saisie passée » followed by the date and times (`session.past_notice`; start only, `session.past_notice_start`, when `ended_at == started_at`) replaces the « commencée à » line. Static text, not a live region.
- « Terminer la saisie » (`session.close_past`) replaces « Terminer la séance » in the action bar and the close confirmation, which adds « Les heures saisies sont conservées. » (`session.close_past_note`); closing keeps the typed times and lands on the summary.
- Plan links and « Suivant » carry `saisie=1`; the page root has `hx-headers='{"X-Upkeep-Past": "1"}'`. A live session open elsewhere shows nothing here.

### L7 — Summary and strings

- With `ended_at == started_at` the time line is `session.summary_when_start` « 18/12/2026 à 18:00 », with no « 0 min »; otherwise `session.summary_when` as before.
- Added keys: `home.past_session`, `past.title`, `past.date_label`, `past.start_label`, `past.end_label`, `past.end_hint`, `session.past_tag`, `session.past_notice`, `session.past_notice_start`, `session.close_past`, `session.close_past_note`, `session.add_sets`, `session.summary_when_start` and the four error keys above. Texts: `fr.json`.

## A2 — aiport settings

Design reasons, wireframes at 360 and 1280 px, states, focus: design note `docs/architecture/2026-12-19-a2-aiport-settings.md`, « UI design ». In roadmap A2 and settled by the user (2026-12-19): no approval needed. No new dependency, script, colour or breakpoint (D-034: no inline script or style).

### A2 — Page (`GET /reglages/aiport`, `PATCH /reglages/aiport`, `POST /reglages/aiport/verification`; `settings_aiport.html`, `settings_aiport_form.html`, `settings_aiport_check.html`, `pages/aiport.css`)

- h1 « Connexion à aiport », muted intro, then `form#aiport-reglages` (`hx-patch`, `hx-target="this"`, `hx-swap="outerHTML"`, `hx-disabled-elt` on its buttons; slot first). Fields, in order, all optional (empty = the file default applies): `aiport-url` (`base_url`, `type="url"`), `aiport-modele` (`model`), key group `fieldset#aiport-cle-groupe`, `aiport-profil-stt` (`stt_profile`), `aiport-langue-stt` (`stt_language`), `aiport-delai` (`timeout_seconds`, numeric text). Each hint shows its example and, for the three fields with a file default, « Valeur du fichier : … » or « Aucune valeur dans le fichier. ».
- Key: write-only, never rendered. Status line « Clé enregistrée. » (database), « Clé du fichier .env utilisée. » (file only) or « Aucune clé. ». With a stored key: radios `key_action` « Garder » (default), « Remplacer », « Effacer » (only then); « Remplacer » reveals `aiport-cle` (`type="password"`, `autocomplete="new-password"`) by CSS `:has()`. No stored key: the password input is shown directly; typing a key means replace. The note on backups is always shown under the group.
- Saved: slot « Réglages aiport enregistrés. », `#annonce`, key input empty, check result cleared out of band. Refused: `200`, messages under fields, first invalid focused, typed key not re-rendered (D-050). Failure: D-053.
- « Tester la connexion » (`section[data-request-scope]`, slot first): `POST …/verification`, result in `#aiport-verification` (`role="status"`, always in the page), two lines « Analyse de texte » and « Dictée vocale »; each failure line `role="alert"`. Outcomes: success, wrong key, unknown alias, unknown profile, unreachable host, timeout, busy, unreadable answer, incomplete settings, no profile (neutral); a voice-only setup (URL, key, profile, no alias) shows « incomplete » on the text line and still checks its profile (R4). The check uses the saved settings and makes no paid call.
- Tab order: back link, URL, alias, key group (radios one stop, then the new key when shown), STT profile, STT language, timeout, « Enregistrer », « Tester la connexion ».

### A2 — Settings page link (`templates/settings.html`)

Section « aiport » between « Estimation du 1RM » and « Données »: muted intro, summary line (« Configuré : modèle fast. » / « Non configuré : l’analyse de texte est désactivée. ») and a `.button` link « Régler aiport » → `/reglages/aiport`. `_nav.html` unchanged.

### A2 — Strings (`web/locales/fr.json`)

Added: `settings.aiport_heading`, every `aiport_settings.*` key (`section_intro`, `summary_ready` / `_missing`, `link`, `title`, `intro`, `saved`, `url_*`, `model_*`, `key_*`, `stt_profile_*`, `stt_language_*`, `timeout_*`, `default_value` / `_none`, `check_*`, `check.<outcome>` with outcomes `ok`, `stt_ok`, `wrong_key`, `unknown_alias`, `unknown_profile`, `unreachable`, `timeout`, `busy`, `failed`, `incomplete`, `no_profile`, `not_run`, plus the line labels `check.llm_label` / `check.stt_label`) and the refusal texts `catalog.error.bad_url`, `bad_alias`, `timeout_range`, `bad_language`, `key_required`, `bad_key`. Reused: `action.save`, `form.optional`, `catalog.error.too_long`, `invalid_choice`, `settings.title`. The French texts are the values in `fr.json`.

## S1 — Voice memo import (`/repas-texte`, `/seance-texte`; D-290 to D-295)

Design reasons, wireframes at 360 and 1280 px, states, focus: design note `docs/architecture/2026-12-19-s1-speech-to-text.md`, « UI design ». Roadmap S1, no approval needed; no new dependency, script, colour, token or breakpoint. The V1 dictation hint stays.

- **Control**: separate form `#memo-formulaire` between the intro and the capture form (never nested), on both pages, absent when no STT profile is set. Status slot first, label « Importer un mémo vocal », native file input (48 px, picker button styled as a secondary button), hint « Fichier audio (m4a, mp3, wav), au plus 25 Mo. Il n’est pas conservé : seul le texte est ajouté ci-dessous. ». No submit button: choosing the file starts the upload (htmx multipart, `ignore:json-enc`).
- **Loading**: « Transcription en cours. Un long mémo peut prendre plusieurs minutes. Gardez cette page ouverte. » (`role=status`, `.loading`); file input, text field and « Analyser » disabled meanwhile. No spinner.
- **Success**: the transcription is appended to the text (new line after a typed start), « Transcription ajoutée au texte. Relisez-la avant d’analyser. » in the slot and `#annonce`; focus on the text field. Over 2 000 characters: « Transcription ajoutée, mais le texte dépasse 2 000 caractères. Raccourcissez-le avant d’analyser. ». Date and meal chosen are kept.
- **Errors** (slot `kind="error"` + `#annonce`, focus on the file input, text untouched, nothing stored): too large with the limit, unsupported format, no or empty file, profile not allowed, file refused, silence (« Aucune parole détectée dans ce mémo. Votre texte n’a pas changé. »), not configured, upload failure (413 / 415 / network / timeout, from the slot `data-message`), and the existing aiport messages (`ai_auth`, `ai_busy`, `ai_unavailable`, `ai_timeout`, `ai_unreachable`, `ai_failed`).
- **Strings**: `voice_memo.label`, `.hint`, `.size` (« {mebibytes} Mo », the file limit in the hint and errors), `.loading`, `.done`, `.done_too_long`; `ai_input.error.stt_too_large`, `stt_unsupported`, `stt_no_file`, `stt_profile`, `stt_rejected`, `stt_empty`, `stt_not_configured`, `stt_upload_failed`; the table with all texts is in the design note.
- **Style**: `.memo` and `.input--file` in `components.css`, tokens only; checked at 360 and 1280 px, light and dark, no horizontal scroll with a long file name.

## N7 — Macros (`GET /macros`, `/macros/{date}`, `/macros/semaine`, `/macros/semaine/{monday}`; `macros_day.html`, `macros_week.html`; D-330 to D-335)

Design reasons, wireframes at 360 and 1280 px, states, focus, string table: design note `docs/architecture/2026-12-19-n7-macro-charts.md`, « UI design ». In roadmap N7 (user request 2026-12-19): no approval needed for the page; the points below marked « default, to confirm » are reversible by text or CSS. No new dependency, script, colour, token or breakpoint; new file `pages/macros.css`.

- **Entry points**: « Macros » in the « Progression » menu (after « Corps »); link « Graphiques des macros » first in the plan panel links of the day view (`food_log_plan.html`).
- **Day**: day title and `.day-nav`; links « Voir la semaine » and « Journal du jour »; one `.plan-row` per macro (energy, protein, carbohydrate, fat): « 1 800 / 2 500 kcal », « Restant : 700 kcal » / « Dépassé de … » (same texts and thousands separator as the plan panel), « partiel » when incomplete, « Pas de cible » without target, « dont 300 kcal d’exercice » under energy. An excess stays neutral (words, not colour). Chart only with a plan and an entry: four horizontal bars in percent of the target, marker at 100 %; table « Voir les données » under it.
- **Week**: « Semaine du 14/12 au 20/12 », links « Semaine précédente » / « Cette semaine » / « Semaine suivante »; per macro a section: total of the week against the sum of targets over counted days, basis line (« Sur 4 jours avec saisie et cible · 1 journée non terminée »), exclusions (« Sans saisie : sam., dim. », « Sans plan : lun. »), seven bars with a target marker per day; a day without entry has no bar (empty, never zero); a day not marked complete is a hollow bar, « non terminée » in the tooltip and the table; a day without plan shows eaten only. Table: Jour (link to the day), Mangé, Cible, Écart, État.
- **States**: empty day and empty week (muted lines, no chart), no plan (« Aucun plan pour ce jour. » and « Définir un plan »), chart load failure (message, table stays), invalid date 404. Page readable without scripts.
- **Accessibility**: canvas `role="img"` with a summary; the table is the equivalent; no colour-only meaning (hollow style, legend, « État » column); every link and button 48 px; no horizontal scroll at 360 px.
- **Strings**: keys `nav.macros`, `macros.*`, `plan.macros_link` (table in the design note); everything else reused.

## N11 — Bilan de la semaine (`/macros/semaine/{monday}`, `#bilan-semaine`; D-400 to D-405; design note `docs/architecture/2026-12-23-n11-week-energy-balance.md`, « UI design »)

Task: see whether the week is above or below the energy target and whether days compensate each other. In roadmap N11 (release 2.5.0); items marked « default, to confirm » are reversible by code, text or CSS. No new dependency, colour, token, breakpoint or stylesheet. Read only.

- **Place**: first section of the Macros week, before « Énergie » (default, to confirm).
- **Figures first** (default, to confirm), large: « Semaine : dépassé de 400 kcal (écart +400 kcal) » or « … restant … (écart −400 kcal) », then « Par jour compté : … », then the basis and exclusion lines of the week totals, « partiel » when incomplete.
- **Chart**: one bar per counted day, eaten − target (the plan's target raised by exercise), above zero when over; hollow bar for a day not marked complete; line « Cumul depuis lundi » with diamond points, drawn over the bars, broken on an uncounted day. Same colour above and below zero (no red or green), stronger zero line (both default, to confirm). A day without entry or energy target has no bar and no point, never zero.
- **Axis** (R7): negative ticks with U+2212 like the tooltips and the table (D-390); a week whose counted days are all exactly on target keeps the zero line in the middle of the axis (−1 to 1), not at the bottom (D-391).
- **Table** « Voir les données »: Jour (link to the day), Écart (kcal), Cumul (kcal), État; « — » on uncounted days. Day labels stay on one line (`.macro-balance-table`).
- **States**: no data in the week: no section; no counted day: « Aucun jour avec saisie et cible d’énergie cette semaine. » and the exclusion lines, no chart or table; chart failure: message, figures and table stay.
- **Accessibility**: canvas `role="img"` with a caption explaining the sign, the table as equivalent, legend shapes, 48 px targets, no horizontal scroll at 360 px.
- **Strings**: `macros.balance.*` (table in the design note).

## N12 — Avancement de la semaine (`/macros/semaine/{monday}`, `#avancement-semaine`; D-410 to D-416; design note `docs/architecture/2026-12-23-n12-week-target-progress.md`, « UI design »)

Task: see how much of the week's plan is already eaten, per macro. In roadmap N12 (release 2.5.0); items marked « default, to confirm » are reversible by code, text or CSS. No new dependency, script, colour, token, breakpoint or stylesheet. Read only.

- **Place**: second section of the Macros week, after « Bilan de la semaine », before « Énergie » (default, to confirm).
- **Rows first**: energy, protein, carbohydrate, fat: « 8 400 / 14 700 kcal · 57 % » (« partiel » when incomplete, « Pas de cible » without target), then on the current week « Prévu à ce jour : 6 300 kcal · 43 % » (default, to confirm) once a day has ended, and « Cible sur 4 jours » when that macro has fewer target days than the week's count.
- **What is counted**: « Cible de la semaine : 7 jours avec plan », « Sans plan, non comptés : lun., mar. », and on the current week the note that logged exercise raises the energy target.
- **Chart**: four horizontal bars in percent of the week target, vertical mark at 100 %, small square « Prévu à ce jour » (current week only) with a 2 px `--color-surface` border so it stands out on the bar, bars past 100 % drawn in full, no colour change.
- **Table** « Voir les données »: Nutriment, Mangé, Cible, %, and « À ce jour » when the marker exists; « — » without target; percent cells never wrap, « Mangé » and « Cible » may wrap before the unit at 360 px.
- **States**: no data in the week: no section; no plan on any day: « Aucun plan ne couvre cette semaine. », no chart; plan with nothing eaten: 0 %; chart failure: message, rows and table stay.
- **Accessibility**: rows and table as text equivalents, canvas `role="img"` with a caption naming the mark and the square, legend shapes, 48 px targets, no horizontal scroll at 360 px.
- **Strings**: `macros.progress.*` (table in the design note).

## N13 — Maintenance on the Macros pages (day and week; D-420 to D-429; design note `docs/architecture/2026-12-25-n13-maintenance.md`, « UI design »)

Task: see what was eaten against the estimated maintenance (the day's total expenditure) as well as against the plan. In roadmap N13 (release 2.6.0); items marked « default, to confirm » are reversible by code, text or CSS. No new dependency, script, colour, token or breakpoint. Read only.

- **Marker** (default, to confirm): filled triangle in `--chart-4`, legend « Maintenance », distinct in shape and colour from the target line and the « Prévu à ce jour » square. Legend items appear only for drawn series.
- **Day**: under the energy row, « Maintenance : 2 150 kcal · déficit de 350 kcal » (amount alone without entries), with or without a plan; a definition line under the rows; triangle on the energy bar when there is a plan, an entry and an expenditure; a « Maintenance » row after « Énergie » in the data table.
- **Bilan de la semaine**: two figure blocks, « Par rapport à la cible » then « Par rapport à la maintenance » (« Semaine : déficit de 2 100 kcal (bilan −2 100 kcal) », average, basis, definition); under them the links « Cible » / « Maintenance » (`?reference=`, `aria-current`, 48 px), only when both have a counted day; the chart and its table follow the chosen reference.
- **Avancement de la semaine**: « Maintenance de la semaine : 16 800 kcal · mangé 50 % » on the energy row, triangle, table row; only when every planned day has a maintenance; on the current week the note says the coming days count no exercise.
- **Énergie (week)**: a triangle per day; under the existing table a second one, Jour | Maintenance | Bilan.
- **Missing data**: « Sans maintenance (poids ou profil manquant) », with the days on the week; never 0, never estimated.
- **Accessibility**: captions name the triangle, tables give every value, direction in words or sign, no horizontal scroll at 360 px.
- **Strings**: `macros.maintenance.*` (table in the design note).

## N9 — Saved macro sets (« Plats enregistrés », `/plats`, D-350 to D-355; design note `docs/architecture/2026-12-20-n9-saved-macro-sets.md`, « UI design »)

Task: log again an estimated whole dish (restaurant, takeaway) in one tap, or with a count. Items marked « default, to confirm » in the design note (name and path, live-only name uniqueness, group above the foods, 4 recent sets, scaled-total limits, link dropped on a nutrient edit) are not yet approved. No new dependency, script, colour, token or breakpoint.

- **Menu**: « Plats enregistrés » third link of « Nutrition », after « Recettes ».
- **Management** (`macro_sets.html`, `macro_set_new.html`, `macro_set.html`, `macro_set_form.html`, `macro_set_archive.html`): list of rows (name, energy, P / G / L known only), « Nouveau plat », toggle « Voir les archivés »; form « Nom » + the quick form's nutrient fields (energy required, for one dish); detail with edit form, note that past days do not change, archive / restore without confirmation; empty state « Aucun plat enregistré. » with a create button.
- **Add panel** (`food_log_results.html`): group « Plats enregistrés » above the foods, rows with tag « Plat », the name button opening the count form and the chip « 1 × » that logs one in a single tap (two taps from the day). Empty query: 4 most recently used sets.
- **Count form** (`food_log_set_form.html`, `GET /nutrition/{date}/plat`): « Nombre » stepper (step 0,5, start 1, shared `_quantity_fields.stepper`), result line « Soit 2 200 kcal · P 90 g · G 240 g · L 100 g » refreshed by server on each stepper tap (no script), « Ajouter », « Retour à la recherche ». Refusals `200` on the count field.
- **Quick form** (add mode): checkbox « Enregistrer comme plat » (hint « Le libellé devient le nom du plat. »); empty or taken label refused on the label field, nothing written.
- **Meal row**: « 2 × Pizza 4 fromages » for a count other than 1, tag « Rapide ».
- **Strings**: `nav.macro_sets`, `macro_sets.*`, `food_log.sets_heading`, `tag_set`, `set_*`, `quick_save_set*`, `quick_counted`, `catalog.error.macro_set_*` (table in the design note).
- **As built**: count error key `catalog.error.macro_set_count_range` « Indiquez un nombre supérieur à 0 et de {max} au plus. »; an empty label is refused with `catalog.error.macro_set_label_required`, mapped in the route (no per-field key `catalog.error.required.label`); the announcement names the meal in lowercase; the quick-form hint is `p.field__hint.choice__hint`.


## N10 — Journal semaine et mois (`GET /nutrition/semaine[/{monday}]`, `/nutrition/mois[/{YYYY-MM}]`; `food_log_week.html`, `food_log_month.html`, `_food_log_switch.html`, `_food_log_period_summary.html`; D-370 to D-376; design note `docs/architecture/2026-12-20-n10-day-log-periods.md`, « UI design »)

Task: review a week or a month of the food log, then open a day. Read only. Items marked « default, to confirm » in the design note (paths, switch, average rule, four-macro summary, month cell content, table layout, marks, `~` for a partial energy) are not yet approved and are reversible by text or CSS. No new dependency, script, colour, token or breakpoint.

- **Switch**: « Jour · Semaine · Mois » under the h1 on the three views (the h1 stays « Nutrition », `food_log.title`, as on the day view), three 48 px links in a row; « Semaine » is not a link when the week would leave the calendar (December 9999); the current view is a non-link with `aria-current="page"`, bold and a bottom border. It keeps the period of the shown day; one tap reaches each view. The day view changes by this line only.
- **Week**: « Semaine du 14/12 au 20/12 », navigation « Semaine précédente / Cette semaine / Semaine suivante ». A table (caption hidden, row headers): per day the link « lun. 14/12 » to the day view with its state under it (« terminée », « non terminée », « sans saisie »), the energy « 1 800 / 2 500 kcal » (eaten only without a target, « — » without entries, « partiel ») and under it « P 120 g · G 200 g · L 60 g ». Two columns at every width. Then « Total et moyenne » for energy, protein, carbohydrate and fat: « Total » and « Moyenne par jour » (a grid, each row with the value on one line and the plan judgement text under it, « Restant : … » / « Dépassé de … », no row span), the N7 basis and exclusion lines, and « Graphiques des macros » to the Macros week. Totals equal the Macros week's.
- **Month**: « Décembre 2026 », navigation « Mois précédent / Ce mois-ci / Mois suivant »; a seven-column calendar table, Monday first, weekday headers as plain short names (no `abbr`), full width at 360 px, cells at least 56 px high and 48 px wide. Each day is a link to its day view showing the day number, the energy eaten (no unit, « ~ » when partial, « — » without entries) and a mark: « ✓ » complete (solid accent bottom border), « … » not complete (dashed border), none for a day without entry. Accessible name by hidden text: « mar. 15/12 : 1 850 kcal, non terminée ». Today has `aria-current="date"`. Days of neighbouring months are blank, not links. Legend line under the grid; then the shared summary over the month's counted days.
- **States**: no entry in the period: rows or grid stay, the summary becomes « Rien de saisi cette semaine. » / « Rien de saisi ce mois-ci. »; no plan: eaten only, « Pas de cible »; future periods read as empty; non-Monday week 303, invalid date or month 404. Pages need no script and have no loading state.
- **Accessibility**: table semantics (caption, `th scope`), no meaning by colour alone (words, marks, border style), 48 px targets, global focus ring, tab order = reading order, current period `aria-current`.
- **Strings**: `food_log.view_nav`, `view.*`, `month_*`, `week_caption`, `period.*`, plus the reused `macros.*` and `plan.*` keys (table in the design note).
