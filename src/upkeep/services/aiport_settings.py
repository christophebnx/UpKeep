"""The aiport connection of the running app (A2, D-270, D-272): the effective settings (the stored
value wins over the file default, field by field), the adapters built from them, the page view,
the save and the connection check. One `AiportRuntime` lives on `app.state.aiport`; its cache is
per user and exact because the server is one process (D-075: a restore needs it stopped).

The key is read only to build an adapter; it is never in a view, a log line or an error.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime

from sqlalchemy.engine import Engine

from upkeep.domain import aiport_settings as rules
from upkeep.domain.aiport_settings import AiportConfig, AiportStored
from upkeep.domain.timestamps import to_text
from upkeep.services.llm import LlmError, LlmPort
from upkeep.services.stt import AiportPort, SttPort, SttProfiles
from upkeep.storage import aiport_settings as storage
from upkeep.storage import db

NOT_RUN = "not_run"
Factory = Callable[[AiportConfig], AiportPort]


@dataclass(frozen=True)
class AiportForm:
    """The raw texts of the settings form."""

    base_url: str | None = None
    model: str | None = None
    timeout_seconds: str | None = None
    stt_profile: str | None = None
    stt_language: str | None = None
    key_action: str | None = None
    api_key: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class SttSettings:
    """What S1 reads to transcribe: the client, the profile and the language.

    `llm_timeout_seconds` is the text-analysis timeout of the settings page, not the
    transcription one: S1 takes that from aiport's `limits.timeout_seconds`
    (`client.stt_profiles().timeout_seconds`)."""

    client: SttPort
    profile: str
    language: str | None
    llm_timeout_seconds: int


@dataclass(frozen=True)
class AiportPage:
    """The form's view: stored values, file defaults (never a key), readiness."""

    stored: AiportStored
    defaults: AiportConfig | None
    default_has_key: bool
    model: str | None
    llm_ready: bool
    stt_ready: bool

    @property
    def key_state(self) -> str:
        """`stored` (database), `env` (file side only) or `none`."""
        if self.stored.has_key:
            return "stored"
        return "env" if self.default_has_key else "none"


@dataclass(frozen=True)
class ConnectionReport:
    """The outcome key of each line of « Tester la connexion »."""

    llm: str
    stt: str


