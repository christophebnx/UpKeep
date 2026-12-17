# Upkeep

Personal training, body and nutrition tracker: exercise catalog with shared variables, session templates organised as menus by movement pattern, fast set logging from the phone, progress tracking (records, RM, charts); body, nutrition, goals, energy and forecast modules are being added. One responsive web app (FastAPI, Jinja2, htmx, SQLite) for a single user, deployed natively on a Synology NAS (or an Infomaniak Jelastic Linux node). The interface is in French. The app starts empty: you create your exercises and templates in it.

Status: release 2.0.0 in progress (training module done in 1.0.0). Scope and milestones: [`docs/release-2.0.0-brief.md`](docs/release-2.0.0-brief.md), [`docs/roadmap.md`](docs/roadmap.md); where the build stands: [`docs/progress.md`](docs/progress.md).

## Documentation

| File | Content |
|---|---|
| `CLAUDE.md` | Project rules: invariants, commands, language, git workflow, definition of done |
| `docs/release-2.0.0-brief.md` | Approved 2.0.0 brief: scope, requirements, milestones, settled questions |
| `docs/release-1.0.0-brief.md` | Approved 1.0.0 brief (training only, done) |
| `docs/roadmap.md` | Milestones with their acceptance criteria (1.0.0: B0, L1a … L6; 2.0.0: F0 onwards) |
| `docs/progress.md` | Build status per milestone |
| `docs/architecture.md` | Layers, flows, responsibility map, configuration |
| `docs/decisions.md` | Decision log (D-NNN) |
| `docs/ui-spec.md` | UI rules and screens |
| `docs/architecture/` | Design notes, one per change |
| `docs/deployment/nas.md` | Install, pairing, update, export and restore on the Synology NAS (LAN only) |
| `docs/deployment/jelastic.md` | Install, update and restore on an Infomaniak Jelastic Linux node (systemd, local disk) |
| `docs/deployment/migration.md` | Moving the data between the NAS and Jelastic, in either direction |
| `docs/deployment/mac.md` | Install on a Mac, alone or as the server for the iPhone on the same Wi-Fi; start at login with launchd |

## Install

On a Mac or a Linux machine (NAS included), `install.sh` installs uv, the clone on `main`, the dependencies, a settings file and the database; it can be run again safely:

```bash
curl -LsSf https://raw.githubusercontent.com/christophebnx/upkeep/main/install.sh | bash -s -- --service --pair iPhone
```

or `./install.sh` from a clone. Options: `--service` (start at boot or login), `--pair NAME` (one-time pairing code), `--data-dir PATH`, and `UPKEEP_CIQUAL_FILE` (CIQUAL table to import); `./install.sh --help` lists them. Then follow the guide for your machine in [`docs/deployment/`](docs/deployment/) (pairing, iPhone access, start at boot).

## Development

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pre-commit install
uv run pytest -q -n auto
uv run ruff check . && uv run ruff format --check .
uv run pylint --disable=all --enable=duplicate-code src
uv run upkeep migrate --config config.example.yaml   # create / upgrade the (empty) database
uv run upkeep serve --config config.example.yaml   # http://127.0.0.1:8765
```

Every page except `/appairage` needs a paired browser: run `uv run upkeep device add NAME --config config.example.yaml` and type the printed code. More commands (backup, export, restore, devices, supervise, update, browser tests): `CLAUDE.md`, section "Commands". Install guides: [`docs/deployment/`](docs/deployment/).

CI (`.github/workflows/ci.yml`, D-079) is paused: it runs only when started by hand. Tests, ruff and duplicate detection run locally before every pull request; gitleaks and the commit-message check run in pre-commit.

## Data sources

The food reference can be filled with the CIQUAL table. Download the XML release from <https://ciqual.anses.fr/#/cms/telechargement/node/20> (`2025_11_03.7z`), extract it (`7z x 2025_11_03.7z`), then import the extracted folder (safe to repeat, a snapshot is taken first; personal foods are never touched):

```bash
uv run upkeep food import-ciqual PATH --config config.example.yaml
```

Attribution (Licence Ouverte / Etalab 2.0): « Source: Ciqual food composition table, ANSES, release of <date>. Licence Ouverte / Etalab 2.0. » The app shows it on CIQUAL foods and their personal copies. Details: D-130 to D-136 in `docs/decisions.md`.

## Claude Code workflow

Changes go through `/feature` (architect → ui-designer → developer → tester → reviewer → documentation), small local fixes through `/fix`, whole-tree checks through `/audit`; `/build-roadmap` builds the milestones in order and resumes from `docs/progress.md`. Hooks keep secrets unread and `main` untouched. Details in `CLAUDE.md` and `.claude/`.

## License

MIT, see `LICENSE`.
