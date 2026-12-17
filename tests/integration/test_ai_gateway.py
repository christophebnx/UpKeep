"""The live gateway (A2a, D-203): clients cached per user, rebuilt on `reload`, off without a key."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm

from upkeep.domain.ai_connection import AiConnection, ConnectionRaw
from upkeep.services import ai_connection as service
from upkeep.services.ai_connection import AiClients, AiGateway

NOW = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
FILE = AiConnection("http://file.test", "slow", 90, "file-key-12345", "dictation")


def raw(**changes: object) -> ConnectionRaw:
    values: dict[str, object] = {
        "enabled": True,
        "base_url": "http://file.test",
        "model": "fast",
        "timeout_seconds": "60",
        "stt_language": "fr",
        "stt_timeout_seconds": "180",
    }
    return ConnectionRaw(**{**values, **changes})  # type: ignore[arg-type]


def gateway(engine: Engine, file: AiConnection | None) -> tuple[AiGateway, list[AiConnection]]:
    built: list[AiConnection] = []

    def factory(connection: AiConnection) -> AiClients:
        built.append(connection)
        return AiClients(FakeLlm("{}"), connection)

    return AiGateway(engine, file, factory), built


def test_clients_are_cached_until_a_reload(migrated_engine: Engine) -> None:
    ai, built = gateway(migrated_engine, FILE)
    first = ai.clients(1)
    assert first is not None and ai.clients(1) is first and len(built) == 1
    service.save(migrated_engine, ai, 1, raw(), NOW)
    second = ai.clients(1)
    assert second is not None and second is not first and second.connection.model == "fast"
    assert second.connection.api_key == "file-key-12345"  # no stored key: the file's
    assert len(built) == 2


def test_no_connection_means_no_clients_and_reset_restores_the_file(migrated_engine: Engine) -> None:
    ai, built = gateway(migrated_engine, None)
    assert ai.clients(1) is None and built == []
    service.save(migrated_engine, ai, 1, raw(api_key="typed-key-123"), NOW)
    assert ai.clients(1) is not None
    service.save(migrated_engine, ai, 1, raw(enabled=False), NOW)
    assert ai.clients(1) is None
    service.reset(migrated_engine, ai, 1)
    assert ai.clients(1) is None and service.view(migrated_engine, ai, 1).source == "none"


def test_the_view_never_carries_the_key(migrated_engine: Engine) -> None:
    ai, _ = gateway(migrated_engine, None)
    service.save(migrated_engine, ai, 1, raw(api_key="typed-key-abcdef"), NOW)
    shown = service.view(migrated_engine, ai, 1)
    assert shown.key_state == "database" and shown.key_tail == "cdef" and shown.has_stored_key
    assert "typed-key" not in repr(shown) and shown.key_set_at == "2026-12-17T10:00:00Z"