class AiportRuntime:
    """Effective aiport settings and adapters per user; see the module docstring."""

    def __init__(self, engine: Engine | None, defaults: AiportConfig | None, factory: Factory | None) -> None:
        self._engine = engine
        self._defaults = defaults
        self._factory = factory
        self._fixed: LlmPort | None = None
        self._lock = threading.Lock()
        self._configs: dict[int, AiportConfig] = {}
        self._generations: dict[int, int] = {}
        self._clients: dict[int, tuple[AiportConfig, AiportPort]] = {}
        self._limits: dict[int, tuple[AiportConfig, SttProfiles]] = {}

    @classmethod
    def fixed(cls, llm: LlmPort | None) -> AiportRuntime:
        """A runtime that always answers `llm` (tests): no storage, no settings page."""
        runtime = cls(None, None, None)
        runtime._fixed = llm
        return runtime

    def _engine_in_use(self) -> Engine:
        if self._engine is None:
            raise RuntimeError("a fixed aiport runtime has no database")
        return self._engine

    def _read(self, user_id: int) -> tuple[AiportStored, str | None]:
        if self._engine is None:
            return AiportStored(), None
        with db.read_transaction(self._engine_in_use()) as connection:
            row = storage.get(connection, user_id)
        if row is None:
            return AiportStored(), None
        key = row.api_key or None
        stored = AiportStored(
            row.base_url, row.model, row.timeout_seconds, row.stt_profile, row.stt_language, key is not None
        )
        return stored, key

    def config(self, user_id: int) -> AiportConfig:
        """The effective settings, cached until the next save of that user."""
        if self._engine is None:
            return AiportConfig()
        with self._lock:
            found = self._configs.get(user_id)
        return found if found is not None else self._load(user_id)[1]

    def _load(self, user_id: int) -> tuple[AiportStored, AiportConfig]:
        """One read of the stored row, cached unless a save committed meanwhile (generation)."""
        with self._lock:
            generation = self._generations.get(user_id, 0)
        stored, key = self._read(user_id)
        config = rules.effective(self._defaults, stored, key)
        with self._lock:
            if self._generations.get(user_id, 0) == generation:
                self._configs[user_id] = config
        return stored, config

    def _client(self, user_id: int, config: AiportConfig) -> AiportPort | None:
        if self._factory is None:
            return None
        with self._lock:
            cached = self._clients.get(user_id)
            if cached is not None and cached[0] == config:
                return cached[1]
        client = self._factory(config)
        with self._lock:
            self._clients[user_id] = (config, client)
        return client

    def llm(self, user_id: int) -> LlmPort | None:
        """The text-analysis adapter when URL, model and key are set, else None."""
        if self._engine is None:
            return self._fixed
        config = self.config(user_id)
        return self._client(user_id, config) if config.llm_ready else None

    def stt(self, user_id: int) -> SttSettings | None:
        """The transcription settings when URL, key and profile are set, else None."""
        if self._engine is None:
            return None
        config = self.config(user_id)
        client = self._client(user_id, config) if config.stt_ready else None
        if client is None or config.stt_profile is None:
            return None
        return SttSettings(client, config.stt_profile, config.stt_language, config.timeout_seconds)

    def stt_limits(self, user_id: int) -> SttProfiles:
        """The profiles and limits of the user's effective STT config (S1, D-293): fetched once and
        cached with the config it came from; an `LlmError` propagates and is not cached."""
        config = self.config(user_id)
        with self._lock:
            cached = self._limits.get(user_id)
        if cached is not None and cached[0] == config:
            return cached[1]
        settings = self.stt(user_id)
        if settings is None:
            raise LlmError("ai_config")
        found = settings.client.stt_profiles()
        with self._lock:
            self._limits[user_id] = (config, found)
        return found

    def forget_stt_limits(self, user_id: int) -> None:
        """Drop the cached limits of that user (a failure that may mean they changed)."""
        with self._lock:
            self._limits.pop(user_id, None)

    def page(self, user_id: int) -> AiportPage:
        """The form's view of the stored settings and the file defaults."""
        stored, config = self._load(user_id) if self._engine else (AiportStored(), AiportConfig())
        defaults = None if self._defaults is None else replace(self._defaults, api_key=None)
        return AiportPage(
            stored,
            defaults,
            bool(self._defaults and self._defaults.api_key),
            config.model or (self._fixed.model if self._fixed else None),
            self.llm(user_id) is not None,
            config.stt_ready,
        )

    def save(self, user_id: int, form: AiportForm, now: datetime) -> AiportPage:
        """Validate and store the form in one transaction (`CatalogError`: nothing is written),
        then drop the user's cached settings."""
        draft = rules.aiport_draft(
            form.base_url,
            form.model,
            form.timeout_seconds,
            form.stt_profile,
            form.stt_language,
            form.key_action,
            form.api_key,
        )
        with self._engine_in_use().begin() as connection:
            storage.save(connection, user_id, draft.columns(), to_text(now))
        with self._lock:
            self._configs.pop(user_id, None)
            self._generations[user_id] = self._generations.get(user_id, 0) + 1
            self._limits.pop(user_id, None)
        return self.page(user_id)

    def check(self, user_id: int) -> ConnectionReport:
        """Check the saved effective settings: the model alias against `GET /api/models`, then the
        STT profile against `GET /api/stt/profiles`. Nothing is written, no paid run. A voice-only
        setup (S1: URL, key and profile, no alias) checks its profile; its text line is incomplete."""
        config = self.config(user_id)
        ready = config.llm_ready or config.stt_ready
        client = self._client(user_id, config) if ready else None
        if client is None:
            return ConnectionReport(rules.INCOMPLETE, NOT_RUN)
        llm = self._check_llm(client, config) if config.llm_ready else rules.INCOMPLETE
        return ConnectionReport(llm, self._check_stt(client, config, llm))

    @staticmethod
    def _check_llm(client: AiportPort, config: AiportConfig) -> str:
        try:
            granted = client.models()
        except LlmError as error:
            return rules.check_outcome(error.code)
        return rules.OK if config.model in granted else rules.UNKNOWN_ALIAS

    @staticmethod
    def _check_stt(client: AiportPort, config: AiportConfig, llm: str) -> str:
        if not config.stt_profile:
            return rules.NO_PROFILE
        if llm == rules.UNREACHABLE:
            return rules.UNREACHABLE
        try:
            granted = client.stt_profiles().profiles
        except LlmError as error:
            outcome = rules.check_outcome(error.code)
            return rules.UNKNOWN_PROFILE if outcome == rules.UNKNOWN_ALIAS else outcome
        return rules.profile_outcome(config.stt_profile, granted)
