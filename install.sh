#!/usr/bin/env bash
# Install Upkeep on a Mac or a Linux machine (Synology NAS included): uv, the clone on
# `main`, the dependencies, a settings file, the database, and optionally the CIQUAL table,
# a start-at-boot service and a pairing code. Safe to run again: it never overwrites an
# existing settings file, unit or agent, and never touches existing data.
#
#   ./install.sh [options]                  # from a clone: install in place
#   bash install.sh [options]               # from anywhere: clone into $UPKEEP_DIR (default ~/upkeep)
#   curl -LsSf <raw install.sh URL> | bash -s -- --service
#
# Options:
#   -h, --help         print this help and exit
#   --data-dir PATH    data folder written into a new settings file (absolute path, outside the clone)
#   --service          register a start-at-boot service (systemd user unit or launchd agent)
#   --pair NAME        print a one-time pairing code for a device called NAME
#
# Environment:
#   UPKEEP_DIR              where to clone when not run from a clone   (default: ~/upkeep)
#   UPKEEP_DATA_DIR         data folder for a new settings file, never in the clone (default: ~/upkeep-data)
#   UPKEEP_REPO             repository URL                             (default: the GitHub repository)
#   UPKEEP_CIQUAL_FILE      CIQUAL release to import: folder, XML file or .7z archive
#   UPKEEP_SERVICE_MANAGER  systemd, launchd or none (default: detected)
#   UPKEEP_NO_START=1       write the service file but start nothing
#
# Exit codes: 0 done, 1 error, 2 usage. Refuses to run as root.
# Guides: docs/deployment/mac.md, docs/deployment/nas.md, docs/deployment/jelastic.md.

set -euo pipefail

REPO_URL="${UPKEEP_REPO:-https://github.com/christophebnx/upkeep.git}"
TARGET_DIR="${UPKEEP_DIR:-$HOME/upkeep}"
DATA_DIR="${UPKEEP_DATA_DIR:-$HOME/upkeep-data}"
SETTINGS="config.yaml"
SERVICE_NAME="upkeep.service"
AGENT_LABEL="dev.upkeep"
USAGE_LINE="usage: install.sh [--help] [--data-dir PATH] [--service] [--pair NAME]"
DATA_DIR_GIVEN=0
SERVICE=0
PAIR_NAME=""
CLEANUP_DIR=""
CLEANUP_FILE=""

say() { printf '==> %s\n' "$*"; }
warn() { printf 'install.sh: warning: %s\n' "$*" >&2; }
fail() { printf 'install.sh: error: %s\n' "$*" >&2; exit 1; }

cleanup() {
  if [ -n "$CLEANUP_DIR" ]; then rm -rf "$CLEANUP_DIR"; fi
  if [ -n "$CLEANUP_FILE" ]; then rm -f "$CLEANUP_FILE"; fi
  return 0
}
trap cleanup EXIT

usage_error() {
  printf 'install.sh: %s\n%s\n' "$1" "$USAGE_LINE" >&2
  exit 2
}

LOWER='y/ABCDEFGHIJKLMNOPQRSTUVWXYZ/abcdefghijklmnopqrstuvwxyz/' # sed: lowercase, no `tr` needed

# physical_path PATH: absolute path with symlinks resolved on the longest existing ancestor and
# the rest cleaned lexically (. and empty parts dropped, .. removes the previous part).
physical_path() {
  local rest="$1" base="" part parts=() out=""
  case "$rest" in
    /*) ;;
    *) rest="$PWD/$rest" ;; # a relative UPKEEP_DIR: every path has a / from here, so the loop ends
  esac
  while [ ! -d "$rest" ] && [ "$rest" != / ] && [ -n "$rest" ]; do
    parts=("${rest##*/}" "${parts[@]+"${parts[@]}"}")
    rest="${rest%/*}"
    [ -n "$rest" ] || rest=/
  done
  base="$(cd "$rest" && pwd -P)"
  [ "$base" = / ] && base=""
  out="$base"
  for part in "${parts[@]+"${parts[@]}"}"; do
    case "$part" in
      "" | .) ;;
      ..) out="${out%/*}" ;;
      *) out="$out/$part" ;;
    esac
  done
  printf '%s' "${out:-/}"
}

