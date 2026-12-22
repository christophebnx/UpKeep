# ops/ — rules

- Host process management: supervision of `upkeep serve`, self-update of a deployed clone and the server-stopped guard of `upkeep restore` (D-038, D-051, D-075). Neither a business operation (`services/`) nor HTTP (`web/`).
- Imports allowed: the standard library, `domain` and `storage` (`tests/unit/test_layering.py`). Never `web`, `services`, `cli` or `config`: paths, commands and settings values are passed in.
- POSIX only (`fcntl`, signals): the NAS and the Jelastic Linux node.
- Tests never run real git, uv or network, and never sleep for real delays: commands, the clock and the wait between restarts are injected; child processes are the fake server `tests/fixtures/fake_server.py`.
- State files (the PID file) go through `storage/files.atomic_write`. Append-only logs are not state files (D-051): they use the stdlib `RotatingFileHandler`.
- Errors derive from `errors.OpsError`; the CLI maps them to exit code 1.

## Modules

| Module | Owns |
|---|---|
| `commands.py` | `self_command(python, command, config_path)`: the one `<python> -m upkeep <command> --config <absolute path>` argv (serve and supervise from `cli.run_supervise`, migrate from `update`) |
| `errors.py` | `OpsError`; `SupervisorRunningError(OpsError)` (the supervisor lock is held, raised by `supervise.acquire_lock`) |
| `logs.py` | `LOG_FORMAT`, `LOG_DATE_FORMAT`, `utc_formatter()`: the one log line format of the server (`cli.configure_logging`) and the supervisor |
| `supervise.py` | `Supervisor(command, log_path, policy, *, monotonic, wait, max_bytes, backup_count, kill_after_s).run(stop)`: child with output copied line by line to `<data_dir>/logs/upkeep.log` (1 MiB × 5), a child that cannot start counts as a failed run (`START_FAILED`, restart delay), `note(message)` writes a caller warning to the log, restart delay from `domain/supervision`, stop = SIGTERM then SIGKILL after 10 s; `log_path(data_dir)`, `acquire_lock(data_dir)` (`flock` on `supervise.lock`), `write_pid` / `remove_pid` (`supervise.pid`), `running_supervisor_pid(data_dir)` |
| `restore.py` | `server_stopped(data_dir, host, port, *, connect)` (D-075): holds `supervise.acquire_lock` for the whole restore (held → `OpsError` "upkeep supervise is running on this data folder; stop it first"), refuses when a TCP connect to the server answers within `PROBE_TIMEOUT_S` (`probe_host`: a wildcard host is probed on `127.0.0.1`; "a server answers on …; stop it first"); the connect is injected in tests |
| `update.py` | `update(repo, config_path, data_dir, tools)`: preconditions (clone on `main`, `git status --porcelain -z --untracked-files=all` empty, `uv` found; when every entry is untracked and inside `data_dir` by `os.path.samefile` (`_inside`: the path or an ancestor up to the clone), the specific `DATA_IN_CLONE` refusal pointing to `docs/deployment/mac.md`, D-362; one parser `_status_entries`), `git pull --ff-only`, `uv sync --frozen`, `upkeep migrate` in a new process, SIGHUP to `running_supervisor_pid`, all run even when HEAD is unchanged so a rerun completes a half-applied update (D-052); a failing step echoes its output and raises `OpsError` (no restart); an undeliverable SIGHUP raises `OpsError` saying the migration was applied. `UpdateTools` (injected runner, supervisor lookup, signal sender, output, python, uv), `run_command` (the real runner) |
