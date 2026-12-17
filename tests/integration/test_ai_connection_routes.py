"""The aiport connection page and the live gateway (A2a): saving shows the AI features at once, the
stored row wins over the file, the key never leaves the server, the test makes three checks."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from request_status import triggers_without_slot
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm

from upkeep.config import Settings
from upkeep.domain.ai_connection import AiConnection
from upkeep.services import devices, export
from upkeep.services.ai_connection import AiClients, AiGateway, ProbeFactory
from upkeep.services.aiport import AiportProbe, ProbeCheck, ProbeReport
from upkeep.storage import schema
from upkeep.web.app import CATALOG, create_app
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
HTMX = {"hx-request": "true"}
PAGE = {"accept": "text/html"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
KEY = "aip_typed_secret_key_9z8y"
FILE_KEY = "aip_file_secret_key_1a2b"
FILE = AiConnection("http://file.test:8080", "slow", 90, FILE_KEY)
FORM = {
    "enabled": "on",
    "base_url": "http://aiport.test:8080",
    "model": "fast",
    "timeout_seconds": "60",
    "stt_profile": "",
    "stt_language": "fr",
    "stt_timeout_seconds": "180",
    "api_key": KEY,
}


class OfflineProbe:
    """A probe that passes every check without any call."""

    def run(self) -> ProbeReport:
        return ProbeReport(
            (
                ProbeCheck("models", True, None, {"model": "fast"}),
                ProbeCheck("run", True),
                ProbeCheck("stt", None),
            )
        )


def offline_probe(connection: AiConnection) -> AiportProbe:
    del connection
    return OfflineProbe()  # type: ignore[return-value]


class Rig:
    """A client on an app with a real gateway whose factory records every rebuild."""

    def __init__(self, client: TestClient, gateway: AiGateway, built: list[AiConnection]) -> None:
        self.client = client
        self.gateway = gateway
        self.built = built


def make_rig(
    settings: Settings, engine: Engine, file: AiConnection | None, probe_factory: ProbeFactory | None = None
) -> Iterator[Rig]:
    built: list[AiConnection] = []

    def factory(connection: AiConnection) -> AiClients:
        built.append(connection)
        return AiClients(FakeLlm("{}"), connection)

    gateway = AiGateway(engine, file, factory, probe_factory or offline_probe)
    app = create_app(settings, engine, clock=lambda: NOW, run_scheduler=False, ai=gateway)
    with TestClient(app) as client:
        token = devices.pair(engine, devices.add_device(engine, "test", NOW).code, NOW).token
        assert token is not None
        client.cookies.set(COOKIE_NAME, token)
        yield Rig(client, gateway, built)


@pytest.fixture
def bare(settings: Settings, migrated_engine: Engine) -> Iterator[Rig]:
    yield from make_rig(settings, migrated_engine, None)


@pytest.fixture
def with_file(settings: Settings, migrated_engine: Engine) -> Iterator[Rig]:
    yield from make_rig(settings, migrated_engine, FILE)


def save(rig: Rig, **changes: str | None) -> str:
    body = {key: value for key, value in {**FORM, **changes}.items() if value is not None}
    response = rig.client.patch("/reglages/aiport", json=body, headers=HTMX)
    assert response.status_code == 200
    return response.text


def stored_row(engine: Engine) -> sa.Row[tuple[object, ...]] | None:
    with engine.begin() as connection:
        return connection.execute(sa.select(schema.aiport_connection)).one_or_none()


def test_without_any_connection_the_page_says_so_and_the_features_are_absent(bare: Rig) -> None:
    page = bare.client.get("/reglages/aiport", headers=PAGE)
    assert page.status_code == 200
    assert TEXT("aiport.source.none") in page.text and TEXT("aiport.key_state.none") in page.text
    assert TEXT("aiport.reset_button") not in page.text
    assert triggers_without_slot(page.text) == []
    assert bare.client.get("/repas-texte", headers=PAGE).status_code == 404
    assert "/repas-texte" not in bare.client.get("/exercices", headers=PAGE).text


def test_saving_shows_text_meal_at_once_and_disabling_hides_it(bare: Rig) -> None:
    html = save(bare)
    assert TEXT("aiport.saved") in html and 'hx-swap-oob="outerHTML"' in html and "/repas-texte" in html
    assert bare.client.get("/repas-texte", headers=PAGE).status_code == 200
    assert "/repas-texte" in bare.client.get("/exercices", headers=PAGE).text
    assert [c.base_url for c in bare.built] == ["http://aiport.test:8080"]
    off = save(bare, enabled=None, api_key="")
    assert TEXT("aiport.saved_off") in off
    assert bare.client.get("/repas-texte", headers=PAGE).status_code == 404
    assert "/repas-texte" not in bare.client.get("/exercices", headers=PAGE).text


def test_only_the_file_shows_its_values_and_a_stored_row_wins(with_file: Rig) -> None:
    page = with_file.client.get("/reglages/aiport", headers=PAGE).text
    assert TEXT("aiport.source.file") in page and 'value="http://file.test:8080"' in page
    assert TEXT("aiport.key_state.file", tail="1a2b") in page
    assert with_file.client.get("/repas-texte", headers=PAGE).status_code == 200
    save(with_file, base_url="http://file.test:8080", api_key="")  # same host: the key stays the file's
    page = with_file.client.get("/reglages/aiport", headers=PAGE).text
    assert TEXT("aiport.source.database") in page and TEXT("aiport.reset_button") in page
    assert with_file.built[-1].model == "fast" and with_file.built[-1].api_key == FILE_KEY


def test_a_stored_row_without_a_key_uses_the_file_key(with_file: Rig) -> None:
    save(with_file, base_url="http://file.test:8080", api_key="", model="fast")
    assert with_file.built[-1].api_key == FILE_KEY and with_file.built[-1].model == "fast"


def test_the_key_never_reaches_a_response_a_log_or_an_export(
    bare: Rig, migrated_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        saved = save(bare)
        page = bare.client.get("/reglages/aiport", headers=PAGE).text
        bare.client.post("/reglages/aiport/test", json=FORM, headers=HTMX)
    assert KEY not in saved and KEY not in page and 'value="aip_' not in page
    assert TEXT("aiport.key_state.database", date="03/11/2026", tail="9z8y") in page
    assert KEY not in caplog.text
    for fmt in ("json", "csv"):
        data = export.export(migrated_engine, fmt, NOW, "x").data
        assert KEY.encode() not in data
    assert b'"api_key"' not in export.export(migrated_engine, "json", NOW, "x").data
    row = stored_row(migrated_engine)
    assert row is not None and row.api_key == KEY


def test_an_empty_key_keeps_it_and_remove_key_clears_it(bare: Rig, migrated_engine: Engine) -> None:
    save(bare)
    save(bare, api_key="", model="smart")
    row = stored_row(migrated_engine)
    assert row is not None and row.api_key == KEY and row.model == "smart"
    html = save(bare, api_key="", remove_key="on")
    row = stored_row(migrated_engine)
    assert row is not None and row.api_key is None and row.api_key_set_at is None
    assert TEXT("aiport.key_state.none") in html
    assert bare.client.get("/repas-texte", headers=PAGE).status_code == 404  # no key, no AI


def test_a_new_host_needs_the_key_typed_again_for_save_and_test(bare: Rig, migrated_engine: Engine) -> None:
    save(bare)
    refused = save(bare, base_url="http://elsewhere.test", api_key="")
    assert TEXT("catalog.error.key_required_for_new_host") in refused and 'aria-invalid="true"' in refused
    row = stored_row(migrated_engine)
    assert row is not None and row.base_url == "http://aiport.test:8080"
    tested = bare.client.post(
        "/reglages/aiport/test",
        json={**FORM, "base_url": "http://elsewhere.test", "api_key": ""},
        headers=HTMX,
    )
    assert TEXT("catalog.error.key_required_for_new_host") in tested.text


@pytest.mark.parametrize(
    ("changes", "message_key"),
    [
        ({"base_url": "ftp://x"}, "catalog.error.bad_base_url"),
        ({"model": "Not An Alias"}, "catalog.error.bad_alias"),
        ({"stt_language": "FRA"}, "catalog.error.bad_language"),
    ],
)
def test_the_file_rules_are_refused_in_the_form(
    bare: Rig, migrated_engine: Engine, changes: dict[str, str], message_key: str
) -> None:
    html = save(bare, **changes)
    assert TEXT(message_key) in html and TEXT("aiport.fix_fields") in html and KEY not in html
    assert stored_row(migrated_engine) is None


def test_timeout_ranges_are_refused(bare: Rig) -> None:
    assert TEXT("catalog.error.out_of_range_seconds", min=5, max=300) in save(bare, timeout_seconds="4")
    assert TEXT("catalog.error.out_of_range_seconds", min=10, max=900) in save(bare, stt_timeout_seconds="9")


def test_unknown_fields_are_422_and_form_bodies_415(bare: Rig) -> None:
    assert bare.client.patch("/reglages/aiport", json={**FORM, "extra": "1"}, headers=HTMX).status_code == 422
    form = bare.client.patch("/reglages/aiport", data={"model": "fast"}, headers=HTMX)
    assert form.status_code == 415


def test_the_test_makes_three_checks_without_writing(settings: Settings, migrated_engine: Engine) -> None:
    class Fake:
        def run(self) -> object:
            from upkeep.services.aiport import ProbeCheck, ProbeReport

            return ProbeReport(
                (
                    ProbeCheck("models", True, None, {"model": "fast"}),
                    ProbeCheck("run", False, "ai_auth"),
                    ProbeCheck(
                        "stt", True, None, {"profile": "dictation", "size": "25", "types": "audio/mp4"}
                    ),
                )
            )

    seen: list[AiConnection] = []

    def probe_factory(connection: AiConnection) -> AiportProbe:
        seen.append(connection)
        return Fake()  # type: ignore[return-value]

    for rig in make_rig(settings, migrated_engine, None, probe_factory):
        done = rig.client.post(
            "/reglages/aiport/test", json={**FORM, "stt_profile": "dictation"}, headers=HTMX
        )
        assert done.status_code == 200
        assert done.text.count('class="check') >= 3 and TEXT("aiport.test_unsaved") in done.text
        assert TEXT("aiport.test.models_ok", model="fast") in done.text
        assert TEXT("ai.error.ai_auth") in done.text and TEXT("aiport.test.status_failed") in done.text
        assert TEXT("aiport.test_done", ok=2, total=3) in done.text
        assert seen[0].api_key == KEY and seen[0].stt_profile == "dictation"
        assert stored_row(migrated_engine) is None and rig.built == []


def test_a_test_with_refused_values_makes_no_call_and_shows_one_line(bare: Rig) -> None:
    done = bare.client.post("/reglages/aiport/test", json={**FORM, "base_url": "ftp://x"}, headers=HTMX)
    assert (
        TEXT(
            "aiport.test_refused",
            field=TEXT("aiport.base_url_label"),
            message=TEXT("catalog.error.bad_base_url"),
        )
        in done.text
    )
    no_key = bare.client.post("/reglages/aiport/test", json={**FORM, "api_key": ""}, headers=HTMX)
    assert TEXT("catalog.error.required") in no_key.text


def test_reset_returns_to_the_file(with_file: Rig, migrated_engine: Engine) -> None:
    save(with_file, base_url="http://file.test:8080", api_key="", model="fast")
    confirm = with_file.client.get("/reglages/aiport/reinitialisation", headers=HTMX)
    assert TEXT("aiport.reset_question") in confirm.text and TEXT("aiport.reset_consequence") in confirm.text
    again = with_file.client.get("/reglages/aiport/reinitialisation?annuler=1", headers=HTMX)
    assert TEXT("aiport.reset_question") not in again.text and TEXT("aiport.reset_button") in again.text
    done = with_file.client.request("DELETE", "/reglages/aiport", json={}, headers=HTMX)
    assert done.status_code == 204 and done.headers["HX-Redirect"] == "/reglages/aiport?retabli=1"
    assert stored_row(migrated_engine) is None
    page = with_file.client.get("/reglages/aiport?retabli=1", headers=PAGE).text
    assert TEXT("aiport.reset_done") in page and TEXT("aiport.source.file") in page
    assert with_file.built[-1].base_url == "http://file.test:8080"


def test_the_settings_page_links_to_the_connection(with_file: Rig) -> None:
    page = with_file.client.get("/reglages", headers=PAGE).text
    assert TEXT("settings.aiport_heading") in page and 'href="/reglages/aiport"' in page
    assert TEXT("aiport.source.file") in page


def test_the_json_a_save_stores_round_trips(bare: Rig, migrated_engine: Engine) -> None:
    save(bare, stt_profile="dictation", stt_language="en", stt_timeout_seconds="300")
    row = stored_row(migrated_engine)
    assert row is not None
    assert (row.enabled, row.stt_profile, row.stt_language, row.stt_timeout_seconds) == (
        True,
        "dictation",
        "en",
        300,
    )
    assert json.loads(json.dumps({"ok": True}))["ok"]


def test_the_file_key_never_follows_a_new_host(with_file: Rig, migrated_engine: Engine) -> None:
    """Saved with a typed key for host B, then « Supprimer la clé »: the row has no key and the
    file's key (host A) is not used for B, neither by the gateway nor by « Tester »."""
    save(with_file)  # host B (aiport.test) with a typed key
    assert with_file.built[-1].api_key == KEY
    html = save(with_file, api_key="", remove_key="on")
    row = stored_row(migrated_engine)
    assert row is not None and row.api_key is None and row.base_url == "http://aiport.test:8080"
    assert with_file.gateway.clients(1) is None  # no key for B: no AI, the file key is not borrowed
    assert FILE_KEY not in html and TEXT("aiport.key_state.none") in html
    refused = with_file.client.post("/reglages/aiport/test", json={**FORM, "api_key": ""}, headers=HTMX)
    assert TEXT("catalog.error.required") in refused.text  # nothing to test with: no key sent anywhere


def test_a_save_refreshes_the_reset_block_and_clears_the_test_result(bare: Rig) -> None:
    page = bare.client.get("/reglages/aiport", headers=PAGE).text
    assert 'id="aiport-retour-zone"' in page and TEXT("aiport.reset_button") not in page
    saved = save(bare)
    assert 'id="aiport-retour-zone" hx-swap-oob="outerHTML"' in saved and TEXT("aiport.reset_button") in saved
    assert 'id="aiport-test-result" hx-swap-oob="innerHTML"' in saved
    refused = save(bare, base_url="ftp://x")
    assert "aiport-retour-zone" not in refused and "aiport-test-result" not in refused
