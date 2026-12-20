"""Command-line entry point and composition root (D-004, D-044).

Exit codes: 0 success, 1 error, 2 usage (no command, unknown command, bad option).
Errors print `upkeep: error: <message>` on stderr. Tests call `main([...])` in-process.
Every command except `--version` reads the settings file given by `--config`. A handler receives
the settings and the parsed arguments; `device` has sub-commands (`add`, `list`, `revoke`).
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import uvicorn
from sqlalchemy.engine import Engine

import upkeep
from upkeep import __version__
from upkeep.config import ConfigError, Settings, load_settings
from upkeep.domain import devices as device_rules
from upkeep.domain.errors import DomainError
from upkeep.domain.timestamps import to_text
from upkeep.domain.users import SINGLE_USER_ID
from upkeep.ops import restore as restore_guard
from upkeep.ops import supervise, update
from upkeep.ops.commands import self_command
from upkeep.ops.errors import OpsError
from upkeep.ops.logs import utc_formatter
from upkeep.services import backups, devices, export
from upkeep.services import ciqual as ciqual_import
from upkeep.services.aiport import AiportClient
from upkeep.storage import db, files, migrate
from upkeep.storage.errors import MigrationError, StorageError
from upkeep.web.app import create_app
from upkeep.web.auth import PAIRING_PATH

PROG = "upkeep"
DEFAULT_CONFIG = Path("config.yaml")
NEVER = "-"

Handler = Callable[[Settings, argparse.Namespace], None]
ActionHandler = Callable[[Engine, Settings, argparse.Namespace], None]


def _now() -> datetime:
    return datetime.now(UTC)


def _backup_now(settings: Settings) -> Path:
    return backups.backup_now(
        settings.database_path, settings.backups_dir, _now(), settings.backup.retention_days
    )


def _make_data_dir(settings: Settings) -> None:
    data_dir = settings.storage.data_dir
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise MigrationError(f"cannot create data folder {data_dir}: {error.strerror}") from error


def _upgrade(settings: Settings, engine: Engine) -> None:
    """Upgrade the database to the head (one transaction) and print the revision: the one path of
    `upkeep migrate` and of a restored older snapshot."""
    revision = migrate.upgrade_to_head(engine)
    print(f"database {settings.database_path} at revision {revision}")


def run_migrate(settings: Settings, args: argparse.Namespace) -> None:
    """Create the data folder if needed, snapshot an existing database with pending revisions,
    then upgrade. A database at an unknown revision is refused before any snapshot or write
    (D-082); the revision line is the only output besides the backup line."""
    del args
    _make_data_dir(settings)
    existed = settings.database_path.is_file()
    engine = db.create_engine(settings.database_path)
    try:
        if existed and migrate.pending(engine):
            print(f"backup {_backup_now(settings)}")
        _upgrade(settings, engine)
    finally:
        engine.dispose()


def run_backup(settings: Settings, args: argparse.Namespace) -> None:
    """Snapshot the database now and prune expired snapshots."""
    del args
    print(_backup_now(settings))


def _taken(path: Path) -> StorageError:
    return StorageError(f"{path} already exists; choose a new file name")


def _new_file(path: Path) -> Path:
    """`path` when it does not exist yet and its folder does (an export never overwrites a file)."""
    if path.exists() or path.is_symlink():
        raise _taken(path)
    if not path.parent.is_dir():
        raise StorageError(f"folder not found: {path.parent}")
    return path


def run_export(settings: Settings, args: argparse.Namespace) -> None:
    """Write the whole database as a JSON or CSV export to a new file (safe while the server
    runs: one short read transaction under WAL; D-072 to D-074)."""
    target = _new_file(args.path)
    engine = _open_current_database(settings)
    try:
        exported = export.export(engine, args.format, _now(), __version__)
    finally:
        engine.dispose()
    try:
        files.atomic_write(target, exported.data, overwrite=False)
    except FileExistsError as error:  # created since `_new_file`: never replaced
        raise _taken(target) from error
    except OSError as error:
        raise StorageError(f"cannot write {target}: {error.strerror}") from error
    print(f"exported {exported.rows} rows to {target}")


def _snapshot_path(settings: Settings, raw: Path) -> Path:
    """A bare snapshot name is looked up in the backups folder first; anything else is a path."""
    if raw.parent == Path(".") and (settings.backups_dir / raw.name).is_file():
        return settings.backups_dir / raw.name
    return raw


def _migrate_restored(settings: Settings, revision: str) -> None:
    """Bring a restored older snapshot to the head as `upkeep migrate` does (no pre-migration
    snapshot: the restored file is itself a backup)."""
    engine = db.create_engine(settings.database_path)
    try:
        _upgrade(settings, engine)
    except MigrationError as error:
        raise MigrationError(
            f"{error}; the restored database is at revision {revision}; run upkeep migrate"
        ) from error
    finally:
        engine.dispose()


def run_restore(settings: Settings, args: argparse.Namespace) -> None:
    """Restore a snapshot as the database with the server stopped (D-075): the current database
    and its side files are kept aside, never deleted; an older revision is then migrated."""
    _make_data_dir(settings)
    snapshot = _snapshot_path(settings, args.snapshot)
    server = settings.server
    with restore_guard.server_stopped(settings.storage.data_dir, server.host, server.port):
        restored = backups.restore(snapshot, settings.database_path, _now())
        for path in restored.kept:
            print(f"kept {path}")
        print(f"restored {snapshot} as {settings.database_path} at revision {restored.revision}")
        if migrate.revision_order(restored.revision) == migrate.OLDER:
            _migrate_restored(settings, restored.revision)


def configure_logging() -> None:
    """Server logs on stderr, UTC timestamps, INFO; uvicorn's loggers propagate here."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(utc_formatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)


