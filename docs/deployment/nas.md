# Install and update on the Synology NAS (LAN only)

Target: Synology DS224+ on DSM 7.2, the app reachable from the home network only (D-013, D-024). No Docker, no reverse proxy, no certificate, no router port forward. Design: `docs/architecture/2026-11-03-l1b-auth-and-deployment.md` and `docs/architecture/2026-11-03-l6-operations.md` (names amended by D-090); decisions D-038, D-049, D-051, D-052, D-074, D-075. Written for `upkeep 2.6.0`, a from-scratch install: the app starts empty, you create your exercises and templates in it (D-083).

Each step ends with a **Check**: a command and the output to expect. Commands run over SSH as the dedicated user unless stated otherwise. Paths below assume the volume `/volume1`; adapt if yours differs.

## Quick install

Do sections 1 and 2 first (dedicated user, SSH, Git: the script does not create users or install packages), then, over SSH as `upkeep`:

```bash
curl -LsSf https://raw.githubusercontent.com/christophebnx/upkeep/main/install.sh \
  | UPKEEP_DIR=/volume1/upkeep/upkeep UPKEEP_DATA_DIR=/volume1/upkeep/data bash -s -- --pair iPhone
```

It installs uv and Python, clones `main` into `UPKEEP_DIR`, runs `uv sync --frozen`, creates `config.yaml` from the example with `data_dir` set to `UPKEEP_DATA_DIR`, creates the database (`upkeep migrate`), and with `--pair iPhone` prints a one-time pairing code. It refuses to run as root, checks its inputs before writing anything, and never overwrites an existing `config.yaml`, data or service file, so running it again is safe. `./install.sh --help` lists the options.

- Do **not** pass `--service`: DSM has no systemd user session or launchd, so the script prints the command to register instead (`cd /volume1/upkeep/upkeep && .venv/bin/upkeep supervise --config config.yaml`). Put it in a DSM Task Scheduler boot-up task as in section 7.
- Optional CIQUAL table: `UPKEEP_CIQUAL_FILE=<folder, XML file or .7z>` imports it after the migration (see « Import the CIQUAL table »). A `.7z` needs `7zz`, `7z`, `7za` or `bsdtar` on the NAS; otherwise extract it yourself and give the folder.
- `--data-dir PATH` is the same as `UPKEEP_DATA_DIR`, and wins over it. Without either, the data folder is `~/upkeep-data`; a data folder that is the clone or inside it is refused (D-360, D-361). The data folder must be on a local volume.
- Edit `config.yaml` afterwards for the LAN (`host: "0.0.0.0"`, `public_host`, section 5): the script does not.

Then go on with section 7 (start at boot), 8 (firewall) and 9 (pair; skip it if you used `--pair`). The numbered sections below are what the script does, step by step; use them to check a step or to install by hand.

## 1. Dedicated user and SSH

1. DSM → Control Panel → User & Group → Create: user `upkeep`, member of `users` only (not `administrators`), with a home folder (Control Panel → User & Group → Advanced → "Enable user home service").
2. DSM → Control Panel → Terminal & SNMP → enable the SSH service. Allow `upkeep` to log in over SSH (on DSM 7 only administrators may by default; either add the user to the SSH-allowed list of your DSM version, or run the install steps from an admin account with `sudo -u upkeep -i`).
3. Create the folder of the app as an administrator: `sudo mkdir -p /volume1/upkeep && sudo chown upkeep:users /volume1/upkeep`.

**Check**: `ssh upkeep@<nas>` then `whoami && ls -ld /volume1/upkeep` → `upkeep` and a folder owned by `upkeep`.

## 2. Git

DSM → Package Center → install **Git Server** (it provides the `git` command).

**Check**: `git --version` → `git version 2.x`.

