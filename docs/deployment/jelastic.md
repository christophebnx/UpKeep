# Install and update on Infomaniak Jelastic Cloud

Target: one Infomaniak Jelastic Cloud environment holding a single **Linux / VPS node** (Ubuntu or AlmaLinux), running `upkeep serve` under systemd, with the database on the node's own disk and plain HTTP on a high, non-standard port (D-013, D-038, D-076). Not the Jelastic Python application server: it is built for WSGI apps, while Upkeep is its own ASGI server with a CLI. Design: `docs/architecture/2026-11-03-l6-operations.md` (names amended by D-090). Written for `upkeep 2.6.0`, a from-scratch install: the app starts empty, you create your exercises and templates in it (D-083).

Each step ends with a **Check**: a command and the output to expect. Commands run over SSH on the node, as `root` (prompt `#`) or as the dedicated user `upkeep` (prompt `$`, after `sudo -iu upkeep`).

> **The data folder must be on the node's own disk.** Never put `data_dir` on a Jelastic Shared Storage container or any mounted network volume (NFS, GlusterFS…): SQLite's locking and its WAL need local storage (brief §7.3). A database on a network volume can be corrupted silently.

## Quick install

Do sections 1 and 2 first (node, dedicated user, git and curl: the script does not create users or install packages), then run the script as `upkeep` (a login session, e.g. `ssh upkeep@<node>`, so that `systemctl --user` works):

```bash
$ curl -LsSf https://raw.githubusercontent.com/christophebnx/upkeep/main/install.sh \
  | UPKEEP_DIR=/home/upkeep/upkeep UPKEEP_DATA_DIR=/home/upkeep/data bash -s -- --service --pair iPhone
```

