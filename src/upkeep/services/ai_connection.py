"""The live AI gateway and the connection page operations (A2a, D-201 to D-204).

`AiGateway` builds the AI clients from the effective connection (the stored row over the settings
file, `domain.ai_connection.effective`), caches them per user and rebuilds them on `reload` (after a
save or a reset): features appear and disappear without a restart. One server process (D-051), so
an in-process cache is enough. `save`, `reset`, `view` and `check_connection` are the use cases of
`/reglages/aiport`. The key is never returned by `view` and never logged.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Protocol

from sqlalchemy.engine import Engine

from upkeep.domain import ai_connection as rules
from upkeep.domain.ai_connection import (
    AiConnection,
    ConnectionRaw,
    StoredConnection,
    connection_draft,
    effective,
    resulting,
)
from upkeep.domain.catalog import CatalogError, Problem
from upkeep.domain.timestamps import to_text
from upkeep.services.aiport import AiportClient, AiportProbe, AiportSttClient, ProbeReport
from upkeep.services.llm import LlmPort
from upkeep.services.speech import SpeechPort
from upkeep.storage import ai_connection as queries
from upkeep.storage import db

ProbeFactory = Callable[[AiConnection], AiportProbe]


@dataclass(frozen=True)
class AiClients:
    """The adapters built for one connection."""

    llm: LlmPort
    connection: AiConnection
    stt: SpeechPort | None = None


def default_factory(connection: AiConnection) -> AiClients:
    """The real adapters for `connection`."""
    llm = AiportClient(connection.base_url, connection.model, connection.timeout_seconds, connection.api_key)
    stt = None
    if connection.stt_profile is not None:
        stt = AiportSttClient(
            connection.base_url,
            connection.stt_profile,
            connection.stt_language,
            connection.stt_timeout_seconds,
            connection.api_key,
        )
    return AiClients(llm, connection, stt)


def default_probe(connection: AiConnection) -> AiportProbe:
    """The real probe for `connection`."""
    return AiportProbe(
        connection.base_url,
        connection.model,
        connection.timeout_seconds,
        connection.api_key,
        connection.stt_profile,
    )


class Gateway(Protocol):
    """What the web layer needs from a gateway (`AiGateway`, or a static one in tests)."""

    file_connection: AiConnection | None
    probe_factory: ProbeFactory

    def clients(self, user_id: int) -> AiClients | None:
        """The clients in force for `user_id`, or None (AI off)."""
        ...

    def reload(self, user_id: int) -> None:
        """Forget what was built for `user_id` (after a save or a reset)."""
        ...


class AiGateway:
    """Clients per user, built from the effective connection, rebuilt after `reload`."""

    def __init__(
        self,
        engine: Engine,
        file_connection: AiConnection | None,
        factory: Callable[[AiConnection], AiClients] = default_factory,
        probe_factory: ProbeFactory = default_probe,
    ) -> None:
        self._engine = engine
        self.file_connection = file_connection
        self.probe_factory = probe_factory
        self._factory = factory
        self._cache: dict[int, AiClients | None] = {}
        self._lock = threading.Lock()

    def clients(self, user_id: int) -> AiClients | None:
        """The clients in force for `user_id` (cached until `reload`)."""
        with self._lock:
            if user_id not in self._cache:
                connection = effective(self.file_connection, load(self._engine, user_id))
                self._cache[user_id] = None if connection is None else self._factory(connection)
            return self._cache[user_id]

    def reload(self, user_id: int) -> None:
        """Drop the cached clients of `user_id`."""
        with self._lock:
            self._cache.pop(user_id, None)


def load(engine: Engine, user_id: int) -> StoredConnection | None:
    """The stored connection (key included: for the gateway only)."""
    with db.read_transaction(engine) as connection:
        return queries.get(connection, user_id)


@dataclass(frozen=True)
class ConnectionView:
    """What the page shows: the form values as texts (`values`, never a key), where they come from,
    the key state (never the key): `key_state` is `database`, `file` or `none`, `key_tail` the last
    characters if long enough, `key_set_at` the UTC timestamp of a stored key."""

    values: ConnectionRaw
    source: str
    key_state: str
    key_tail: str
    key_set_at: str | None
    has_stored: bool
    has_stored_key: bool


def _defaults() -> ConnectionRaw:
    return ConnectionRaw(
        True,
        "",
        "",
        str(rules.DEFAULT_TIMEOUT),
        "",
        rules.DEFAULT_LANGUAGE,
        str(rules.DEFAULT_STT_TIMEOUT),
    )


def _texts(connection: AiConnection | StoredConnection, enabled: bool) -> ConnectionRaw:
    """A connection's values as the form's texts (the one mapping, no key)."""
    return ConnectionRaw(
        enabled,
        connection.base_url,
        connection.model,
        str(connection.timeout_seconds),
        connection.stt_profile or "",
        connection.stt_language,
        str(connection.stt_timeout_seconds),
    )


def view(engine: Engine, gateway: Gateway, user_id: int) -> ConnectionView:
    """The connection page's values, source and key state."""
    stored = load(engine, user_id)
    file = gateway.file_connection
    if stored is not None:
        values = _texts(stored, stored.enabled)
        state, key = rules.usable_key(stored.api_key, file, stored.base_url)
    elif file is not None:
        values = _texts(file, True)
        state, key = rules.usable_key(None, file, file.base_url)
    else:
        values = _defaults()
        state, key = rules.SOURCE_NONE, None
    return ConnectionView(
        values=values,
        source=rules.source_of(file, stored),
        key_state=state,
        key_tail=rules.key_tail(key),
        key_set_at=stored.api_key_set_at if stored and stored.api_key else None,
        has_stored=stored is not None,
        has_stored_key=bool(stored and stored.api_key),
    )