## 3. uv (and Python)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh     # installs into ~/.local/bin
. ~/.profile                                        # or open a new SSH session
uv python install 3.12
```

**Check**: `uv --version` → `uv 0.x`; `uv python find 3.12` → a path under `~/.local/share/uv/python/`.

## 4. Clone `main`

```bash
cd /volume1/upkeep
git clone --branch main https://github.com/christophebnx/upkeep.git upkeep
```

The clone lives on the local volume. The data folder must be on a local volume too, **never a mounted network share** (SQLite locking).

`install.sh` does steps 3 to 6 in one go (`UPKEEP_REPO` changes the repository); this guide shows each step.

**Check**: `git -C /volume1/upkeep/upkeep rev-parse --abbrev-ref HEAD` → `main`.

## 5. Settings

```bash
cd /volume1/upkeep/upkeep
cp config.example.yaml config.yaml
```

Edit `config.yaml` (git-ignored):

```yaml
server:
  host: "0.0.0.0"                  # listen on the LAN
  port: 8765
  public_host: "192.168.1.20"      # the LAN IP or name you type in the browser, without port
  https: false

storage:
  data_dir: "/volume1/upkeep/data" # absolute, on a local volume

backup:
  retention_days: 30

calendar:
  time_zone: "Europe/Brussels"     # where the sessions take place (optional, this is the default)
```

`public_host` must be exactly the host name typed in the browser: other `Host` headers are refused, and the device cookie is bound to that name. `time_zone` gives each session its local date and the times shown on its pages; it does not depend on the NAS's own zone (D-065). Write booleans as `true` / `false`. Duplicate keys, unknown keys and wrong types stop the command with an error.

Optional: to describe meals as text or dictate a session report (the keyboard microphone types the text; the voice memo import below is the only audio sent), connect aiport on the page « Réglages » → « aiport » (`/reglages/aiport`): address, model alias, API key, timeout, then « Tester la connexion ». Changes apply at once, without a restart. The page values win, field by field, over the optional defaults in the `aiport:` section of `config.yaml` (`base_url`, `model`, `timeout_seconds`, `api_key_secret`) and the `.env` key (`AIPORT_API_KEY=…`), which stay supported. The key entered on the page is stored in the database: it is in the daily snapshot backups, not in the exports. Without usable settings (address, model, key) the feature is absent. See `config.example.yaml`.

With a dictation (STT) profile set on the same page (the language is optional), the meal and session text pages also offer « Importer un mémo vocal »: the user picks an audio file (an iPhone Voice Memo), aiport transcribes it and the text lands in the field. The file limit is aiport's own, at most 25 MiB in Upkeep. The audio is forwarded then dropped: Upkeep never stores it. The first install of this feature adds the `python-multipart` dependency: `uv run upkeep update` runs `uv sync`, which pulls it.

**Check**: `grep -E '^ +(host|public_host|data_dir):' config.yaml` → the three values above.

## 6. Install and create the database

```bash
uv sync --frozen
.venv/bin/upkeep --version
.venv/bin/upkeep migrate --config config.yaml
```

**Check**: `upkeep 2.6.0` (or the current version), then `database /volume1/upkeep/data/upkeep.sqlite at revision 0013` (or the current head). Nothing else is printed: the database is empty (no exercise, no template). Create your exercises and templates in the app once it runs (section 9).

## 7. Start at boot

DSM → Control Panel → Task Scheduler → Create → Triggered Task → User-defined script:

- General: task name `upkeep`, user **`upkeep`**, event **Boot-up**, enabled.
- Task Settings → Run command:

  ```bash
  cd /volume1/upkeep/upkeep && .venv/bin/upkeep supervise --config config.yaml
  ```

Then select the task and click **Run** once, so you do not have to reboot now.

`upkeep supervise` runs `upkeep serve`, restarts it after a crash (1, 2, 4… seconds, at most 5 minutes), writes the logs to `/volume1/upkeep/data/logs/upkeep.log` (rotated, 5 × 1 MiB), and refuses to start twice on the same data folder.

**Check**: `cat /volume1/upkeep/data/supervise.pid` → a number; `tail -n 3 /volume1/upkeep/data/logs/upkeep.log` → a line ending in `Uvicorn running on http://0.0.0.0:8765 (Press CTRL+C to quit)`; from the NAS, `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8765/appairage` → `200`.

## 8. Firewall (LAN only)

DSM → Control Panel → Security → Firewall → enable, edit the rules of the active profile:

