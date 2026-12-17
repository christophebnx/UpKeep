"""Without aiport settings (no AI adapter) every session report route is a 404 and no page links to one."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from support.fake_llm import FakeLlm

from upkeep.config import Settings
from upkeep.services import devices
from upkeep.web.app import CATALOG, create_app
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)


def paired(settings: Settings, engine: Engine, llm: FakeLlm | None) -> Iterator[TestClient]:
    app = create_app(settings, engine, clock=lambda: NOW, run_scheduler=False, llm=llm)
    with TestClient(app) as test_client:
        code = devices.add_device(engine, "t", NOW).code
        token = devices.pair(engine, code, NOW).token
        assert token is not None
        test_client.cookies.set(COOKIE_NAME, token)
        yield test_client


@pytest.fixture
def bare(settings: Settings, migrated_engine: Engine) -> Iterator[TestClient]:
    build_catalog(migrated_engine, with_templates=False)
    yield from paired(settings, migrated_engine, None)


def test_every_route_is_a_404_without_an_adapter(bare: TestClient) -> None:
    for method, path in (
        ("get", "/seance-texte"),
        ("post", "/seance-texte"),
        ("get", "/seance-texte/1"),
        ("post", "/seance-texte/1/analyse"),
        ("delete", "/seance-texte/1"),
        ("get", "/seance-texte/1/suppression"),
        ("get", "/seance-texte/1/exercices/0"),
        ("get", "/seance-texte/1/exercices/0/recherche?q=a"),
        ("post", "/seance-texte/1/validation"),
    ):
        body = {"text": "a", "local_date": "2026-11-03"} if method == "post" else {}
        reply = bare.request(
            method.upper(), path, headers={**PAGE, **HTMX}, json=body if method != "get" else None
        )
        assert reply.status_code == 404, (method, path, reply.status_code)


def test_no_entry_point_is_rendered_without_an_adapter(bare: TestClient) -> None:
    home = bare.get("/", headers=PAGE).text
    assert "seance-texte" not in home and TEXT("session_text.entry_home") not in home
    started = bare.post("/seances", json={"location": "gym", "template_id": ""}, headers=HTMX)
    target = started.headers["HX-Redirect"].split("#")[0]
    session = bare.get(target, headers=PAGE).text
    assert "seance-texte" not in session and TEXT("session_text.entry_session") not in session
    assert "seance-texte" not in bare.get("/", headers=PAGE).text  # the resume block of an open session


def test_the_entry_points_appear_with_an_adapter(settings: Settings, migrated_engine: Engine) -> None:
    build_catalog(migrated_engine, with_templates=False)
    client = next(paired(settings, migrated_engine, FakeLlm()))
    assert "/seance-texte" in client.get("/", headers=PAGE).text
    started = client.post("/seances", json={"location": "gym", "template_id": ""}, headers=HTMX)
    assert "/seance-texte" in client.get(started.headers["HX-Redirect"].split("#")[0], headers=PAGE).text
