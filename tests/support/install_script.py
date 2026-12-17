"""A sandbox to run `install.sh` (R2, D-196): a temporary clone (the script, `pyproject.toml`,
`config.example.yaml`), a temporary home, and a PATH made of stubs and symlinks to the few real
tools the script needs, so no real `uv`, `git`, `curl`, `7z` or service manager is ever reachable.
The stubs append their arguments to a call log kept outside the clone and the home."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REAL_TOOLS = ("bash", "sed", "grep", "mktemp", "mv", "rm", "mkdir", "cat", "uname", "dirname")
BASH = shutil.which("bash") or "/bin/bash"

SYSTEM_FOLDERS = ("/usr/bin", "/bin", "/usr/local/bin", "/opt/homebrew/bin")


def _real_tool(name: str) -> str | None:
    """The system's tool, preferring the standard folders over wrappers earlier on the PATH."""
    for folder in SYSTEM_FOLDERS:
        candidate = Path(folder) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return shutil.which(name)


# stub name -> script body (the call is logged first by `_stub`)
UV = r"""
case "$*" in
  *"device add"*) echo "CODE-1234" ;;
  *"import-ciqual"*)
    path="$5"
    if [ -d "$path" ]; then echo "import-dir-exists: $path" >>"$UPKEEP_STUB_LOG"; fi ;;
esac
if [ -n "${UPKEEP_STUB_FAIL:-}" ]; then
  case "$*" in *"$UPKEEP_STUB_FAIL"*) echo "stub failure" >&2; exit 1 ;; esac
fi
exit 0
"""
SEVEN_ZIP = r"""
for arg in "$@"; do case "$arg" in -o*) out="${arg#-o}" ;; esac; done
echo "<ciqual/>" >"$out/alim_2025.xml"
"""
ID = r"""
case "$1" in -u) echo "${UPKEEP_STUB_UID:-1000}" ;; -un) echo tester ;; *) echo tester ;; esac
"""


@dataclass
class Sandbox:
    """One installation attempt: where things are and how to run the script."""

    root: Path
    clone: Path = field(init=False)
    home: Path = field(init=False)
    stubs: Path = field(init=False)
    log: Path = field(init=False)
    tmp: Path = field(init=False)
    env: dict[str, str] = field(init=False)

    def __post_init__(self) -> None:
        self.clone = self.root / "clone"
        self.home = self.root / "home"
        self.stubs = self.root / "stubs"
        self.tmp = self.root / "tmp"
        self.log = self.root / "calls.log"
        real = self.root / "realtools"
        for folder in (self.clone, self.home, self.stubs, self.tmp, real):
            folder.mkdir(parents=True)
        self.log.write_text("")
        for name in ("install.sh", "pyproject.toml", "config.example.yaml"):
            shutil.copy(REPO / name, self.clone / name)
        for name in REAL_TOOLS:
            found = _real_tool(name)
            assert found, f"{name} is needed to test install.sh"
            (real / name).symlink_to(found)
        self.add_stub("uv", UV)
        self.add_stub("git")
        self.add_stub("id", ID, log=False)
        self.add_stub("systemctl")
        self.add_stub("loginctl")
        self.add_stub("launchctl")
        self.env = {
            "PATH": f"{self.stubs}{os.pathsep}{real}",
            "HOME": str(self.home),
            "TMPDIR": str(self.tmp),
            "UPKEEP_STUB_LOG": str(self.log),
            "LC_ALL": "C",
        }

    def add_stub(self, name: str, body: str = "", *, log: bool = True) -> None:
        recording = f'echo "{name} $*" >>"$UPKEEP_STUB_LOG"\n' if log else ""
        path = self.stubs / name
        path.write_text(f"#!{BASH}\n{recording}{body}")
        path.chmod(0o755)

    def remove_stub(self, name: str) -> None:
        (self.stubs / name).unlink()

    def run(
        self, *args: str, env: dict[str, str] | None = None, stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run `bash clone/install.sh args` (cwd outside the clone and the home)."""
        full = {**self.env, **(env or {})}
        command = ["bash", str(self.clone / "install.sh"), *args]
        if stdin is not None:  # piped, like `curl ... | bash -s -- args`
            command = ["bash", "-s", "--", *args]  # $0 is the bare word "bash"
        return subprocess.run(
            command,
            env=full,
            cwd=self.root,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    @property
    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()

    def snapshot(self) -> dict[str, tuple[bytes, int]]:
        """Every file of the clone and the home: path -> (bytes, mtime in ns)."""
        found: dict[str, tuple[bytes, int]] = {}
        for base in (self.clone, self.home):
            for path in sorted(base.rglob("*")):
                if path.is_file():
                    found[str(path)] = (path.read_bytes(), path.stat().st_mtime_ns)
        return found