1. Allow: port 8765 (TCP), source IP = your LAN subnet (e.g. `192.168.1.0/255.255.255.0`).
2. Keep SSH and DSM allowed from the LAN.
3. Last rule: deny all.

Do **not** add any port forward on the router: the app is not exposed to the Internet during development (D-013).

**Check**: from a computer on the LAN, `curl -s -o /dev/null -w '%{http_code}\n' http://<public_host>:8765/appairage` → `200`; from a phone on mobile data (Wi-Fi off), the same URL does not load.

## 9. Pair the iPhone

Already done if you ran `install.sh --pair iPhone` (the code is valid 10 minutes: ask for another one if it expired). On the NAS:

```bash
cd /volume1/upkeep/upkeep
.venv/bin/upkeep device add iPhone --config config.yaml
```

It prints `device "iPhone" added; pairing code 1234 5678, valid until …Z (10 minutes)` and `open http://<public_host>:8765/appairage on the device and type the code`. In Safari on the iPhone, open that URL, type the 8 digits, tap « Appairer ». The browser lands on the home page and stays paired as long as it is used at least once every 400 days.

The code works once, for 10 minutes, and five wrong attempts block it. To get a new one: `upkeep device revoke iPhone --config config.yaml`, then `upkeep device add iPhone` again. Do the same for the desktop browser with another name.

Then create your exercises and session templates in the app (the catalog and the templates start empty).

**Check**: `.venv/bin/upkeep device list --config config.yaml` → a row `iPhone  paired  …`.

## 10. Day-to-day

- Logs: `tail -f /volume1/upkeep/data/logs/upkeep.log`.
- Stop: `kill $(cat /volume1/upkeep/data/supervise.pid)` (the server stops, then the supervisor; the PID file is removed). Start again with the task's **Run** button.
- Revoke a lost device: `.venv/bin/upkeep device revoke <name> --config config.yaml` (works while the server runs).
- Manual backup: `.venv/bin/upkeep backup --config config.yaml` (the server also takes one every day).

**Check**: after `kill`, `cat /volume1/upkeep/data/supervise.pid` → `No such file or directory`.

## 11. Update

When you are **not logging a session** (during the few seconds between the migration and the restart the old server runs on the new files):

```bash
cd /volume1/upkeep/upkeep
.venv/bin/upkeep update --config config.yaml
```

It refuses to run unless the clone is on `main` with no local changes (`config.yaml` and a gitignored data folder do not count; a data folder inside the clone that shows as local changes gets its own message, see [`mac.md`](mac.md) « Move the data folder out of the clone »; `install.sh` itself refuses a data folder inside the clone), then pulls, runs `uv sync --frozen`, migrates the database (after a backup when a revision is pending), and asks the supervisor to restart on the new code. When the pull brings nothing new it prints `already up to date; checking dependencies and database` and still runs the sync, the migration and the restart (D-052). If a step fails, it prints the step and its output, exits with code 1, and does not restart: the running server keeps its code. **Fix the cause and run `upkeep update` again**: the rerun completes the sync and the migration even though the code is already pulled, then restarts the server.

From 2.0.0 to 2.1.0 the update applies two revisions, `0009` (quick entries) and `0010` (session reports), after the backup; every 2.0.0 row is kept and nothing needs re-entering (tested by `tests/integration/test_upgrade_2_0_to_2_1.py`). From 2.1.0 to 2.2.0 it applies one revision, `0011` (the `aiport_setting` table of the « aiport » settings page), after the backup; every 2.1.0 row is kept (tested by `tests/integration/test_upgrade_2_1_to_2_2.py`). The update also installs the new `python-multipart` dependency through `uv sync`. Existing `aiport:` settings and the `.env` key keep working: the page only overrides them, field by field. From 2.2.0 to 2.3.0 it applies one revision, `0012` (portion counts on day entries and recipe ingredients), after the backup; every 2.2.0 row is kept and an entry logged with a portion reads as one portion (tested by `tests/integration/test_upgrade_2_2_to_2_3.py`). From 2.3.0 to 2.4.0 it applies one revision, `0013` (the `macro_set` table of the saved macro sets and two nullable link columns on quick entries), after the backup; every 2.3.0 row is kept and nothing needs re-entering (tested by `tests/integration/test_upgrade_2_3_to_2_4.py`). The day log's week and month views need no revision. From 2.4.0 to 2.5.0 the update applies no revision (the head stays `0013`): the evolution of an exercise's sessions and the week energy balance are computed from the stored facts, every 2.4.0 row is read as it is (tested by `tests/integration/test_upgrade_2_4_to_2_5.py`). From 2.5.0 to 2.6.0 the update applies no revision either (the head stays `0013`): the nutrition against the maintenance level is computed from the stored facts, every 2.5.0 row is read as it is (tested by `tests/integration/test_upgrade_2_5_to_2_6.py`). The data folder of an existing install is never moved: the settings file keeps its `data_dir`; only a new install defaults to `~/upkeep-data` and refuses a data folder inside the clone.

