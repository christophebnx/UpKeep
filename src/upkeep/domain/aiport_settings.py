"""The aiport connection settings (A2, D-270, D-273): the rules of every field (URL, alias, timeout,
language, key), the effective value of a field (the stored one wins over the file default), the
readiness of the two features, and the outcome keys of the connection check.

Pure: values and texts in, values out. The key travels only in `AiportConfig` and in a draft; a
view of stored settings holds `has_key` instead (it is never shown, D-270). Refusals are
`catalog.CatalogError` problems on the fields `base_url`, `model`, `timeout_seconds`,
`stt_profile`, `stt_language`, `key_action`, `api_key` (D-050).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from upkeep.domain import units
from upkeep.domain.catalog import Problem, choice_input, raise_if, text_input, unit_input

ALIAS_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
"""An aiport model alias, also the name of an STT profile."""
LANGUAGE_PATTERN = re.compile(r"^[a-z]{2,3}$")
TIMEOUT_RANGE = (5, 300)
DEFAULT_TIMEOUT = 60
URL_MAX = 200
ALIAS_MAX = 64
LANGUAGE_MAX = 10
KEY_MAX = 512
KEEP, REPLACE, CLEAR = "keep", "replace", "clear"
KEY_ACTIONS = (KEEP, REPLACE, CLEAR)

OK = "ok"
WRONG_KEY = "wrong_key"
UNKNOWN_ALIAS = "unknown_alias"
UNKNOWN_PROFILE = "unknown_profile"
UNREACHABLE = "unreachable"
TIMEOUT = "timeout"
BUSY = "busy"
FAILED = "failed"
INCOMPLETE = "incomplete"
NO_PROFILE = "no_profile"
_OUTCOMES = {
    "ai_auth": WRONG_KEY,
    "ai_config": UNKNOWN_ALIAS,
    "ai_unreachable": UNREACHABLE,
    "ai_timeout": TIMEOUT,
    "ai_busy": BUSY,
    "ai_unavailable": BUSY,
}


def base_url(value: str) -> str | None:
    """An http(s) URL with a host, no user info, query or fragment, the trailing slash dropped;
    None when `value` is not one."""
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


@dataclass(frozen=True)
class AiportConfig:
    """Effective (or default) settings, each optional except the timeout; carries the key."""

    base_url: str | None = None
    model: str | None = None
    api_key: str | None = field(default=None, repr=False)
    timeout_seconds: int = DEFAULT_TIMEOUT
    stt_profile: str | None = None
    stt_language: str | None = None

    @property
    def llm_ready(self) -> bool:
        """Text analysis can run: URL, model alias and key are set."""
        return bool(self.base_url and self.model and self.api_key)

    @property
    def stt_ready(self) -> bool:
        """Voice transcription can run: URL, key and profile are set."""
        return bool(self.base_url and self.api_key and self.stt_profile)


@dataclass(frozen=True)
class AiportStored:
    """The stored row as values for a view; `has_key` says a key is stored, the key never leaves."""

    base_url: str | None = None
    model: str | None = None
    timeout_seconds: int | None = None
    stt_profile: str | None = None
    stt_language: str | None = None
    has_key: bool = False


def effective(
    defaults: AiportConfig | None, stored: AiportStored | None, stored_key: str | None
) -> AiportConfig:
    """Field by field: the stored value when not None, else the default (the key likewise)."""
    base = defaults or AiportConfig()
    row = stored or AiportStored()

    def pick[T](own: T | None, fallback: T) -> T:
        return fallback if own is None else own

    return AiportConfig(
        base_url=pick(row.base_url, base.base_url),
        model=pick(row.model, base.model),
        api_key=pick(stored_key, base.api_key),
        timeout_seconds=pick(row.timeout_seconds, base.timeout_seconds),
        stt_profile=pick(row.stt_profile, base.stt_profile),
        stt_language=pick(row.stt_language, base.stt_language),
    )


@dataclass(frozen=True)
class AiportDraft:
    """The validated form: every field None when cleared; `api_key` set only with `replace`."""

    base_url: str | None
    model: str | None
    timeout_seconds: int | None
    stt_profile: str | None
    stt_language: str | None
    key_action: str
    api_key: str | None = field(default=None, repr=False)

    def columns(self) -> dict[str, str | int | None]:
        """The columns to write: every field, and the key only for `replace` / `clear`."""
        columns: dict[str, str | int | None] = {
            "base_url": self.base_url,
            "model": self.model,
            "timeout_seconds": self.timeout_seconds,
            "stt_profile": self.stt_profile,
            "stt_language": self.stt_language,
        }
        if self.key_action != KEEP:
            columns["api_key"] = self.api_key
        return columns


def _alias(problems: list[Problem], name: str, raw: str | None) -> str | None:
    before = len(problems)
    value = text_input(problems, name, raw, ALIAS_MAX, required=False)
    if value is None or len(problems) > before:
        return None
    if not ALIAS_PATTERN.fullmatch(value):
        problems.append(Problem(name, "bad_alias"))
        return None
    return value


def _url(problems: list[Problem], raw: str | None) -> str | None:
    value = text_input(problems, "base_url", raw, URL_MAX, required=False)
    if value is None:
        return None
    found = base_url(value)
    if found is None:
        problems.append(Problem("base_url", "bad_url"))
    return found


def _timeout(problems: list[Problem], raw: str | None) -> int | None:
    value = unit_input(problems, "timeout_seconds", units.INT, raw, required=False)
    if value is not None and not TIMEOUT_RANGE[0] <= value <= TIMEOUT_RANGE[1]:
        problems.append(Problem("timeout_seconds", "timeout_range"))
        return None
    return value


def _language(problems: list[Problem], raw: str | None) -> str | None:
    value = text_input(problems, "stt_language", raw, LANGUAGE_MAX, required=False)
    if value is None:
        return None
    if not LANGUAGE_PATTERN.fullmatch(value.lower()):
        problems.append(Problem("stt_language", "bad_language"))
        return None
    return value.lower()


def _key(problems: list[Problem], action: str, raw: str | None) -> str | None:
    """The key to store for `replace`; None otherwise. Surrounding whitespace is a paste artefact."""
    if action != REPLACE:
        return None
    value = (raw or "").strip()
    if not value:
        problems.append(Problem("api_key", "key_required"))
        return None
    if len(value) > KEY_MAX or any(char.isspace() or not char.isprintable() for char in value):
        problems.append(Problem("api_key", "bad_key"))
        return None
    return value


def key_action(problems: list[Problem], raw_action: str | None, raw_key: str | None) -> str:
    """The key action; an absent one is `replace` when a key was typed, else `keep`."""
    if not (raw_action or "").strip():
        return REPLACE if (raw_key or "").strip() else KEEP
    return choice_input(problems, "key_action", raw_action, KEY_ACTIONS, required=False) or KEEP


def aiport_draft(
    raw_url: str | None,
    raw_model: str | None,
    raw_timeout: str | None,
    raw_profile: str | None,
    raw_language: str | None,
    raw_action: str | None,
    raw_key: str | None,
) -> AiportDraft:
    """The form's texts as a draft: every field optional (empty → cleared, the default applies),
    every problem at once (`CatalogError`): `bad_url`, `bad_alias` (model and profile),
    `timeout_range` (or a unit code), `bad_language`, `invalid_choice` (key action),
    `key_required`, `bad_key`."""
    problems: list[Problem] = []
    action = key_action(problems, raw_action, raw_key)
    draft = AiportDraft(
        base_url=_url(problems, raw_url),
        model=_alias(problems, "model", raw_model),
        timeout_seconds=_timeout(problems, raw_timeout),
        stt_profile=_alias(problems, "stt_profile", raw_profile),
        stt_language=_language(problems, raw_language),
        key_action=action,
        api_key=_key(problems, action, raw_key),
    )
    raise_if(problems)
    return draft


def check_outcome(code: str | None) -> str:
    """The outcome key of an `LlmError` code (None: success)."""
    return OK if code is None else _OUTCOMES.get(code, FAILED)


def profile_outcome(profile: str, granted: tuple[str, ...]) -> str:
    """`ok` when `profile` is among the granted ones, else `unknown_profile`."""
    return OK if profile in granted else UNKNOWN_PROFILE
