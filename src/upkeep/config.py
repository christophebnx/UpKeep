"""Machine settings and secrets, loaded once by the CLI and passed down explicitly (D-044).

The settings file is YAML (`--config`, default `config.yaml` in the current folder); secrets come
from the `.env` file in the same folder, read without touching `os.environ`. No other module
reads the environment or these files.
"""

from __future__ import annotations

import re
from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field
from datetime import tzinfo
from pathlib import Path
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from dotenv import dotenv_values

SECRETS_FILE_NAME = ".env"
DATABASE_FILE_NAME = "upkeep.sqlite"
BACKUPS_FOLDER_NAME = "backups"
DEFAULT_RETENTION_DAYS = 30
DEFAULT_TIME_ZONE = "Europe/Brussels"
PORT_RANGE = (1, 65535)
AIPORT_TIMEOUT_RANGE = (5, 300)
AIPORT_DEFAULT_TIMEOUT = 60
AIPORT_DEFAULT_KEY_NAME = "AIPORT_API_KEY"
AIPORT_STT_DEFAULT_TIMEOUT = 300
AIPORT_STT_TIMEOUT_RANGE = (10, 1800)
AIPORT_STT_DEFAULT_LANGUAGE = "fr"
_STT_LANGUAGE = re.compile(r"^[a-z]{2,3}$")
_AIPORT_ALIAS = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")

_SECTIONS: dict[str, dict[str, tuple[type, bool]]] = {
    # section -> key -> (type, required)
    "server": {"host": (str, True), "port": (int, True), "public_host": (str, True), "https": (bool, False)},
    "storage": {"data_dir": (str, True)},
    "backup": {"retention_days": (int, False)},
    "calendar": {"time_zone": (str, False)},
    "aiport": {
        "base_url": (str, True),
        "model": (str, True),
        "timeout_seconds": (int, False),
        "api_key_secret": (str, False),
        "stt_profile": (str, False),
        "stt_language": (str, False),
        "stt_timeout_seconds": (int, False),
    },
}
_REQUIRED_SECTIONS = frozenset({"server", "storage"})


class ConfigError(Exception):
    """The settings file is missing, malformed or holds an invalid value."""


@dataclass(frozen=True)
class ServerSettings:
    """`server:` where `upkeep serve` listens and which host name it answers to."""

    host: str
    port: int
    public_host: str
    https: bool = False


@dataclass(frozen=True)
class StorageSettings:
    """`storage:` the data folder (absolute)."""

    data_dir: Path


@dataclass(frozen=True)
class BackupSettings:
    """`backup:` snapshot retention (D-045)."""

    retention_days: int = DEFAULT_RETENTION_DAYS


@dataclass(frozen=True)
class CalendarSettings:
    """`calendar:` the IANA time zone giving a session its local date and times (D-065)."""

    time_zone: str = DEFAULT_TIME_ZONE

    @property
    def tz(self) -> tzinfo:
        """The zone as a `tzinfo`; the name was checked when the settings were loaded."""
        return ZoneInfo(self.time_zone)


@dataclass(frozen=True)
class AiportSettings:
    """`aiport:` the user's aiport gateway (D-161); the key comes from the secrets file."""

    base_url: str
    model: str
    api_key: str = field(repr=False)
    timeout_seconds: int = AIPORT_DEFAULT_TIMEOUT
    stt_profile: str | None = None
    stt_language: str | None = AIPORT_STT_DEFAULT_LANGUAGE
    stt_timeout_seconds: int = AIPORT_STT_DEFAULT_TIMEOUT


@dataclass(frozen=True)
class Settings:
    """Everything the application needs from the machine, immutable once loaded."""

    server: ServerSettings
    storage: StorageSettings
    backup: BackupSettings
    secrets: Mapping[str, str]
    calendar: CalendarSettings = field(default_factory=CalendarSettings)
    aiport: AiportSettings | None = None

    @property
    def database_path(self) -> Path:
        """The SQLite database file inside the data folder."""
        return self.storage.data_dir / DATABASE_FILE_NAME

    @property
    def backups_dir(self) -> Path:
        """The folder of database snapshots inside the data folder."""
        return self.storage.data_dir / BACKUPS_FOLDER_NAME


