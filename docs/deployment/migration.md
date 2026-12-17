# Move the data between the NAS and Jelastic

Moving Upkeep from the Synology NAS to Infomaniak Jelastic Cloud, or back, is a backup on the source, a copy, and a restore on the target (D-075, D-076). The database file carries everything (catalog, sessions, food, body, goals, settings, devices); the devices pair again because their cookie is bound to the host name. Written for `upkeep 1.0.0` (release 2.0.0 in progress).

> **Only data written by Upkeep can be moved.** A database, snapshot or export from release 1.0.0 (the former name, revisions 0002 to 0004) cannot be upgraded or imported (D-082): `upkeep migrate` and `upkeep restore` refuse it with `… is at revision 0004, unknown to this version (head 0001): it needs newer code, or it comes from release 1.0.0, which cannot be upgraded (D-082)` and change nothing. Start from scratch instead, with the install guides.

Below, **source** is the install that holds the data today and **target** the new one. Paths: NAS `/volume1/upkeep/…` (`docs/deployment/nas.md`), Jelastic `/home/upkeep/…` (`docs/deployment/jelastic.md`). Each step ends with a **Check**.

## Quick install

The target is prepared with `install.sh` (section 1): on the NAS `UPKEEP_DIR=… UPKEEP_DATA_DIR=… ./install.sh`, on Jelastic the same as `upkeep` with `--service` added later, after the restore. Then sections 2 to 7 move the data. Sections 1 to 7 are what to do by hand and what to check.

## 1. Prepare the target

Prepare the target with `install.sh`, as in the « Quick install » section of its guide (`nas.md` or `jelastic.md`), **without** `--service` and `--pair` so that nothing starts yet. The script installs the code and creates `config.yaml` and an empty database; the restore sets that empty database aside as `upkeep.sqlite.before-restore-<UTC time>` and replaces it. By hand instead: the guide **up to the settings**, then `uv sync --frozen`, without `upkeep migrate`. Either way:

- Same `calendar: time_zone` as the source: local dates and times of the sessions depend on it.
- Code at the **same version as the source, or newer**: a snapshot at a revision the target does not know is refused (`… unknown to this version …`: update the code first). A snapshot at an older shipped revision is migrated by the restore.
- Do not start the server on the target yet (NAS: do not click **Run**; Jelastic: do not create or enable the service yet, or stop it: `systemctl stop upkeep`, with `--user` for the script's user unit).

**Check**: on the target, `.venv/bin/upkeep --version` prints a version equal to or newer than the source's; no server answers on the target's port.

## 2. Stop the source and take a backup

Stop the source so that nothing is written after the backup:

- NAS: `kill $(cat /volume1/upkeep/data/supervise.pid)`.
- Jelastic: `systemctl stop upkeep`.

Then, on the source:

```bash
.venv/bin/upkeep backup --config config.yaml
```

It prints the snapshot path, e.g. `/volume1/upkeep/data/backups/upkeep-20261103T184200Z.sqlite`.

**Check**: the printed file exists; `ls -l` shows a size of a few hundred KiB or more.

## 3. Copy the snapshot to the target

Create the target's backups folder and copy the printed file into it, e.g. NAS → Jelastic:

```bash
ssh upkeep@<jelastic node> mkdir -p /home/upkeep/data/backups
scp /volume1/upkeep/data/backups/upkeep-20261103T184200Z.sqlite upkeep@<jelastic node>:/home/upkeep/data/backups/
```

Jelastic → NAS: the same with the paths swapped (`/volume1/upkeep/data/backups/` on the NAS).

**Check**: `sha256sum` of the file gives the same value on both hosts.

## 4. Restore on the target

```bash
.venv/bin/upkeep restore upkeep-20261103T184200Z.sqlite --config config.yaml
```

The bare name is looked up in the target's backups folder. The output ends with `restored … as <target data_dir>/upkeep.sqlite at revision …` (then `database … at revision …` when the target's code is newer and migrates it). Refusals change nothing (`docs/deployment/nas.md` section 13).

**Check**: `ls <target data_dir>` → `upkeep.sqlite`.

## 5. Start the target

- NAS: DSM → Task Scheduler → task `upkeep` → **Run** (and make sure the task is enabled for boot).
- Jelastic: `systemctl enable --now upkeep` (the root unit of `jelastic.md` section 7), or `systemctl --user enable --now upkeep` after `install.sh --service` has written its user unit (rerun it on the target now; it keeps `config.yaml` and the restored data).

**Check**: `curl -s -o /dev/null -w '%{http_code}\n' http://<target public_host>:<port>/appairage` → `200`.

## 6. Pair the devices again

The device cookie is bound to the host name typed in the browser, and the target has a different one: each browser must pair again. On the target, for each device listed by `upkeep device list`:

```bash
.venv/bin/upkeep device revoke iPhone --config config.yaml
.venv/bin/upkeep device add iPhone --config config.yaml
```

Open the printed URL on that device (on Jelastic with an endpoint, use the endpoint's public port), type the code. Update the bookmarks and the iPhone home-screen icon to the new address.

**Check**: `.venv/bin/upkeep device list --config config.yaml` → each device `paired` with a fresh `LAST SEEN`; « Historique » on the iPhone shows the latest session logged on the source.

## 7. Keep the source stopped, then retire it

Keep the source stopped, and keep its data, until the target has been used for a while:

- NAS: DSM → Task Scheduler → task `upkeep` → disable it (so a reboot does not start it).
- Jelastic: `systemctl disable --now upkeep` (`--user` for the script's unit).

Running both would split new sessions between two databases. Once the target is confirmed, the source's data folder can be archived; nothing on the target depends on it.

**Check**: on the source, `curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:<port>/appairage` → `000` (nothing answers), also after a reboot.
