"""The aiport connection (A2a, D-201, D-202): what the application connects with, which source wins
(the stored row over the settings file), and the rules of the connection form. The URL, alias and
range rules are the D-161 ones; `config.py` calls them too, so the file and the page share one rule
set. Pure: no I/O; the key is carried, never shown."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from upkeep.domain.catalog import Problem, raise_if
from upkeep.domain.text import is_digits

TIMEOUT_RANGE = (5, 300)
DEFAULT_TIMEOUT = 60
STT_TIMEOUT_RANGE = (10, 900)
DEFAULT_STT_TIMEOUT = 180
DEFAULT_LANGUAGE = "fr"
KEY_MAX = 512
URL_MAX = 300
ALIAS_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
LANGUAGE_PATTERN = re.compile(r"^[a-z]{2,3}$")
TAIL_CHARS = 4
TAIL_MIN_KEY = 8
SOURCE_DATABASE = "database"
SOURCE_FILE = "file"
SOURCE_NONE = "none"
_DEFAULT_PORTS = {"http": 80, "https": 443}


@dataclass(frozen=True)
class AiConnection:
    """What the AI clients are built from; `api_key` never appears in a `repr`."""

    base_url: str
    model: str
    timeout_seconds: int
    api_key: str = field(repr=False)
    stt_profile: str | None = None
    stt_language: str = DEFAULT_LANGUAGE
    stt_timeout_seconds: int = DEFAULT_STT_TIMEOUT

    @property
    def audio_enabled(self) -> bool:
        """Whether a speech-to-text profile is set."""
        return self.stt_profile is not None


@dataclass(frozen=True)
class StoredConnection:
    """The `aiport_connection` row: `api_key` None falls back to the settings file's key."""

    enabled: bool
    base_url: str
    model: str
    timeout_seconds: int
    stt_profile: str | None
    stt_language: str
    stt_timeout_seconds: int
    api_key: str | None = field(default=None, repr=False)
    api_key_set_at: str | None = None


def usable_key(stored_key: str | None, file: AiConnection | None, base_url: str) -> tuple[str, str | None]:
    """Which key goes with `base_url` and where it comes from: the stored key (`database`), else the
    settings file's key (`file`) only when `base_url` is the file's own server (same scheme, host and
    port: a key is never sent to a server it was not set for, D-202), else none. The one rule of
    `effective`, `resulting` and the page's key state."""
    if stored_key:
        return SOURCE_DATABASE, stored_key
    if file is not None and origin(file.base_url) == origin(base_url):
        return SOURCE_FILE, file.api_key
    return SOURCE_NONE, None


def _with_key(connection: StoredConnection | ConnectionDraft, key: str) -> AiConnection:
    return AiConnection(
        connection.base_url,
        connection.model,
        connection.timeout_seconds,
        key,
        connection.stt_profile,
        connection.stt_language,
        connection.stt_timeout_seconds,
    )


def effective(file: AiConnection | None, stored: StoredConnection | None) -> AiConnection | None:
    """The connection in force: a stored row replaces the file section as a whole; disabled → None;
    its key is the stored one, else the file's when the row names the file's server (`usable_key`);
    without a usable key there is no connection."""
    if stored is None:
        return file
    if not stored.enabled:
        return None
    _, key = usable_key(stored.api_key, file, stored.base_url)
    return _with_key(stored, key) if key else None


def source_of(file: AiConnection | None, stored: StoredConnection | None) -> str:
    """Where the values shown come from: `database`, `file` or `none`."""
    if stored is not None:
        return SOURCE_DATABASE
    return SOURCE_FILE if file is not None else SOURCE_NONE


def normalize_base_url(value: str) -> str | None:
    """The http(s) URL without its trailing slash, or None when it is not an http or https URL with a
    host and without user info, query or fragment (D-161)."""
    try:
        parts = urlsplit(value.strip())
        _ = parts.port
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    if "@" in parts.netloc or parts.query or parts.fragment or "?" in value or "#" in value:
        return None
    return value.strip().rstrip("/")


def is_alias(value: str) -> bool:
    """Whether `value` has the shape of an aiport alias or profile name."""
    return ALIAS_PATTERN.fullmatch(value) is not None


def is_language(value: str) -> bool:
    """Whether `value` is a Whisper language code shape (2 or 3 lower-case letters)."""
    return LANGUAGE_PATTERN.fullmatch(value) is not None


def in_range(value: int, bounds: tuple[int, int]) -> bool:
    """Whether `value` is within the inclusive bounds."""
    return bounds[0] <= value <= bounds[1]


