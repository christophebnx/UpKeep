"""A paired test device, shared by conftest and the integration tests."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.engine import Engine

from upkeep.services import devices

FIXED_NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)


def pair_device(engine: Engine, name: str = "test", now: datetime = FIXED_NOW) -> str:
    """Add a device and pair it through the service; return its token (the cookie value)."""
    code = devices.add_device(engine, name, now).code
    token = devices.pair(engine, code, now).token
    assert token is not None
    return token