# data_in_clone DATA CLONE: success when DATA is CLONE or lies inside it (case-insensitive, D-361).
data_in_clone() {
  local data clone
  data="$(physical_path "$1" | sed "$LOWER")"
  clone="$(physical_path "$2" | sed "$LOWER")"
  [ "$data" = "$clone" ] && return 0
  case "$data" in
    "$clone"/*) return 0 ;;
  esac
  return 1
}

# Everything runs inside main, called on the last line: piped from curl, bash then has read
# the whole script before running any step (no partial run on a cut download, and no child
# command can read the rest of the script from stdin).
main() {
# 1. options
while [ "$#" -gt 0 ]; do
  case "$1" in
    -h | --help)
      printf '%s\n\n' "$USAGE_LINE"
      # $0 is "bash" when piped from curl: no header to print then
      if [ -f "$0" ] && grep -q '^# Options:' "$0"; then
        sed -n '/^# Options:/,/^# Exit codes/p' "$0" | sed 's/^# \{0,1\}//'
      fi
      exit 0
      ;;
    --data-dir)
      [ "$#" -ge 2 ] || usage_error "--data-dir needs a value"
      DATA_DIR="$2"
      DATA_DIR_GIVEN=1
      shift 2
      ;;
    --data-dir=*)
      DATA_DIR="${1#--data-dir=}"
      DATA_DIR_GIVEN=1
      shift
      ;;
    --service)
      SERVICE=1
      shift
      ;;
    --pair)
      [ "$#" -ge 2 ] || usage_error "--pair needs a value"
      [ -n "$2" ] || usage_error "--pair needs a non-empty name"
      PAIR_NAME="$2"
      shift 2
      ;;
    --pair=*)
      PAIR_NAME="${1#--pair=}"
      [ -n "$PAIR_NAME" ] || usage_error "--pair needs a non-empty name"
      shift
      ;;
    *) usage_error "unknown option '$1'" ;;
  esac
done

# 2. validate inputs, before anything is written
# `id -u` rather than $EUID: the integration test puts a stub `id` on the PATH.
[ "$(id -u)" != 0 ] || fail "do not run this script as root: it installs for the user who owns the data"
case "$DATA_DIR" in
  /*) ;;
  *) fail "the data folder must be an absolute path, got '$DATA_DIR'" ;;
esac
unsafe=$'"\\|&\n' # characters that break the sed substitution or the YAML string
case "$DATA_DIR" in
  *["$unsafe"]*) fail "the data folder must not contain a double quote, backslash, | & or a newline" ;;
esac
if [ -n "${UPKEEP_CIQUAL_FILE:-}" ] && [ ! -e "$UPKEEP_CIQUAL_FILE" ]; then
  fail "UPKEEP_CIQUAL_FILE does not exist: $UPKEEP_CIQUAL_FILE"
fi
if [ -n "${UPKEEP_CIQUAL_FILE:-}" ]; then # absolute: the script changes folder before using it
  if [ -d "$UPKEEP_CIQUAL_FILE" ]; then
    UPKEEP_CIQUAL_FILE="$(cd "$UPKEEP_CIQUAL_FILE" && pwd)"
  else
    UPKEEP_CIQUAL_FILE="$(cd "$(dirname "$UPKEEP_CIQUAL_FILE")" && pwd)/${UPKEEP_CIQUAL_FILE##*/}"
  fi
fi
case "${UPKEEP_SERVICE_MANAGER:-}" in
  "" | systemd | launchd | none) ;;
  *) fail "UPKEEP_SERVICE_MANAGER must be systemd, launchd or none" ;;
esac

# the clone: this script's folder, else an existing clone in $TARGET_DIR, else $TARGET_DIR to clone
NEED_CLONE=0
script_dir="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" && pwd)" # "." when piped from curl
if [ -f "$script_dir/pyproject.toml" ] && grep -q '^name = "upkeep"' "$script_dir/pyproject.toml"; then
  app_dir="$script_dir"
  say "using the clone in $app_dir"
elif [ -d "$TARGET_DIR/.git" ]; then
  app_dir="$TARGET_DIR"
  say "using the existing clone in $app_dir"
else
  [ -e "$TARGET_DIR" ] && fail "$TARGET_DIR exists and is not a clone; set UPKEEP_DIR to another folder"
  app_dir="$TARGET_DIR"
  NEED_CLONE=1
