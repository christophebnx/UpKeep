# N2 — CIQUAL import (design note)

Status: IMPLEMENTED (deviations: the copy route builds the detail only on refusal; the CLI actions share a `_run_action` helper). Was: APPROVED FOR AUTONOMOUS MODE. Implements roadmap N2, brief §4.4 and §10, and D-088. New decisions D-130 to D-136 (written in `docs/decisions.md`). No decision is superseded; no schema change, no migration; no released data format changes; no user data is at risk (the import touches CIQUAL rows only, after a snapshot). Every user-visible behaviour is in the roadmap, the brief or D-088. No /build-roadmap stop condition applies: the official file was reached and its format established (brief §10).

**Defaults to confirm** (reversible, recorded as « default, to confirm »; the main session lists them under user validations):
1. **CIQUAL foods are imported with no state and no confidence** (`state = NULL`, `confidence = NULL`): CIQUAL names say « cru » / « cuit » in free text and its confidence codes are per value, not per food (D-132).
2. **A value the importer cannot read fails the whole import** (nothing written), rather than being stored as unknown (D-131).
3. **A personal copy takes the live portions of the CIQUAL food, not its aliases** (D-134).

## Context

Request: give `upkeep` a command that imports the official ANSES CIQUAL table into the food reference (D-088), idempotently, mapping its constituents to the eight Upkeep nutrients, and let the user correct a CIQUAL food by creating a personal copy, with the Etalab attribution in the UI and docs.

Facts on the source (fetched by the main session on 2026-12-16, not refetched):
- Current release CIQUAL 2025 (ANSES, 2025-11-03), Licence Ouverte / Etalab 2.0. Download page `https://ciqual.anses.fr/#/cms/telechargement/node/20`: `2025_11_03.7z` (XML, 1.7 MB), `.xlsx`, `.xls`, a PDF. The data.gouv 2020 links are dead.
- The 7z holds `alim_2025_11_03.xml` (3 484 `ALIM` records), `alim_grp_…`, `compo_2025_11_03.xml` (69 MB, 257 816 `COMPO` records), `const_…` (74 constituents), `sources_…`. UTF-8 with BOM, CRLF; every value padded with spaces; decimal comma; non-numeric contents `-`, `traces`, `< x`.
- Codes are digits and unique; French names are unique (case-insensitive); 7 names exceed 160 characters (max 191). No duplicate (food, constituent) pair; every food has rows; energy is `-` or `traces` for 145 foods.
- Stdlib `xml.etree.ElementTree.iterparse` reads the compo file in ≈ 1.8 s. The stdlib reads neither 7z (`py7zr`) nor xlsx (`openpyxl`).

State of the code after N1 (reused, not duplicated):
- `food` already has `ciqual_code` (unique per user, present iff `source = 'ciqual'`, check `ck_food_ciqual_code`) and `copied_from_id` (self FK). No schema change is needed.
- `domain/foods`: `Nutrients`, `CIQUAL`, `MANUAL`, `ENERGY_MAX_KCAL`, `MASS_MAX_MG`, `food_draft`, `check_food_name`, `check_editable` (`food_read_only`), `check_not_archived`, `portion_draft` / `PortionDraft`.
- `storage/foods`: `insert`, `get`, `personal_names` (CIQUAL excluded), `nutrient_values` / `nutrients_of`, `portions_of`, `insert_portion`; `storage/app_settings.get` / `put`.
- `services/foods.get_detail` / `create`; `web/routes/foods` (`_form_values`, `_context`, `FoodBody`, `FOOD_IDS`, `food_form.html`, `food_edit.html` with the `food.ciqual_note`).
- `cli.py`: `_open_current_database`, `_backup_now`, nested actions (`device`), exit codes 0 / 1 / 2. `domain/users.SINGLE_USER_ID` is how a CLI-side service picks the user (`services/devices`).

## Chosen design

### 1. Input (D-130)

