"""Session report routes: pages render, a stepper tap re-renders a row without writing, failures
show the shared failed block, the entry points exist only with an AI adapter."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.catalog import build_catalog
from support.fake_llm import FakeLlm

from upkeep.config import Settings
from upkeep.services import devices, session_text
from upkeep.services.llm import LlmError
from upkeep.storage import schema
from upkeep.web.ai import FIELD_MAX
from upkeep.web.app import CATALOG, create_app
from upkeep.web.auth import COOKIE_NAME
from upkeep.web.locale import load_catalog
from upkeep.web.routes.session_text import SET_TEXTS_MAX

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)


@pytest.fixture
def llm() -> FakeLlm:
    return FakeLlm()


@pytest.fixture
def client(settings: Settings, migrated_engine: Engine, llm: FakeLlm) -> Iterator[TestClient]:
    build_catalog(migrated_engine, with_templates=False)
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False, llm=llm)
    with TestClient(app) as test_client:
        token = devices.pair(migrated_engine, devices.add_device(migrated_engine, "t", NOW).code, NOW).token
        assert token is not None
        test_client.cookies.set(COOKIE_NAME, token)
        yield test_client


def capture(client: TestClient, text: str) -> int:
    reply = client.post("/seance-texte", json={"text": text, "local_date": "2026-11-03"}, headers=HTMX)
    return int(reply.headers["HX-Redirect"].rsplit("/", 1)[1])


def test_the_capture_page_has_the_dictation_field_and_hints(client: TestClient) -> None:
    page = client.get("/seance-texte", headers=PAGE).text
    for needle in ('rows="6"', 'autocorrect="off"', 'spellcheck="false"', 'enterkeyhint="enter"'):
        assert needle in page
    assert TEXT("ai_input.dictation_hint") in page and TEXT("session_text.text_hint") in page
    assert TEXT("session_text.recent_empty") in page


def test_a_refused_form_stays_on_the_form(client: TestClient) -> None:
    reply = client.post("/seance-texte", json={"text": "", "local_date": "2026-11-03"}, headers=HTMX)
    assert reply.status_code == 200 and TEXT("catalog.error.text_required") in reply.text
    future = client.post("/seance-texte", json={"text": "x", "local_date": "2026-12-03"}, headers=HTMX)
    assert TEXT("catalog.error.date_in_future") in future.text


def test_a_stepper_tap_rerenders_the_row_and_writes_nothing(
    client: TestClient, migrated_engine: Engine
) -> None:
    raw_id = capture(client, "tractions 3 fois 10")
    url = f"/seance-texte/{raw_id}/exercices/0?include=0.0&reps_0.0=10&pas=0.0:reps:up"
    reply = client.get(url, headers=HTMX)
    assert reply.status_code == 200 and 'value="11"' in reply.text and "barre-validation" in reply.text
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.set_entry)).scalar() == 0
    assert client.get(f"/seance-texte/{raw_id}/exercices/0.1", headers=HTMX).status_code == 404


def test_an_ai_failure_is_a_stored_reprocessable_page(client: TestClient, llm: FakeLlm) -> None:
    llm.script(LlmError("ai_unreachable"))
    raw_id = capture(client, "tractions 3 fois 10")
    failed = client.get(f"/seance-texte/{raw_id}", headers=PAGE).text
    assert TEXT("ai_input.error.ai_unreachable") in failed and TEXT("action.retry") in failed
    llm.script(json.dumps({"exercises": []}))
    assert client.post(f"/seance-texte/{raw_id}/analyse", json={}, headers=HTMX).status_code == 204
    assert TEXT("session_text.empty_result") in client.get(f"/seance-texte/{raw_id}", headers=PAGE).text


def test_a_set_refusal_is_shown_on_its_set_and_writes_nothing(
    client: TestClient, migrated_engine: Engine
) -> None:
    raw_id = capture(client, "tractions 1 fois 10")
    view = session_text.draft(migrated_engine, 1, raw_id, date(2026, 11, 3))
    picked = view.rows[0].exercise
    assert picked is not None
    body = {
        "target": "new",
        "location": "gym",
        "local_date": "2026-11-03",
        "include": ["0.0"],
        "exercise_0": str(picked.id),
        "reps_0.0": "",
        "type_0.0": "work",
    }
    reply = client.post(f"/seance-texte/{raw_id}/validation", json=body, headers=HTMX)
    assert reply.status_code == 200 and TEXT("session_text.sets_refused") in reply.text
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.session)).scalar() == 0


def test_the_entry_points_exist_with_an_adapter(client: TestClient) -> None:
    assert TEXT("session_text.entry_home") in client.get("/", headers=PAGE).text
    started = client.post("/seances", json={"location": "gym", "template_id": ""}, headers=HTMX)
    session_page = client.get(started.headers["HX-Redirect"].split("#")[0], headers=PAGE).text
    assert TEXT("session_text.entry_session") in session_page


def test_a_nested_exercises_commit_body_is_accepted(client: TestClient, migrated_engine: Engine) -> None:
    raw_id = capture(client, "tractions 1 fois 10")
    view = session_text.draft(migrated_engine, 1, raw_id, date(2026, 11, 3))
    picked = view.rows[0].exercise
    assert picked is not None
    body = {
        "target": "new",
        "location": "gym",
        "local_date": "2026-11-03",
        "exercises": [
            {
                "key": "0",
                "exercise_id": picked.id,
                "sets": [{"key": "0.0", "type": "work", "texts": {"reps": "10"}}],
            }
        ],
    }
    reply = client.post(f"/seance-texte/{raw_id}/validation", json=body, headers=HTMX)
    assert reply.status_code == 204 and reply.headers["HX-Redirect"].startswith("/seances/")
    with migrated_engine.connect() as connection:
        reps = connection.execute(sa.select(schema.set_entry.c.reps)).scalars().all()
    assert reps == [10]


def _nested_body(texts: dict[str, str]) -> dict[str, object]:
    return {
        "target": "new",
        "location": "gym",
        "local_date": "2026-11-03",
        "exercises": [
            {"key": "0", "exercise_id": 1, "sets": [{"key": "0.0", "type": "work", "texts": texts}]}
        ],
    }


@pytest.mark.parametrize(
    "texts",
    [
        {"reps": "1" * (FIELD_MAX + 1)},
        {"x" * (FIELD_MAX + 1): "10"},
        {f"var_{i}": "1" for i in range(SET_TEXTS_MAX + 1)},
    ],
    ids=["long value", "long key", "too many keys"],
)
def test_the_nested_commit_body_is_bounded_like_the_flat_one(
    client: TestClient, migrated_engine: Engine, texts: dict[str, str]
) -> None:
    raw_id = capture(client, "tractions 1 fois 10")
    reply = client.post(f"/seance-texte/{raw_id}/validation", json=_nested_body(texts), headers=HTMX)
    assert reply.status_code == 422
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.session)).scalar() == 0


def test_the_nested_commit_body_takes_texts_at_the_bounds(client: TestClient) -> None:
    raw_id = capture(client, "tractions 1 fois 10")
    texts = {f"var_{i}": "" for i in range(SET_TEXTS_MAX - 1)} | {"reps": "1" * FIELD_MAX}
    reply = client.post(f"/seance-texte/{raw_id}/validation", json=_nested_body(texts), headers=HTMX)
    assert reply.status_code in {200, 204}


def test_reprocessing_a_committed_report_is_refused_before_any_ai_call(
    client: TestClient, migrated_engine: Engine, llm: FakeLlm
) -> None:
    raw_id = capture(client, "tractions 1 fois 10")
    picked = session_text.draft(migrated_engine, 1, raw_id, date(2026, 11, 3)).rows[0].exercise
    assert picked is not None
    texts = {"reps": "10"}
    body = _nested_body(texts) | {
        "exercises": [
            {"key": "0", "exercise_id": picked.id, "sets": [{"key": "0.0", "type": "work", "texts": texts}]}
        ]
    }
    assert client.post(f"/seance-texte/{raw_id}/validation", json=body, headers=HTMX).status_code == 204
    calls = len(llm.calls)
    again = client.post(f"/seance-texte/{raw_id}/analyse", json={}, headers=HTMX)
    assert again.status_code == 200 and "HX-Redirect" not in again.headers
    # The refusal re-renders the committed page (`web/ai.reprocess_response`); that page has no
    # status slot and the button swaps nothing, so the message is not shown: open point of the
    # 2026-12-17 audit outcome.
    assert TEXT("session_text.committed_title") in again.text
    assert calls == len(llm.calls)  # refused before any AI call
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.set_entry)).scalar() == 1