fi

# the data folder must not be the clone or inside it (D-361); an existing settings file wins
if [ ! -e "$app_dir/$SETTINGS" ] && data_in_clone "$DATA_DIR" "$app_dir"; then
  fail "the data folder $DATA_DIR is the clone folder $app_dir or inside it (folder names differing only by case are one folder on macOS); choose another with --data-dir, e.g. \$HOME/upkeep-data"
fi

# 3. system, git, uv, the clone
SYSTEM="$(uname -s)"
case "$SYSTEM" in
  Darwin | Linux) ;;
  *) fail "unsupported system $SYSTEM: use macOS or Linux" ;;
esac

if ! command -v git >/dev/null 2>&1; then
  if [ "$SYSTEM" = Darwin ]; then
    fail "git is missing: run 'xcode-select --install', then run this script again"
  fi
  fail "git is missing: install it with your system's package manager, then run this script again"
fi

export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  say "installing uv into ~/.local/bin"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  command -v uv >/dev/null 2>&1 || fail "uv was installed but is not on the PATH; open a new terminal and run this script again"
fi

if [ "$NEED_CLONE" = 1 ]; then
  say "cloning $REPO_URL into $TARGET_DIR"
  git clone --branch main "$REPO_URL" "$TARGET_DIR"
fi
cd "$app_dir"

# 4. the clone path must be safe to write unquoted into a unit or a plist
if [ "$SERVICE" = 1 ]; then
  [[ "$app_dir" =~ ^[A-Za-z0-9/._-]+$ ]] \
    || fail "--service needs a clone path made of letters, digits and / . _ - only, got '$app_dir'"
  [[ "$HOME" =~ ^[A-Za-z0-9/._-]+$ ]] \
    || fail "--service needs a home folder path made of letters, digits and / . _ - only, got '$HOME'"
fi

# 5. dependencies (uv also installs Python 3.12 if needed)
say "installing the dependencies"
uv sync --frozen || fail "installing the dependencies failed (uv sync)"

# 6. settings file, created once from the example
if [ -e "$SETTINGS" ]; then
  say "keeping the existing $SETTINGS"
  if [ "$DATA_DIR_GIVEN" = 1 ]; then say "the data folder given is ignored: $SETTINGS already sets it"; fi
else
  say "creating $SETTINGS (data folder: $DATA_DIR)"
  CLEANUP_FILE="$(mktemp "$SETTINGS.XXXXXX")"
  sed "s|^\(  *\)data_dir:.*|\1data_dir: \"$DATA_DIR\"|" config.example.yaml >"$CLEANUP_FILE"
  mv "$CLEANUP_FILE" "$SETTINGS"
  CLEANUP_FILE=""
fi

# 7. database: create or upgrade the schema (no seed data, D-083)
say "creating or upgrading the database"
uv run upkeep migrate --config "$SETTINGS" || fail "creating or upgrading the database failed"

# 8. CIQUAL table (D-193)
extract_archive() { # extract_archive ARCHIVE DIR
  if command -v 7zz >/dev/null 2>&1; then 7zz x "-o$2" "$1"
  elif command -v 7z >/dev/null 2>&1; then 7z x "-o$2" "$1"
  elif command -v 7za >/dev/null 2>&1; then 7za x "-o$2" "$1"
  elif command -v bsdtar >/dev/null 2>&1; then bsdtar -xf "$1" -C "$2"
  else
    fail "no tool to extract $1 (7zz, 7z, 7za, bsdtar): extract the archive and set UPKEEP_CIQUAL_FILE to the extracted folder"
  fi
}

if [ -n "${UPKEEP_CIQUAL_FILE:-}" ]; then
  ciqual_path="$UPKEEP_CIQUAL_FILE"
  case "$ciqual_path" in
    *.7z)
      CLEANUP_DIR="$(mktemp -d)"
      say "extracting $ciqual_path"
      extract_archive "$ciqual_path" "$CLEANUP_DIR" >/dev/null || fail "could not extract $ciqual_path"
      ciqual_path="$CLEANUP_DIR"
      ;;
  esac
  say "importing the CIQUAL table from $ciqual_path"
  uv run upkeep food import-ciqual "$ciqual_path" --config "$SETTINGS" || fail "the CIQUAL import failed"