- The command reads the **extracted XML release**: `alim_*.xml` (names) and `compo_*.xml` (values). The other three files are not needed: the constituent codes are fixed in code (§2) and groups and sources are not used.
- `PATH` is either the folder holding the extracted files, or one of the two files (its folder is then used). The folder must hold **exactly one** `alim_*.xml` whose name does not start with `alim_grp` and exactly one `compo_*.xml`; zero or several of either is an error naming what was found.
- A path ending in `.7z`, `.xlsx` or `.xls` is refused with « extract the 7z archive (CIQUAL XML release) and pass the folder ». No new dependency (brief §10: none is measured as needed).
- The release date is read from the `alim` file name (`alim_YYYY_MM_DD.xml` → `YYYY-MM-DD`, a valid date, else none) and kept for the attribution (§6).
- The real release is **never committed** (72 MB uncompressed, ANSES's file). A developer who wants to try it extracts it under `.local/dev-data/ciqual/` (invariant 4: the only data folder Claude works in; `.local/` is never committed). Tests use a synthetic fixture and a generated file (§8).

### 2. Domain — `domain/ciqual.py` (new, pure)

- `CiqualError(DomainError)`: a refusal of the file's content, message in English naming the food code and constituent code.
- `CONSTITUENTS: Mapping[str, str]`, nutrient key → CIQUAL `const_code`, in `metrics.NUTRIENTS` order (a test asserts the keys equal `NUTRIENTS`):

  | Nutrient | `const_code` | CIQUAL constituent |
  |---|---|---|
  | `energy` | `328` | Energie, Règlement UE N° 1169/2011 (kcal/100 g) |
  | `protein` | `25000` | Protéines, N x facteur de Jones (g/100 g): CIQUAL's reference protein column (25003 is N x 6.25) |
  | `carbohydrate` | `31000` | Glucides (g/100 g) |
  | `sugars` | `32000` | Sucres (g/100 g) |
  | `fat` | `40000` | Lipides (g/100 g) |
  | `saturated_fat` | `40302` | AG saturés (g/100 g) |
  | `fibre` | `34100` | Fibres alimentaires (g/100 g) |
  | `salt` | `10004` | Sel chlorure de sodium (g/100 g) |

  Adding a nutrient to `metrics.NUTRIENTS` makes that test fail until a mapping is chosen (D-120 already says a new nutrient needs an N2 mapping).
- `food_code(raw) -> str`: stripped, `text.is_digits`, canonical `str(int(…))` so a padded or zero-led code stays the same key across releases; else `CiqualError`.
- `amount(raw, key, *, food, constituent) -> int | None` (D-131):
  - stripped; empty, `-`, `traces` (case-folded) or a text starting with `<` → `None` (unknown, never zero);
  - otherwise it must match `digits[,digits]` (a dot is accepted too): `decimal.Decimal`, then energy rounded half up to whole kcal, the masses ×1 000 rounded half up to mg (`ROUND_HALF_UP`, as D-124 rounds);
  - any other text, or a value above `foods.ENERGY_MAX_KCAL` / `foods.MASS_MAX_MG`, raises `CiqualError`.
  - Why not `units.parse`: it refuses more than three decimals by design (lossless user input, D-055); the import must round a publisher's six decimals. Different responsibility, same canonical units (`foods.nutrient_kind`).
  - The form rule `part_exceeds_total` is **not** applied: the importer stores what ANSES publishes.
- `CiqualFood(code, name, nutrients: foods.Nutrients)` and `foods_of(alims: Iterable[tuple[str, str]], values: Iterable[tuple[str, str, str]]) -> list[CiqualFood]`:
  - `alims` are raw `(alim_code, alim_nom_fr)`; `values` raw `(alim_code, const_code, teneur)` already limited to the eight codes.
  - Refusals (`CiqualError`): an empty name, a duplicate food code, a duplicate (food, constituent) pair, a value for a food absent from `alims`, a mapped constituent that appears in no row at all (a renumbered release must not silently become « all unknown »), no food at all.
  - Names are stripped and kept as published, whatever their length (the 160-character limit is a form rule, D-121; the `name` column has no length check).
  - A mapped constituent missing for one food is unknown (`None`).
- `release_date(file_name) -> str | None` (§1) and `RELEASE_SETTING = "ciqual.release_date"`.
- `ImportPlan(create, update, unchanged, absent)` and `plan(incoming: Sequence[CiqualFood], existing: Mapping[str, tuple[int, str, Nutrients]]) -> ImportPlan`:
  - `existing` maps the code of every CIQUAL food of the user (archived included) to its id, name and nutrients;
  - a new code → `create`; a known code whose name or nutrients differ → `update` (id, food); equal → counted `unchanged`; an existing code absent from the file → counted `absent` (kept as is).
  - The plan is the one statement of the upsert rule; storage only executes it.

### 3. Storage

**`storage/ciqual.py`** (new; reads the files, no rule):
- `CiqualFileError(StorageError)` (in `storage/errors.py`).
- `CiqualFiles(alim: Path, compo: Path)` and `locate(path) -> CiqualFiles` (the §1 rules on the file system).
- `read_alims(path) -> list[tuple[str, str]]`: `iterparse` over `ALIM`, the raw `alim_code` and `alim_nom_fr` texts; `elem.clear()` after each record.
- `read_values(path, const_codes: frozenset[str]) -> list[tuple[str, str, str]]`: `iterparse` over `COMPO`, keeping only rows whose stripped `const_code` is in `const_codes` (≈ 28 000 of 258 000), raw texts, `elem.clear()`.
- A `ParseError`, an `OSError` or a record missing one of the read elements → `CiqualFileError` (« malformed CIQUAL file <path>: … »). `defusedxml` is not added: the file is chosen by the user on their own machine and the stdlib parser does not resolve external entities.

**`storage/foods.py`** (extended, no rule):
- `insert(..., *, copied_from_id: int | None = None)`: the copy link (§5); every other caller unchanged.
- `ciqual_foods(connection, user_id) -> dict[str, tuple[int, str, Nutrients]]`: the user's CIQUAL foods by code, archived included, one query (input of `ciqual.plan`).
- `insert_ciqual(connection, user_id, foods: Sequence[CiqualFood], created_at)`: one `executemany`; `source = 'ciqual'`, `ciqual_code`, name, `nutrient_values`, `state` and `confidence` `NULL`.
- `update_ciqual(connection, changes: Sequence[tuple[int, CiqualFood]])`: one `executemany` writing **name and nutrient columns only** (never state, source, confidence, code, copy link or `archived_at`).

### 4. Services — `services/ciqual.py` (new)

- `CiqualRelease(folder, release_date, foods)` and `read_release(path) -> CiqualRelease`: `storage/ciqual.locate`, `read_alims`, `read_values(frozenset(CONSTITUENTS.values()))`, then `domain/ciqual.foods_of`. No database access: a bad file fails here, before any snapshot or write.
- `ImportReport(read, created, updated, unchanged, absent)` and `import_release(engine, user_id, release, now) -> ImportReport`: **one transaction**: `storage/foods.ciqual_foods` → `domain/ciqual.plan` → `insert_ciqual` / `update_ciqual` → `app_settings.put(RELEASE_SETTING, date)` when the release has a date. A failure rolls everything back.
- Personal foods are never read or written: they have no `ciqual_code` (`ck_food_ciqual_code`), so matching by code cannot reach them, copies included. Aliases and portions are other tables and are not touched.

### 5. Personal copy (D-134)

- `domain/foods.check_copyable(source, archived)`: `food_not_ciqual` when the source is not `ciqual`, `food_archived` when archived (an archived food shows no action until restored, D-121).
- `services/foods`:
  - `FoodView` gains `copied_from_id` and `copied_from_name` (`None` unless the food is a copy); `FoodDetail` gains `ciqual_release: str | None` (read from `app_settings` for a CIQUAL food or a copy, else `None`).
  - `copy_form(engine, user_id, food_id) -> FoodDetail`: `get_detail` after `check_copyable` (its refusal is turned into `NotFoundError` by the service: there is no copy page for that food).
  - `create_copy(engine, user_id, food_id, form, now) -> int`, one transaction: `_row`, `check_copyable`, `food_draft(source=MANUAL)` (every form rule: name 1–160, state required, energy required, ranges, parts), `check_food_name` against personal foods, `storage/foods.insert(..., copied_from_id=food_id)`, then each live portion of the original re-inserted on the copy (`PortionDraft(label, label_key, grams)` from the row: same values, no re-validation needed). Aliases are not copied. The original is not modified in any way.
  - Several copies of one food are allowed; personal name uniqueness already prevents two copies with the same name.
- `web/routes/foods`:

  | Method, path | Function | Answer |
  |---|---|---|
  | `GET /aliments/{id}/copie` | `copy_food_page` | `food_copy.html`: the food form in create mode, prefilled by `_form_values(detail)` (name, state empty for CIQUAL, nutrients as input texts, confidence), posting to the route below; 404 for a non-CIQUAL or archived food |
  | `POST /aliments/{id}/copie` | `copy_food` | `FoodBody`; success `204` + `HX-Redirect: /aliments/{copy_id}`; refusal → `food_form.html` `200` (ids `FOOD_IDS`, D-050) |

  Nothing is written until the user saves the prefilled form, so a stray tap creates nothing. The `PATCH /aliments/{id}` refusal `food_read_only` stays for a forged edit.
- A CIQUAL name longer than 160 characters (7 foods) is prefilled as is; saving refuses it with the existing `too_long` message under « Nom », and the user shortens it. No silent truncation.

### 6. Attribution (D-135)

- Text (strings in `locales/fr.json`, additive keys): `food.ciqual_attribution` « Source : table de composition nutritionnelle Ciqual de l’Anses, version du {date}. Licence Ouverte / Etalab 2.0. » and `food.ciqual_attribution_undated` (same without the version). `{date}` through `Display.local_date`.
- Where: on a CIQUAL food's page, on the copy page and on a copy's page (its values derive from CIQUAL). No external link (web rule: no external URL); the text names the source and the licence, as Etalab 2.0 asks.
- Docs: `README.md` « Data sources » section (same text in English, licence, download page URL as text), `docs/deployment/nas.md` « Import the CIQUAL table » (download the 7z, extract, run the command), `CLAUDE.md` commands list.

### 7. CLI (D-133) — `upkeep food import-ciqual PATH --config …`

- `food` is a command with nested actions, like `device` (`--config` after the action). One action in N2: `import-ciqual`, positional `path`.
- Order: `_open_current_database` (missing or outdated database → « run upkeep migrate », exit 1) → `services/ciqual.read_release(path)` (every file error before any write) → snapshot through the existing `_backup_now` (prints `backup <path>`, as `upkeep migrate` does before a change) → `import_release(engine, SINGLE_USER_ID, release, now)` → one summary line.
- User: `domain/users.SINGLE_USER_ID`, as `services/devices` does (D-017); the web reads the same id from the paired device.
- Output (English, D-004): `CIQUAL 2025-11-03 from <folder>: 3484 foods read; 3484 created, 0 updated, 0 unchanged; 0 kept absent from this release` (`CIQUAL release of unknown date` when no date). There is no « skipped » count: every record is either imported or the whole import fails.
- Exit codes: 0 success; 1 `CiqualError` (a `DomainError`), `CiqualFileError` / `StorageError`, `MigrationError`, `ConfigError` (all already caught by `main`), message `upkeep: error: …`; 2 usage.
- Safe while the server runs: one short `BEGIN IMMEDIATE` transaction under WAL (`busy_timeout`), as `upkeep device`.

### 8. Error handling

| Failure | What the user sees | What is left |
|---|---|---|
| Path missing, no / several `alim_*.xml` or `compo_*.xml`, a `.7z` / `.xls(x)` | `upkeep: error: …`, exit 1 | nothing written, no snapshot |
| Malformed XML, missing element | `malformed CIQUAL file <path>: …`, exit 1 | same |
| Unreadable or out-of-range value, duplicate code or pair, orphan value, a mapped constituent absent | `CIQUAL food <code>, constituent <code>: …`, exit 1 | same |
| Snapshot fails | `BackupError`, exit 1 | nothing written |
| Database error during the write | exit 1 | the transaction is rolled back; the snapshot remains |
| Copy form refused | messages under the fields, `200` | nothing written |

### Reused and new map rows

Reused: `food.ciqual_code` / `ck_food_ciqual_code`, `food.copied_from_id`, `domain/foods` (`Nutrients`, `nutrient_kind`, limits, `food_draft`, `check_food_name`, `check_editable`), `storage/foods` (`nutrient_values`, `nutrients_of`, `insert`, `portions_of`, `insert_portion`), `storage/app_settings`, `domain/text.is_digits`, `domain/users.SINGLE_USER_ID`, `cli._open_current_database` / `_backup_now`, the food form, `Display.local_date`. No file is written by the import besides the snapshot (`storage/backup`, already atomic).

New rows for `docs/architecture.md`:

| Responsibility | Implementation |
|---|---|
| CIQUAL constituent mapping, value reading and rounding, upsert plan | `domain/ciqual` (`CONSTITUENTS`, `amount`, `foods_of`, `plan`, `release_date`) |
| Locating and reading the CIQUAL XML files | `storage/ciqual` |
| CIQUAL rows of the food table (read by code, bulk insert, bulk update) | `storage/foods` (`ciqual_foods`, `insert_ciqual`, `update_ciqual`) |
| CIQUAL import operation | `services/ciqual` (`read_release`, `import_release`) |
| CIQUAL import from the CLI | `cli` (`food import-ciqual`) |
| Personal copy of a CIQUAL food | `domain/foods.check_copyable`, `services/foods.copy_form` / `create_copy`, `web/routes/foods` (`/aliments/{id}/copie`) |

## Rejected options

- **Reading the 7z or the xlsx**: needs `py7zr` or `openpyxl`, a new dependency with no measured need (brief §10); the extracted XML is the official format and is read by the stdlib in under 2 s.
- **Requiring all five XML files**: `const`, `alim_grp` and `sources` are not used; the eight constituent codes are fixed in code and guarded by the « constituent absent » refusal.
- **Committing the real file**: 72 MB of a third party's data in the repository; the parser is proved by a synthetic fixture in the same format and the size by a generated file.
- **`< x` stored as x or x/2, `traces` as 0**: invents a value; the roadmap says missing and traces are unknown.
- **An unreadable value stored as unknown with a warning**: a format change would pass silently; failing is reversible later (default, to confirm).
- **Applying the form rules (`part_exceeds_total`) to CIQUAL**: would drop or alter published data; the copy form applies them when the user takes ownership.
- **Truncating long CIQUAL names to 160 characters**: loses ANSES's text and could create equal names; the form rule applies to the copy only.
- **Inferring the state from the name** (« cru », « cuit »): a heuristic that would be wrong on composite names; `NULL` is « not stated » (D-120).
- **A food-level confidence derived from the per-value `code_confiance`**: a new aggregation rule for little value; the source `ciqual` already says where values come from.
- **Deleting or archiving CIQUAL foods absent from a newer release**: N3 entries point to them (invariant 8); they are kept as they are and counted.
- **Creating the copy on the first tap, then redirecting to its edit form**: a stray tap leaves a personal duplicate; the prefilled form writes only on save, and the result is the same personal food.
- **Copying aliases**: the same alias on the original and the copy makes A1's alias lookup ambiguous; the user moves the alias if wanted.
- **Archiving the original on copy**: the roadmap says the original is left unchanged.
- **No snapshot, or a snapshot only when something changes**: an update rewrites CIQUAL values that past day totals are computed from (invariant 9); one snapshot per run is cheap and pruned by retention; skipping it on a no-op would need a second read.
- **Importing at `upkeep migrate` or from the web**: D-083 and D-088.

## Impacts

- **Decisions** (written in `docs/decisions.md`, section « CIQUAL import (N2) »):
  - D-130: input = extracted XML release, path rules, no dependency, real file not committed.
  - D-131: constituent mapping, value reading (unknown for `-` / traces / `<`), rounding half up, strict failure (default, to confirm).
  - D-132: upsert by code, what an update writes, personal foods untouched, absent kept, state and confidence `NULL` (default, to confirm), names as published.
  - D-133: CLI shape, order (read, snapshot, one transaction), single user, output, exit codes, release date stored.
  - D-134: personal copy flow, routes, what is copied (portions yes, aliases no: default, to confirm).
  - D-135: attribution text and places.
  - D-136: the < 60 s criterion measured on a generated file of the real size in the default suite.
  None is superseded; they refine D-088, D-120, D-121 and D-123.
- **Effect on history**: re-importing a newer release changes the values of CIQUAL foods, so day totals computed from them (N3) change too. This is what D-088's upsert means and invariant 9 implies; the snapshot before the write and the personal copy (values frozen by the user) are the answers. Documented in `docs/deployment/nas.md`.
- **Search**: up to 3 484 more candidates, the size D-123 measured.
- **Export / backup / restore**: no new table or column; `populated.py` gains one CIQUAL food and one copy (with `copied_from_id`) so export round trips cover the link.
- **Docs**: `docs/architecture.md` (rows above, a « CIQUAL import » flow line), package `CLAUDE.md` of `domain` (`ciqual`, `foods.check_copyable`), `storage` (`ciqual`, `foods` additions, `errors`), `services` (`ciqual`, `foods` additions), `web` (copy routes, `food_copy.html`); root `CLAUDE.md` command line; `README.md`; `docs/deployment/nas.md`; `docs/ui-spec.md` (ui-designer, « N2 — »); `CHANGELOG.md`. Shared files get additive edits only.
- **Layering**: `domain/ciqual` imports only `domain` and the stdlib (`decimal`, `re`, `datetime`).

## Test plan

| « Done when » criterion | Tests |
|---|---|
| Importing the synthetic fixture twice yields the same foods with `source = ciqual`; missing or « traces » values are unknown, not zero | `tests/integration/test_n2_done_when.py`: `cli.main(["food", "import-ciqual", <fixture>, "--config", …])` twice on a migrated `tmp_path` database. First run: exit 0, created = n, a snapshot line. Second run: 0 created, 0 updated, n unchanged; the `food` rows (every column but `id`) are identical. Every row has `source = 'ciqual'`, its code, `state` and `confidence` `NULL`. The fixture's `-`, `traces`, `< 0,5` and missing-row values are `NULL`; checked against `expected.json` |
| Editing a CIQUAL food in the UI creates a personal copy and leaves the original unchanged | same file (TestClient, paired device): the CIQUAL food page shows the copy action and the attribution; `GET /aliments/{id}/copie` is prefilled; `POST` with state « cooked » and a changed protein → `HX-Redirect` to a new id; the copy has `source = 'manual'`, `copied_from_id`, no code, the original's live portions, no alias; the original row, its aliases and portions are byte-identical before and after; a second import still leaves the copy untouched |
| Full file in < 60 s | `tests/integration/test_ciqual_import_performance.py` (D-136, `real_fsync`): generates in `tmp_path` an `alim` file of 3 500 foods and a `compo` file of 3 500 × 74 rows in the real layout (BOM, CRLF, padding, decimal comma, a mix of `-` / `traces` / `<`), then times `read_release` + `import_release` on an empty database (< 60 s) and a second run (all unchanged); prints both timings. Run alone: `uv run pytest -q tests/integration/test_ciqual_import_performance.py` |
| *(user validation)* real file on the NAS | listed by the main session; command documented in `docs/deployment/nas.md` |

Fixtures (`/add-fixture` conventions, `"synthetic": true`):
- `tests/fixtures/ciqual-release/`: `alim_2025_11_03.xml`, `compo_2025_11_03.xml` (UTF-8 BOM, CRLF, padded values, `missing=" "` attributes, unmapped constituents, about ten foods), `expected.json` (stored rows by code), `notes.md`. Cases: decimal comma; six decimals rounded half up (`0,0005` g → 1 mg, `0,000499` g → 0 mg); energy `59,5` → 60; `-`, `traces`, `TRACES`, `< 0,5`, empty; a mapped constituent missing for one food; a food with every nutrient unknown; a name of 191 characters; sugars above carbohydrate (stored as published).
- `tests/fixtures/ciqual-release-next/`: a later release: one name changed, one value changed, one food removed, one food added, one unchanged; `expected.json` gives the report counts and rows.

Other tests:
- `tests/unit/test_ciqual.py`: `CONSTITUENTS` keys equal `metrics.NUTRIENTS`; `food_code` (padding, leading zeros, « ² » refused); `amount` for every accepted and refused spelling, both rounding boundaries, the range limits; `foods_of` refusals (empty name, duplicate code, duplicate pair, orphan value, absent constituent, no food); `release_date` (valid, invalid date, other name); `plan` (create, update on name only, on one nutrient only, unchanged, absent, archived existing treated like any existing code).
- `tests/integration/test_ciqual_files.py` (`tmp_path`): `locate` with a folder, each file, a `.7z`, a missing path, two `alim_*.xml`, `alim_grp_*` ignored; `read_values` filtering; malformed XML and a missing element → `CiqualFileError`.
- `tests/integration/test_ciqual_service.py`: personal foods (including copies with the CIQUAL name) untouched by an import; an archived CIQUAL food updated and still archived; aliases and portions kept; absent foods kept; `ciqual.release_date` stored; a failure in the middle of the write rolls back everything (injected error).
- `tests/integration/test_cli.py`: `food import-ciqual` output line, exit 1 on each refusal with nothing written and no snapshot, exit 1 on an outdated database, exit 2 without a path; `--config` after the action.
- `tests/integration/test_foods_service.py`: `copy_form` / `create_copy` (name taken, `too_long` on a long CIQUAL name, energy required when CIQUAL energy is unknown, `food_not_ciqual`, `food_archived`, several copies with different names, soft-deleted portions not copied); `FoodView.copied_from_*`, `FoodDetail.ciqual_release`.
- `tests/unit/test_foods.py`: `check_copyable`.
- `tests/integration/test_food_routes.py`: copy page 200 / 404 (personal, archived, foreign), `POST` refusal fragment and redirect; attribution on CIQUAL and copy pages, absent on a personal food.
- `tests/e2e/test_food_pages.py`: copy flow in the browser at 360 and 1280 px, light and dark, no horizontal scroll with the 191-character name, targets ≥ 48 px.
- Existing web audits cover the new template (status slot, strings from `fr.json`).

## Commit plan

Branch `claude/upkeep-n2`, footer `Milestone: N2`, each commit green.

1. `feat(domain): add CIQUAL mapping, value reading and import plan`: `domain/ciqual`, `foods.check_copyable`, unit tests, fixtures, `domain/CLAUDE.md`.
2. `feat(storage): read CIQUAL XML files and write CIQUAL food rows`: `storage/ciqual`, `errors`, `storage/foods` additions, tests, `storage/CLAUDE.md`.
3. `feat(cli): add upkeep food import-ciqual`: `services/ciqual`, `cli.py`, done-when (import part), performance and CLI tests, `services/CLAUDE.md`, root `CLAUDE.md` command, `README.md`, `docs/deployment/nas.md`.
4. `feat(nutrition): add the personal copy of a CIQUAL food and its attribution`: `services/foods` additions, routes, `food_copy.html`, strings, CSS if any, `populated.py`, route, done-when (copy part) and e2e tests, `web/CLAUDE.md`.
5. `docs(docs): close milestone N2`: `docs/architecture.md`, `CHANGELOG.md`.

## UI design

Task: a CIQUAL food is read-only; the user who finds a wrong or missing value (energy unknown, raw/cooked not stated) makes their own version in one short form, then logs with it. Decision: is this CIQUAL value good enough as published, or do I make my own version. Information: the CIQUAL values and their source on the page, what the copy keeps and leaves, and on a copy, which CIQUAL food it came from. Rare, desktop mostly, nothing on the session path (no tap budget); the 48 px rule holds. Exact ids, strings and states are in `docs/ui-spec.md`, « N2 — » sections. Everything is in roadmap N2, brief §4.4 and D-088, D-134, D-135: no approval needed. No new dependency, script, colour, token, breakpoint or JS.

**Layout** (one column, max `--text-max`, same as N1; 360 and 1280 px differ only by width).

```
CIQUAL food  /aliments/{id}          Copy page  /aliments/{id}/copie        A copy  /aliments/{id}
Lentilles, cuites  (h1)               Copie de Lentilles, cuites  (h1)       Lentilles maison  (h1)
Cuit · CIQUAL · Code CIQUAL : 20502   Corrigez les valeurs, choisissez       Cuit · Saisi à la main
Pour 100 g                             l'état, puis enregistrez : ...        Copie de Lentilles, cuites (link)
 Énergie ........... 116 kcal         Nom [ Lentilles, cuites        ]      Pour 100 g
 ...                                   État ( ) Cru ( ) Cuit ( ) Tel...       ...
 Source : table de composition ...     Valeurs pour 100 g  (8 rows)           Source : table ... (muted)
Portions / Alias (as N1)               Confiance ...                         Portions (copied) / Alias / Modifier
(replaces « Modifier l'aliment »:)     [Créer ma version] [Annuler]          Archivage
 Valeurs CIQUAL en lecture seule...    Source : table de composition ...
 Pour corriger ces valeurs, créez...
 [ Créer ma version ]
Archivage
```

**Entry point** (`food_edit.html`, CIQUAL branch only, in place of the lone `food.ciqual_note`): the same `section#aliment-edition`, now `food.ciqual_note` (unchanged) then a muted `food.copy_hint`, then `<a class="button" id="aliment-copier" href="/aliments/{id}/copie">` « Créer ma version ». A plain link (GET, nothing written until the user saves the prefilled form), styled like the « Modifier l'aliment » summary it replaces, same position (after Alias, before Archivage: reading and portions first, the rare correction last). An archived CIQUAL food keeps `food.archived_notice` and no link (the page would be a 404). A personal food is unchanged.

**Copy page** (`food_copy.html`, extends like `food_new.html`): h1 `food.copy_title` « Copie de {name} » (also the page title; long names wrap: `overflow-wrap: anywhere` on `.page-head h1` in `foods.css`), muted `food.copy_intro`, then `food_form.html` in create mode with `copy_of` set (below), then the attribution. The form is prefilled by `_form_values(detail)`: name as CIQUAL publishes it, nutrients as input texts (an unknown value is an empty input), state **none selected** (CIQUAL does not state it), confidence « Non précisée ». Energy stays required: for the 145 foods whose CIQUAL energy is unknown the field is empty and `required`. No new field, no source input; the result is a manual food.

`food_form.html` changes (one template, no copy of it): `copy_of` (the source `FoodView`, `None` elsewhere) selects `hx-post="/aliments/{copy_of.id}/copie"`, the primary label `food.copy_action` « Créer ma version », and the cancel link `href="/aliments/{copy_of.id}"` (back to the CIQUAL food, not to the list). `editing` stays false, so `autofocus` falls on « Nom » on first display, and on the first invalid field after a refusal (existing rule). Ids unchanged (`aliment-formulaire`, `aliment-nom`, ...).

**Save flow.** `POST /aliments/{id}/copie` JSON; success `204` + `HX-Redirect: /aliments/{copy_id}`: the user lands on the copy's page (the next step is its portions, as after N1 create); no toast, the h1, « Saisi à la main » and « Copie de … » say what happened. Refusal `200`, `food_form.html` with messages under the fields and every typed text kept (N1 rules): `too_long` under « Nom » for a CIQUAL name over 160 characters (prefilled whole, the user shortens it; no truncation), `required` under « État » and, if unknown, « Énergie », `food_name_taken` (a second copy with the same name), range and `part_exceeds_total` messages as N1. Failure (network, 5xx): the D-053 slot at the top of the form, button re-enabled (`hx-disabled-elt`). Back button after a save shows the form again; saving the same name then gives `food_name_taken`: no duplicate.

**A copy's provenance.** `food_meta.html` gains, when `detail.food.copied_from_id`, a second muted line `p#aliment-origine`: `food.copied_from` « Copie de » + `<a href="/aliments/{copied_from_id}">{copied_from_name}</a>` (internal link, also to an archived original: its page stays readable). The link is a block with `min-height: var(--target-min)` (48 px, the project rule is stricter than the WCAG 2.2 inline-link exemption). Source stays « Saisi à la main » on the first meta line (it is a manual food); no new tag in the list rows.

**Attribution** (D-135): one muted `<p class="muted food-attribution">`, no link, no icon, as the last element of the values `section` in `food_values.html` (it is the footer of the numbers it credits, so it follows them when the section is refreshed out of band), shown when the food's source is `ciqual` or `copied_from_id` is set; on the copy page, after the form (below the actions so it never pushes the fields down on a phone). Text: `food.ciqual_attribution` « Source : table de composition nutritionnelle Ciqual de l’Anses, version du {date}. Licence Ouverte / Etalab 2.0. » with `{date}` = `show.local_date(detail.ciqual_release)`; when the release date is unknown (`ciqual_release is none`) `food.ciqual_attribution_undated`. Personal foods that are not copies show none. It is not focusable, not a live region.

**States.** CIQUAL page: dated attribution, undated attribution, archived (no copy link), all values unknown (copy form opens with empty fields). Copy page: prefilled, refused per field, request failure, 404 (personal, archived, foreign or forged id: the 404 page). Copy page of a copy: the copy's own page, no copy action (personal food, editable in place as N1).

**Keyboard and focus.** CIQUAL page tab order adds « Créer ma version » where « Modifier l'aliment » was (after Alias, before Archiver). Copy page: « Nom » (autofocus), « État » (one stop), eight inputs, confidence (one stop), « Créer ma version », « Annuler »; Enter in a field submits. Copy's page: the origin link comes right after the h1 in the DOM and on screen.

**Style (`foods.css`, tokens only):** `.food-attribution { max-width: var(--text-max); }` (colour is `.muted`, already ≥ 4.5:1 light and dark), `.food-origin a { display: inline-flex; align-items: center; min-height: var(--target-min); }`, `.page-head h1 { overflow-wrap: anywhere; }` (foods pages only: the rule sits in `foods.css`, scoped `.food-title` if a class on the h1 is cleaner). `#aliment-copier` reuses `.button`. No new colour.

**Checks for review mode** (Chromium at 360 and 1280 px, light and dark): no horizontal scroll on the CIQUAL page, the copy page and a copy's page with the 191-character CIQUAL name in the h1, the « Nom » field and the origin link; « Créer ma version » (link and submit), « Annuler » and the origin link ≥ 48 px; attribution contrast; focus lands on « Nom » on first display; refusal of the long name focuses « Nom » with `too_long`; no inline script or style, no external resource (the attribution is text).

**Strings** (new keys in `locales/fr.json`, additive; reused: `food.ciqual_note`, `food.archived_notice`, `food.name_*`, `action.cancel`, `provenance.*`, every `catalog.error.*` of N1): `food.copy_action` « Créer ma version »; `food.copy_hint` « Pour corriger ces valeurs, créez votre version : l’original reste inchangé, ses portions sont copiées, pas ses alias. »; `food.copy_title` « Copie de {name} »; `food.copy_intro` « Corrigez les valeurs, choisissez l’état, puis enregistrez : l’aliment CIQUAL reste tel que publié. »; `food.copied_from` « Copie de »; `food.ciqual_attribution`, `food.ciqual_attribution_undated` (above); `catalog.error.food_not_ciqual` « Seul un aliment CIQUAL peut être copié. ».

**Needs approval.** None.
