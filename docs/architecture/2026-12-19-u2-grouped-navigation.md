# U2 — Grouped navigation menus (design note)

Status: IMPLEMENTED (as built: phone summaries at `--text-sm`, header 97 px at 360 px). Was: APPROVED FOR AUTONOMOUS MODE (implements `docs/roadmap.md` « Release 2.2.0 », U2, decided by the user on 2026-12-19). Decisions D-260 to D-264. The only decision superseded is the N4 default « no top-level link » (D-154, a default the roadmap item replaces). No migration, no data format change, no new script, CSP unchanged (D-034).

## Context

Request: the flat header (five tracking links plus the « Catalogue » `<details>` on the phone, the catalog list beside it from 40rem) becomes four native dropdown menus, Sport, Nutrition, Progression and Config. Every listed page is reachable in two taps from any protected page, and the menu that holds the current page is marked.

Current state:

- `web/templates/_nav.html` is included by every protected page (42 templates; not `error.html`, not `pairing.html`). It holds a tracking `ul` (Historique, Progression, Nutrition, Objectifs, Corps), a catalog `ul` (Exercices, Variables, Séances types, Aliments, Recettes) shown from 40rem, and the same catalog list inside `<details class="site-nav__more">` « Catalogue » below 40rem. That `<details>` is `open` when the page is in the catalog.
- The current link comes from a `section` context key that each route sets: `history` (history, the closed session detail, `session_text`), `progress`, `nutrition` (the food log, but also `meal_text`, `nutrition_plans` and `exclusions`), `goals`, `body`, `exercises`, `variables`, `templates`, `foods`, `recipes`. `/reglages` has none. A coarse `section` cannot mark the right link once Plans and Exclusions have their own links: today `/plans` would mark « Journal ».
- CSS: `components.css` holds `.site-nav*`, plus the L5 / N3 rules (lines 123-184 and 579-600). `base.css` holds `.site-header*`. The phone header is four rows, 193 px (`docs/ui-spec.md` « N3 — Header »).
- Tests that pin the header: `tests/e2e/test_session_template_edges.py::test_header_takes_four_rows_on_the_phone_without_overflow`, `tests/e2e/test_body_pages.py::test_header_tracking_list_fits_and_targets_are_large`, `tests/e2e/test_session_templates.py::test_nav_has_three_links_that_fit_on_the_phone`, `tests/e2e/test_tracking.py` (phone header `<= 4 * TARGET_MIN + 24`), `tests/e2e/test_catalog_flows.py::test_nav_marks_the_section_on_detail_pages`, the `aria-current` checks in `tests/e2e/test_exercises.py`, `test_variables.py` and `test_session_templates.py`. Integration tests: `test_web.py::test_home_page`, `test_web_history.py::test_nav_has_tracking_links_and_the_catalog_twice` (counts three `ul`), the exact-markup asserts `<a class="site-nav__link" href="/historique" aria-current="page">` in `test_web_history.py` and `test_web_progress.py`, and the `href="…" aria-current="page"` asserts in `test_web_exercises.py`, `test_web_templates.py`, `test_web_variables.py`, `test_n1_done_when.py`, `test_c1_done_when.py` and `test_food_log_routes.py`.

## Chosen design

### 1. One source for the menus and the current link: `web/navigation.py` (new, web layer)

`web/navigation.py` is a pure module with no I/O and no FastAPI import (D-260):