def _open_current_database(settings: Settings) -> Engine:
    """An engine on the database, refused unless the file exists and is at the head revision."""
    engine = db.create_engine(settings.database_path)
    try:
        current = settings.database_path.is_file() and migrate.is_up_to_date(engine)
    except MigrationError:
        engine.dispose()
        raise
    if not current:
        engine.dispose()
        raise MigrationError("database is not up to date; run upkeep migrate")
    return engine


def _llm(settings: Settings) -> AiportClient | None:
    """The aiport adapter when the settings hold an `aiport:` section, else None (A1 is absent)."""
    aiport = settings.aiport
    if aiport is None:
        return None
    return AiportClient(
        aiport.base_url,
        aiport.model,
        aiport.timeout_seconds,
        aiport.api_key,
        stt_profile=aiport.stt_profile,
        stt_language=aiport.stt_language,
        stt_timeout_seconds=aiport.stt_timeout_seconds,
    )


def _stt_on(settings: Settings) -> bool:
    """Whether audio upload is configured (an `aiport.stt_profile`)."""
    return settings.aiport is not None and settings.aiport.stt_profile is not None


def run_serve(settings: Settings, args: argparse.Namespace) -> None:
    """Serve the web app on the configured host and port (one worker), once the database is current."""
    del args
    engine = _open_current_database(settings)
    configure_logging()
    client = _llm(settings)
    app = create_app(settings, engine, clock=_now, llm=client, stt=client if _stt_on(settings) else None)
    uvicorn.run(
        app,
        host=settings.server.host,
        port=settings.server.port,
        server_header=False,
        proxy_headers=False,
        log_config=None,
    )


def _supervise_once(data_dir: Path, log_file: Path, config: Path, notice: str | None) -> bool:
    """Hold the lock and the PID file while the server is supervised; True when SIGHUP asked for a
    re-execution (the lock and PID file are released first, so the new process can take them)."""
    lock = supervise.acquire_lock(data_dir)
    stop = threading.Event()
    reexec = threading.Event()

    def on_stop(signum: int, frame: object) -> None:
        del signum, frame
        stop.set()

    def on_hangup(signum: int, frame: object) -> None:
        reexec.set()
        on_stop(signum, frame)

    try:
        supervise.write_pid(data_dir, os.getpid())
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, on_stop)
        signal.signal(signal.SIGHUP, on_hangup)
        supervisor = supervise.Supervisor(self_command(sys.executable, "serve", config), log_file)
        if notice is not None:
            supervisor.note(notice)
        supervisor.run(stop)
    finally:
        supervise.remove_pid(data_dir)
        os.close(lock)
    return reexec.is_set()


