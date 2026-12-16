# Install on a Mac

Run Upkeep on a Mac: alone (use it from the Mac's browser) or as the server for the iPhone on the same Wi-Fi. Same native deployment as the NAS (D-024): a git clone on `main`, uv, `upkeep migrate`, `upkeep serve` or `upkeep supervise`. Plain HTTP, local network only (D-013). The server stops while the Mac sleeps. A from-scratch install: the app starts empty, you create your exercises and templates in it (D-083).

## Quick install

Steps 1 to 4 in one command (git must be installed: `xcode-select --install`). It installs uv, clones into `~/upkeep`, creates the settings file with the data folder `~/Upkeep` and the database; run it again any time, it overwrites nothing:

```bash
curl -LsSf https://raw.githubusercontent.com/christophebnx/upkeep/main/install.sh | bash
```

`UPKEEP_DIR` and `UPKEEP_DATA_DIR` change the two folders, `UPKEEP_REPO` the repository URL. Then go on with section 5.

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

- `storage: data_dir`: a folder for your real data outside the clone, e.g. `"~/Upkeep"`. Never a synced folder (iCloud Drive, Dropbox, OneDrive): syncing a live SQLite file can corrupt it.
- Keep `calendar: time_zone: "Europe/Brussels"` unless you train elsewhere.
- For the Mac alone, keep `host: "127.0.0.1"` and `public_host: "localhost"`. For the iPhone, see section 6.

Without `--config`, every `upkeep` command reads `config.yaml` in the current folder; run them from `~/upkeep`.

## 4. Create the database and start

```bash
uv run upkeep migrate        # creates the empty database (prints "database … at revision 0001")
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

`upkeep supervise` runs the server and restarts it after a crash (D-051); launchd starts the supervisor at login. Create `~/Library/LaunchAgents/dev.upkeep.plist`, replacing `YOU` with your user name (`whoami`):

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
  <key>StandardErrorPath</key><string>/Users/YOU/Upkeep/launchd.log</string>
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

Without the supervisor: `git pull --ff-only && uv sync --frozen && uv run upkeep migrate`, then restart `upkeep serve`. Each migration takes a snapshot first. Never edit files in this clone: `upkeep update` refuses a clone with local changes.

## 9. Backups, export, restore

- A snapshot is taken every day the server runs, in `<data_dir>/backups/` (30 days kept). Also `uv run upkeep backup`.
- Copy `<data_dir>/backups/` to another disk now and then (Time Machine covers it if `data_dir` is in your home folder).
- Export: « Réglages » → « Données », or `uv run upkeep export ~/Desktop/upkeep.json`.
- Restore: stop the server (section 7), then `uv run upkeep restore <snapshot name>`; the current database is kept aside. Details in [`nas.md`](nas.md) section 13; the steps are the same on the Mac.

## 10. Browser tests on WebKit (pending V1 check)

The Mac can run the WebKit browser tests the build environment could not:

```bash
uv run playwright install webkit chromium
UPKEEP_REQUIRE_BROWSER=1 uv run pytest -q tests/e2e
```

## Moving to the NAS later

Follow [`migration.md`](migration.md): take a snapshot on the Mac, copy it to the NAS, `upkeep restore` it there.