- `Link(key, href, label_key, prefixes)` and `Menu(key, label_key, links)` are frozen dataclasses.
- `MENUS: tuple[Menu, ...]` is the one ordered definition of the header:
  - **Sport** (`nav.menu.sport`): `history` `/historique` (prefixes `/historique`, `/seances`, `/seance-texte`, and since R4 L7's `/seance-passee`), `templates` `/seances-types`, `exercises` `/exercices`, `variables` `/variables`.
  - **Nutrition** (`nav.menu.nutrition`): `journal` `/nutrition` (prefixes `/nutrition`, `/repas-texte`), `foods` `/aliments`, `recipes` `/recettes`, `plans` `/plans`, `exclusions` `/exclusions`.
  - **Progression** (`nav.menu.progress`): `progress` `/progression` (prefixes `/progression`, `/rm`), `goals` `/objectifs`, `body` `/corps`.
  - **Config** (`nav.menu.config`): `settings` `/reglages`, `aiport` `/reglages/aiport`.
- `current(path: str) -> Current | None`, where `Current(menu, link)` holds the keys. A prefix matches when `path == prefix` or `path.startswith(prefix + "/")`, so `/seances-types` never matches `/seances`. The longest matching prefix wins, so `/reglages/aiport` beats `/reglages`. `/` and unknown paths give `None`.
- `rendering.create_environment` registers two globals, `nav_menus` (`MENUS`) and `nav_current` (`current`). `_nav.html` calls `nav_current(request.url.path)`. `render` already puts `request` in every context.

The current link is computed from the path, not from `section`, for three reasons. A page gets the right mark with no route change, including A2's `/reglages/aiport` page built in parallel and L7's new session pages. Plans and Exclusions no longer share « nutrition ». And the rule becomes one unit-tested function instead of a key spread over 15 routes.

The `section` keys that routes pass become unused. U2 does not edit route modules, so that A2 (`routes/settings`) and L7 (`routes/sessions`, `routes/history`, home) stay conflict-free. R4's `/audit` removes the dead `section` keys and the `section` parameter of `ai.base_context` in one pass after the merge (recorded in D-260 and in `docs/progress.md`).

### 2. Markup: `web/templates/_nav.html` (rewritten)

The template loops over `nav_menus`, so no link is written twice and the twice-rendered catalog `ul` is gone. One `<details class="site-nav__menu" name="site-nav">` per menu:

- `<summary class="site-nav__summary">` holds the menu label. It gets the extra class `site-nav__summary--current` when `nav_current(...)` names this menu.
- `<ul class="site-nav__panel">` holds the links. Each link keeps today's exact markup, `<a class="site-nav__link" href="…" aria-current="page">`, on the current link only, so the existing exact-string asserts keep passing.
- No menu is `open` on load (the panel overlays the page, see 3). The `name` attribute makes the menus exclusive (one open at a time) in Safari 17.2+ and Chromium 120+. Older engines let several open, which the roadmap allows (D-262).
- The tab order is the four summaries in order, then the links of an open menu. Enter and Space toggle a summary natively. Esc and a tap outside do not close a menu (no script): tapping the summary again closes it, and following a link navigates away.

### 3. Layout: header CSS (`components.css` `.site-nav*`, `tokens.css` one token)

The L5 / N3 rules for `.site-nav__list*` and `.site-nav__more` are replaced by `.site-nav__menu`, `.site-nav__summary` and `.site-nav__panel` (D-261):

- **Phone (below 40rem):** two rows. The brand row stays as is. The nav row is one flex row of the four summaries, `flex-basis: 100%`, `justify-content: space-between`, each summary 48 px high. `flex-wrap: wrap` is kept as the fallback for a wide system font: a third row, still under 193 px.
  - The estimate is about 260 px of label text plus four chevrons, within the 328 px content width at 360 px. The header comes to about 105 px with the menus closed (budget 193 px).
  - `.site-nav` is `position: relative` and the menus are static. An open panel is `position: absolute; inset-inline: 0; top: 100%`: a full-width column of 48 px link rows under the menu row, `--color-surface` background, a `--color-divider` border, `z-index: var(--z-nav-panel)`. It overlays the page, so the page does not move.
- **Desktop (from 40rem):** the four summaries sit on the brand row, after the brand. Each menu is `position: relative`, and its panel opens under its summary (`min-width: 12rem`). The last menu's panel is aligned to the right edge (`inset-inline-end: 0`), so it never overflows at 640-1280 px.
- **Summary:** `list-style: none` and `::-webkit-details-marker { display: none }`. A CSS chevron `::after` turns when the menu is `[open]` (a glyph in CSS content, not French text).
  - `.site-nav__summary--current` reuses today's current style (`--color-accent`, inset 3 px bar).
  - Existing focus-visible rules apply. Hover underlines as for links.
- **New token:** `--z-nav-panel: 10` in `tokens.css`. There is no existing z-index token. The skip link's literal `z-index: 10` is left alone.

### 4. Strings: `web/locales/fr.json`

- Added: `nav.menu.sport` « Sport », `nav.menu.nutrition` « Nutrition », `nav.menu.progress` « Progression », `nav.menu.config` « Config », `nav.journal` « Journal », `nav.plans` « Plans », `nav.exclusions` « Exclusions », `nav.settings` « Réglages », `nav.aiport` « aiport ».
- Removed (no other use, checked): `nav.nutrition`, `nav.catalog`.
- Kept: `nav.history`, `nav.templates`, `nav.exercises`, `nav.variables`, `nav.foods`, `nav.recipes`, `nav.progress`, `nav.goals`, `nav.body`, `layout.nav_label`.

### 5. Responsibilities

- New in the responsibility map (`docs/architecture.md`): « Header menus and the current link of a path » → `web/navigation` (`MENUS`, `current`), rendered by `web/templates/_nav.html`.
- Reused: `rendering.create_environment` (globals), `render` (`request` in context).
- `web/CLAUDE.md` module table: add `navigation.py`, and update the `_nav.html` and `static/css/` entries.

### 6. Out of U2 (other branches or R4)

- The aiport page itself (A2). Until A2 merges, the « aiport » link leads to a 404, which is acceptable inside the release because both merge before R4.
- Route `section` cleanup (R4 audit).
- `pages/home.css` `.main--nav` min-height still assumes three header rows (already stale at four). With two rows the resume block ends about 48 px short of the screen bottom on the phone: cosmetic, and left to R4 because home is L7's area.

### Error handling

Nothing is written, and no request is added: the nav is static markup. An unknown path renders the menus with nothing marked.

## Rejected options

- **Keep `section` and split it (`plans`, `exclusions`, `settings`, `aiport`):** this touches 15 route modules, including `routes/settings` (A2) and `routes/sessions` / `routes/history` (L7). Every future page would have to remember the key, and A2's page would depend on a key U2 defines.
- **Compute the current link in Jinja (a prefix table in the template):** the rule could not be unit-tested, and a longest-prefix match in Jinja is hard to read.
- **Open the current menu on load (as N3 did for « Catalogue »):** with an overlay panel it would cover the page heading on every page.
- **In-flow panels (pushing the page down):** a panel inside a four-across row breaks the row on the phone. A full-width in-flow panel would move the page content under the user's finger.
- **A first-party script for outside-tap or Esc closing, or a single-open rule:** the roadmap fixes « no script ». The `name` attribute gives exclusivity natively where supported.
- **Keep the plain list from 40rem (menus on the phone only):** this means two markups and two sets of tests. The roadmap asks for four menus, and desktop keyboard use works with `<details>`.
- **Put the menu structure in `domain/`:** it is URL and label-key wiring, a web concern.

## Impacts

- Decisions D-260 to D-264 are appended to `docs/decisions.md`. D-264 supersedes the « no new top-level navigation link » default of D-154.
- `docs/ui-spec.md`: a new section « U2 — Header menus » replaces « N3 — Header ». That section and the older header sections (L2, L3, L5, C1, B1, N1) get a one-line « superseded by U2 » pointer, and the strings table gains the keys above. The token table gains `--z-nav-panel`.
- `docs/architecture.md` responsibility map, `web/CLAUDE.md`, `CHANGELOG.md` (2.2.0, unreleased).
- Compatibility: no URL, data or export change. Bookmarks are unchanged.

## Test plan

### Unit (`tests/unit/test_navigation.py`, new)

- Each link's own path and a child path (`/exercices/12`, `/plans/3`, `/seances/7`, `/repas-texte/4`, `/rm/5`, `/corps/mesures`) give the expected `(menu, link)`.
- `/seances-types/2` gives `templates`, not `history`.
- `/reglages/aiport` gives `aiport`, and `/reglages` gives `settings`.
- `/`, `/nutritionx` and `/api/export` give `None`.
- `MENUS` order and labels match the roadmap, every `label_key` exists in `fr.json`, and hrefs are unique.

### Integration (`tests/integration/test_navigation.py`, new; existing tests adjusted)

- For every protected GET page reachable on a seeded database (home, history, closed and open session, templates, exercise, variable, food log day, food, recipe, plans, plan, exclusions, progress index and page, goals, goal, body, measurements, settings, and with the fake AI `/repas-texte` and `/seance-texte`):
  - the nav has four `details.site-nav__menu` elements in order, none `open`, each with `name="site-nav"`;
  - all 14 hrefs are present, including `/reglages/aiport`;
  - exactly one `aria-current="page"` link, the expected one, sits inside the summary marked `--current`. Home has none.
- `test_web_history.py::test_nav_has_tracking_links_and_the_catalog_twice` is rewritten as « four menus, each link once ». The other exact-markup asserts stay as they are (the markup is kept).

### E2E (Chromium and WebKit, 360 and 1280 px, light and dark)

- Rewrite `test_header_takes_four_rows_on_the_phone_without_overflow` as `test_header_menus_fit_on_one_row`:
  - at 360 px the four summaries share one row under the brand, the header is at most 193 px (the roadmap figure) with the menus closed, `scrollWidth <= innerWidth`, and summaries are at least 48 px high;
  - at 1280 px the summaries are on the brand row;
  - an open panel's links are at least 48 px high and stay inside the viewport, with the last menu's panel at 640 and 1280 px.
- `test_header_tracking_list_fits…` (body), `test_nav_has_three_links…` (templates) and the `test_tracking.py` header bound are folded into the test above or retargeted (open « Sport » first). The `aria-current` checks in `test_catalog_flows`, `test_exercises`, `test_variables` and `test_session_templates` locate the link by `href` (it is hidden while the menu is closed) or open the menu first.
- New `test_every_menu_link_in_two_taps` (phone):
  - from home, an open session page and `/reglages`, tap a summary (1) and then a link (2) for each of the 13 pages built in this release. The test checks the landed page's `aria-current` and the marked summary.
  - for « aiport », it only checks that the link is visible with `href="/reglages/aiport"` after one tap. The target page belongs to A2.
- Keyboard (desktop): Tab reaches the four summaries in order, Enter opens one, Tab reaches its first link, and Enter navigates. Where `name` is supported, opening a second menu closes the first.

## UI design

Task and decision: from any protected page the user reaches one of 13 pages in two taps (open a menu, tap a link), and sees at a glance which menu holds the current page. On the phone the header must stay small, because the page content (the session above all) matters more than the navigation. No decision beyond D-260 to D-264 is needed: no `NEEDS USER APPROVAL`.

### Layout

360 px, menus closed (about 105 px, budget 193 px):

```
+--------------------------------------+
| Upkeep                               |  brand row, 48 px
| Sport  Nutrition  Progression  Config|  menu row, 48 px
+--------------------------------------+
```

360 px, « Sport » open (overlay, the page does not move):

```
| Sport v  Nutrition  Progression  Config|
|+------------------------------------+|
|| Historique                  (current)|  48 px rows,
|| Séances types                       |  full width of
|| Exercices                           |  the nav row
|| Variables                           |  (328 px)
|+------------------------------------+|
   page content underneath
```

1280 px (the same from 40rem): the four summaries on the brand row, after the brand; the panel opens under its own summary:

```
| Upkeep   Sport v  Nutrition  Progression  Config |
|          +-----------+                           |
|          | Historique|  min-width 12rem          |
|          | ...       |                           |
```

- Phone: `.site-nav` is `position: relative; flex-basis: 100%; display: flex; flex-wrap: wrap; justify-content: space-between`. Each `.site-nav__menu` is static, so the panel anchors on the nav row. Panel: `position: absolute; inset-inline: 0; top: 100%; z-index: var(--z-nav-panel)`, `--color-bg` background (distinct from the `--color-surface` header), 1 px `--color-divider` border, no shadow, no radius beyond `--radius-md`.
- Summary fit at 360 px: the content width is 328 px. Labels at `--text-base` semibold are about 265 px. The chevron is 0.5rem wide with `--space-1` gap (about 12 px each, 48 px for four), so about 313 px. This is tight: `flex-wrap: wrap` stays as the fallback (a third row of 48 px gives 153 px, still within 193 px). The e2e test at 360 px is the check. If the labels do not fit on one row in WebKit, drop the summary font to `--text-sm` rather than add padding.
- Desktop: `.site-nav__menu { position: relative }`, panel `top: 100%; inset-inline-start: 0; min-width: 12rem; width: max-content`. `.site-nav__menu:last-child > .site-nav__panel { inset-inline-start: auto; inset-inline-end: 0 }`. Summary `padding-inline: var(--space-2)` from 40rem, as links today; gap between menus `--space-2`.
- Touch targets: every summary and every panel link has `min-height: var(--target-min)` (48 px) and `min-width: var(--target-min)`. Panel links are `display: flex; align-items: center; padding-inline: var(--space-4)` so the whole row is the target. Panel `ul` has `list-style: none; margin: 0; padding: 0`.

### Components and styling

- Reused: `.site-nav__link` (panel links, markup unchanged), tokens `--color-*`, `--target-min`, `--space-*`, `--weight-semibold`, `--radius-md`, the existing focus-visible rule. New: `.site-nav__menu`, `.site-nav__summary`, `.site-nav__summary--current`, `.site-nav__panel`; token `--z-nav-panel: 10` (the same in light and dark). No new colour: dark and light come from the existing `--color-bg`, `--color-surface`, `--color-text`, `--color-divider`, `--color-accent` (contrast already validated in `docs/ui-spec.md`: accent on surface and on bg in both schemes).
- Summary: `display: flex; align-items: center; gap: var(--space-1); min-height: var(--target-min); cursor: pointer; color: var(--color-text); font-weight: var(--weight-semibold); list-style: none`, plus `::-webkit-details-marker { display: none }`. Hover underlines the label.
- Disclosure indicator: a CSS chevron on `::after` (a 0.4rem square with `border-inline-end` and `border-block-end` 2 px in `currentColor`, rotated 45 deg; rotated -135 deg when `[open]`). It is decorative, with no content string and no French text. State is carried by the native `details` semantics (expanded or collapsed announced by the screen reader), not by the chevron alone.
- Current menu: `.site-nav__summary--current` gets `color: var(--color-accent)` and `box-shadow: inset 0 -3px 0 var(--color-accent)`, the style of today's current link. Colour is not the only cue: the bar is a shape. It is marked while the menu is closed, so the user knows where they are without opening it.
- Current link in the open panel: unchanged rule `.site-nav__link[aria-current="page"]`, but the bar becomes an inset 3 px bar on the inline start (`inset 3px 0 0 var(--color-accent)`) so it reads in a vertical list. Colour `--color-accent`. In a panel the link is also the only `aria-current` of the page, as today.
- Open summary: `[open] > .site-nav__summary` gets no extra fill (sober); the panel border and the rotated chevron are enough. The current-menu bar is kept when open.
- `.main--nav` in `pages/home.css` and the removed `.site-nav__list*`, `.site-nav__more` rules: see section 6 above; the removal of `.site-nav__list*` and `.site-nav__more` is part of U2.

### States

- Closed (default), open, current menu, current link, hover, focus-visible: as above. Disabled: none. Loading, error, empty and success: not applicable (static markup, no request, no write); an unknown path shows four unmarked menus.
- Reduced motion: there is no animation; the chevron rotates without transition.
- Forced colours and dark mode: border, bar and chevron use `currentColor` or tokens, so they follow the scheme.

### Keyboard, focus and screen reader

- Tab order: skip link, brand, the four summaries in order, then (only while a menu is open) its links, then the next summary. Enter and Space on a summary toggle it. Shift+Tab goes back through the open links to the summary.
- Focus ring: the existing global `:focus-visible` outline, kept on summary and links; the outline is not clipped (the header has no `overflow: hidden`, to check in review).
- Esc and outside tap do not close (D-262, no script). The panel overlays only the page content below the nav, so the summaries stay reachable to close it. Activating a link navigates, and the new page loads with every menu closed.
- Screen reader: `<nav aria-label>` (`layout.nav_label`) is kept; the summary reads as a disclosure button with its expanded state. The current link carries `aria-current="page"`. The current summary has no `aria-current` (the attribute belongs to the link); its marking is visual, and the link inside tells the user the location once the menu is opened.
- Where `name="site-nav"` is unsupported, several menus may be open on the phone and their panels would overlap at the same anchor. Accepted by D-262; the later one in the DOM paints on top.

### Strings (`web/locales/fr.json`)

`nav.menu.sport` « Sport », `nav.menu.nutrition` « Nutrition », `nav.menu.progress` « Progression », `nav.menu.config` « Config »; links: `nav.history` « Historique », `nav.templates` « Séances types », `nav.exercises` « Exercices », `nav.variables` « Variables », `nav.journal` « Journal », `nav.foods` « Aliments », `nav.recipes` « Recettes », `nav.plans` « Plans », `nav.exclusions` « Exclusions », `nav.progress` « Progression », `nav.goals` « Objectifs », `nav.body` « Corps », `nav.settings` « Réglages », `nav.aiport` « aiport ». No visually hidden text is added. Same list as section 4 above, with no key added by the UI design.

### Scope guard

Only `_nav.html`, `components.css` (`.site-nav*`), `tokens.css` (one token) and `fr.json`. No change to `settings`, `home` or session templates. `docs/ui-spec.md` is left to the documentation step (it already has the U2 section in the Impacts list).
