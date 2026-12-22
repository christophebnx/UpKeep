"""`install.sh` run in a sandbox: stub `uv`, `git`, service managers and extractor, a temporary
home and clone (R2; D-192 to D-196)."""

from __future__ import annotations

import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from support.install_script import REPO, SEVEN_ZIP, Sandbox

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="install.sh targets macOS and Linux")

SYNC = "uv sync --frozen"
MIGRATE = "uv run upkeep migrate --config config.yaml"
SYSTEMD = {"UPKEEP_SERVICE_MANAGER": "systemd", "UPKEEP_NO_START": "1"}
SERVICE_TOOLS = ("systemctl", "loginctl", "launchctl")


@pytest.fixture
def box(tmp_path: Path) -> Sandbox:
    return Sandbox(tmp_path)


def _data(box: Sandbox) -> Path:
    return box.root / "data"


def _install(box: Sandbox, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return box.run("--data-dir", str(_data(box)), *args, env=env)


def _unit(box: Sandbox) -> Path:
    return box.home / ".config/systemd/user/upkeep.service"


def _plist(box: Sandbox) -> Path:
    return box.home / "Library/LaunchAgents/dev.upkeep.plist"


def _settings(box: Sandbox) -> Path:
    return box.clone / "config.yaml"


def _import_calls(box: Sandbox) -> list[str]:
    return [c for c in box.calls if "import-ciqual" in c]


def _service_calls(box: Sandbox) -> list[str]:
    return [c for c in box.calls if c.startswith(SERVICE_TOOLS)]


# --- help and usage


def test_help_exits_0_and_does_nothing(box: Sandbox) -> None:
    before = box.snapshot()
    done = box.run("--help")
    assert done.returncode == 0
    for option in ("--data-dir", "--service", "--pair"):
        assert option in done.stdout
    assert box.calls == []
    assert box.snapshot() == before


@pytest.mark.parametrize("args", [("--bogus",), ("--data-dir",), ("--pair",), ("--pair", ""), ("--pair=",)])
def test_usage_errors_exit_2(box: Sandbox, args: tuple[str, ...]) -> None:
    done = box.run(*args)
    assert done.returncode == 2
    assert "usage: install.sh" in done.stderr
    assert box.calls == []
    assert not _settings(box).exists()


def test_help_piped_from_curl_still_exits_0(box: Sandbox) -> None:
    done = box.run("--help", stdin=(box.clone / "install.sh").read_text())
    assert done.returncode == 0
    assert "usage: install.sh" in done.stdout


# --- first run, rerun, existing settings


def test_first_run_creates_settings_and_migrates(box: Sandbox) -> None:
    done = _install(box)
    assert done.returncode == 0, done.stderr
    settings = _settings(box).read_text()
    assert f'data_dir: "{_data(box)}"' in settings
    assert "\n# aiport:" in settings
    assert "\naiport:" not in settings
    assert [c for c in box.calls if c.startswith("uv")] == [SYNC, MIGRATE]
    assert "uv run upkeep serve" in done.stdout  # no service: the start command
    assert "device add NAME" in done.stdout


def test_second_run_changes_nothing(box: Sandbox) -> None:
    assert _install(box, "--service", env=SYSTEMD).returncode == 0
    first_calls = list(box.calls)
    before = box.snapshot()
    again = _install(box, "--service", env=SYSTEMD)
    assert again.returncode == 0, again.stderr
    assert box.snapshot() == before  # bytes and mtimes
    assert box.calls[len(first_calls) :] == first_calls
    assert not list(box.clone.glob("config.yaml.*"))


def test_existing_settings_are_kept_byte_for_byte(box: Sandbox) -> None:
    mine = b'storage:\n  data_dir: "/mine"\n# my own comment\n'
    _settings(box).write_bytes(mine)
    done = _install(box)
    assert done.returncode == 0
    assert _settings(box).read_bytes() == mine
    assert "keeping the existing config.yaml" in done.stdout
    assert "ignored" in done.stdout  # the explicit data folder
    assert MIGRATE in box.calls


def test_data_dir_from_the_environment_and_the_flag_wins(box: Sandbox) -> None:
    assert box.run(env={"UPKEEP_DATA_DIR": "/srv/from-env"}).returncode == 0
    assert 'data_dir: "/srv/from-env"' in _settings(box).read_text()
    _settings(box).unlink()
    assert box.run("--data-dir=/srv/flag", env={"UPKEEP_DATA_DIR": "/srv/from-env"}).returncode == 0
    assert 'data_dir: "/srv/flag"' in _settings(box).read_text()


def test_the_default_data_dir_is_upkeep_data_in_home(box: Sandbox) -> None:
    assert box.run().returncode == 0
    assert f'data_dir: "{box.home}/upkeep-data"' in _settings(box).read_text()


@pytest.mark.parametrize(
    "bad",
    ["relative/path", "", '/with"quote', "/back\\slash", "/pipe|here", "/amp&here", "/new\nline"],
)
def test_invalid_data_dir_is_refused_before_anything_is_written(box: Sandbox, bad: str) -> None:
    before = box.snapshot()
    done = box.run("--data-dir", bad)
    assert done.returncode == 1
    assert "install.sh: error:" in done.stderr
    assert box.calls == []
    assert not _settings(box).exists()
    assert box.snapshot() == before


# --- data folder out of the clone (R6, D-360, D-361)


def _refused(box: Sandbox, data: str) -> subprocess.CompletedProcess[str]:
    before = box.snapshot()
    done = box.run("--data-dir", data)
    assert done.returncode == 1, done.stdout
    assert "is the clone folder" in done.stderr
    assert box.calls == []
    assert box.snapshot() == before
    assert not _settings(box).exists()
    return done


@pytest.mark.parametrize(
    "suffix",
    [
        "",
        "/",
        "//",
        "/data",
        "/data/",
        "/a/b/c",
        "/.",
        "/./data",
        "/../clone",
        "/../clone/data",
        "/nothing/../data",
        "/a/b/../..",
    ],
)
def test_a_data_folder_equal_to_or_inside_the_clone_is_refused(box: Sandbox, suffix: str) -> None:
    done = _refused(box, f"{box.clone}{suffix}")
    assert str(box.clone) in done.stderr


@pytest.mark.parametrize("name", ["CLONE", "Clone", "CLONE/sub", "cLoNe/Data/"])
def test_a_data_folder_differing_only_by_case_is_refused(box: Sandbox, name: str) -> None:
    done = _refused(box, f"{box.root}/{name}")
    assert "differing only by case" in done.stderr
    assert "--data-dir" in done.stderr


def test_a_dotdot_path_resolving_into_the_clone_is_refused(box: Sandbox) -> None:
    (box.root / "other").mkdir()
    _refused(box, f"{box.root}/other/../clone/data")
    _refused(box, f"{box.root}/nonexistent/../clone")


def test_a_symlink_to_the_clone_is_refused(box: Sandbox) -> None:
    link = box.root / "link"
    link.symlink_to(box.clone)
    _refused(box, str(link))
    _refused(box, f"{link}/data")
    _refused(box, f"{link}/")


def test_a_symlink_inside_the_clone_pointing_out_is_accepted(box: Sandbox) -> None:
    outside = box.root / "outside"
    outside.mkdir()
    (box.clone / "ext").symlink_to(outside)
    assert box.run("--data-dir", str(box.clone / "ext")).returncode == 0


@pytest.mark.parametrize("name", ["clone-data", "clone2", "clone.d", "cloneX/data"])
def test_a_folder_sharing_only_a_prefix_with_the_clone_is_accepted(box: Sandbox, name: str) -> None:
    done = box.run("--data-dir", f"{box.root}/{name}")
    assert done.returncode == 0, done.stderr
    assert f'data_dir: "{box.root}/{name}"' in _settings(box).read_text()


def test_the_parent_of_the_clone_is_accepted(box: Sandbox) -> None:
    assert box.run("--data-dir", str(box.root)).returncode == 0


def test_an_existing_settings_file_skips_the_data_folder_check(box: Sandbox) -> None:
    mine = b'storage:\n  data_dir: "/mine"\n'
    _settings(box).write_bytes(mine)
    done = box.run("--data-dir", str(box.clone / "data"))
    assert done.returncode == 0, done.stderr
    assert _settings(box).read_bytes() == mine
    assert "ignored" in done.stdout
    done = box.run("--data-dir", str(box.clone), env={"UPKEEP_DATA_DIR": str(box.clone)})
    assert done.returncode == 0


def test_the_environment_variable_is_checked_like_the_flag(box: Sandbox) -> None:
    done = box.run(env={"UPKEEP_DATA_DIR": f"{box.clone}/data"})
    assert done.returncode == 1
    assert "is the clone folder" in done.stderr
    assert box.calls == []


def test_the_default_data_folder_is_accepted_beside_the_clone(box: Sandbox) -> None:
    assert box.run().returncode == 0
    assert f'data_dir: "{box.home}/upkeep-data"' in _settings(box).read_text()


def test_a_home_clone_refuses_the_mixed_case_default_of_old_versions(box: Sandbox) -> None:
    """The bug: clone ~/upkeep, data folder ~/Upkeep (one folder on a case-insensitive disk)."""
    clone = box.home / "upkeep"
    shutil.move(str(box.clone), clone)
    before = {p: p.read_bytes() for p in clone.iterdir()}
    done = subprocess.run(
        ["bash", str(clone / "install.sh"), "--data-dir", str(box.home / "Upkeep")],
        env=box.env,
        cwd=box.root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert str(box.home / "Upkeep") in done.stderr
    assert str(clone) in done.stderr
    assert box.calls == []
    assert before == {p: p.read_bytes() for p in clone.iterdir()}


@pytest.mark.parametrize("data", ["", "/", "/Sub", "/sub/deeper"])
def test_the_clone_from_curl_path_refuses_a_data_folder_in_the_target(box: Sandbox, data: str) -> None:
    target = box.home / "upkeep"
    before = box.snapshot()
    done = box.run(
        "--data-dir",
        f"{box.home}/Upkeep{data}",
        env={"UPKEEP_DIR": str(target)},
        stdin=(box.clone / "install.sh").read_text(),
    )
    assert done.returncode == 1, done.stdout
    assert "is the clone folder" in done.stderr
    assert box.calls == []  # no git clone, no uv
    assert not target.exists()
    assert box.snapshot() == before


def test_the_clone_from_curl_path_accepts_a_neighbour_data_folder(box: Sandbox) -> None:
    target = box.home / "upkeep"
    done = box.run(
        "--data-dir",
        f"{box.home}/upkeep-data",
        env={"UPKEEP_DIR": str(target)},
        stdin=(box.clone / "install.sh").read_text(),
    )
    assert "is the clone folder" not in done.stderr
    assert any(c.startswith("git clone") and c.endswith(str(target)) for c in box.calls)  # stub git


@pytest.mark.parametrize("target", ["upkeep", "~/upkeep"])
def test_a_relative_target_does_not_hang_and_is_checked(box: Sandbox, target: str) -> None:
    # no "/" in the path (or a quoted, unexpanded "~"): resolved against the current folder
    done = box.run(
        "--data-dir",
        f"{box.root}/{target.upper()}/data",
        env={"UPKEEP_DIR": target},
        stdin=(box.clone / "install.sh").read_text(),
    )
    assert done.returncode == 1, done.stdout
    assert "is the clone folder" in done.stderr
    assert box.calls == []


def test_an_existing_folder_that_is_not_a_clone_is_refused_before_any_write(box: Sandbox) -> None:
    target = box.home / "upkeep"
    target.mkdir()
    (target / "notes.txt").write_text("mine")
    before = box.snapshot()
    done = box.run(
        "--data-dir",
        str(box.home / "upkeep-data"),
        env={"UPKEEP_DIR": str(target)},
        stdin=(box.clone / "install.sh").read_text(),
    )
    assert done.returncode == 1
    assert "exists and is not a clone" in done.stderr
    assert box.calls == []
    assert box.snapshot() == before


# --- guards


def test_root_is_refused(box: Sandbox) -> None:
    done = _install(box, env={"UPKEEP_STUB_UID": "0"})
    assert done.returncode == 1
    assert "root" in done.stderr
    assert box.calls == []
    assert not _settings(box).exists()


def test_unknown_service_manager_is_refused(box: Sandbox) -> None:
    done = _install(box, env={"UPKEEP_SERVICE_MANAGER": "runit"})
    assert done.returncode == 1
    assert box.calls == []


def test_missing_git_is_reported_in_a_host_agnostic_way(box: Sandbox) -> None:
    box.remove_stub("git")
    done = _install(box)
    assert done.returncode == 1
    assert "package manager" in done.stderr
    assert not any(c.startswith("uv") for c in box.calls)


def test_a_failing_sync_stops_before_the_settings(box: Sandbox) -> None:
    done = _install(box, env={"UPKEEP_STUB_FAIL": "sync"})
    assert done.returncode != 0
    assert not _settings(box).exists()


def test_a_failing_migration_stops_before_the_service(box: Sandbox) -> None:
    done = _install(box, "--service", env={"UPKEEP_STUB_FAIL": "migrate", **SYSTEMD})
    assert done.returncode != 0
    assert not _unit(box).exists()


def test_service_needs_a_safe_clone_path(box: Sandbox) -> None:
    odd = box.root / "my clone"
    shutil.move(str(box.clone), odd)
    done = subprocess.run(
        ["bash", str(odd / "install.sh"), "--service", "--data-dir", str(_data(box))],
        env={**box.env, **SYSTEMD},
        cwd=box.root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    assert "letters, digits" in done.stderr
    assert not any(c.startswith("uv") for c in box.calls)
    assert not (odd / "config.yaml").exists()


# --- service


def test_systemd_unit_is_written_without_starting(box: Sandbox) -> None:
    done = _install(box, "--service", env=SYSTEMD)
    assert done.returncode == 0, done.stderr
    unit = _unit(box).read_text()
    assert f"WorkingDirectory={box.clone}\n" in unit
    assert f"ExecStart={box.clone}/.venv/bin/upkeep serve --config {box.clone}/config.yaml\n" in unit
    assert "Restart=on-failure\nRestartSec=5\n" in unit
    assert "WantedBy=default.target" in unit
    assert _service_calls(box) == []
    assert "systemctl --user" in done.stdout  # the start commands are printed
    assert [p.name for p in _unit(box).parent.iterdir()] == ["upkeep.service"]


def test_systemd_unit_follows_xdg_config_home(box: Sandbox) -> None:
    xdg = box.root / "xdg"
    assert _install(box, "--service", env={**SYSTEMD, "XDG_CONFIG_HOME": str(xdg)}).returncode == 0
    assert (xdg / "systemd/user/upkeep.service").is_file()
    assert not _unit(box).exists()


def test_an_edited_unit_is_kept(box: Sandbox) -> None:
    assert _install(box, "--service", env=SYSTEMD).returncode == 0
    _unit(box).write_text("[Service]\n# mine\n")
    done = _install(box, "--service", env=SYSTEMD)
    assert done.returncode == 0
    assert _unit(box).read_text() == "[Service]\n# mine\n"
    assert "keeping" in done.stdout


def test_systemd_start_calls_systemctl_and_linger(box: Sandbox) -> None:
    done = _install(box, "--service", env={"UPKEEP_SERVICE_MANAGER": "systemd"})
    assert done.returncode == 0, done.stderr
    assert "systemctl --user daemon-reload" in box.calls
    assert "systemctl --user enable --now upkeep.service" in box.calls
    assert "loginctl enable-linger tester" in box.calls


def test_a_linger_failure_is_only_a_warning(box: Sandbox) -> None:
    box.add_stub("loginctl", "exit 1")
    done = _install(box, "--service", env={"UPKEEP_SERVICE_MANAGER": "systemd"})
    assert done.returncode == 0
    assert "loginctl enable-linger tester" in done.stderr


def test_launchd_agent_is_written_without_starting(box: Sandbox) -> None:
    done = _install(box, "--service", env={"UPKEEP_SERVICE_MANAGER": "launchd", "UPKEEP_NO_START": "1"})
    assert done.returncode == 0, done.stderr
    with _plist(box).open("rb") as handle:
        agent = plistlib.load(handle)
    assert agent["Label"] == "dev.upkeep"
    assert agent["ProgramArguments"] == [
        f"{box.clone}/.venv/bin/upkeep",
        "supervise",
        "--config",
        f"{box.clone}/config.yaml",
    ]
    assert agent["WorkingDirectory"] == str(box.clone)
    assert agent["RunAtLoad"] is True
    assert agent["KeepAlive"] is True
    assert agent["StandardErrorPath"] == f"{box.home}/Library/Logs/upkeep-launchd.log"
    assert _service_calls(box) == []


def test_an_unloaded_agent_is_bootstrapped_and_an_edited_one_kept(box: Sandbox) -> None:
    env = {"UPKEEP_SERVICE_MANAGER": "launchd"}
    box.add_stub("launchctl", 'case "$1" in print) exit 1 ;; esac')
    assert _install(box, "--service", env=env).returncode == 0
    boot = [c for c in box.calls if c.startswith("launchctl bootstrap")]
    assert boot == [f"launchctl bootstrap gui/1000 {_plist(box)}"]
    _plist(box).write_text("mine")
    assert _install(box, "--service", env=env).returncode == 0
    assert _plist(box).read_text() == "mine"


def test_a_loaded_agent_is_not_bootstrapped_again(box: Sandbox) -> None:
    done = _install(box, "--service", env={"UPKEEP_SERVICE_MANAGER": "launchd"})
    assert done.returncode == 0
    assert "launchctl print gui/1000/dev.upkeep" in box.calls
    assert not any(c.startswith("launchctl bootstrap") for c in box.calls)


def test_service_manager_none_prints_the_start_command(box: Sandbox) -> None:
    done = _install(box, "--service", env={"UPKEEP_SERVICE_MANAGER": "none"})
    assert done.returncode == 0
    assert f"cd {box.clone} && .venv/bin/upkeep supervise --config config.yaml" in done.stdout
    assert not _unit(box).exists()
    assert not _plist(box).exists()
    assert _service_calls(box) == []


@pytest.mark.skipif(sys.platform != "linux", reason="detection depends on uname")
def test_without_systemctl_the_detected_manager_is_none(box: Sandbox) -> None:
    box.remove_stub("systemctl")
    done = _install(box, "--service")
    assert done.returncode == 0
    assert "no service manager here" in done.stdout
    assert not _unit(box).exists()


@pytest.mark.skipif(sys.platform != "linux", reason="detection depends on uname")
def test_a_user_systemd_instance_is_detected(box: Sandbox) -> None:
    done = _install(box, "--service", env={"UPKEEP_NO_START": "1"})
    assert done.returncode == 0
    assert _unit(box).is_file()
    assert "systemctl --user show-environment" in box.calls


def test_no_service_without_the_flag(box: Sandbox) -> None:
    assert _install(box, env={"UPKEEP_SERVICE_MANAGER": "systemd"}).returncode == 0
    assert not _unit(box).exists()
    assert _service_calls(box) == []


# --- pairing


def test_pair_calls_device_add_and_shows_the_code(box: Sandbox) -> None:
    done = _install(box, "--pair", "iPhone")
    assert done.returncode == 0
    assert "uv run upkeep device add iPhone --config config.yaml" in box.calls
    assert "CODE-1234" in done.stdout
    assert "rerun with --pair" not in done.stdout


def test_pair_equals_form(box: Sandbox) -> None:
    assert _install(box, "--pair=Mac").returncode == 0
    assert "uv run upkeep device add Mac --config config.yaml" in box.calls


def test_a_failing_pairing_exits_1(box: Sandbox) -> None:
    done = _install(box, "--pair", "iPhone", env={"UPKEEP_STUB_FAIL": "device add"})
    assert done.returncode == 1
    assert "revoke the device 'iPhone'" in done.stderr


def test_no_pairing_without_the_flag(box: Sandbox) -> None:
    assert _install(box).returncode == 0
    assert not any("device add" in c for c in box.calls)


# --- CIQUAL


def test_ciqual_folder_is_imported_as_is_after_the_migration(box: Sandbox, tmp_path: Path) -> None:
    folder = tmp_path / "ciqual"
    folder.mkdir()
    done = _install(box, env={"UPKEEP_CIQUAL_FILE": str(folder)})
    assert done.returncode == 0, done.stderr
    uv_calls = [c for c in box.calls if c.startswith("uv")]
    assert uv_calls[-2:] == [MIGRATE, f"uv run upkeep food import-ciqual {folder} --config config.yaml"]


def test_ciqual_xml_file_is_imported_as_is(box: Sandbox, tmp_path: Path) -> None:
    xml = tmp_path / "alim.xml"
    xml.write_text("<x/>")
    assert _install(box, env={"UPKEEP_CIQUAL_FILE": str(xml)}).returncode == 0
    assert _import_calls(box) == [f"uv run upkeep food import-ciqual {xml} --config config.yaml"]


def test_ciqual_7z_is_extracted_into_a_temporary_folder_removed_afterwards(
    box: Sandbox, tmp_path: Path
) -> None:
    archive = tmp_path / "ciqual.7z"
    archive.write_bytes(b"7z")
    box.add_stub("7zz", SEVEN_ZIP)
    done = _install(box, env={"UPKEEP_CIQUAL_FILE": str(archive)})
    assert done.returncode == 0, done.stderr
    extracted = _import_calls(box)[0].split()[5]
    assert extracted != str(archive)
    assert Path(extracted).parent == box.tmp
    assert f"import-dir-exists: {extracted}" in box.calls  # it existed at import time
    assert not Path(extracted).exists()
    assert list(box.tmp.iterdir()) == []


def test_ciqual_7z_without_any_extractor_stops_with_a_message(box: Sandbox, tmp_path: Path) -> None:
    archive = tmp_path / "ciqual.7z"
    archive.write_bytes(b"7z")
    done = _install(box, env={"UPKEEP_CIQUAL_FILE": str(archive)})
    assert done.returncode == 1
    assert "extract the archive and set UPKEEP_CIQUAL_FILE to the extracted folder" in done.stderr
    assert _import_calls(box) == []
    assert list(box.tmp.iterdir()) == []


def test_ciqual_7z_falls_back_to_bsdtar(box: Sandbox, tmp_path: Path) -> None:
    archive = tmp_path / "ciqual.7z"
    archive.write_bytes(b"7z")
    box.add_stub("bsdtar", 'for a in "$@"; do last="$a"; done; echo "<x/>" >"$last/a.xml"')
    assert _install(box, env={"UPKEEP_CIQUAL_FILE": str(archive)}).returncode == 0
    extracted = _import_calls(box)[0].split()[5]
    assert f"bsdtar -xf {archive} -C {extracted}" in box.calls


def test_a_relative_ciqual_path_is_read_from_the_caller_folder(box: Sandbox) -> None:
    (box.root / "ciqual").mkdir()  # the script runs from box.root, then changes to the clone
    assert _install(box, env={"UPKEEP_CIQUAL_FILE": "ciqual"}).returncode == 0
    assert _import_calls(box) == [
        f"uv run upkeep food import-ciqual {box.root / 'ciqual'} --config config.yaml"
    ]


def test_a_failing_extraction_exits_1_with_a_message(box: Sandbox, tmp_path: Path) -> None:
    archive = tmp_path / "ciqual.7z"
    archive.write_bytes(b"7z")
    box.add_stub("7zz", "exit 2")  # 7-Zip's own "fatal" code must not leak as a usage error
    done = _install(box, env={"UPKEEP_CIQUAL_FILE": str(archive)})
    assert done.returncode == 1
    assert f"could not extract {archive}" in done.stderr
    assert _import_calls(box) == []
    assert list(box.tmp.iterdir()) == []


def test_a_missing_ciqual_path_is_refused_before_uv(box: Sandbox, tmp_path: Path) -> None:
    done = _install(box, env={"UPKEEP_CIQUAL_FILE": str(tmp_path / "nothing")})
    assert done.returncode == 1
    assert "does not exist" in done.stderr
    assert box.calls == []


def test_a_failing_import_exits_1_before_pairing(box: Sandbox, tmp_path: Path) -> None:
    folder = tmp_path / "ciqual"
    folder.mkdir()
    env = {"UPKEEP_CIQUAL_FILE": str(folder), "UPKEEP_STUB_FAIL": "import-ciqual"}
    done = _install(box, "--pair", "x", env=env)
    assert done.returncode == 1
    assert "CIQUAL import failed" in done.stderr
    assert not any("device add" in c for c in box.calls)


# --- lint


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck is not installed")
def test_shellcheck_is_clean() -> None:
    done = subprocess.run(
        ["shellcheck", str(REPO / "install.sh")], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stdout
