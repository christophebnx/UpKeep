# Install on a Mac

Run Upkeep on a Mac: alone (use it from the Mac's browser) or as the server for the iPhone on the same Wi-Fi. Same native deployment as the NAS (D-024): a git clone on `main`, uv, `upkeep migrate`, `upkeep serve` or `upkeep supervise`. Plain HTTP, local network only (D-013). The server stops while the Mac sleeps. A from-scratch install: the app starts empty, you create your exercises and templates in it (D-083).

## Quick install

Sections 1 to 4 and 7 in one command (git must be installed: `xcode-select --install`). It installs uv, clones `main` into `~/upkeep`, runs `uv sync --frozen`, creates the settings file with the data folder `~/upkeep-data` (it refuses a data folder that is the clone or inside it, also when only the case of the names differs), creates the database, and with the options below registers the start-at-login agent and prints a pairing code:

```bash
curl -LsSf https://raw.githubusercontent.com/christophebnx/upkeep/main/install.sh | bash -s -- --service --pair Mac
```

- `--service`: writes `~/Library/LaunchAgents/dev.upkeep.plist` (agent `dev.upkeep`, running `upkeep supervise`, restarted after a crash, logs in `<data_dir>/logs/` and `~/Library/Logs/upkeep-launchd.log`) and loads it. It starts at login; stop it with `launchctl bootout gui/$(id -u)/dev.upkeep`. Without `--service`, start by hand with `uv run upkeep serve` (section 4).
- `--pair NAME`: prints a one-time code for a device called NAME; open http://localhost:8765/appairage and type it (section 5).
- `--data-dir PATH` (absolute, wins over `UPKEEP_DATA_DIR`), `UPKEEP_DIR` (clone folder), `UPKEEP_REPO` (repository URL). `./install.sh --help` lists the options.
- Optional CIQUAL table: `UPKEEP_CIQUAL_FILE=<folder, XML file or .7z>` imports it after the migration (a `.7z` needs `7zz`, `7z`, `7za` or `bsdtar`).
- `--service` needs a clone and home path made of letters, digits and `/ . _ -` only. Run it again any time: it refuses to run as root and never overwrites `config.yaml`, data or an existing agent file.

For the iPhone, set `host` and `public_host` as in section 6. The numbered sections below are what the script does, step by step.

## 1. Prerequisites (once)

```bash
xcode-select --install                               # git
curl -LsSf https://astral.sh/uv/install.sh | sh      # uv, installed into ~/.local/bin
```

Open a new Terminal window afterwards so `uv` is on the `PATH`.

## 2. Get the app

```bash
git clone --branch main https://github.com/christophebnx/upkeep.git ~/upkeep
cd ~/upkeep
uv sync --frozen                                     # Python 3.12 and the dependencies, in .venv
```

## 3. Settings

```bash
cp config.example.yaml config.yaml
open -e config.yaml                                  # TextEdit
```

Change:

- `storage: data_dir`: a folder for your real data outside the clone, e.g. `"~/upkeep-data"`. Never `~/Upkeep`: on the Mac's case-insensitive disk it is the clone `~/upkeep`. Never a synced folder (iCloud Drive, Dropbox, OneDrive): syncing a live SQLite file can corrupt it.
- Keep `calendar: time_zone: "Europe/Brussels"` unless you train elsewhere.
- For the Mac alone, keep `host: "127.0.0.1"` and `public_host: "localhost"`. For the iPhone, see section 6.

Without `--config`, every `upkeep` command reads `config.yaml` in the current folder; run them from `~/upkeep`.

## 4. Create the database and start

```bash
uv run upkeep migrate        # creates the empty database (prints "database … at revision 0013")
uv run upkeep serve          # http://localhost:8765 — Ctrl-C to stop
```

Then create your exercises and session templates in the app.

## 5. Pair the Mac's browser

In a second Terminal tab:

```bash
cd ~/upkeep
uv run upkeep device add Mac   # prints a one-time code, valid 10 minutes
```

Open http://localhost:8765/appairage and type the code. `uv run upkeep device list` shows the paired devices; `uv run upkeep device revoke NAME` removes one.

## 6. Use it from the iPhone (same Wi-Fi)

1. Find the Mac's address: `ipconfig getifaddr en0` (Wi-Fi; try `en1` if empty), e.g. `192.168.1.20`. Give the Mac a fixed address in the router (DHCP reservation) so it does not change.
2. In `config.yaml`: `host: "0.0.0.0"` (accept the local network) and `public_host: "192.168.1.20"` (the address the iPhone types; any other host name is refused).
3. Restart `upkeep serve` and allow incoming connections when the macOS firewall asks.
4. `uv run upkeep device add iPhone`, then open `http://192.168.1.20:8765/appairage` in Safari on the iPhone and type the code. Add the page to the home screen if you like (Share → Sur l'écran d'accueil).

Do not forward this port on the router: the app has no HTTPS in V1 (D-013).

## 7. Start automatically at login (optional)

`install.sh --service` does this (D-194). By hand: `upkeep supervise` runs the server and restarts it after a crash (D-051); launchd starts the supervisor at login. Create `~/Library/LaunchAgents/dev.upkeep.plist`, replacing `YOU` with your user name (`whoami`) (the script calls `/Users/YOU/upkeep/.venv/bin/upkeep supervise` directly, which is equivalent):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>dev.upkeep</string>
  <key>WorkingDirectory</key><string>/Users/YOU/upkeep</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/YOU/.local/bin/uv</string>
    <string>run</string>
    <string>upkeep</string>
    <string>supervise</string>
    <string>--config</string>
    <string>/Users/YOU/upkeep/config.yaml</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardErrorPath</key><string>/Users/YOU/Library/Logs/upkeep-launchd.log</string>
</dict>
</plist>
```

```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.upkeep.plist   # start now and at each login
launchctl bootout gui/$(id -u)/dev.upkeep                                  # stop and disable
```

The server logs are in `<data_dir>/logs/`. Stop the launchd job before running `upkeep serve` by hand: two servers on one port cannot both start.

## 8. Update

```bash
cd ~/upkeep
uv run upkeep update         # with upkeep supervise running: pull main, sync, migrate, restart (D-052)
```

Without the supervisor: `git pull --ff-only && uv sync --frozen && uv run upkeep migrate`, then restart `upkeep serve`. Each migration takes a snapshot first. Never edit files in this clone: `upkeep update` refuses a clone with local changes. When the only changes are your data files because the data folder is inside the clone, it says so and points to « Move the data folder out of the clone » below.

From 2.0.0 to 2.1.0 the update applies two revisions, `0009` (quick entries) and `0010` (session reports), after the backup; every 2.0.0 row is kept and nothing needs re-entering (tested by `tests/integration/test_upgrade_2_0_to_2_1.py`). From 2.1.0 to 2.2.0 it applies one revision, `0011` (the `aiport_setting` table of the « aiport » settings page), after the backup; every 2.1.0 row is kept (tested by `tests/integration/test_upgrade_2_1_to_2_2.py`). The update also installs the new `python-multipart` dependency through `uv sync`. Existing `aiport:` settings and the `.env` key keep working: the page only overrides them, field by field. From 2.2.0 to 2.3.0 it applies one revision, `0012` (portion counts on day entries and recipe ingredients), after the backup; every 2.2.0 row is kept and an entry logged with a portion reads as one portion (tested by `tests/integration/test_upgrade_2_2_to_2_3.py`). From 2.3.0 to 2.4.0 it applies one revision, `0013` (the `macro_set` table of the saved macro sets and two nullable link columns on quick entries), after the backup; every 2.3.0 row is kept and nothing needs re-entering (tested by `tests/integration/test_upgrade_2_3_to_2_4.py`). The day log's week and month views need no revision. From 2.4.0 to 2.5.0 the update applies no revision (the head stays `0013`): the evolution of an exercise's sessions and the week energy balance are computed from the stored facts, every 2.4.0 row is read as it is (tested by `tests/integration/test_upgrade_2_4_to_2_5.py`). From 2.5.0 to 2.6.0 the update applies no revision either (the head stays `0013`): the nutrition against the maintenance level is computed from the stored facts, every 2.5.0 row is read as it is (tested by `tests/integration/test_upgrade_2_5_to_2_6.py`). The data folder of an existing install is never moved: the settings file keeps its `data_dir`; only a new install defaults to `~/upkeep-data` and refuses a data folder inside the clone.

## Move the data folder out of the clone

Needed when `upkeep update` says « the data folder … is inside the clone … ». Cause: `install.sh` before this fix (R6) wrote the default data folder `~/Upkeep`, and on a case-insensitive disk (macOS APFS) `~/Upkeep` is the clone `~/upkeep`, so the database, `backups/` and `logs/` sit in the clone and show as local changes. Until you move them the app works as usual (serve, supervise, backups); only `upkeep update` refuses. Nothing is moved for you.

1. Stop the server so no file is open: `launchctl bootout gui/$(id -u)/dev.upkeep` (a plain kill is restarted by `KeepAlive`), or Ctrl-C on a hand-started `upkeep serve`.
2. Take a backup: `cd ~/upkeep && uv run upkeep backup --config config.yaml`.
3. Create the new folder: `mkdir ~/upkeep-data`.
4. Move the data entries by name, from the old data folder (the current `data_dir`, `~/Upkeep` here) to the new one. Never move the folder itself, which may be your clone. Paste this as is in Terminal (it runs in `bash`, so it behaves the same from the default `zsh`):

   ```bash
   bash -c 'shopt -s nullglob; cd "$1" || exit 1
   for f in upkeep.sqlite* .tmp-upkeep.sqlite-* .tmp-supervise.pid-* .tmp-restore-* backups logs supervise.lock supervise.pid; do
     if [ -e "$f" ]; then mv -v "$f" "$2"/; fi
   done' move ~/Upkeep ~/upkeep-data
   ```

   It moves everything Upkeep writes in its data folder: the database and its side files (`upkeep.sqlite`, `-wal`, `-shm`, `-journal`, and the `upkeep.sqlite.before-restore-*` copies a restore keeps aside), the leftovers of an interrupted write (`.tmp-*`), the snapshots (`backups/`), the logs (`logs/`) and the supervisor's `supervise.lock` and `supervise.pid`. Missing entries are skipped; each moved entry is printed.
5. In `~/upkeep/config.yaml`, set `storage: data_dir:` to the absolute path, e.g. `"/Users/<you>/upkeep-data"`.
6. `uv run upkeep migrate --config config.yaml` must print `database … at revision …` for your existing revision. If it creates a new empty database, stop and check step 4: the files are not in `~/upkeep-data`.
7. Restart: `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/dev.upkeep.plist`, or `uv run upkeep serve`. Open the app: your exercises and sessions are there.
8. `git status` shows nothing and `uv run upkeep update --config config.yaml` runs.

**Check**: `git -C ~/upkeep status --porcelain` → empty; the app shows your data. If `git status` still lists files, they are not your data: do not delete them, and ask.

## 9. Backups, export, restore

- A snapshot is taken every day the server runs, in `<data_dir>/backups/` (30 days kept). Also `uv run upkeep backup`.
- Copy `<data_dir>/backups/` to another disk now and then (Time Machine covers it if `data_dir` is in your home folder).
- Export (`format_version` 2, every table of release 2.6.0 (portion counts and saved macro sets included), the aiport settings without their key): « Réglages » → « Données », or `uv run upkeep export ~/Desktop/upkeep.json`.
- aiport (optional, text meals and session dictation): connect it on « Réglages » → « aiport » (`/reglages/aiport`), no restart needed. The page values win over the optional `aiport:` section of `config.yaml` and the `.env` key. The key entered there is stored in the database, so it is in the snapshots, not in the exports. With a dictation (STT) profile set there too, the meal and session text pages offer « Importer un mémo vocal » (an audio file, aiport's limit, at most 25 MiB in Upkeep; the audio is not stored). `uv sync` pulls the new `python-multipart` dependency on update.
- Restore: stop the server (section 7), then `uv run upkeep restore <snapshot name>`; the current database is kept aside. Details in [`nas.md`](nas.md) section 13; the steps are the same on the Mac.

## 10. Browser tests on WebKit (pending V1 check)

The Mac can run the WebKit browser tests the build environment could not:

```bash
uv run playwright install webkit chromium
UPKEEP_REQUIRE_BROWSER=1 uv run pytest -q tests/e2e
```

## Moving to the NAS later

Follow [`migration.md`](migration.md): take a snapshot on the Mac, copy it to the NAS, `upkeep restore` it there.
