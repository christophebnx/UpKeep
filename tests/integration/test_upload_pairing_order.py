"""The audio upload path checks the request before it looks at the device (review A2b): a cross-site
or non-JSON request never reaches the device check, the device check writes nothing, and the device
authentication still renews the cookie of a valid upload."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm, FakeSpeech, StaticGateway

from upkeep.config import Settings
from upkeep.services import devices
from upkeep.storage import schema
from upkeep.web.app import create_app
from upkeep.web.auth import COOKIE_NAME

PAIRED_AT = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
LATER = PAIRED_AT + timedelta(hours=3)  # past the renewal delay: authentication would touch the row
BODY = {"audio_base64": base64.b64encode(b"audio").decode(), "media_type": "audio/mp4"}


def last_seen(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return connection.execute(sa.select(schema.device.c.last_seen_at)).scalar_one()


def rig(settings: Settings, engine: Engine) -> tuple[TestClient, str]:
    token = devices.pair(engine, devices.add_device(engine, "phone", PAIRED_AT).code, PAIRED_AT).token
    assert token is not None
    gateway = StaticGateway(FakeLlm("{}"), FakeSpeech("j'ai fait des tractions"))
    app = create_app(settings, engine, clock=lambda: LATER, run_scheduler=False, ai=gateway)
    client = TestClient(app)
    client.cookies.set(COOKIE_NAME, token)
    return client, token


def test_a_cross_site_upload_with_a_valid_cookie_is_refused_and_writes_nothing(
    settings: Settings, migrated_engine: Engine
) -> None:
    client, _ = rig(settings, migrated_engine)
    before = last_seen(migrated_engine)
    with client:
        refused = client.post("/seance-audio", json=BODY, headers={"origin": "http://evil.example"})
    assert refused.status_code == 403
    assert last_seen(migrated_engine) == before


def test_the_device_check_of_the_upload_is_read_only(settings: Settings, migrated_engine: Engine) -> None:
    token = devices.pair(
        migrated_engine, devices.add_device(migrated_engine, "p", PAIRED_AT).code, PAIRED_AT
    ).token
    assert token is not None
    before = last_seen(migrated_engine)
    assert devices.is_paired(migrated_engine, token, LATER) is True
    assert devices.is_paired(migrated_engine, "x" * 10, LATER) is False
    assert last_seen(migrated_engine) == before


def test_a_valid_upload_still_renews_the_device_cookie(settings: Settings, migrated_engine: Engine) -> None:
    client, _ = rig(settings, migrated_engine)
    with client:
        done = client.post("/seance-audio", json=BODY, headers={"hx-request": "true"})
    assert done.status_code == 204
    assert COOKIE_NAME in done.headers.get("set-cookie", "")
    assert last_seen(migrated_engine) != PAIRED_AT.strftime("%Y-%m-%dT%H:%M:%SZ")