def _current(file: AiConnection | None, stored: StoredConnection | None) -> AiConnection | None:
    """The connection holding a key today even when switched off (the key's host rule)."""
    return effective(file, None if stored is None else replace(stored, enabled=True))


def save(engine: Engine, gateway: Gateway, user_id: int, raw: ConnectionRaw, now: datetime) -> None:
    """Validate then store the connection in one transaction, then reload the gateway. Refused
    input raises `CatalogError` and writes nothing; an empty key keeps the current key."""
    with engine.begin() as connection:
        stored = queries.get(connection, user_id)
        draft = connection_draft(raw, current=_current(gateway.file_connection, stored))
        key = draft.new_key or (None if draft.clear_key or stored is None else stored.api_key)
        kept_at = stored.api_key_set_at if stored and not draft.new_key else None
        queries.put(
            connection,
            user_id,
            StoredConnection(
                draft.enabled,
                draft.base_url,
                draft.model,
                draft.timeout_seconds,
                draft.stt_profile,
                draft.stt_language,
                draft.stt_timeout_seconds,
                key,
                to_text(now) if draft.new_key else (kept_at if key else None),
            ),
            to_text(now),
        )
    gateway.reload(user_id)


def reset(engine: Engine, gateway: Gateway, user_id: int) -> None:
    """Delete the stored connection (back to the settings file), then reload the gateway."""
    with engine.begin() as connection:
        queries.delete(connection, user_id)
    gateway.reload(user_id)


def check_connection(engine: Engine, gateway: Gateway, user_id: int, raw: ConnectionRaw) -> ProbeReport:
    """Run the three checks with the typed values (nothing is written). An empty key field means the
    current key, under the same host rule as a save; no key at all is refused."""
    stored = load(engine, user_id)
    file = gateway.file_connection
    draft = connection_draft(raw, current=_current(file, stored))
    tested = resulting(draft, file, stored)
    if tested is None:
        raise CatalogError([Problem("api_key", "required")])
    return gateway.probe_factory(tested).run()
