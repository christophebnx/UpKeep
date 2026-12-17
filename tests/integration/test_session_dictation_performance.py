"""The dictation draft page with a realistic catalog (A2b): 150 exercises (some with a variable and
a setting) and a 15-set answer, median of 30 `GET /seance-audio/{id}` under 1 s; the catalog build the
prompt and the draft share is timed and its query count reported (one query per exercise today).
To time it alone: `uv run pytest -q tests/integration/test_session_dictation_performance.py -s`."""

from __future__ import annotations

import json
import statistics
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from support.fake_llm import FakeLlm, FakeSpeech, StaticGateway

from upkeep.config import Settings
from upkeep.services import devices, exercises, session_dictation, variables
from upkeep.services.exercises import ExerciseForm
from upkeep.services.variables import VariableForm
from upkeep.web.app import create_app
from upkeep.web.auth import COOKIE_NAME

pytestmark = pytest.mark.timing

USER = 1
NOW = datetime(2026, 12, 17, 18, 40, tzinfo=UTC)
TZ = ZoneInfo("Europe/Brussels")
CALLS = 30
MEDIAN_LIMIT_S = 1.0
CATALOG_SIZE = 150
CATEGORIES = ("strength", "bodyweight", "kettlebell", "cardio")


def _set(reps: int, weight: int) -> dict[str, object]:
    return {
        "type": "work",
        "reps": reps,
        "weight_g": weight,
        "duration_s": None,
        "distance_m": None,
        "measures": [],
    }


@pytest.fixture
def catalog_ids(migrated_engine: Engine) -> list[int]:
    rpe = variables.create(migrated_engine, USER, VariableForm("RPE", "decimal", "set", scale="1"))
    resistance = variables.create(migrated_engine, USER, VariableForm("Resistance", "int", "setting"))
    ids = []
    for index in range(CATALOG_SIZE):
        category = CATEGORIES[index % len(CATEGORIES)]
        found = exercises.create(
            migrated_engine, USER, ExerciseForm(f"Exercice numero {index:03d}", category, "gym")
        )
        if index % 3 == 0:
            exercises.add_field(migrated_engine, USER, found, variable_id=rpe)
        if index % 5 == 0:
            exercises.add_field(migrated_engine, USER, found, variable_id=resistance)
        ids.append(found)
    return ids


def answer(ids: list[int]) -> str:
    items = [
        {
            "order": n,
            "exercise": f"e{ids[n * 8]}",  # indexes divisible by 4 are strength: weight is recorded
            "said": f"exercice {n}",
            "settings": [],
            "sets": [_set(8, 70_000 + 500 * k) for k in range(3 if n < 3 else 2)],
            "notes": None,
        }
        for n in range(6)
    ]
    count = sum(len(item["sets"]) for item in items)  # type: ignore[arg-type]
    assert count == 15
    return json.dumps(
        {
            "date": None,
            "start_time": "18:00",
            "duration_s": 3600,
            "location": "gym",
            "exercises": items,
            "unmatched": [],
            "notes": None,
        }
    )


@pytest.fixture
def ai_client(settings: Settings, migrated_engine: Engine, catalog_ids: list[int]) -> Iterator[TestClient]:
    gateway = StaticGateway(FakeLlm(answer(catalog_ids)), FakeSpeech("des exercices"))
    app = create_app(settings, migrated_engine, clock=lambda: NOW, run_scheduler=False, ai=gateway)
    with TestClient(app) as client:
        token = devices.pair(
            migrated_engine, devices.add_device(migrated_engine, "perf", NOW).code, NOW
        ).token
        assert token is not None
        client.cookies.set(COOKIE_NAME, token)
        yield client


def test_the_catalog_build_and_the_draft_page_stay_under_a_second(
    ai_client: TestClient, migrated_engine: Engine
) -> None:
    created = ai_client.post(
        "/seance-audio",
        json={"audio_base64": "YWJj", "media_type": "audio/mp4"},
        headers={"hx-request": "true"},
    )
    assert created.status_code == 204
    raw_id = int(str(created.headers["HX-Redirect"]).rsplit("/", 1)[1])
    page = ai_client.get(f"/seance-audio/{raw_id}")
    assert page.status_code == 200 and page.text.count('class="draft-row ') == 6
    queries: list[str] = []
    event.listen(migrated_engine, "before_cursor_execute", lambda *a: queries.append(a[2]))
    build: list[float] = []
    for _ in range(CALLS):
        queries.clear()
        started = time.perf_counter()
        with migrated_engine.connect() as connection:
            session_dictation._catalog(connection, USER)
        build.append(time.perf_counter() - started)
    catalog_queries = len(queries)
    durations = []
    for _ in range(CALLS):
        started = time.perf_counter()
        assert ai_client.get(f"/seance-audio/{raw_id}").status_code == 200
        durations.append(time.perf_counter() - started)
    median = statistics.median(durations)
    print(
        f"\ncatalog build ({CATALOG_SIZE} exercises): median {statistics.median(build) * 1000:.0f} ms, "
        f"{catalog_queries} queries; draft page: median {median * 1000:.0f} ms, "
        f"max {max(durations) * 1000:.0f} ms"
    )
    assert median < MEDIAN_LIMIT_S


def test_the_draft_service_alone_and_the_prompt_build_are_fast(
    ai_client: TestClient, migrated_engine: Engine
) -> None:
    created = ai_client.post(
        "/seance-audio",
        json={"audio_base64": "YWJj", "media_type": "audio/mp4"},
        headers={"hx-request": "true"},
    )
    raw_id = int(str(created.headers["HX-Redirect"]).rsplit("/", 1)[1])
    timings = []
    for _ in range(CALLS):
        started = time.perf_counter()
        view = session_dictation.draft(migrated_engine, USER, raw_id, TZ)
        timings.append(time.perf_counter() - started)
    assert view.draft is not None and view.draft.set_count == 15
    print(f"\ndraft service: median {statistics.median(timings) * 1000:.0f} ms")
    assert statistics.median(timings) < MEDIAN_LIMIT_S
    with migrated_engine.connect() as connection:
        total = connection.execute(sa.select(sa.func.count()).select_from(sa.table("exercise"))).scalar_one()
    assert total == CATALOG_SIZE