def origin(base_url: str) -> tuple[str, str, int]:
    """Scheme, host and port of a normalised URL (default port filled): the identity of a server."""
    parts = urlsplit(base_url)
    scheme = parts.scheme.lower()
    return scheme, (parts.hostname or "").lower(), parts.port or _DEFAULT_PORTS[scheme]


def key_tail(key: str | None) -> str:
    """The last characters of a key, only when it is long enough not to half reveal a short one."""
    if key is None or len(key) < TAIL_MIN_KEY:
        return ""
    return key[-TAIL_CHARS:]


@dataclass(frozen=True)
class ConnectionRaw:
    """The form as typed."""

    enabled: bool = True
    base_url: str | None = None
    model: str | None = None
    timeout_seconds: str | None = None
    stt_profile: str | None = None
    stt_language: str | None = None
    stt_timeout_seconds: str | None = None
    api_key: str | None = None
    remove_key: bool = False


@dataclass(frozen=True)
class ConnectionDraft:
    """A validated form. `new_key` is the typed key (None: keep); `clear_key` drops the stored key."""

    enabled: bool
    base_url: str
    model: str
    timeout_seconds: int
    stt_profile: str | None
    stt_language: str
    stt_timeout_seconds: int
    new_key: str | None = field(default=None, repr=False)
    clear_key: bool = False


def _seconds(problems: list[Problem], name: str, raw: str | None, bounds: tuple[int, int]) -> int:
    text = (raw or "").strip()
    if not text:
        problems.append(Problem(name, "required"))
        return bounds[0]
    if not is_digits(text) or len(text) > 6:
        problems.append(Problem(name, "not_a_number"))
        return bounds[0]
    value = int(text)
    if not in_range(value, bounds):
        problems.append(Problem(name, "out_of_range_seconds", {"min": bounds[0], "max": bounds[1]}))
    return value


def _url(problems: list[Problem], raw: str | None) -> str:
    text = (raw or "").strip()
    if not text:
        problems.append(Problem("base_url", "required"))
        return ""
    url = normalize_base_url(text) if len(text) <= URL_MAX else None
    if url is None:
        problems.append(Problem("base_url", "bad_base_url"))
        return ""
    return url


def _alias(problems: list[Problem], name: str, raw: str | None, *, required: bool) -> str | None:
    text = (raw or "").strip()
    if not text:
        if required:
            problems.append(Problem(name, "required"))
        return None
    if not is_alias(text):
        problems.append(Problem(name, "bad_alias"))
    return text


def _language(problems: list[Problem], raw: str | None) -> str:
    text = (raw or "").strip() or DEFAULT_LANGUAGE
    if not is_language(text):
        problems.append(Problem("stt_language", "bad_language"))
    return text


def connection_draft(raw: ConnectionRaw, *, current: AiConnection | None) -> ConnectionDraft:
    """Validate the connection form (every problem at once, `CatalogError`). `current` is the
    connection in force: when it holds a key and the typed URL names another server (scheme, host or
    port) and no key was typed, the form is refused with `key_required_for_new_host` (D-202)."""
    problems: list[Problem] = []
    url = _url(problems, raw.base_url)
    model = _alias(problems, "model", raw.model, required=True) or ""
    timeout = _seconds(problems, "timeout_seconds", raw.timeout_seconds, TIMEOUT_RANGE)
    profile = _alias(problems, "stt_profile", raw.stt_profile, required=False)
    language = _language(problems, raw.stt_language)
    stt_timeout = _seconds(
        problems,
        "stt_timeout_seconds",
        raw.stt_timeout_seconds or str(DEFAULT_STT_TIMEOUT),
        STT_TIMEOUT_RANGE,
    )
    key = (raw.api_key or "").strip() or None
    if key is not None and len(key) > KEY_MAX:
        problems.append(Problem("api_key", "too_long", {"max": KEY_MAX}))
    if key is None and url and current is not None and origin(url) != origin(current.base_url):
        problems.append(Problem("api_key", "key_required_for_new_host"))
    raise_if(problems)
    return ConnectionDraft(
        raw.enabled, url, model, timeout, profile, language, stt_timeout, key, raw.remove_key and key is None
    )


def resulting(
    draft: ConnectionDraft, file: AiConnection | None, stored: StoredConnection | None
) -> AiConnection | None:
    """The connection a saved (or tested) draft would give: its typed key, else the stored key
    kept, else the file's when the draft names the file's server (`usable_key`); None without a key."""
    key = draft.new_key
    if key is None and not draft.clear_key and stored is not None:
        key = stored.api_key
    _, key = usable_key(key, file, draft.base_url)
    return _with_key(draft, key) if key else None