**Check**: the last line is `restart requested (supervisor pid N)`; `grep 'supervisor started' /volume1/upkeep/data/logs/upkeep.log | tail -n 1` shows a fresh timestamp after an update.

## Import the CIQUAL table (optional)

Fills the food reference with the ANSES CIQUAL table (about 3 500 foods). Run it when you want the foods, and again for a newer release.

With `install.sh`: set `UPKEEP_CIQUAL_FILE` to the extracted folder, the XML file or the `.7z` archive (it is extracted into a temporary folder, removed at the end), then run the script; it imports right after the migration, and a failed import fails the script. By hand:

1. Download the XML release from `https://ciqual.anses.fr/#/cms/telechargement/node/20` (`2025_11_03.7z`) and extract it: `7z x 2025_11_03.7z -o/volume1/upkeep/ciqual` (the folder must hold one `alim_*.xml` and one `compo_*.xml`; the command itself refuses a `.7z`, `.xlsx` or `.xls` file).
2. Import: `.venv/bin/upkeep food import-ciqual /volume1/upkeep/ciqual --config config.yaml` (the server may keep running). It takes a snapshot, then creates or updates the CIQUAL foods by code and prints one summary line. Nothing is written when the file or a value cannot be read.
3. A newer release changes the values of CIQUAL foods, so totals computed from them change too; a personal copy keeps its values. Foods absent from a newer release are kept.

Attribution (Licence Ouverte / Etalab 2.0), shown by the app on CIQUAL foods and their copies: « Source: Ciqual food composition table, ANSES, release of <date>. Licence Ouverte / Etalab 2.0. » (D-135).

**Check**: the last line starts with `CIQUAL 2025-11-03 from …: 3484 foods read`.

## 12. Export the data

A complete copy of every stored fact (archived and deleted items included), to keep or to open in another tool. The JSON file is `format_version` 2 and holds every table of release 2.6.0 (portion counts and saved macro sets included), the aiport settings without their key. It is not a backup: the app cannot be restored from it (section 13 restores a backup).

- From a browser: « Réglages » (linked from « Progression ») → « Données » → « Exporter en JSON » (one lossless file) or « Exporter en CSV » (a zip with one table per kind of data, for Excel, Numbers or LibreOffice). Safari on the iPhone asks where to save the file (Files).
- From the NAS, while the server runs:

  ```bash
  cd /volume1/upkeep/upkeep
  .venv/bin/upkeep export /volume1/upkeep/export-$(date +%Y%m%d).json --config config.yaml
  .venv/bin/upkeep export /volume1/upkeep/export-$(date +%Y%m%d).zip --format csv --config config.yaml
  ```

  The file must not exist yet (an existing file is never replaced) and its folder must exist.

Values are in stored units: weights in grams (`weight_g`), durations in seconds, distances in metres; enum values by key, with their labels in the `variable` table. The device and pairing-code hashes are not exported (D-072). CSV files are UTF-8 with a BOM and `;` as separator; an empty cell means "no value" (the JSON tells an empty text from no value, the CSV cannot).

**Check**: the command prints `exported N rows to /volume1/upkeep/export-….json`; `head -c 200 /volume1/upkeep/export-….json` shows `"format": "upkeep-export"`.

## 13. Restore a backup