It installs uv and Python, clones `main`, runs `uv sync --frozen`, creates `config.yaml` (data folder `UPKEEP_DATA_DIR`, on the node's own disk) and the database, then with `--service` writes the systemd **user** unit `~/.config/systemd/user/upkeep.service` (it runs `upkeep serve`, `Restart=on-failure`), enables and starts it, and enables lingering (`loginctl enable-linger upkeep`) so the unit starts at boot without a login. If lingering is refused, the script warns: run `# loginctl enable-linger upkeep` as `root`. `--pair iPhone` prints a one-time pairing code. It refuses to run as root, checks its inputs before writing anything and never overwrites `config.yaml`, data or an existing unit, so running it again is safe. `./install.sh --help` lists the options.

- Optional CIQUAL table: `UPKEEP_CIQUAL_FILE=<folder, XML file or .7z>` imports it after the migration (`bsdtar`, `7zz`, `7z` or `7za` needed for a `.7z`).
- `--data-dir PATH` is the same as `UPKEEP_DATA_DIR`, and wins over it. Without either, the data folder is `~/upkeep-data`; a data folder that is the clone or inside it is refused (D-360, D-361). Never a Shared Storage or network volume.
- Then edit `config.yaml` as in section 5 (`host`, `port`, `public_host`) and restart: `$ systemctl --user restart upkeep`. The script does not set them. Logs: `$ journalctl --user -u upkeep`.
- The root **system** unit of section 7 (D-076) stays the manual alternative; do not run both for the same data folder.

Then go on with section 8 (exposure and firewall). The numbered sections below are what the script does, step by step.

## 1. Environment and node

1. Jelastic dashboard → **New Environment** → the **VPS** (or "Custom" / "Linux") tab → a **Ubuntu** (22.04 or later) or **AlmaLinux** (9 or later) node. One node, no load balancer, no Shared Storage.
2. Resources: 1 to 2 cloudlets reserved is enough for one user; give the node a **disk** of a few GiB (the database and 30 daily snapshots stay small).
3. Network: attach a **public IPv4** to the node (recommended), or plan a TCP endpoint (step 8).
4. Open an SSH session: dashboard → node → **Web SSH**, or your own key through the Jelastic SSH gate.

**Check**: `# cat /etc/os-release | head -n 2` → Ubuntu or AlmaLinux; `# df -h /home` → a local device (e.g. `/dev/…`), not an `nfs` or `glusterfs` mount.

## 2. Dedicated user, git

```bash
# useradd --create-home --shell /bin/bash upkeep
# apt-get install -y git curl        # Ubuntu
# dnf install -y git curl            # AlmaLinux
```

**Check**: `# id upkeep` → a uid; `# git --version` → `git version 2.x`.

## 3. uv and Python (as `upkeep`)

```bash
# sudo -iu upkeep
$ curl -LsSf https://astral.sh/uv/install.sh | sh     # installs into ~/.local/bin
$ . ~/.profile                                        # or open a new session
$ uv python install 3.12
```

**Check**: `$ uv --version` → `uv 0.x`; `$ uv python find 3.12` → a path under `~/.local/share/uv/python/`.

## 4. Clone `main`

```bash
$ cd /home/upkeep
$ git clone --branch main https://github.com/christophebnx/upkeep.git upkeep
```

**Check**: `$ git -C /home/upkeep/upkeep rev-parse --abbrev-ref HEAD` → `main`.

## 5. Settings

```bash
$ cd /home/upkeep/upkeep
$ cp config.example.yaml config.yaml
```

Edit `config.yaml` (git-ignored):

```yaml
server:
  host: "0.0.0.0"               # listen on every interface of the node
  port: 18765                   # high, non-standard
  public_host: "203.0.113.10"   # exactly what you type in the browser: the public IP, or the endpoint's host name
  https: false

storage:
  data_dir: "/home/upkeep/data" # absolute, on the node's own disk (never Shared Storage)

backup:
  retention_days: 30

calendar:
  time_zone: "Europe/Brussels"  # where the sessions take place
```

`public_host` must be exactly the host name typed in the browser, without the port: other `Host` headers are refused and the device cookie is bound to that name. If the NAS install is also used, keep the same `time_zone` on both (`docs/deployment/migration.md`). Write booleans as `true` / `false`; duplicate keys, unknown keys and wrong types stop the command with an error.

**Check**: `$ grep -E '^ +(host|port|public_host|data_dir):' config.yaml` → the four values above.

## 6. Install and create the database

```bash
$ uv sync --frozen
$ .venv/bin/upkeep --version
$ .venv/bin/upkeep migrate --config config.yaml
```

When the data will come from another install (NAS), follow `docs/deployment/migration.md` from here: the restore sets the empty database aside (`install.sh` already created it) and replaces it.

**Check**: `upkeep 2.6.0` (or the current version), then `database /home/upkeep/data/upkeep.sqlite at revision 0013` (or the current head). Nothing else is printed: the database is empty. Create your exercises and templates in the app once it runs (section 9).

## 7. systemd unit

systemd starts the server at boot, restarts it after a crash and keeps its logs, so `upkeep supervise` is not used on Jelastic (D-038, D-076). The daily backup runs inside the server, as on the NAS. This is the manual alternative to `install.sh --service` (a user unit with lingering, D-194); with the script's unit, skip this section. As `root`, create `/etc/systemd/system/upkeep.service`:

```ini
[Unit]
Description=Upkeep
After=network-online.target
Wants=network-online.target

[Service]
User=upkeep
WorkingDirectory=/home/upkeep/upkeep
ExecStart=/home/upkeep/upkeep/.venv/bin/upkeep serve --config config.yaml
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
# systemctl daemon-reload
# systemctl enable --now upkeep
```

**Check**: `# systemctl is-active upkeep` → `active`; `# journalctl -u upkeep -n 5` → a line ending in `Uvicorn running on http://0.0.0.0:18765 (Press CTRL+C to quit)`; `# curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18765/appairage` → `200`.

## 8. Exposure (plain HTTP) and firewall

V1 serves plain HTTP on the configured port; no Jelastic SSL, no load balancer, no reverse proxy (D-013: HTTPS is V2).

- **Public IP** (recommended): browse `http://<public IP>:18765/`; `public_host` is the IP (or a DNS name you point at it).
- **TCP endpoint** (no public IP): dashboard → environment **Settings** → **Endpoints** → add a TCP endpoint to private port `18765`. Jelastic gives a host name and a public port: set `public_host` to that host name and type the **public** port in the browser. The pairing URL printed by `upkeep device add` shows the private port: replace it by the public one.

Firewall: dashboard → environment **Settings** → **Firewall** (or the node's own firewall) → inbound rule allowing TCP `18765` only, plus SSH; everything else denied.

**Check**: from your computer, `curl -s -o /dev/null -w '%{http_code}\n' http://<public_host>:<port>/appairage` → `200`; only that port and SSH are open (e.g. `nc -z -w 3 <public_host> 8080` fails).

## 9. Pair the devices

```bash
$ cd /home/upkeep/upkeep
$ .venv/bin/upkeep device add iPhone --config config.yaml
```

(Already done for the first device if you ran `install.sh --pair iPhone`; the code is valid 10 minutes.)

Open the printed URL in Safari on the iPhone (with the public port when using an endpoint), type the 8 digits, tap « Appairer ». Same for the desktop browser with another name. Then create your exercises and session templates in the app (they start empty).

**Check**: `$ .venv/bin/upkeep device list --config config.yaml` → a row `iPhone  paired  …`.

## 10. Day-to-day

- Logs: `# journalctl -u upkeep -f`.
- Stop / start / restart: `# systemctl stop upkeep`, `# systemctl start upkeep`, `# systemctl restart upkeep`.
- Manual backup: `$ .venv/bin/upkeep backup --config config.yaml` (the server also takes one every day into `/home/upkeep/data/backups/`).
- With the script's user unit, replace `# systemctl …` and `# journalctl -u upkeep` by `$ systemctl --user …` and `$ journalctl --user -u upkeep`, here and in the update and restore sections.
- Export (`format_version` 2, every table of release 2.6.0 (portion counts and saved macro sets included), the aiport settings without their key): `$ .venv/bin/upkeep export /home/upkeep/export-$(date +%Y%m%d).json --config config.yaml` (or `--format csv`), or « Réglages » → « Données » in the browser.
- Revoke a lost device: `$ .venv/bin/upkeep device revoke <name> --config config.yaml`.

**Check**: `$ ls /home/upkeep/data/backups` → `upkeep-<UTC time>.sqlite` files, the newest less than a day old.

## 11. Update

When you are not logging a session:

```bash
$ cd /home/upkeep/upkeep
$ .venv/bin/upkeep update --config config.yaml
# systemctl restart upkeep
```

`upkeep update` refuses unless the clone is on `main` with no local changes (a data folder inside the clone shows as local changes and gets its own message; see [`mac.md`](mac.md) « Move the data folder out of the clone »), then pulls, runs `uv sync --frozen` and migrates the database (after a backup when a revision is pending), as on the NAS (D-052). It ends with `no upkeep supervise running; restart the server yourself`: systemd runs the server here, so restart it with `systemctl restart upkeep`. If a step fails, fix the cause and run `upkeep update` again before restarting.

From 2.0.0 to 2.1.0 the update applies two revisions, `0009` (quick entries) and `0010` (session reports), after the backup; every 2.0.0 row is kept and nothing needs re-entering (tested by `tests/integration/test_upgrade_2_0_to_2_1.py`). From 2.1.0 to 2.2.0 it applies one revision, `0011` (the `aiport_setting` table of the « aiport » settings page), after the backup; every 2.1.0 row is kept (tested by `tests/integration/test_upgrade_2_1_to_2_2.py`). The update also installs the new `python-multipart` dependency through `uv sync`. Existing `aiport:` settings and the `.env` key keep working: the page only overrides them, field by field. From 2.2.0 to 2.3.0 it applies one revision, `0012` (portion counts on day entries and recipe ingredients), after the backup; every 2.2.0 row is kept and an entry logged with a portion reads as one portion (tested by `tests/integration/test_upgrade_2_2_to_2_3.py`). From 2.3.0 to 2.4.0 it applies one revision, `0013` (the `macro_set` table of the saved macro sets and two nullable link columns on quick entries), after the backup; every 2.3.0 row is kept and nothing needs re-entering (tested by `tests/integration/test_upgrade_2_3_to_2_4.py`). The day log's week and month views need no revision. From 2.4.0 to 2.5.0 the update applies no revision (the head stays `0013`): the evolution of an exercise's sessions and the week energy balance are computed from the stored facts, every 2.4.0 row is read as it is (tested by `tests/integration/test_upgrade_2_4_to_2_5.py`). From 2.5.0 to 2.6.0 the update applies no revision either (the head stays `0013`): the nutrition against the maintenance level is computed from the stored facts, every 2.5.0 row is read as it is (tested by `tests/integration/test_upgrade_2_5_to_2_6.py`). The data folder of an existing install is never moved: the settings file keeps its `data_dir`; only a new install defaults to `~/upkeep-data` and refuses a data folder inside the clone.

**Check**: `# journalctl -u upkeep -n 20` shows a fresh `Uvicorn running on …` line; `$ .venv/bin/upkeep --version` → the new version.

## 12. Restore a backup

```bash
# systemctl stop upkeep
$ cd /home/upkeep/upkeep
$ ls /home/upkeep/data/backups
$ .venv/bin/upkeep restore upkeep-20261103T020000Z.sqlite --config config.yaml
# systemctl start upkeep
```

`upkeep restore` refuses while a server answers on the configured port (`a server answers on 127.0.0.1:18765; stop it first`). It probes the port once, at its start, and systemd is not covered by the supervise lock: stop the unit with `systemctl stop upkeep` (never by killing the process: `Restart=on-failure` would start it again within 5 s, possibly after the probe and in the middle of the restore), and start it only once the restore has printed its last line. It keeps the current database aside as `upkeep.sqlite.before-restore-<UTC time>` (never deleted), restores the snapshot and migrates it when it comes from an older shipped revision; details, refusals and an interrupted restore (rerun the command) as in `docs/deployment/nas.md` section 13.

**Check**: the output ends with `restored … at revision …` (and `database … at revision …` after a migration); `# systemctl is-active upkeep` → `active` after the start.

## 13. Reboot check

Dashboard → node → **Restart node**.

**Check**: `# systemctl is-active upkeep` → `active`; the iPhone opens the app without pairing again.