def load_settings(config_path: Path) -> Settings:
    """Read and validate the settings file, then the secrets file beside it."""
    raw = _read_yaml(config_path)
    _check_shape(raw, config_path)
    base = config_path.resolve().parent
    server = raw["server"]
    secrets = _read_secrets(base / SECRETS_FILE_NAME)
    return Settings(
        server=ServerSettings(
            host=_non_empty(server["host"], "server.host", config_path),
            port=_in_range(server["port"], PORT_RANGE, "server.port", config_path),
            public_host=_non_empty(server["public_host"], "server.public_host", config_path),
            https=server.get("https", False),
        ),
        storage=StorageSettings(data_dir=_data_dir(raw["storage"]["data_dir"], base, config_path)),
        backup=BackupSettings(retention_days=_retention(raw.get("backup", {}), config_path)),
        secrets=secrets,
        calendar=CalendarSettings(time_zone=_time_zone(raw.get("calendar", {}), config_path)),
        aiport=_aiport(raw.get("aiport", {}), secrets, config_path),
    )


class _UniqueKeyLoader(yaml.SafeLoader):
    """A safe loader that refuses a mapping holding the same key twice (YAML itself keeps the last)."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, Hashable):
                raise yaml.constructor.ConstructorError(
                    None, None, f"unsupported key {key!r}", key_node.start_mark
                )
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


def _read_yaml(config_path: Path) -> dict[str, Any]:
    try:
        content = config_path.read_bytes().decode("utf-8")
        raw = yaml.load(content, Loader=_UniqueKeyLoader)
    except FileNotFoundError:
        raise ConfigError(f"settings file not found: {config_path}") from None
    except yaml.YAMLError as error:
        raise ConfigError(f"{config_path}: malformed YAML: {' '.join(str(error).split())}") from None
    except UnicodeDecodeError:
        raise ConfigError(f"{config_path}: not UTF-8 text") from None
    except OSError as error:
        raise ConfigError(f"cannot read settings file {config_path}: {error.strerror}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{config_path}: the settings must be a mapping of sections")
    return raw


def _check_shape(raw: dict[Any, Any], config_path: Path) -> None:
    """Refuse unknown sections or keys, missing required ones and wrong types."""
    for section, values in raw.items():
        if section not in _SECTIONS:
            raise ConfigError(f"{config_path}: unknown section {section!r}")
        if values is None and section not in _REQUIRED_SECTIONS:
            raw[section] = values = {}  # every key commented out: an empty optional section
        if not isinstance(values, dict):
            raise ConfigError(f"{config_path}: {section} must be a mapping")
    for section in sorted(_REQUIRED_SECTIONS - raw.keys()):
        raise ConfigError(f"{config_path}: missing section {section!r}")
    for section, values in raw.items():
        _check_section(section, values, config_path)


def _check_section(section: str, values: dict[Any, Any], config_path: Path) -> None:
    keys = _SECTIONS[section]
    if not values and section not in _REQUIRED_SECTIONS:
        return  # an empty optional section: its required keys apply once it holds one
    for key, value in values.items():
        if key not in keys:
            raise ConfigError(
                f"{config_path}: unknown key {section}.{key if isinstance(key, str) else repr(key)}"
            )
        expected = keys[key][0]
        if not isinstance(value, expected) or (expected is int and isinstance(value, bool)):
            raise ConfigError(f"{config_path}: {section}.{key} must be of type {expected.__name__}")
    for key, (_, required) in keys.items():
        if required and key not in values:
            raise ConfigError(f"{config_path}: missing key {section}.{key}")


def _non_empty(value: str, name: str, config_path: Path) -> str:
    if not value.strip():
        raise ConfigError(f"{config_path}: {name} must not be empty")
    return value


def _in_range(value: int, bounds: tuple[int, int], name: str, config_path: Path) -> int:
    low, high = bounds
    if not low <= value <= high:
        raise ConfigError(f"{config_path}: {name} must be between {low} and {high}")
    return value


def _data_dir(value: str, base: Path, config_path: Path) -> Path:
    path = Path(_non_empty(value, "storage.data_dir", config_path)).expanduser()
    return path if path.is_absolute() else (base / path).resolve()


def _retention(backup: dict[str, Any], config_path: Path) -> int:
    days = backup.get("retention_days", DEFAULT_RETENTION_DAYS)
    if days < 1:
        raise ConfigError(f"{config_path}: backup.retention_days must be at least 1")
    return days


def _time_zone(calendar: dict[str, Any], config_path: Path) -> str:
    """The configured IANA zone name, refused when `zoneinfo` does not know it."""
    name = calendar.get("time_zone", DEFAULT_TIME_ZONE)
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"{config_path}: calendar.time_zone: unknown time zone {name!r}") from None
    return name


def _aiport(section: dict[str, Any], secrets: Mapping[str, str], config_path: Path) -> AiportSettings | None:
    """The optional `aiport:` section; None when absent or empty."""
    if not section:
        return None
    model = section["model"]
    if not _AIPORT_ALIAS.fullmatch(model):
        raise ConfigError(f"{config_path}: aiport.model must be an aiport model alias")
    timeout = _in_range(
        section.get("timeout_seconds", AIPORT_DEFAULT_TIMEOUT),
        AIPORT_TIMEOUT_RANGE,
        "aiport.timeout_seconds",
        config_path,
    )
    key_name = _non_empty(
        section.get("api_key_secret", AIPORT_DEFAULT_KEY_NAME), "aiport.api_key_secret", config_path
    )
    if not secrets.get(key_name):
        raise ConfigError(
            f"{config_path}: aiport needs the secret {key_name!r} in the {SECRETS_FILE_NAME} file"
        )
    stt_profile, stt_language, stt_timeout = _stt(section, config_path)
    return AiportSettings(
        base_url=_base_url(section["base_url"], config_path),
        model=model,
        api_key=secrets[key_name],
        timeout_seconds=timeout,
        stt_profile=stt_profile,
        stt_language=stt_language,
        stt_timeout_seconds=stt_timeout,
    )


def _stt(section: dict[str, Any], config_path: Path) -> tuple[str | None, str | None, int]:
    """The speech-to-text keys of `aiport:` (D-254): profile, language (`""` sends none), timeout;
    a language or timeout without a profile is refused (an inert setting is a mistake)."""
    profile = section.get("stt_profile")
    if profile is None:
        for key in ("stt_language", "stt_timeout_seconds"):
            if key in section:
                raise ConfigError(f"{config_path}: aiport.{key} needs aiport.stt_profile")
    elif not _AIPORT_ALIAS.fullmatch(profile):
        raise ConfigError(f"{config_path}: aiport.stt_profile must be an aiport STT profile name")
    language = section.get("stt_language", AIPORT_STT_DEFAULT_LANGUAGE)
    if language != "" and not _STT_LANGUAGE.fullmatch(language):
        raise ConfigError(f"{config_path}: aiport.stt_language must be a language code such as fr")
    timeout = _in_range(
        section.get("stt_timeout_seconds", AIPORT_STT_DEFAULT_TIMEOUT),
        AIPORT_STT_TIMEOUT_RANGE,
        "aiport.stt_timeout_seconds",
        config_path,
    )
    return profile, language or None, timeout


def _base_url(value: str, config_path: Path) -> str:
    """An http(s) URL with a host, no user info, query or fragment; the trailing slash dropped."""
    message = (
        f"{config_path}: aiport.base_url must be an http or https URL without user info, query or fragment"
    )
    try:
        parts = urlsplit(value.strip())
        _ = parts.port
    except ValueError:
        raise ConfigError(message) from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError(message)
    if "@" in parts.netloc or parts.query or parts.fragment or "?" in value or "#" in value:
        raise ConfigError(message)
    return value.strip().rstrip("/")


def _read_secrets(path: Path) -> Mapping[str, str]:
    """The secrets file as a read-only mapping; a missing file is an empty mapping."""
    if not path.is_file():
        return MappingProxyType({})
    try:
        values = dotenv_values(path)
    except UnicodeDecodeError:
        raise ConfigError(f"{path}: not UTF-8 text") from None
    except OSError as error:
        raise ConfigError(f"cannot read secrets file {path}: {error.strerror}") from None
    return MappingProxyType({key: value or "" for key, value in values.items()})