Restore replaces the database by one of the daily snapshots in `/volume1/upkeep/data/backups/` (or any snapshot file of this version). **Stop the server first**: `upkeep restore` refuses while `upkeep supervise` holds its lock or while anything answers on the configured port, and then changes nothing.

1. Stop: `kill $(cat /volume1/upkeep/data/supervise.pid)`. Do not start the server again (task **Run**, a reboot) until step 4: `upkeep restore` holds the supervise lock while it runs, so `upkeep supervise` cannot start meanwhile, but it probes the port only once, at its start, so a plain `upkeep serve` started during the restore would not be caught.
2. Choose the snapshot: `ls /volume1/upkeep/data/backups` → `upkeep-20261103T020000Z.sqlite` … (UTC times, newest last).
3. Restore (a bare name is looked up in the backups folder; a path works too):

   ```bash
   cd /volume1/upkeep/upkeep
   .venv/bin/upkeep restore upkeep-20261103T020000Z.sqlite --config config.yaml
   ```

   It copies the snapshot (with its `-wal` / `-journal` files when present) into a scratch folder beside the database, writes one checked single-file copy of it (latest writes included), checks its schema revision, then moves the current database aside, **never deleting it**: `kept /volume1/upkeep/data/upkeep.sqlite.before-restore-<UTC time>` (with its `-wal` / `-shm` files when present, so the copy opens with its latest writes), then `restored … as /volume1/upkeep/data/upkeep.sqlite at revision 0001`. A snapshot taken by an older shipped revision is then migrated as `upkeep migrate` does (`database … at revision …`). The snapshot file itself is only read.
4. Start again with the task's **Run** button (DSM → Control Panel → Task Scheduler → `upkeep`).

Refusals print `upkeep: error: …`, exit with code 1 and leave the current database as it was: a corrupt or truncated snapshot (`snapshot failed the integrity check`), a file that is not an Upkeep database, a snapshot at a revision this code does not know (`snapshot is at revision X, unknown to this version (head …): it needs newer code, or it comes from release 1.0.0, which cannot be upgraded (D-082)`: run `upkeep update` first, unless it is a 1.0.0 file, see `docs/deployment/migration.md`), the database itself, a running server (`… stop it first`).

If the restore is interrupted between moving the current database aside and the final rename (power cut, disk error), `upkeep.sqlite` is missing and the server refuses to start (`database is not up to date; run upkeep migrate`): **run the same `upkeep restore` command again**; it completes (nothing is left to move aside). Keep the `.before-restore-*` files until you are sure you do not need them: they are not snapshots and are never pruned. The restore needs free space for about two copies of the snapshot while it runs; the scratch folder is removed at the end.

To **undo a restore**, restore the set kept aside, by its full path (a bare name is looked up in the backups folder): stop the server, then

```bash
.venv/bin/upkeep restore /volume1/upkeep/data/upkeep.sqlite.before-restore-<UTC time> --config config.yaml
```

It reads the file and the `-wal` / `-journal` beside it without changing them (a `-shm` is ignored), keeps every row (those still in the `-wal` included), and moves the database it replaces aside in its turn (`….before-restore-<new time>`).

**Check**: `ls /volume1/upkeep/data` → `upkeep.sqlite` and `upkeep.sqlite.before-restore-…`; after **Run**, « Historique » ends at the snapshot's date. The snapshot holds the devices as they were then: a device paired, or whose cookie was renewed, after the snapshot is sent to « Appairage »; pair it again with `upkeep device revoke <name>` then `upkeep device add <name>`.

## 14. Reboot check

Reboot the NAS (DSM → Restart). After it is back:

**Check**: `cat /volume1/upkeep/data/supervise.pid` → a number; the iPhone opens the app directly, without pairing again.

## Later: exposure through the DDNS (not V1 development)

Exposing the app on the Internet is a router change made by the user: forward a high, non-standard external port to `<NAS>:8765`. `public_host` then becomes the DDNS name. The device cookie is bound to the host name typed in the browser, so each device pairs again under the new name. HTTPS and a reverse proxy are V2 (D-013).

## Other hosts

- Infomaniak Jelastic Cloud: `docs/deployment/jelastic.md`.
- Moving the data between the NAS and Jelastic, in either direction: `docs/deployment/migration.md`.