def run_supervise(settings: Settings, args: argparse.Namespace) -> None:
    """Run `upkeep serve` under a supervisor: restarts, rotating logs, one instance per data folder.

    SIGTERM / SIGINT stop the server and exit; SIGHUP (sent by `upkeep update`) stops the server and
    re-executes the supervisor, so both run the updated code. A failed re-execution (e.g. `.venv`
    being rebuilt) is logged and supervision resumes in this process, whose restart delay covers a
    server that cannot start yet.
    """
    data_dir = settings.storage.data_dir
    log_file = supervise.log_path(data_dir)
    notice: str | None = None
    while _supervise_once(data_dir, log_file, args.config, notice):
        command = self_command(sys.executable, "supervise", args.config)
        try:
            os.execv(command[0], command)
        except OSError as error:
            notice = f"cannot re-execute the supervisor ({error.strerror}); supervising with the current code"
            print(f"{PROG}: warning: {notice}", file=sys.stderr)
        else:
            return  # only reached when `execv` is replaced in tests


def run_update(settings: Settings, args: argparse.Namespace) -> None:
    """Update this deployed clone (pull, sync, migrate) and restart the supervised server."""
    tools = update.UpdateTools(
        run=update.run_command,
        find_supervisor=supervise.running_supervisor_pid,
        send_signal=os.kill,
        out=print,
        python=sys.executable,
        uv=shutil.which("uv"),
    )
    repo = Path(upkeep.__file__).resolve().parents[2]
    update.update(repo, args.config, settings.storage.data_dir, tools)


def _pairing_url(settings: Settings) -> str:
    scheme = "https" if settings.server.https else "http"
    return f"{scheme}://{settings.server.public_host}:{settings.server.port}{PAIRING_PATH}"