fi

# 9. service (D-194)
write_once() { # write_once FILE: content on stdin; never overwrites
  if [ -e "$1" ]; then
    cat >/dev/null
    say "keeping the existing $1"
    return 0
  fi
  mkdir -p "$(dirname "$1")"
  CLEANUP_FILE="$(mktemp "$1.XXXXXX")"
  cat >"$CLEANUP_FILE"
  mv "$CLEANUP_FILE" "$1"
  CLEANUP_FILE=""
  say "wrote $1"
}

service_manager() {
  if [ -n "${UPKEEP_SERVICE_MANAGER:-}" ]; then
    printf '%s' "$UPKEEP_SERVICE_MANAGER"
  elif [ "$SYSTEM" = Darwin ]; then
    printf launchd
  elif command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
    printf systemd
  else
    printf none
  fi
}

SERVICE_NOTE=""
install_systemd() {
  local unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$SERVICE_NAME" user
  user="$(id -un)"
  write_once "$unit" <<UNIT
[Unit]
Description=Upkeep

[Service]
WorkingDirectory=$app_dir
ExecStart=$app_dir/.venv/bin/upkeep serve --config $app_dir/$SETTINGS
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT
  if [ "${UPKEEP_NO_START:-}" = 1 ]; then
    SERVICE_NOTE="start it with: systemctl --user daemon-reload && systemctl --user enable --now $SERVICE_NAME && loginctl enable-linger $user"
    return 0
  fi
  systemctl --user daemon-reload
  systemctl --user enable --now "$SERVICE_NAME"
  loginctl enable-linger "$user" \
    || warn "could not enable lingering: ask an administrator to run 'loginctl enable-linger $user' so Upkeep starts at boot"
  SERVICE_NOTE="the service $SERVICE_NAME is running (systemctl --user status $SERVICE_NAME)"
}

install_launchd() {
  local plist="$HOME/Library/LaunchAgents/$AGENT_LABEL.plist" uid
  uid="$(id -u)"
  write_once "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$AGENT_LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$app_dir/.venv/bin/upkeep</string>
    <string>supervise</string>
    <string>--config</string>
    <string>$app_dir/$SETTINGS</string>
  </array>
  <key>WorkingDirectory</key><string>$app_dir</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/upkeep-launchd.log</string>
</dict>
</plist>
PLIST
  if [ "${UPKEEP_NO_START:-}" = 1 ]; then
    SERVICE_NOTE="start it with: launchctl bootstrap gui/$uid $plist"
    return 0
  fi
  if launchctl print "gui/$uid/$AGENT_LABEL" >/dev/null 2>&1; then
    say "the agent $AGENT_LABEL is already loaded"
  else
    launchctl bootstrap "gui/$uid" "$plist"
  fi
  SERVICE_NOTE="the agent $AGENT_LABEL is loaded (starts at login)"
}

if [ "$SERVICE" = 1 ]; then
  case "$(service_manager)" in
    systemd) install_systemd ;;
    launchd) install_launchd ;;
    *)
      SERVICE_NOTE="no service manager here; register this command with the host's own boot mechanism: cd $app_dir && .venv/bin/upkeep supervise --config $SETTINGS"
      ;;
  esac
fi

# 10. pairing (D-195)
PAIRED=0
if [ -n "$PAIR_NAME" ]; then
  uv run upkeep device add "$PAIR_NAME" --config "$SETTINGS" \
    || fail "pairing failed: revoke the device '$PAIR_NAME' or choose another name"
  PAIRED=1
fi

# 11. summary
printf '\nUpkeep is installed in %s.\n\nNext steps:\n' "$app_dir"
if [ "$SERVICE" = 1 ]; then
  printf '  %s\n' "$SERVICE_NOTE"
else
  printf '  cd "%s" && uv run upkeep serve      # http://localhost:8765 (Ctrl-C to stop)\n' "$app_dir"
fi
if [ "$PAIRED" = 0 ]; then
  printf '  uv run upkeep device add NAME       # one-time code for /appairage (or rerun with --pair NAME)\n'
fi
printf '\nTo use it from the iPhone on the same Wi-Fi, set host and public_host in %s.\n' "$SETTINGS"
}

main "$@"