def _device_add(engine: Engine, settings: Settings, args: argparse.Namespace) -> None:
    new = devices.add_device(engine, args.name, _now())
    minutes = int(device_rules.CODE_TTL.total_seconds() // 60)
    print(
        f'device "{new.name}" added; pairing code {device_rules.format_code(new.code)}, '
        f"valid until {to_text(new.expires_at)} ({minutes} minutes)"
    )
    print(f"open {_pairing_url(settings)} on the device and type the code")


def _device_list(engine: Engine, settings: Settings, args: argparse.Namespace) -> None:
    del settings, args
    rows = [("NAME", "STATE", "CREATED", "LAST SEEN")]
    for info in devices.list_devices(engine):
        last_seen = to_text(info.last_seen_at) if info.last_seen_at else NEVER
        rows.append((info.name, info.state.value, to_text(info.created_at), last_seen))
    if len(rows) == 1:
        print("no devices")
        return
    widths = [max(len(row[column]) for row in rows) for column in range(len(rows[0]) - 1)]
    for row in rows:
        cells = [cell.ljust(width) for cell, width in zip(row[:-1], widths, strict=True)]
        print("  ".join([*cells, row[-1]]))


def _device_revoke(engine: Engine, settings: Settings, args: argparse.Namespace) -> None:
    del settings
    devices.revoke_device(engine, args.name, _now())
    print(f'device "{args.name.strip()}" revoked')


DEVICE_ACTIONS: dict[str, tuple[str, ActionHandler]] = {
    "add": ("add a device and print its one-time pairing code", _device_add),
    "list": ("list devices with their state and last use", _device_list),
    "revoke": ("revoke a device: its browser must pair again", _device_revoke),
}


def _run_action(
    actions: dict[str, tuple[str, ActionHandler]], settings: Settings, args: argparse.Namespace
) -> None:
    """Run the chosen action of a nested command on the current database (safe while the server runs: WAL)."""
    engine = _open_current_database(settings)
    try:
        actions[args.action][1](engine, settings, args)
    finally:
        engine.dispose()


def run_device(settings: Settings, args: argparse.Namespace) -> None:
    """Run a `upkeep device` action on the current database."""
    _run_action(DEVICE_ACTIONS, settings, args)


def _import_ciqual(engine: Engine, settings: Settings, args: argparse.Namespace) -> None:
    release = ciqual_import.read_release(args.path)  # every file error before any write
    print(f"backup {_backup_now(settings)}")
    report = ciqual_import.import_release(engine, SINGLE_USER_ID, release, _now())
    label = f"CIQUAL {release.release_date}" if release.release_date else "CIQUAL release of unknown date"
    print(
        f"{label} from {release.folder}: {report.read} foods read; {report.created} created, "
        f"{report.updated} updated, {report.unchanged} unchanged; "
        f"{report.absent} kept absent from this release"
    )


FOOD_ACTIONS: dict[str, tuple[str, ActionHandler]] = {
    "import-ciqual": ("import the extracted CIQUAL XML release into the food reference", _import_ciqual),
}


def run_food(settings: Settings, args: argparse.Namespace) -> None:
    """Run a `upkeep food` action on the current database."""
    _run_action(FOOD_ACTIONS, settings, args)


def _food_arguments(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", metavar="<action>", required=True)
    for name, (help_text, _) in FOOD_ACTIONS.items():
        action = actions.add_parser(name, help=help_text)
        action.add_argument(
            "path", type=Path, help="folder of the extracted CIQUAL XML files, or one of them"
        )
        _config_argument(action)


def _config_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help=f"settings file (default: {DEFAULT_CONFIG} in the current folder)",
    )


def _device_arguments(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="action", metavar="<action>", required=True)
    for name, (help_text, _) in DEVICE_ACTIONS.items():
        action = actions.add_parser(name, help=help_text)
        if name != "list":
            action.add_argument("name", help="device name (e.g. iPhone)")
        _config_argument(action)


def _export_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path", type=Path, help="new file to write (an existing file is never replaced)")
    parser.add_argument(
        "--format", choices=export.FORMATS, default=export.FORMATS[0], help="json (default) or csv (a zip)"
    )
    _config_argument(parser)


def _restore_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "snapshot", type=Path, help="snapshot file, or a bare name looked up in <data_dir>/backups/"
    )
    _config_argument(parser)


@dataclass(frozen=True)
class Command:
    """A `upkeep` sub-command: help text, handler, and its extra arguments if any."""

    help: str
    run: Handler
    arguments: Callable[[argparse.ArgumentParser], None] | None = None


COMMANDS: dict[str, Command] = {
    "migrate": Command("create or upgrade the database to the latest schema", run_migrate),
    "backup": Command("snapshot the database now and prune expired snapshots", run_backup),
    "restore": Command(
        "replace the database by a snapshot (server stopped; the current one is kept aside)",
        run_restore,
        _restore_arguments,
    ),
    "serve": Command("serve the web app (host and port from the settings file)", run_serve),
    "supervise": Command("run the server, restart it after a crash, write logs", run_supervise),
    "export": Command("write every stored fact to a new JSON or CSV file", run_export, _export_arguments),
    "update": Command("pull main, sync, migrate, then restart upkeep supervise", run_update),
    "device": Command(
        "add, list or revoke the devices allowed to use the app", run_device, _device_arguments
    ),
    "food": Command("import the CIQUAL food table", run_food, _food_arguments),
}


def build_parser() -> argparse.ArgumentParser:
    """The `upkeep` argument parser with one sub-command per operation."""
    parser = argparse.ArgumentParser(prog=PROG, description="Upkeep: training, body and nutrition tracker.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="<command>")
    for name, command in COMMANDS.items():
        sub = commands.add_parser(name, help=command.help)
        if command.arguments is None:
            _config_argument(sub)
        else:  # nested actions carry `--config` (a parent default would override the child's value)
            command.arguments(sub)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run `upkeep` with `argv` and return the exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_usage(sys.stderr)
        return 2
    try:
        COMMANDS[args.command].run(load_settings(args.config), args)
    except (DomainError, ConfigError, StorageError, OpsError) as error:
        print(f"{PROG}: error: {error}", file=sys.stderr)
        return 1
    return 0
